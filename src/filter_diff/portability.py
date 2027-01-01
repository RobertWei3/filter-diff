"""Compare concrete operations, keeping case contracts separate from observations."""

from __future__ import annotations

import hashlib
import platform
from collections import Counter, defaultdict
from contextlib import ExitStack
from copy import deepcopy
from datetime import datetime, timezone
from itertools import product
from pathlib import Path

from filter_diff.adapters.qdrant import (
    PAGE,
    QUERY,
    TOP_K,
    Haystack,
    LangChain,
    Native,
    encode,
)
from filter_diff.cases import CATALOG
from filter_diff.compare import _strict_equal, meta_changes
from filter_diff.model import CaseFile
from filter_diff.runner import _versions, source_revision
from filter_diff.services import Sandbox

TargetKey = tuple[str, str, str]

REGISTRY = {
    (cls.framework, cls.backend, mode): cls
    for cls in (Haystack, LangChain, Native)
    for mode in ("local", "docker")
}
OPERATIONS = ("scan", "vector")


def fields(expr, *, required=False):
    if "conditions" in expr:
        return {field for sub in expr["conditions"] for field in fields(sub, required=required)}
    if required and expr["op"] == "not in" and expr["value"] == []:
        return set()
    return {expr["field"]}


def sdk_leaves(value):
    if isinstance(value, list):
        for item in value:
            yield from sdk_leaves(item)
    elif isinstance(value, dict):
        if "key" in value:
            yield value
        else:
            for item in value.values():
                yield from sdk_leaves(item)


def operands(expr):
    """Keep field/operand pairs, allowing reordered groups and expanded membership."""
    if "conditions" in expr:
        for sub in expr["conditions"]:
            yield from operands(sub)
        return
    field, op, value = expr["field"], expr["op"], expr["value"]
    if op in ("in", "not in"):
        for item in value:
            yield field, "eq", item
    elif op in ("==", "!="):
        yield field, "eq", value
    else:
        if isinstance(value, str):
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        yield field, {">": "gt", ">=": "gte", "<": "lt", "<=": "lte"}[op], value


def sdk_operands(leaves, prefix):
    for leaf in leaves:
        field = leaf["key"].removeprefix(prefix)
        if "range" in leaf:
            bounds = leaf["range"]
            if (
                bounds.keys() == {"gte", "lte"}
                and all(type(v) in (int, float) for v in bounds.values())
                and bounds["gte"] == bounds["lte"]
            ):
                yield field, "eq", bounds["gte"]
            else:
                for op, value in bounds.items():
                    if isinstance(value, str):
                        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
                    yield field, op, value
        else:
            match = leaf.get("match", leaf)
            for value in match.get("any", [match.get("value")]):
                yield field, "eq", value


def bindings(terms):
    # Closed ranges can normalize 1 to 1.0, but True is a different filter operand.
    return Counter((key, op, isinstance(value, bool), value) for key, op, value in terms)


def normalize(value, prefix):
    if isinstance(value, list):
        return [normalize(item, prefix) for item in value]
    if isinstance(value, dict):
        return {k: v.removeprefix(prefix) if k == "key" else normalize(v, prefix) for k, v in value.items()}
    return value


def assess(row, vectors, exact=True):
    """Check the result without removing, inserting or reordering a single hit."""
    ids, expected = row["ids"], row["expected_ids"]
    vector = row["operation"] == "vector"
    problems = []
    if len(ids) != len(set(ids)):
        problems.append("duplicate_ids")
    if set(ids) - vectors.keys():
        problems.append("unknown_ids")
    if vector and len(ids) > TOP_K:
        problems.append("top_k")
    if expected is not None:
        actual = set(ids)
        wanted = set(expected)
        if vector and exact:
            # Dot with [1, 0, ...]. Compare scores to allow ties, including at K.
            rank = sorted(expected, key=lambda i: -vectors[i][0])[:TOP_K]
            scores = [vectors[i][0] for i in rank]
            row["expected_scores"] = scores
            if [vectors[i][0] for i in ids if i in vectors] != scores:
                problems.append("ranking_or_count")
            if len({vectors[i][0] for i in expected}) == len(expected):
                row["expected_top_k"] = rank
                wanted = set(rank)
            else:
                wanted = {i for i in expected if len(expected) <= TOP_K or vectors[i][0] > scores[-1]}
        row["missing_ids"] = sorted(wanted - actual) if not vector or exact else None
        row["extra_ids"] = sorted(actual - (wanted if "expected_top_k" in row else set(expected)))
        if vector:
            row["outside_filter"] = sorted(actual - set(expected))
        if row["extra_ids"] or row["missing_ids"]:
            problems.append("wrong_ids")
    row["violations"] = problems
    row["status"] = "failure" if problems else "observed" if expected is None else "pass"
    if problems:
        row["kind"] = "incorrect_result"


