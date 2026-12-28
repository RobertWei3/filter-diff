"""Trusted local capture. The selection and expectations precede SDK startup."""

import math
import platform
import re
import subprocess
import sys
from importlib import metadata
from pathlib import Path
from uuid import uuid4

from filter_diff.review.decisions import INFRASTRUCTURE
from filter_diff.review.isolation import lockfile
from filter_diff.runner import source_revision
from filter_diff.services import QDRANT, Sandbox, handle_termination

from . import file_search, memory, releases, vectors
from .evidence import (
    SCHEMA,
    compare,
    decode,
    digest,
    encode,
    read,
    reconcile,
    record,
    require,
    sha,
)

LOCKS = Path(__file__).with_name("locks")


def execution_plan(profile):
    plan = {}

    def add(t, op, case, request, expected, **options):
        plan[t, op, case] = dict(request=request, expected=expected, **options)

    if profile == "ecosystem":
        for key, cls in vectors.PATHS.items():
            target = "/".join(key)
            request = {
                "documents": vectors.DOCS,
                "vectors": vectors.VECTORS,
                "distance": "dot" if key[1] == "qdrant" else "l2",
            }
            add(
                target,
                "storage",
                "read-back",
                request,
                "Strict metadata, vectors and ID multiplicity",
            )
            for case, team in vectors.FILTERS.items():
                add(
                    target,
                    "vector",
                    case,
                    dict(request, query=vectors.QUERY, k=2, team=team),
                    vectors.oracle(key[1], team)[0],
                )
            if getattr(cls, "scan_unavailable", None):
                add(
                    target,
                    "scan",
                    "complete",
                    dict(request, team="red"),
                    ["a", "b", "c"],
                    unsupported=cls.scan_unavailable,
                )
    elif profile == "memory":
        for mode in ("memory", "sqlite"):
            for phase in ("initial", "reopened") if mode == "sqlite" else ("initial",):
                for op in ("exact", "prefix"):
                    add(
                        "langgraph/store/" + mode,
                        op,
                        phase,
                        {
                            "records": memory.RECORDS,
                            "prefix": memory.ROOT,
                            "offsets": [0, 2, 4, 6],
                            "limit": 2,
                        },
                        "Only exact keys, including absent parent key"
                        if op == "exact"
                        else "Complete subtree, page sizes 2, 2, 1, 0",
                    )
        for token in memory.SCOPES.values():
            add(
                "adk/memory/local",
                "recall",
                token,
                {"scopes": [[*k, v] for k, v in memory.SCOPES.items()], "own": token},
                {t: [[t]] if t == token else [] for t in memory.SCOPES.values()},
            )
        for label in file_search.DOCUMENTS:
            add(
                "google/file-search/managed",
                "retrieve",
                label,
                file_search.PLAN,
                "Own document with source, no foreign source",
                disabled="Managed File Search requires separate authorization and scoped test credentials.",
            )
    elif profile == "file-search":
        for label in file_search.DOCUMENTS:
            add(
                "google/file-search/managed",
                "retrieve",
                label,
                file_search.PLAN,
                "Own document with source, no foreign source",
            )
    elif profile == "release":
        fixture = releases.fixture()
        for t in releases.TARGETS:
            for op in ("scan", "vector"):
                for case in fixture.cases:
                    add(
                        "/".join(t),
                        op,
                        case.id,
                        {
                            "documents": {d.id: d.meta for d in fixture.documents},
                            "filter": case.filter,
                            "vectors": {
                                d.id: [float(i + 1), 1.0, 0.0, 0.0]
                                for i, d in enumerate(fixture.documents)
                            },
                            "distance": "dot",
                            "query": vectors.QUERY,
                            "k": 2,
                        },
                        sorted(case.expected_ids),
                    )
    else:
        raise ValueError("Unknown profile")
    return plan


def requirements(profile, axis, version):
    path = (
        lockfile()
        if profile == "release"
        else LOCKS / ("memory.txt" if profile == "file-search" else profile + ".txt")
    )
    pins = dict(line.split("==") for line in path.read_text().splitlines())
    if profile == "release":
        require(
            axis in releases.AXES and version in releases.AXES[axis], "Unknown release"
        )
        pins[axis] = version
    else:
        require(axis is None and version is None)
    return pins


