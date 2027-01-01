"""Bounded opt-in nested and membership search, independent of legacy seed identities."""

import argparse
import sys
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from random import Random
from unittest.mock import patch

from phase7_probes import bounded, query

from filter_diff.adapters.qdrant import PAGE, Native
from filter_diff.behaviors.generate import generate, reduce_case
from filter_diff.compat.evidence import digest, encode, read, require, sha
from filter_diff.history.engine import append
from filter_diff.history.experiments import checked_lock
from filter_diff.model import CaseFile, DocSpec
from filter_diff.portability import REGISTRY, harness_digest, prepare

CONTROL = {"field": "marker", "op": "==", "value": "yes"}
TARGETS = ("native", "haystack")
SEEDS = range(1, 65)


def oracle(docs, expr):
    def accepts(meta, node):
        op = node["op"]
        if "conditions" in node:
            parts = [accepts(meta, c) for c in node["conditions"]]
            if op == "NOT":
                (value,) = parts
                return not value
            require(op in ("AND", "OR") and parts)
            return all(parts) if op == "AND" else any(parts)
        actual = meta
        for field in node["field"].split("."):
            actual = actual[field]
        require(op in ("==", "in") and type(actual) is str)
        return actual == node["value"] if op == "==" else actual in node["value"]

    return sorted(i for i, m in docs.items() if accepts(m, expr))


def plan(seed):
    source, _ = generate(seed)
    rng = Random(seed)
    teams = [m["team"] for m in source.values()]
    docs = {
        i: dict(m, author={"team": rng.choice(teams)}, marker="yes")
        for i, m in source.items()
    }
    left = {"field": "author.team", "op": "==", "value": rng.choice(teams)}
    right = {"field": "team", "op": "==", "value": rng.choice(teams)}
    empty = {"field": rng.choice(("team", "author.team")), "op": "in", "value": []}
    if rng.choice((True, False)):
        empty = {"op": "NOT", "conditions": [empty]}
    if rng.choice((True, False)):
        left = {"op": "NOT", "conditions": [left]}

    def tree(reverse=False, duplicate=False):
        branch = {
            "op": "OR",
            "conditions": [right, empty] + ([right] if duplicate else []),
        }
        return {
            "op": "AND",
            "conditions": [branch, left] if reverse else [left, branch],
        }

    expressions = {
        "control": CONTROL,
        "base": tree(),
        "reverse": tree(True),
        "duplicate": tree(duplicate=True),
    }
    expected = {k: oracle(docs, e) for k, e in expressions.items()}
    require(expected["base"] == expected["reverse"] == expected["duplicate"])
    return {
        "seed": seed,
        "docs": docs,
        "expressions": expressions,
        "expected": expected,
    }


@contextmanager
def collection(fw, docs):
    adapter = REGISTRY[fw, "qdrant", "local"](
        None, {i: [1.0, 0.0, 0.0, 0.0] for i in docs}
    )
    fixture = {"exact": True, "storage_changes": {}}
    try:
        prepare(
            adapter, CaseFile([DocSpec(k, v) for k, v in docs.items()], []), fixture
        )
        require("error" not in fixture and not fixture["storage_changes"])
        yield adapter, fixture
    finally:
        adapter.close()


def scan(adapter, fixture, expr, expected):
    row = query(adapter, fixture, "scan", "generated", expr, expected)
    for p in row.get("parameters", []):
        p["owned"] = p.pop("collection") == adapter.collection
    require(
        row["stage"] == "result"
        and row["sdk_completed"] is True
        and type(row["calls"]) is int
        and row["calls"] > 0
        and row["parameters"] == [{"owned": True}] * row["calls"],
        "Incomplete scan",
    )
    return row


def trial(fw, item):
    with collection(fw, item["docs"]) as (adapter, fixture):
        rows = {
            k: scan(adapter, fixture, expr, item["expected"][k])
            for k, expr in item["expressions"].items()
        }
    relations = {
        k: rows[k]["ids"] == rows["base"]["ids"] for k in ("reverse", "duplicate")
    }
    return {"rows": rows, "relations": relations}


def injected(docs, expr, fault):
    expected = oracle(docs, expr)
    with collection("native", docs) as (adapter, fixture):
        clean = scan(adapter, fixture, expr, expected)
        require(clean["status"] == "pass" and expected)
        original = adapter.translate
        scroll = adapter.client.scroll
        if fault == "translation":
            change = patch.object(
                adapter, "translate", lambda e: original(dict(e, field="absent"))
            )
        elif fault == "conversion":
            change = patch.object(
                adapter, "scan", lambda c: Native.scan(adapter, c)[1:]
            )
        else:

            def truncate(*args, **kwargs):
                points, _ = scroll(*args, **kwargs)
                return points, None

            change = patch.object(adapter.client, "scroll", truncate)
        with change:
            bad = scan(adapter, fixture, expr, expected)
        return {"clean": clean, "injected": bad}


def boundary(record):
    row = record["injected"]
    if row["status"] != "failure":
        return None
    if "field_mapping" in row["violations"]:
        return "translation"
    if "result_conversion" in row["violations"]:
        return "conversion"
    if (
        row["sdk_filters"] == record["clean"]["sdk_filters"][:1]
        and row["calls"] == 1
        and row["sdk_ids"] == record["clean"]["sdk_ids"][:PAGE]
        and record["clean"]["calls"] > 1
    ):
        return "page"
    return "unknown"


def injections(out):
    docs = plan(1)["docs"]
    for fault in ("translation", "conversion", "page"):

        def reproduces(sample, expr, fault=fault):
            return (
                all("marker" in m for m in sample.values())
                and boundary(injected(sample, expr, fault)) == fault
            )

        initial = injected(docs, CONTROL, fault)
        require(boundary(initial) == fault)
        sample, expr, attempts, done = reduce_case(docs, CONTROL, reproduces, 96)
        require(done)
        replays = [injected(sample, expr, fault) for _ in range(2)]
        require(all(boundary(r) == fault for r in replays))
        append(
            out / (fault + ".json"),
            encode(
                {
                    "initial": initial,
                    "docs": sample,
                    "expr": expr,
                    "attempts": attempts,
                    "replays": replays,
                }
            ),
        )


def search(out):
    counts = Counter(attempted=0, applicable=0, failed=0, unsupported=0, incomplete=0)
    cases = set()
    for seed in SEEDS:
        item = plan(seed)
        cases.add(digest([item["docs"], item["expressions"]["base"]]))
        for fw in TARGETS:
            result = trial(fw, item)
            append(
                out / f"{seed}-{fw}.json", encode(dict(item=item, target=fw, **result))
            )
            for row in result["rows"].values():
                counts["attempted"] += 1
                counts["applicable"] += 1
                counts["failed"] += row["status"] != "pass"
            counts["relation_failures"] += sum(
                not ok for ok in result["relations"].values()
            )
    summary = {"counts": counts, "unique_inputs": len(cases)}
    append(out / "results.json", encode(summary))
    print(summary)
    return int(bool(counts["failed"] or counts["relation_failures"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--inject", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    identity = {
        "runtime": [sys.version, sys.platform],
        "harness": harness_digest(),
        "lock": sha(checked_lock().encode()),
        "inject": args.inject,
        "scripts": [
            sha(read(Path(__file__).with_name(f)))
            for f in ("phase7_search.py", "phase7_probes.py")
        ],
    }
    append(args.out / "identity.json", encode(identity))
    if args.inject:
        injections(args.out)
        return 0
    return search(args.out)


if __name__ == "__main__":
    raise SystemExit(bounded(main, 120))