def error(exc, stage):
    return {
        "stage": stage,
        "error_type": type(exc).__name__,
        "error_message": str(exc)[:1200],
    }


def check_conversion(row, expr, prefix):
    """Enforce trace integrity separately from the YAML ID expectation."""
    expected = {prefix + field for field in fields(expr)}
    # Haystack can compile an empty exclusion to a field-free tautology.
    required = {prefix + field for field in fields(expr, required=True)}
    for page, translated in enumerate(row.get("sdk_filters", [row["sdk_filter"]]), 1):
        leaves = list(sdk_leaves(translated))
        actual = {leaf["key"] for leaf in leaves}
        if (
            actual - expected
            or required - actual
            or (len(expected) > 1 and bindings(operands(expr)) != bindings(sdk_operands(leaves, prefix)))
        ):
            stage = "field_mapping" if actual else "filter_translation"
        elif not _strict_equal(translated, row["sdk_filter"]):
            stage = "filter_translation"
        else:
            continue
        row["violations"].append(stage)
        row["first_divergence"] = stage
        row["divergent_call"] = page
        break

    if Counter(row["ids"]) != Counter(row["sdk_ids"]) or (
        row["operation"] == "vector" and row["ids"] != row["sdk_ids"]
    ):
        row["violations"].append("result_conversion")
        row.setdefault("first_divergence", "result_conversion")
    if row["violations"]:
        row["status"] = "failure"
        row.setdefault("kind", "trace_mismatch")
        row.setdefault("first_divergence", "retrieval" if row["operation"] == "vector" else "query")

    # Metadata changes are evidence, independent of the case's ID contract.
    if "framework_metadata" in row:
        row["metadata_changes"] = {}
        for doc_id in row["framework_metadata"].keys() | row["sdk_metadata"].keys():
            meta = row["framework_metadata"].get(doc_id)
            before = row["sdk_metadata"].get(doc_id)
            if isinstance(before, dict) and isinstance(meta, dict):
                changes = meta_changes(before, meta)
                if changes:
                    row["metadata_changes"][doc_id] = changes
            elif not _strict_equal(before, meta):
                row["metadata_changes"][doc_id] = {"*": f"{before!r} -> {meta!r}"}
        if row["metadata_changes"]:
            row.setdefault("first_divergence", "result_conversion")


def exercise(adapter, case, row, fixture):
    stage = "translation"
    try:
        condition = adapter.translate(deepcopy(case.filter))
        row["framework_filter"] = encode(condition)
        stage = "query"
        with adapter.observe(row["operation"], row):
            if row["operation"] == "scan":
                result = adapter.scan(condition)
                row["ids"] = sorted(result)
            else:
                hits = adapter.vector(condition)
                row["ids"] = [doc for doc, _ in hits]
                row["scores"] = [score for _, score in hits]
        stage = "adapter"
        if not row["calls"]:
            raise RuntimeError("No SDK call observed for the requested operation")
        row["stage"] = "result"
        assess(row, adapter.vectors, fixture["exact"])
        row["normalized_filter"] = normalize(row["sdk_filter"], adapter.prefix)
        check_conversion(row, case.filter, adapter.prefix)
    except Exception as exc:  # noqa: BLE001 - retain failures as evidence
        refused = adapter.refused(exc)
        if stage == "query" and not row.get("calls"):
            stage = "framework_translation" if refused else "before_sdk"
        elif stage == "query" and row.get("sdk_completed"):
            stage = "result_conversion"
        incomplete = (
            (stage in ("translation", "adapter") and not refused)
            or isinstance(exc, (OSError, ImportError))
            or type(exc).__name__ in {"ResponseHandlingException", "ConnectError", "ReadTimeout"}
        )
        row.update(error(exc, stage))
        row["kind"] = (
            "adapter_or_environment" if incomplete else "unsupported" if refused else "unexpected_error"
        )
        row["status"] = "error" if incomplete else "failure" if row["expected_ids"] is not None else "observed"
        row["first_divergence"] = stage
    touched = {name.split(".")[0] for name in fields(case.filter)} | {"*"}
    if row["operation"] == "vector":
        touched.add("$vector")
    if any(touched.intersection(changes) for changes in fixture["storage_changes"].values()):
        row["first_divergence"] = "storage"


