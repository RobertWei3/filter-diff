"""Failure-only salvage. Never admit a checkpoint as a complete run."""

from contextlib import contextmanager

from filter_diff.behaviors import evaluate, plan
from filter_diff.cases import load_suite
from filter_diff.compare import meta_changes
from filter_diff.compat.evidence import decode, encode, read, require, sha
from filter_diff.portability import REGISTRY, assess
from filter_diff.review import decisions, mapped, observations
from filter_diff.review.plan import ALL, MATRIX

from .archive import SCHEMA, validate_trace
from .engine import append, safe


def confirmed(result):
    if result["status"] == "failure":
        return result
    if result["status"] == "error":
        violations = [v for v in result["violations"] if v != "exception"]
        if violations:
            return dict(
                result, status="failure", violations=violations, interrupted=True
            )
    return None


@contextmanager
def isolated(invalid):
    """A corrupt sibling must not discard separately checkable observations."""
    try:
        yield
    except (ValueError, LookupError, TypeError, AttributeError):
        if invalid is None:
            raise
        invalid.append(True)


def behavior_failures(target, raw, invalid):
    require(target in MATRIX)
    for spec in plan.probes(target, plan.SUITES, 1, 64):
        if spec.key not in raw:
            continue
        observation = raw[spec.key]
        with isolated(invalid):
            if finding := confirmed(evaluate.score(target, spec, observation)):
                yield (target, spec.suite, "behaviors", spec.case), finding
            continue
        # Later query validation failed. Independently rescore completed snapshots.
        snapshots = {}
        for stage in ("before", "after"):
            with isolated(invalid):
                if stage in observation and (
                    stage == "before"
                    or spec.request["action"] not in ("read", "vector")
                ):
                    diff = list(
                        evaluate.snapshot(
                            target, spec, observation[stage], stage == "after"
                        )
                    )
                    if diff:
                        snapshots[stage] = diff
        if snapshots:
            yield (
                (target, spec.suite, "behaviors", spec.case),
                {
                    "status": "failure",
                    "violations": [k + "_storage" for k in snapshots],
                    **snapshots,
                },
            )


def point_failures(target, dataset, points, vectors, invalid):
    changes = {}
    with isolated(invalid):
        require(type(points) is dict)
        for name, point in points.items():
            with isolated(invalid):
                changes.update(
                    observations.point_changes(
                        target, dataset, {name: point}, vectors, partial=True
                    )
                )
    return changes


def partial_queries(target, dataset, ds, op, queries, vectors, invalid):
    require(op in ("scan", "vector") and isinstance(queries, list))
    for case, response in zip(dataset.cases, queries):
        with isolated(invalid):
            row = {
                "operation": op,
                "filter": case.filter,
                "expected_ids": None
                if case.expected_ids is None
                else sorted(case.expected_ids),
            }
            observations.query(
                row, response, REGISTRY[tuple(target.split("/"))], vectors
            )
            if row["status"] == "failure" and not decisions.unavailable(
                {"error_type": None} | row
            ):
                yield (target, op, ds, case.id), row


def flushed(target, records, datasets, invalid=None):
    """Score complete responses before a later timeout without calling an SDK."""
    require(target in ALL)
    for ds, dataset in datasets.items():
        if ds not in records:
            continue
        with isolated(invalid):
            raw = records[ds]
            if target in MATRIX:
                vectors = observations.inputs(dataset)["vectors"]
                changes = point_failures(
                    target, dataset, raw.get("points", {}), vectors, invalid
                )
                if changes:
                    yield (
                        (target, "storage", ds, "read-back"),
                        {"status": "failure", "changes": changes},
                    )
                for op, queries in raw.get("queries", {}).items():
                    with isolated(invalid):
                        yield from partial_queries(
                            target, dataset, ds, op, queries, vectors, invalid
                        )
                continue
            if mapped.required(target, ds):
                if mapped.CONTROL not in records:
                    continue
                raw, _ = mapped.combine(
                    target, dataset, {"mixed": raw, "scalar": records[mapped.CONTROL]}
                )
            if raw["rejected"]:
                continue
            stored = raw["stored"]
            changes = {
                doc.id: diff
                for doc in dataset.documents
                if doc.id in stored and (diff := meta_changes(doc.meta, stored[doc.id]))
            }
            if changes:
                yield (
                    (target, "storage", ds, "read-back"),
                    {"status": "failure", "changes": changes},
                )
            if set(stored) != {d.id for d in dataset.documents}:
                continue
            for case, response in zip(dataset.cases, raw["queries"]):
                with isolated(invalid):
                    if case.expected_ids is None or decisions.unavailable(response):
                        continue
                    if response["error_type"]:
                        require(isinstance(response["error_type"], str))
                        yield (target, "scan", ds, case.id), response
                    else:
                        row = {
                            "operation": "scan",
                            "ids": observations.ids(response["ids"]),
                            "expected_ids": sorted(case.expected_ids),
                        }
                        assess(row, stored)
                        if row["status"] == "failure":
                            yield (target, "scan", ds, case.id), row
    if "behaviors" in records:
        yield from behavior_failures(target, records["behaviors"], invalid)


