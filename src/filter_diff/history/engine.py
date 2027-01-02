"""Append-only evidence and directional comparisons. No automatic promotion."""

import os
import re
import tempfile
from collections import Counter
from pathlib import Path

from filter_diff.behaviors.evaluate import comparable
from filter_diff.compat.evidence import decode, digest, encode, read, require
from filter_diff.review import decisions, report

from .archive import HERE, PAIRS, SCHEMA, audit, catalog


def manifest():
    return decode(read(HERE / "manifest.json"))


def bundled(blob=None):
    units = catalog()
    pinned = decode(read(HERE / "hosted.json", manifest()["hosted.json"]))
    entries = pinned if blob is None else audit(blob, units)
    runs = {}
    for name, entry in entries.items():
        require(encode(entry) == encode(pinned[name]))
        deltas = {tuple(d["key"]): d for d in entry["changes"]}
        cells = []
        for key, u in sorted(units.items()):
            v = u["executions"][entry["reference"]]
            value = deltas.get(key, v)
            cells.append(
                {
                    "key": list(key),
                    "input": u["input"],
                    "actual": value["actual"],
                    "output": value["output"],
                    "fingerprint": v.get("fingerprint"),
                    "trace": v["trace"] if key[2] != "behaviors" else None,
                }
            )
        require(
            digest([[c["key"], c["output"]] for c in cells]) == entry["outcome_root"]
        )
        meta = {k: v for k, v in entry.items() if k != "changes"}
        runs[name] = {"schema": SCHEMA, "id": name, "meta": meta, "cells": cells}
    return runs


def safe(path):
    require(
        ".." not in path.parts
        and not any(p.is_symlink() for p in [path, *path.parents]),
        "Unsafe path",
    )
    return path


def append(path, data):
    safe(path)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            try:
                os.link(f.name, path)
            except FileExistsError:
                require(read(path) == data, "Conflicting run identity")
        finally:
            Path(f.name).unlink(missing_ok=True)


def install(store, runs):
    safe(store).mkdir(parents=True, exist_ok=True)
    for name, run in runs.items():
        require(re.fullmatch(r"(?:\d+|local-[0-9a-f]{32})-(base|head)", name))
        append(store / (name + ".json"), encode(run))


def load(store, receipts=()):
    expected = bundled()
    runs = {}
    pins = {}
    for receipt in receipts:
        require(not safe(receipt).resolve().is_relative_to(safe(store).resolve()))
        for name, pin in decode(read(receipt))["runs"].items():
            require(name.startswith("local-") and name not in pins)
            pins[name] = pin
    for path in safe(store).glob("*.json"):
        if path.stem in pins:
            run = decode(read(path, pins[path.stem]))
            require(run["id"] == path.stem)
            runs[path.stem] = run
            continue
        require(
            path.stem in expected and read(path) == encode(expected[path.stem]),
            "Untrusted store entry",
        )
        runs[path.stem] = expected[path.stem]
    require(runs, "Empty store")
    require(
        all(
            name.rsplit("-", 1)[0] + "-" + side in runs
            for name in runs
            for side in ("head", "base")
        ),
        "Missing paired execution",
    )
    return runs


def select(runs, name):
    if name in runs:
        return name
    choices = sorted(
        k
        for k, r in runs.items()
        if re.fullmatch("[0-9a-f]{7,40}", name) and r["meta"]["source"].startswith(name)
    )
    require(len(choices) == 1, "Expected one run. Candidates: " + ", ".join(choices))
    return choices[0]


def change(key, a, b):
    if not a or not b:
        return "incomplete"
    if (
        a["status"] == "inapplicable"
        and key[2] != "behaviors"
        and not (key[0].startswith("langchain/qdrant/") and key[1] == "scan")
    ):
        return "incomplete"
    if key[1] == "storage" and key[2] != "behaviors":
        if any(
            x["status"] == "pass" and x.get("verified_readback") is not True
            for x in (a, b)
        ):
            return "incomplete"
        if a["status"] == b["status"] == "failure" and sum(
            map(len, b.get("changes", {}).values())
        ) > sum(map(len, a.get("changes", {}).values())):
            return "worsened"
    if key[2] == "behaviors":
        a, b = comparable(a), comparable(b)
    return decisions.classify(a, b)