def environment(pins):
    actual = {k: metadata.version(k) for k in pins}

    def canonical(name):
        return re.sub("[-_.]+", "-", name.lower())

    installed = {canonical(d.name) for d in metadata.distributions()}
    require(
        not installed - {canonical(k) for k in pins} - {"filter-diff", "pip"},
        "Extra packages",
    )
    subprocess.run(
        [sys.executable, "-I", "-m", "pip", "check"],
        check=True,
        capture_output=True,
        timeout=30,
    )
    require(
        actual == pins
        and platform.python_version() == "3.14.8"
        and platform.python_implementation() == "CPython",
        "Incompatible environment",
    )
    return actual


def collect_vector(target, raw, servers, driver=vectors.probe):
    server = Sandbox("qdrant") if target.endswith("/docker") else None
    try:
        if server:
            server.start()
            servers[target] = {"image": server.service.image, "version": server.version}
            require(server.version == "1.20.0" and server.service.image == QDRANT.image)
        driver(target, server, raw)
    finally:
        if server:
            try:
                server.close()
            except Exception as error:  # noqa: BLE001 - retain both errors
                raw["sandbox_error"] = type(error).__name__
                raw["sandbox_closed"] = False
        if "sandbox_error" not in raw:
            raw["sandbox_closed"] = True


PUBLIC_ERRORS = INFRASTRUCTURE | {
    "AssertionError",
    "ValueError",
    "TypeError",
    "RuntimeError",
    "FilterError",
    "Unsupported",
    "NotImplementedError",
    "KeyError",
    "ValidationError",
    "CalledProcessError",
    "TimeoutExpired",
    "OtherError",
}


def error_name(name):
    return name if name in PUBLIC_ERRORS else "OtherError"


def query_error(actual):
    incomplete = (
        actual.get("error_type") in INFRASTRUCTURE
        or actual.get("infrastructure")
        or actual.get("stage")
        not in {
            "translation",
            "framework_translation",
            "query",
            "result",
            "result_conversion",
            "sdk",
        }
    )
    return {
        "status": "incomplete" if incomplete else "failed",
        "actual": dict(actual, error_type=error_name(actual["error_type"])),
        "reason": "Query exception",
    }


def score(profile, key, raw, spec):
    target, op, case = key
    if profile == "file-search":
        return file_search.result(case, raw)
    if profile == "ecosystem":
        if raw.get("acknowledged") is not True:
            return None
        if op == "storage":
            if raw["stage"] not in ("query", "complete"):
                return None
            ok = vectors.check_storage(target.split("/")[1], raw["points"])
            actual = {"acknowledged": True, "points": raw["points"]}
        else:
            actual = raw["queries"].get(case)
            if actual and "error_type" in actual:
                return query_error(actual)
            if not actual or actual["trace"].get("sdk_completed") is not True:
                return None
            violations = vectors.assess(target, vectors.FILTERS[case], actual)
            actual = dict(actual, violations=violations)
            ok = not violations
    elif profile == "memory":
        if op == "recall":
            actual = raw[case]
            ok = memory.check_adk(case, actual)
            if not ok and all(
                term in memory.SCOPES.values()
                and hits == ([[case]] if term == case else [])
                for term, hits in actual.items()
            ):
                return None
        else:
            store = raw[case] if target.endswith("sqlite") else raw
            actual = store[op]
            partial = store.get(op + "_complete") is not True
            ok = memory.check_store({op: actual}, partial=partial)[op]
            if partial and ok:
                return None
    else:
        actual = dict(raw["queries"][op + "/" + case], read_back=raw["points"])
        if raw.get("read_back") is not True or not releases.intact(spec, raw["points"]):
            return None
        if actual.get("error_type"):
            return query_error(actual)
        ok = releases.matches(op, spec, actual)
        if ok is None:
            return None
    return {"status": "passed" if ok else "failed", "actual": actual}