def collected(frame, invalid=None):
    datasets = load_suite("all")
    cases = decisions.required(datasets, ALL)
    config = frame["identity"]

    def normalized(row, info):
        key = decisions.identity(row)
        result = decisions.normalize(row, info, cases[key], datasets[key[2]])
        if result["status"] == "failure":
            yield key, result

    if "matrix" in frame:
        with isolated(invalid):
            matrix = frame["matrix"]
            for row in matrix["results"]:
                with isolated(invalid):
                    _, info = next(
                        decisions.matrix_rows(dict(matrix, results=[row]), config)
                    )
                    validate_trace(row, matrix["datasets"][row["dataset"]]["vectors"])
                    yield from normalized(row, info)
        for ds, dataset in datasets.items():
            with isolated(invalid):
                fixtures = frame["matrix"]["datasets"][ds]["fixtures"]
                for target, fixture in fixtures.items():
                    with isolated(invalid):
                        require(target in MATRIX)
                        changes = point_failures(
                            target,
                            dataset,
                            fixture["points"],
                            observations.inputs(dataset)["vectors"],
                            invalid,
                        )
                        if changes:
                            yield (
                                (target, "storage", ds, "read-back"),
                                {"status": "failure", "changes": changes},
                            )
    with isolated(invalid):
        for target, runs in frame.get("legacy", {}).items():
            for ds, run in runs.items():
                with isolated(invalid):
                    require(target in ALL - MATRIX)
                    for row, info in decisions.legacy_rows(
                        target, {ds: run}, {ds: datasets[ds]}
                    ):
                        with isolated(invalid):
                            yield from normalized(row, info)
                    changes = run["targets"][0]["storage_changes"]
                    if changes:
                        yield (
                            (target, "storage", ds, "read-back"),
                            {"status": "failure", "changes": changes},
                        )
    with isolated(invalid):
        for target, raw in frame.get("behaviors", {}).items():
            with isolated(invalid):
                yield from behavior_failures(target, raw, invalid)
    for state in ("pending", "interrupted"):
        with isolated(invalid):
            if state in frame:
                yield from flushed(
                    frame[state]["target"], frame[state]["records"], datasets, invalid
                )


def violations(frame, invalid=None):
    seen = set()
    for key, result in collected(frame, invalid):
        if key not in seen:
            seen.add(key)
            yield key, result


def salvage(folder):
    body = read(safe(folder) / "results.json")
    data = decode(body)
    require(type(data["exit_code"]) is int and data["exit_code"] == 2)
    members = {"results.json": sha(body)}
    failures = []
    invalid = []
    seen = set()
    for side in ("base", "head"):
        for name in (side + ".json", side + "-partial.json"):
            if not (folder / name).exists():
                continue
            payload = read(folder / name)
            members[name] = sha(payload)
            try:
                frame = decode(payload)
                require(
                    encode(frame["identity"])
                    == encode(dict(data["config"], sha=data[side]))
                )
                bad = []
                for key, value in violations(frame, bad):
                    if (side, key) in seen:
                        continue
                    seen.add((side, key))
                    failures.append(
                        {
                            "key": list(key),
                            "member": name,
                            "fingerprint": decisions.fingerprint(value),
                            "status": "failure",
                        }
                    )
                if bad:
                    invalid.append(name)
            except (ValueError, LookupError, TypeError, AttributeError):
                invalid.append(name)
    return {
        "schema": SCHEMA,
        "baseline": data["base"],
        "candidate": data["head"],
        "incomplete": True,
        "exit_code": 2,
        "members": members,
        "invalid": invalid,
        "confirmed": failures,
    }


def preserve(folder, receipt):
    append(receipt, encode(salvage(folder)))


def check(folder, receipt):
    require(not safe(receipt).resolve().is_relative_to(safe(folder).resolve()))
    evidence = salvage(folder)
    require(read(receipt) == encode(evidence))
    return evidence