def compare(runs, baseline, candidate, axis):
    require(axis in ("source", "sdk", "none"))
    a, b = (select(runs, n) for n in (baseline, candidate))
    require(a != b, "Same execution")
    old, new = runs[a], runs[b]
    x, y = old["meta"], new["meta"]
    drift = [
        k
        for k in (
            "controller",
            "platform",
            "python",
            "generator",
            "contract",
            "seeds",
            "layers",
            "worker",
            "source",
        )
        if x[k] != y[k]
    ]
    packages = sorted(
        k
        for k in x["requested"].keys() | y["requested"].keys()
        if x["requested"].get(k) != y["requested"].get(k)
    )
    if packages:
        drift.append("sdk" if packages == ["qdrant-client"] else "dependencies")
    for t in sorted(x["actual"].keys() | y["actual"].keys()):
        if t not in x["actual"] or t not in y["actual"]:
            drift.append("coverage")
            continue
        if t.endswith("/docker") and any(
            m["actual"][t]["server_version"] in (None, "", "unknown") for m in (x, y)
        ):
            drift.append("version mismatch")
        for field in ("image", "server_version"):
            if x["actual"][t][field] != y["actual"][t][field]:
                drift.append(t + "/" + field)
        for meta in (x, y):
            if not all(
                meta["requested"].get(k) == v
                for k, v in meta["actual"][t]["versions"].items()
            ):
                drift.append("version mismatch")
    allowed = {axis}
    if axis == "sdk" and "sdk" in drift:
        allowed.update(("layers", "worker"))
    confounded = sorted(set(drift) - allowed)
    invalid = bool(
        set(drift) & {"generator", "contract", "seeds", "version mismatch", "coverage"}
    )
    if "origin" in x and "origin" in y:
        invalid |= bool(set(drift) & {"controller", "platform", "python", "dependencies"})
    reviews = list(x["advisory"]) if x["run"] == y["run"] else []
    if confounded or packages:
        reviews.append("Review environment changes")
    left, right = ({tuple(c["key"]): c for c in r["cells"]} for r in (old, new))
    require(len(left) == len(old["cells"]) and len(right) == len(new["cells"]))
    for side, other, run in ((left, right, old), (right, left, new)):
        for item in run.get("readbacks", []):
            key = tuple(item["key"])
            require(
                key[1] == "storage" and item["actual"].get("verified_readback") is True
            )
            if (
                key not in side
                and key in other
                and other[key]["actual"]["status"] == "failure"
            ):
                side[key] = item
    rows = []
    for key in sorted(left.keys() | right.keys()):
        prior, current = left.get(key, {}), right.get(key, {})
        before, after = prior.get("actual", {}), current.get("actual", {})
        changed = prior.get("output") != current.get("output")
        trace_changed = encode(prior.get("trace")) != encode(current.get("trace"))
        decision = change(key, before, after)
        # Private receipts bind complete comparable outcomes before redaction.
        # Hosted projections are pinned and have no behavior failures.
        semantic_change = changed
        if key[2] == "behaviors":
            if "comparison" in prior and "comparison" in current:
                semantic_change = prior["comparison"] != current["comparison"]
            elif (
                before.get("status") == after.get("status") == "pass"
                and before.get("operation") == after.get("operation") == "vector"
                and before.get("ids") != after.get("ids")
            ):
                semantic_change = False
        if trace_changed and decision == "unchanged":
            decision = "review"
        if invalid or prior.get("input") != current.get("input"):
            decision = "incomplete"
        elif semantic_change and decision in ("pre_existing", "unchanged"):
            decision = "changed_failure" if decision == "pre_existing" else "review"
        rows.append(
            dict(
                zip(decisions.KEY, key),
                decision=decision,
                base=before,
                head=after,
                input=prior.get("input"),
                outputs=[prior.get("output"), current.get("output")],
                fingerprint=current.get("fingerprint"),
                trace=current.get("trace"),
                trace_changed=trace_changed,
                changed=changed,
            )
        )
    data = {
        "schema": SCHEMA,
        "baseline": a,
        "candidate": b,
        "axis": axis,
        "meta": [x, y],
        "review": reviews,
        "errors": [],
        "drift": drift,
        "packages": packages,
        "confounders": confounded,
        "comparability": "incomparable"
        if invalid
        else "confounded"
        if confounded
        else "comparable",
        "results": rows,
        "outcomes": [
            dict(Counter(c["actual"]["status"] for c in side.values()))
            for side in (left, right)
        ],
    }
    if "origin" in x and "origin" in y:
        from .diagnosis import describe_changes

        data["pair_exits"] = [x["exit"], y["exit"]]
        describe_changes(data)
    report.summarize(data)
    return data


def verify(data, runs=None):
    expected = compare(
        bundled() if runs is None else runs,
        data["baseline"],
        data["candidate"],
        data["axis"],
    )
    require(
        encode(expected) == encode(data), "Comparison differs from verified evidence"
    )
    return expected


def reconcile(runs):
    ledger = {}
    differences = []
    totals = {}
    for ref, run in PAIRS.items():
        for side in ("base", "head"):
            a, b = [n + "-" + side for n in (ref, run)]
            comparison = compare(runs, a, b, "source")
            require(
                comparison["counts"]
                == {"pre_existing": 69, "inapplicable": 116, "unchanged": 1131}
            )
            totals[b] = comparison["outcomes"]
            for row in comparison["results"]:
                key = decisions.identity(row)
                if row["changed"]:
                    differences.append(
                        {
                            "pair": [a, b],
                            "key": list(key),
                            "before": row["base"]["ids"],
                            "after": row["head"]["ids"],
                            "outputs": row["outputs"],
                        }
                    )
                if row["decision"] == "pre_existing":
                    item = ledger.setdefault(
                        key,
                        {
                            "key": list(key),
                            "input": row["input"],
                            "fingerprint": row["fingerprint"],
                            "matches": [],
                            "kind": "storage"
                            if key[1] == "storage"
                            else "exception"
                            if row["head"].get("error_type")
                            else "ids",
                        },
                    )
                    require(
                        item["input"] == row["input"]
                        and item["fingerprint"] == row["fingerprint"]
                        and row["outputs"][0] == row["outputs"][1]
                    )
                    item["matches"].append(
                        {"pair": [a, b], "output": row["outputs"][0]}
                    )
    require(len(ledger) == 69 and all(len(v["matches"]) == 4 for v in ledger.values()))
    return {
        "schema": SCHEMA,
        "ledger": list(ledger.values()),
        "differences": differences,
        "outcomes": totals,
        "kinds": dict(Counter(i["kind"] for i in ledger.values())),
        "backends": dict(Counter(k[0].split("/")[1] for k in ledger)),
    }