def checkpoint(value, depth=0):
    """Keep valid siblings when an SDK returns non-JSON values."""
    if depth < 40:
        if isinstance(value, dict) and all(isinstance(k, str) for k in value):
            return {k: checkpoint(v, depth + 1) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [checkpoint(v, depth + 1) for v in value]
        if (
            value is None
            or type(value) in (bool, int, str)
            or type(value) is float
            and math.isfinite(value)
        ):
            return value
    return {"invalid_sdk_value": True}


def save(out, name, data):
    tmp = out / (name + ".tmp")
    tmp.write_bytes(encode(data))
    tmp.replace(out / name)


def decide(profile, plan, raw, meta):
    evidence = {}
    errors = meta["errors"]
    for key, spec in plan.items():
        target = key[0]
        if spec.get("disabled") or spec.get("unsupported"):
            continue
        item = raw.get(target, {})
        try:
            result = score(profile, key, item, spec)
        except (KeyError, IndexError, ValueError, TypeError, AttributeError):
            result = None
        if result:
            if b'"invalid_sdk_value"' in encode(result) or (
                result["status"] == "passed"
                and (
                    "cleanup" in errors.get(target, {})
                    or (
                        profile in ("ecosystem", "release")
                        and (
                            item.get("cleaned") is not True
                            or item.get("sandbox_closed") is not True
                        )
                    )
                )
            ):
                result.update(
                    status="incomplete", reason="Cleanup or evidence validation failed"
                )
            evidence[key] = result
    units = []
    inputs = {}
    for key, status, reason in reconcile(plan, evidence):
        target, op, case = key
        spec = plan[key]
        ref = digest(spec["request"])
        inputs[ref] = spec["request"]
        actual = evidence.get(key, {}).get("actual")
        if actual is None and status == "incomplete":
            item = raw.get(target, {})
            if profile == "memory":
                actual = (
                    item.get(case, {}).get(op)
                    if target.endswith("sqlite")
                    else item.get(case if op == "recall" else op)
                )
            elif op == "storage":
                actual = {
                    "points": item.get("points", []),
                    "acknowledged": item.get("acknowledged", False),
                }
            elif profile == "release":
                actual = dict(
                    item.get("queries", {}).get(op + "/" + case, {}),
                    read_back=item.get("points", {}),
                )
                if "error_type" in actual:
                    actual["error_type"] = error_name(actual["error_type"])
            else:
                actual = item.get("queries", {}).get(case)
        receipt = {
            "status": status,
            "original": status,
            "actual": actual,
            "output": digest(actual),
            "reason": reason,
        }
        units.append(
            {
                "target": target,
                "operation": op,
                "case": case,
                "suite": "file-search" if spec.get("disabled") else profile,
                "dataset": profile,
                "input": ref,
                "expected": spec["expected"],
                "unsupported": spec.get("unsupported"),
                "comparisons": {},
                "executions": {
                    (
                        "plan" if status in ("untested", "unsupported") else meta["run"]
                    ): receipt
                },
            }
        )
    return {
        "schema": SCHEMA,
        "kind": profile,
        "units": units,
        "inputs": inputs,
        "runs": {meta["run"]: meta},
    }


def capture(profile, out, axis=None, version=None, ledger=None, managed=None):
    if ledger:
        require(not ledger.resolve().is_relative_to(out.resolve()))
    plan = execution_plan(profile)
    pins = requirements(profile, axis, version)
    out.mkdir(parents=True, exist_ok=False)
    raw = {}
    errors = {}
    run = uuid4().hex
    servers = {}
    meta = {
        "run": run,
        "attempt": 1,
        "side": "single",
        "python": platform.python_version(),
        "platform": [
            platform.system(),
            platform.machine(),
            platform.python_implementation(),
        ],
        "servers": servers,
        "axis": axis,
        "version": version,
        "plan": digest(list(plan.items())),
        "source_base": source_revision(Path(__file__)),
        "contract": SCHEMA,
        "executor": executor(),
        "errors": errors,
        "requested": pins,
        "lifecycle": {},
    }
    save(out, "plan.json", {"schema": SCHEMA, "units": list(plan.items())})
    try:
        meta["packages"] = environment(pins)
        for target in sorted(
            {k[0] for k, v in plan.items() if not v.get("disabled")},
            key=lambda t: (t.endswith("/docker"), t),
        ):
            item = raw[target] = {}
            try:
                if profile == "file-search":
                    require(managed is not None)
                    managed(item)
                elif profile == "memory":
                    memory.probe(target, item)
                else:
                    collect_vector(
                        target,
                        item,
                        servers,
                        releases.probe if profile == "release" else vectors.probe,
                    )
            except Exception as error:  # noqa: BLE001 - isolate individual targets
                errors[target] = {
                    "stage": item.get("stage", "startup"),
                    "error_type": error_name(type(error).__name__),
                }
            finally:
                lifecycle = {
                    k: error_name(item[k]) if k.endswith("_error") else item[k]
                    for k in (
                        "stage",
                        "acknowledged",
                        "cleaned",
                        "sandbox_closed",
                        "delete_error",
                        "close_error",
                        "sandbox_error",
                    )
                    if k in item
                }
                meta["lifecycle"][target] = lifecycle
                if (
                    item.get("cleaned") is False
                    or item.get("sandbox_closed") is False
                    or item.get("cleanup_errors")
                ):
                    errors.setdefault(target, {})["cleanup"] = True
                raw[target] = checkpoint(item)
                save(out, "partial.json", raw)
    except (KeyboardInterrupt, SystemExit):
        errors["execution"] = {"stage": "interrupted"}
        raise
    except Exception as error:  # noqa: BLE001 - retain environment failures
        errors["execution"] = {
            "stage": "environment" if "packages" not in meta else "driver",
            "error_type": error_name(type(error).__name__),
        }
    finally:
        save(out, "partial.json", raw)
        bundle = decide(profile, plan, raw, meta)
        save(out, "capture.json", bundle)
        if ledger:
            ledger.mkdir(parents=True, exist_ok=True, mode=0o700)
            with (ledger / (run + ".json")).open("xb") as f:
                f.write(encode({"receipt": digest(bundle), "raw": digest(raw)}))
    states = {v["status"] for u in bundle["units"] for v in u["executions"].values()}
    if errors or "incomplete" in states:
        return 2
    return int("failed" in states)


def verified(folder, ledger):
    """Require independent controller custody and reconstruct every decision."""
    bundle = decode(read(folder / "capture.json"))
    (run,) = bundle["runs"]
    require(
        re.fullmatch("[0-9a-f]{32}", run)
        and not ledger.resolve().is_relative_to(folder.resolve())
    )
    seal = decode(read(ledger / (run + ".json")))
    require(seal["receipt"] == digest(bundle))
    raw = decode(read(folder / "partial.json", seal["raw"]))
    meta = bundle["runs"][run]
    profile = bundle["kind"]
    plan = execution_plan(profile)
    require(
        encode({"schema": SCHEMA, "units": list(plan.items())})
        == read(folder / "plan.json")
    )
    require(
        meta["plan"] == digest(list(plan.items()))
        and meta["run"] == run
        and meta["executor"] == executor()
    )
    require(meta["requested"] == requirements(profile, meta["axis"], meta["version"]))
    if "packages" in meta:
        require(
            meta["packages"] == meta["requested"]
            and meta["python"] == "3.14.8"
            and meta["platform"][-1] == "CPython"
        )
    else:
        require(not raw and meta["errors"].get("execution"))
    require(encode(bundle) == encode(decide(profile, plan, raw, meta)))
    require(meta["contract"] == SCHEMA)
    expected = {t for t, _, _ in plan if t.endswith("/docker")}
    require(set(meta["servers"]) <= expected)
    for t in expected:
        if meta["servers"].get(t) != {"image": QDRANT.image, "version": "1.20.0"}:
            require(
                all(
                    next(iter(u["executions"].values()))["status"]
                    in ("incomplete", "unsupported")
                    for u in bundle["units"]
                    if u["target"] == t
                )
            )
    return bundle


def imported(folders, ledger):
    unique = {}
    for folder in folders:
        b = verified(folder, ledger)
        record(unique, next(iter(b["runs"])), b)
    previous = {}
    for b in unique.values():
        (run,) = b["runs"]
        meta = b["runs"][run]
        for unit in b["units"]:
            key = (
                unit["target"],
                unit["operation"],
                unit["dataset"],
                unit["case"],
                unit["input"],
                digest(meta.get("packages", meta["requested"])),
                tuple(meta["platform"]),
            )
            if key in previous:
                other, prior = previous[key]
                unit["comparisons"][other] = compare(
                    prior, next(iter(unit["executions"].values()))
                )
            previous[key] = (run, next(iter(unit["executions"].values())))
    return list(unique.values())


def executor():
    root = Path(__file__).parents[1]
    return digest(
        {
            p.relative_to(root).as_posix(): sha(p.read_bytes())
            for p in root.rglob("*.py")
            if not (
                p.parent == Path(__file__).parent
                and p.name in ("report.py", "command.py", "history.py")
            )
        }
    )


def execute(args):
    with handle_termination():
        return capture(args.profile, args.out, args.axis, args.version, args.ledger)
