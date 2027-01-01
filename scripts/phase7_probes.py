"""Fresh, local investigations. The archived diagnoses are read-only inputs."""

import argparse
import signal
import sys
import uuid
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from filter_diff.adapters.qdrant import QUERY, TOP_K
from filter_diff.behaviors.operations import parameters
from filter_diff.cases import load_suite
from filter_diff.compat.evidence import decode, encode, read, require
from filter_diff.history import diagnosis, engine
from filter_diff.history.experiments import checked_lock
from filter_diff.model import Case, CaseFile, DocSpec
from filter_diff.portability import OPERATIONS, REGISTRY, exercise, prepare
from filter_diff.services import Sandbox, handle_termination


def hypothesis(name):
    if name.startswith("nested"):
        return (
            "write loss or path rewrite",
            "Cross flat and nested values after read-back",
            "stored path and query key",
        )
    if "date" in name:
        return (
            "text inference or comparison conversion",
            "Change only UTC suffix",
            "schema and native date IDs",
        )
    if "strong-not" in name:
        return (
            "tokenization or negation",
            "Change only tokenization and compare the positive conjunction",
            "native complement IDs",
        )
    if "empty-list" in name:
        return (
            "validation or membership semantics",
            "Compare singleton and empty membership",
            "first rejected call",
        )
    if "not" in name:
        return (
            "unsupported NOT or grouping",
            "Compare conjunction with its complement",
            "first rejected clause or decoded IDs",
        )
    return (
        "empty group rejected or treated as no constraint",
        "Compare equality, empty OR and match-none",
        "selector and first response",
    )


def inventory(root):
    runs = engine.bundled()
    require(encode(engine.reconcile(runs)) == read(root / "ledger/results.json"))
    catalog = load_suite("all")
    records = {}
    pointers = {}
    for pair, axis in (("52264875763", "source"), ("52266425938", "sdk")):
        data = engine.compare(runs, pair + "-base", pair + "-head", axis)
        require(encode(data) == read(root / pair / "results.json"))
        report = diagnosis.diagnose(data)
        require(encode(report) == read(root / (pair + "-diag") / "results.json"))
        previous = [r for r in report["diagnoses"] if r["decision"] == "pre_existing"]
        require(
            Counter(r["category"] for r in previous)
            == {"unknown": 51, "translation": 12, "storage_change": 6}
        )
        for r in previous:
            if r["category"] != "unknown":
                continue
            key = tuple(r["key"])
            _target, _op, ds, name = key
            case = next(c for c in catalog[ds].cases if c.id == name)
            reasons, test, missing = hypothesis(name)
            row = {
                "key": key,
                "expectation": f"cases/{ds}.yaml#{name}",
                "predicate": case.filter,
                "expected": sorted(case.expected_ids),
                "symptom": r["observation"],
                "hypotheses": reasons,
                "intervention": test,
                "missing": missing,
            }
            require(encode(records.setdefault(key, row)) == encode(row))
            pointers.setdefault(key, []).append(pair + "/results.json" + r["evidence"])
    require(len(records) == 51)
    for row in records.values():
        row["evidence"] = pointers[row["key"]]
        require(len(row["evidence"]) == 2)
        if row["key"][1] == "vector":
            row["expectation"] += " (exact top two by dot product)"
    return list(records.values())


@contextmanager
def capture_http(adapter, calls):
    """Observe only this disposable collection, without storing request headers."""
    import httpx

    original = httpx.Client.send

    def send(client, request, **kwargs):
        response = original(client, request, **kwargs)
        if str(request.url).startswith(
            adapter.location + "/collections/" + adapter.collection + "/points/"
        ):
            calls.append(
                {
                    "path": request.url.path,
                    "request": decode(request.content),
                    "status": response.status_code,
                    "response": decode(response.read()),
                }
            )
        return response

    with patch.object(httpx.Client, "send", send):
        yield


def query(adapter, fixture, op, name, expr, expected):
    row = {"operation": op, "expected_ids": expected, "http": []}
    case = Case(name, "phase7", expr, "", frozenset(expected))
    with parameters(adapter, op, row), capture_http(adapter, row["http"]):
        exercise(adapter, case, row, fixture)
    return row


PROBES = {
    "positive": ({"field": "page", "op": "==", "value": "100"}, ["foo0"]),
    "membership": ({"field": "page", "op": "in", "value": []}, []),
    "empty-or": ({"op": "OR", "conditions": []}, []),
}


