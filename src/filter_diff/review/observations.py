"""Translate bounded, untrusted observations into host-owned Phase 1 and 2 evidence."""

from __future__ import annotations

import json
import math
import secrets
import shutil
import time
import uuid
from dataclasses import asdict
from pathlib import Path

from filter_diff import checks, portability, runner
from filter_diff.adapters.haystack import REFERENCE, TARGETS
from filter_diff.compare import meta_changes
from filter_diff.model import Outcome
from filter_diff.review import isolation, mapped
from filter_diff.review.plan import MATRIX

TRACE = {
    "calls",
    "sdk_filters",
    "sdk_ids",
    "sdk_filter",
    "sdk_completed",
    "sdk_metadata",
    "framework_filter",
    "framework_metadata",
    "scores",
}


def fields(value, names):
    if not isinstance(value, dict) or value.keys() != set(names):
        raise ValueError("Missing or unexpected observation fields")


def sequence(value, size=None):
    if not isinstance(value, list) or (size is not None and len(value) != size):
        raise ValueError("Incorrect number of observations")
    return value


def ids(value):
    if not all(isinstance(doc, str) for doc in sequence(value)):
        raise ValueError("Expected document IDs")
    return value


def inputs(dataset):
    return {
        "documents": [asdict(doc) for doc in dataset.documents],
        "vectors": {doc.id: [float(i + 1), 1.0, 0.0, 0.0] for i, doc in enumerate(dataset.documents)},
        "filters": [case.filter for case in dataset.cases],
    }


def validate_reply(reply, request, tree):
    fields(reply, ("nonce", "imports", "observations"))
    if reply["nonce"] != request["nonce"]:
        raise ValueError("Stale worker response")
    paths = {module: path for path, (_, modules) in request["roots"].items() for module in modules}
    fields(reply["imports"], paths)
    for module, path in reply["imports"].items():
        expected = Path(tree, request["roots"][paths[module]][0], *module.split("."), "__init__.py")
        if not expected.exists():
            expected = expected.parent.with_suffix(".py")
        if not expected.is_file() or str(expected.relative_to(tree)) != path:
            raise ValueError("Unverified import path")
    fields(reply["observations"], request["datasets"])


class RecordedStore:
    """Feed Phase 1's trusted runner the raw replies for this single dataset."""

    def __init__(self, target, record, server):
        fields(record, ("queries", "stored", "rejected"))
        if not isinstance(record["stored"], dict) or not isinstance(record["rejected"], dict):
            raise TypeError("Invalid read-back")
        self.key = target.key
        self.title = target.title
        self.mode = target.mode
        self.packages = target.packages
        self.limitations = target.limitations
        self.sandbox = server
        self.record = record
        self.queries = iter(record["queries"])

    def setup(self, _docs):
        return self.record["rejected"]

    def read_back(self):
        return self.record["stored"]

    def teardown(self):
        pass

    def run(self, _expr):
        row = next(self.queries)
        fields(row, ("ids", "error_type", "error_message", "explicit_error", "stage"))
        if row["stage"] not in ("translation", "query") or type(row["explicit_error"]) is not bool:
            raise ValueError("Invalid query stage")
        if row["error_type"]:
            if row["ids"] is not None or not isinstance(row["error_type"], str):
                raise ValueError("Invalid query error")
        elif len(set(ids(row["ids"]))) != len(row["ids"]):
            raise ValueError("Duplicate scan ID")
        return Outcome(**dict(row, ids=None if row["ids"] is None else frozenset(row["ids"])))


def legacy(key, dataset, record, server, versions):
    target = TARGETS[key.rsplit("/", 1)[0]]
    fields(record, ("queries", "stored", "rejected"))
    sequence(record["queries"], len(dataset.cases))
    run = runner.run(dataset, REFERENCE(), [RecordedStore(target, record, server)])
    run.targets[0].versions = {pkg: versions[pkg] for pkg in target.packages}
    return dict(runner.to_jsonable(run), checks=[asdict(c) for c in checks.evaluate(run)])


def query(row, observation, cls, vectors):
    trace = observation["trace"]
    if not isinstance(trace, dict) or trace.keys() - TRACE:
        raise ValueError("Invalid SDK trace fields")
    row.update(trace)
    if "error_type" in observation:
        fields(observation, ("trace", "error_type", "error_message", "stage", "refused"))
        stage, refused = observation["stage"], observation["refused"]
        if (
            type(refused) is not bool
            or stage not in ("translation", "query")
            or not isinstance(observation["error_type"], str)
            or not observation["error_type"]
            or not isinstance(observation["error_message"], str)
        ):
            raise ValueError("Malformed query error")
        if stage == "query" and not trace.get("calls"):
            stage = "framework_translation" if refused else "before_sdk"
        elif stage == "query" and trace.get("sdk_completed"):
            stage = "result_conversion"
        status = "failure" if row["expected_ids"] is not None else "observed"
        row.update(
            status="error" if stage == "translation" and not refused else status,
            stage=stage,
            error_type=observation["error_type"],
            error_message=observation["error_message"],
            kind="unsupported" if refused else "unexpected_error",
        )
        return
    fields(observation, ("trace", "ids"))
    row.update(ids=ids(observation["ids"]), stage="result")
    required = TRACE - {"framework_metadata", "scores"}
    if cls.prefix:
        required.add("framework_metadata")
    if row["operation"] == "vector":
        required.add("scores")
    fields(trace, required)
    if (
        type(trace["calls"]) is not int
        or trace["calls"] < 1
        or trace["sdk_completed"] is not True
        or not sequence(trace["sdk_filters"], trace["calls"])
        or trace["sdk_filter"] != trace["sdk_filters"][0]
    ):
        raise ValueError("Missing SDK evidence")
    ids(trace["sdk_ids"])
    fields(trace["sdk_metadata"], trace["sdk_ids"])
    if cls.prefix:
        fields(trace["framework_metadata"], row["ids"])
    if row["operation"] == "vector":
        for score in sequence(trace["scores"], len(row["ids"])):
            if type(score) not in (float, int) or not math.isfinite(score):
                raise ValueError("Invalid score")
    portability.assess(row, vectors)
    portability.check_conversion(row, row["filter"], cls.prefix)