def prepare(adapter, dataset, fixture):
    stage = "setup"
    try:
        adapter.setup()
        stage = "write"
        adapter.write(deepcopy(dataset.documents))
        stage = "read_back"
        adapter.read_back(fixture)
        if fixture["points"].keys() != adapter.vectors.keys():
            raise ValueError("Missing or unexpected document after write")
        for doc in dataset.documents:
            point = fixture["points"][doc.id]
            payload = point["payload"]
            meta = adapter.metadata(payload)
            changes = meta_changes(doc.meta, meta) if isinstance(meta, dict) else {"*": "Missing metadata"}
            if point["vector"] != adapter.vectors[doc.id]:
                changes["$vector"] = "Stored vector differs from input"
            if changes:
                fixture["storage_changes"][doc.id] = changes
    except Exception as exc:  # noqa: BLE001 - retain failures as evidence
        fixture["error"] = error(exc, stage)


def compare_rows(rows):
    """Compare like operations only. Native is another observation, never an oracle."""
    index = {(r["target"], r["case"], r["operation"]): r for r in rows}
    for row in rows:
        if row["status"] in ("inapplicable", "error"):
            continue
        suffix = f"/{row['backend']}/{row['mode']}"
        native = index.get(("native" + suffix, row["case"], row["operation"]))
        peers = {"native": "native" + suffix, "local": f"{row['framework']}/{row['backend']}/local"}
        if row["framework"] == "haystack" and (
            not native or native["status"] in ("error", "inapplicable") or native["ids"] is None
        ):
            peers["langchain"] = "langchain" + suffix
        for axis, target in peers.items():
            peer = index.get((target, row["case"], row["operation"]))
            if not peer or peer is row or peer["status"] in ("inapplicable", "error"):
                continue
            if (peer["ids"], peer.get("error_type")) == (
                row["ids"],
                row.get("error_type"),
            ):
                continue
            diff = {
                "target": target,
                "ids": peer["ids"],
                "error_type": peer.get("error_type"),
            }
            if peer["ids"] is not None and row["ids"] is not None:
                diff["missing_ids"] = sorted(set(peer["ids"]) - set(row["ids"]))
                diff["extra_ids"] = sorted(set(row["ids"]) - set(peer["ids"]))
            row.setdefault("differences", {})[axis] = diff
            if axis == "local":
                stage = "sdk_or_server"
            elif row.get("normalized_filter") != peer.get("normalized_filter"):
                stage = "filter_translation"
            else:
                stage = "query"
            row.setdefault("first_divergence", stage)