def validate_or(record, framework, mode):
    """Check the one-point intervention independently at each observed boundary."""
    prefix = {"native": "", "langchain": "metadata."}[framework]
    point = record["points"]["foo0"]
    payload = point["payload"]
    require(point["point_id"] == str(uuid.uuid5(uuid.NAMESPACE_URL, "foo0")))
    require(
        record["exact"] is True
        and not record["storage_changes"]
        and "error" not in record
    )
    outcomes = {}
    require(
        set(record["points"]) == {"foo0"}
        and (payload["metadata"] if prefix else payload) == {"page": "100"}
    )
    require(encode(point["vector"]) == encode([1.0, 1.0, 0.0, 0.0]))
    online = mode == "docker"
    require(record["server"] == ("1.20.0" if online else None))
    ops = ["vector"] if prefix else OPERATIONS
    require(set(record["queries"]) == {op + "/" + n for op in ops for n in PROBES})
    for op in ops:
        params = {"collection": record["collection"]}
        if op == "vector":
            params.update(query=QUERY, limit=TOP_K, exact=True if online else None)
        for name, (_, expected) in PROBES.items():
            row = record["queries"][op + "/" + name]
            match = {"value": "100"} if name == "positive" else {"any": []}
            selector = {"must": [{"key": prefix + "page", "match": match}]}
            if name == "empty-or":
                selector = {"should": []}
            actual = row["ids"]
            require(
                actual in ([], ["foo0"]) and (name == "empty-or" or actual == expected)
            )
            failed = actual != expected
            violations = ["wrong_ids"] if failed else []
            if failed and op == "vector":
                violations.insert(0, "ranking_or_count")
            require(
                row["operation"] == op
                and row["sdk_filter"] == selector
                and row["violations"] == violations
                and row["missing_ids"] == []
                and row["extra_ids"] == (actual if failed else [])
                and "error_type" not in row
            )
            if name == "empty-or":
                outcomes[op] = "failed" if failed else "passed"
            require(
                row["stage"] == "result"
                and row["sdk_completed"] is True
                and type(row["calls"]) is int
                and row["calls"] == 1
                and row["sdk_filters"] == [selector]
                and row["framework_filter"] == selector
                and row["expected_ids"] == expected
                and row["sdk_ids"] == row["ids"] == actual
                and row["status"] == ("pass" if actual == expected else "failure")
                and encode(row["parameters"]) == encode([params])
            )
            if op == "vector":
                require(encode(row["scores"]) == encode([1.0] if actual else []))
            if online:
                (call,) = row["http"]
                kind = "scroll" if op == "scan" else "query"
                require(
                    call["path"] == f"/collections/{record['collection']}/points/{kind}"
                    and call["request"]["filter"] == selector
                    and call["status"] == 200
                )
                request = call["request"]
                require(encode(request["limit"]) == encode(2))
                if op == "vector":
                    require(
                        request["params"]["exact"] is True
                        and encode(request["query"]["nearest"]) == encode(QUERY)
                    )
                else:
                    require(call["response"]["result"]["next_page_offset"] is None)
                require(
                    [p["id"] for p in call["response"]["result"]["points"]]
                    == [point["point_id"]] * len(actual)
                )
            else:
                require(not row["http"])
    return outcomes


def qdrant(framework, server=None):
    mode = "docker" if server else "local"
    adapter = REGISTRY[framework, "qdrant", mode](
        server, {"foo0": [1.0, 1.0, 0.0, 0.0]}
    )
    record = {
        "collection": adapter.collection,
        "server": server.version if server else None,
        "exact": True,
        "storage_changes": {},
        "queries": {},
        "unsupported": adapter.scan_unavailable,
    }
    try:
        prepare(adapter, CaseFile([DocSpec("foo0", {"page": "100"})], []), record)
        require("error" not in record and not record["storage_changes"])
        for op in OPERATIONS:
            if op == "scan" and adapter.scan_unavailable:
                continue
            for name, (expr, expected) in PROBES.items():
                record["queries"][op + "/" + name] = query(
                    adapter, record, op, name, expr, expected
                )
        return record
    finally:
        adapter.close()


def run_or(out):
    for i in range(3):
        server = Sandbox("qdrant")
        try:
            server.start()
            for mode in ("local", "docker"):
                for fw in ("native", "langchain"):
                    record = qdrant(fw, server if mode == "docker" else None)
                    engine.append(out / f"{i}-{mode}-{fw}.json", encode(record))
                    require(set(validate_or(record, fw, mode).values()) == {"failed"})
        finally:
            server.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("inventory", "qdrant"))
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.step == "inventory" and not args.baseline:
        parser.error("--baseline required for inventory")
    args.out.mkdir(parents=True)
    if args.step == "inventory":
        engine.append(args.out / "inventory.json", encode(inventory(args.baseline)))
    else:
        checked_lock()
        run_or(args.out)
    return 0


def bounded(action, seconds):
    """Keep SIGTERM cleanup active and separate incomplete probes from mismatches."""

    def deadline(*_):
        raise TimeoutError("Experiment deadline")

    with handle_termination():
        signal.signal(signal.SIGALRM, deadline)
        signal.alarm(seconds)
        try:
            return action()
        except Exception as exc:  # noqa: BLE001 - fail closed at the CLI boundary
            print("Incomplete:", type(exc).__name__, str(exc)[:200], file=sys.stderr)
            return 2
        finally:
            signal.alarm(0)


if __name__ == "__main__":
    raise SystemExit(bounded(main, 600))