def matrix_target(matrix, key, dataset, name, record, server, versions):
    parts = tuple(key.split("/"))
    cls = portability.REGISTRY[parts]
    fields(record, ("queries", "points", "collection"))
    source = matrix["datasets"][name]
    vectors = source["vectors"]
    fields(record["points"], vectors)
    fixture = source["fixtures"][key] = {
        "exact": cls.exact,
        "points": record["points"],
        "collection": record["collection"],
        "storage_changes": {},
    }
    for doc in dataset.documents:
        point = record["points"][doc.id]
        fields(point, ("point_id", "payload", "vector"))
        meta = point["payload"].get(cls.prefix[:-1]) if cls.prefix else point["payload"]
        changes = meta_changes(doc.meta, meta) if isinstance(meta, dict) else {"*": "Missing metadata"}
        if point["vector"] != vectors[doc.id]:
            changes["$vector"] = "Stored vector differs from input"
        if changes:
            fixture["storage_changes"][doc.id] = changes
    queries = record["queries"]
    if not isinstance(queries, dict) or set(queries) not in ({"vector"}, {"scan", "vector"}):
        raise ValueError("Missing operation evidence")
    capabilities = {"vector": True, "scan": "scan" in queries}
    info = matrix["targets"].setdefault(
        key,
        {
            "capabilities": capabilities,
            "image": server.service.image if server else None,
            "server_version": server.version if server else None,
            "versions": {pkg: versions[pkg] for pkg in cls.packages},
        },
    )
    if info["capabilities"] != capabilities:
        raise ValueError("Inconsistent capability across datasets")
    for op in portability.OPERATIONS:
        for index, case in enumerate(dataset.cases):
            row = {
                "target": key,
                "operation": op,
                "case": case.id,
                "dataset": name,
                "filter": case.filter,
                "expected_ids": None if case.expected_ids is None else sorted(case.expected_ids),
            }
            if op in queries:
                query(row, sequence(queries[op], len(dataset.cases))[index], cls, vectors)
            else:
                row.update(status="inapplicable", reason=cls.scan_unavailable or "Scan capability withdrawn")
            matrix["results"].append(row)


def collect(root, roots, config, datasets, sha, image, versions):
    deadline = time.monotonic() + config["timeout"]
    tree = root / "tree"
    shutil.copyfile(isolation.HERE / "worker.py", root / "worker.py")
    if "src/filter_diff" not in roots:
        shutil.copytree(
            isolation.HERE.parent,
            root / "harness/filter_diff",
            ignore=shutil.ignore_patterns("__pycache__", "catalog", "review"),
        )
    # The private staging root contains only source and the entry point.
    root.chmod(0o755)
    data = {
        "identity": dict(config, sha=sha),
        "environment": uuid.uuid4().hex,
        "image": image,
        "imports": {},
        "legacy": {},
    }
    fixtures = {name: inputs(dataset) for name, dataset in datasets.items()}
    if MATRIX.intersection(config["targets"]):
        data["matrix"] = {k: config[k] for k in ("top_k", "page_size", "query", "distance")}
        data["matrix"].update(
            targets={},
            results=[],
            datasets={
                name: {"case_sha256": config["cases"][name], "vectors": values["vectors"], "fixtures": {}}
                for name, values in fixtures.items()
            },
        )
    for key in config["targets"]:
        _, backend, mode = key.split("/")
        with isolation.database(backend if mode == "docker" else None, image, deadline) as (network, server):
            inputs_by_name = fixtures.copy()
            if "odd" in fixtures and mapped.required(key, "odd"):
                control = inputs_by_name[mapped.CONTROL] = inputs(datasets["odd"])
                control["documents"] = [doc for doc in control["documents"] if doc["id"] == mapped.SCALAR]
                control["vectors"] = {mapped.SCALAR: control["vectors"][mapped.SCALAR]}
            request = {
                "roots": roots,
                "nonce": secrets.token_hex(16),
                "target": key,
                "datasets": inputs_by_name,
                "ports": server.service.ports if server else [],
                "password": server.password if backend == "pgvector" else None,
            }
            output = isolation.container(
                image, network, deadline, ["/input/worker.py"], tree=root, request=json.dumps(request).encode()
            )
            reply = isolation.decode(output)
            validate_reply(reply, request, tree)
            data["imports"].update(reply["imports"])
            for name, dataset in datasets.items():
                record = reply["observations"][name]
                if key in MATRIX:
                    matrix_target(data["matrix"], key, dataset, name, record, server, versions)
                else:
                    probes = None
                    if mapped.required(key, name):
                        probes = {"mixed": record, "scalar": reply["observations"][mapped.CONTROL]}
                        try:
                            record, _ = mapped.combine(key, dataset, probes)
                        except (ValueError, TypeError, AttributeError, KeyError) as exc:
                            raise mapped.InvalidMapping(key, probes, exc) from exc
                    run = legacy(key, dataset, record, server, versions)
                    if probes:
                        run["mapping_probes"] = probes
                    data["legacy"].setdefault(key, {})[name] = run
    return data