def run_target(data, datasets, target, operations, remote, startup):
    cls = REGISTRY[target]
    framework, backend, mode = target
    key = "/".join(target)
    for name, dataset in datasets.items():
        source = data["datasets"][name]
        fixture = source["fixtures"][key] = {
            "storage_changes": {},
            "exact": cls.exact,
        }
        with ExitStack() as cleanup:
            if remote and startup:
                fixture["error"] = startup
            elif any(op != "scan" or not cls.scan_unavailable for op in operations):
                try:
                    adapter = cls(remote, deepcopy(source["vectors"]))
                except Exception as exc:  # noqa: BLE001 - report construction separately
                    fixture["error"] = error(exc, "adapter")
                else:
                    cleanup.callback(adapter.close)
                    fixture["collection"] = adapter.collection
                    prepare(adapter, dataset, fixture)
            for case, op in product(dataset.cases, operations):
                row = {
                    "target": key,
                    "framework": framework,
                    "backend": backend,
                    "mode": mode,
                    "dataset": name,
                    "case": case.id,
                    "group": case.group,
                    "operation": op,
                    "filter": case.filter,
                    "expected_ids": sorted(case.expected_ids) if case.expected_ids is not None else None,
                    "ids": None,
                    "missing_ids": None,
                    "extra_ids": None,
                }
                if op == "scan" and cls.scan_unavailable:
                    row.update(status="inapplicable", reason=cls.scan_unavailable)
                elif "error" in fixture:
                    row.update(status="error", kind="fixture", **fixture["error"])
                    row["first_divergence"] = row["stage"]
                else:
                    exercise(adapter, case, row, fixture)
                data["results"].append(row)


def harness_digest():
    files = sorted(Path(__file__).parent.rglob("*.py"))
    digest = hashlib.sha256()
    for file in files:
        digest.update(file.relative_to(Path(__file__).parent).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(file.read_bytes()).digest())
    return digest.hexdigest()


def run_matrix(
    datasets: dict[str, CaseFile],
    selection: list[TargetKey],
    operations: tuple[str, ...] = OPERATIONS,
    *,
    check: bool = False,
    custom: Path | None = None,
) -> dict:
    """Run each selected path on an independent copy of every selected fixture."""
    data = {
        "started_at": datetime.now(timezone.utc).isoformat(),
        "python": platform.python_version(),
        "harness_revision": source_revision(Path(__file__)),
        "harness_sha256": harness_digest(),
        "check": check,
        "top_k": TOP_K,
        "query": QUERY,
        "distance": "dot",
        "page_size": PAGE,
        "targets": {},
        "datasets": {},
        "results": [],
    }
    for name, dataset in datasets.items():
        path = custom or CATALOG / f"{name}.yaml"
        data["datasets"][name] = {
            "case_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "documents": {doc.id: doc.meta for doc in dataset.documents},
            "vectors": {doc.id: [float(i + 1), 1.0, 0.0, 0.0] for i, doc in enumerate(dataset.documents)},
            "fixtures": {},
        }
    with ExitStack() as resources:
        server = startup = None
        for framework, backend, mode in selection:
            cls = REGISTRY[framework, backend, mode]
            key = f"{framework}/{backend}/{mode}"
            applicable = any(op != "scan" or not cls.scan_unavailable for op in operations)
            if mode == "docker" and applicable and server is None:
                server = Sandbox(backend)
                resources.callback(server.close)
                try:
                    server.start()
                except Exception as exc:  # noqa: BLE001 - retain failures as evidence
                    startup = error(exc, "service")
            remote = server if mode == "docker" else None
            data["targets"][key] = {
                "framework": framework,
                "backend": backend,
                "mode": mode,
                "versions": _versions(cls.packages),
                "capabilities": {
                    "scan": not cls.scan_unavailable,
                    "scan_reason": cls.scan_unavailable,
                    "vector": True,
                    "limitations": cls.limitations,
                },
                "payload_prefix": cls.prefix,
                "image": remote.service.image if remote else None,
                "server_version": remote.version if remote else None,
            }
            run_target(data, datasets, (framework, backend, mode), operations, remote, startup)
    rows = data["results"]
    compare_rows(rows)
    summary = {}
    for axis in ("target", "framework", "mode", "operation", "group"):
        counts = defaultdict(Counter)
        for row in rows:
            counts[row[axis]][row["status"]] += 1
        summary[axis] = {k: dict(v) for k, v in counts.items()}
    data["summary"] = summary
    incomplete = any(r["status"] == "error" for r in rows) or not any(
        r["status"] != "inapplicable" and (not check or r["expected_ids"] is not None) for r in rows
    )
    failed = any(r["status"] == "failure" for r in rows)
    data["exit_code"] = 2 if incomplete else int(check and failed)
    return data
