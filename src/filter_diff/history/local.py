"""Local full-matrix admissions require a separate trusted controller receipt."""

import json
import re
from datetime import date

from filter_diff.behaviors.evaluate import comparable
from filter_diff.cases import load_suite
from filter_diff.compare import meta_changes
from filter_diff.compat.evidence import decode, digest, encode, read, require, sha
from filter_diff.compat.history import public
from filter_diff.review import decisions, observations
from filter_diff.review.plan import MATRIX

from .archive import NAMES, SCHEMA, catalog, score
from .engine import safe


def readback(frame, key, dataset):
    """A legacy delta alone is insufficient proof of a repair."""
    t, _, ds, _ = key
    if t in MATRIX:
        points = frame["matrix"]["datasets"][ds]["fixtures"][t]["points"]
        changes = observations.point_changes(
            t, dataset, points, observations.inputs(dataset)["vectors"]
        )
    else:
        run = frame["legacy"][t][ds]
        if "history_readback" not in run:
            return None
        stored = run["history_readback"]
        require(stored.keys() == {d.id for d in dataset.documents})
        changes = {
            d.id: diff
            for d in dataset.documents
            if (diff := meta_changes(d.meta, stored[d.id]))
        }
    return (
        {"status": "failure", "changes": changes}
        if changes
        else {"status": "pass", "changes": {}, "verified_readback": True}
    )


def projection(value):
    result = public(value)
    if value.get("verified_readback") is True:
        result["verified_readback"] = True
    for stage in ("public_before", "public_after", "request_evidence"):
        if stage in value:
            result[stage] = value[stage]
    if "exact_control" in value:
        result["exact_control"] = projection(value["exact_control"])
    return result


def project(members, receipt):
    require(NAMES <= members.keys() and type(receipt["exit"]) is int)
    require(receipt["members"] == {k: sha(v) for k, v in members.items()})
    run = receipt["run"]
    require(re.fullmatch("local-[0-9a-f]{32}", run) and type(receipt["sweep"]) is bool)
    options = {}
    if "evaluation" in receipt:
        evaluation = receipt["evaluation"]
        require(evaluation["policy"] == "review-1")
        options["today"] = date.fromisoformat(evaluation["date"]).isoformat()
        options["rules"] = decisions.exceptions(json.dumps(evaluation["exceptions"]))
    d, sides = score(
        members, receipt["base"], receipt["head"], receipt["sweep"], **options
    )
    require(d["exit_code"] == receipt["exit"] and receipt["exit"] in (0, 1, 3))
    return project_scores(members, d, sides, run, "readback_required" in receipt)


def project_scores(members, d, sides, run, require_readback):
    units = catalog()
    datasets = load_suite("all")
    results = {}
    for side, (meta, scores, traces) in sides.items():
        frame = decode(members[side + ".json"])
        for t in d["targets"]:
            for ds, dataset in datasets.items():
                key = (t, "storage", ds, "read-back")
                value = readback(frame, key, dataset)
                if value is None:
                    require(
                        not require_readback and (key in scores or key not in units),
                        "Missing raw storage evidence",
                    )
                    continue
                if value["status"] == "failure":
                    require(encode(value) == encode(scores[key]))
                else:
                    require(key not in scores)
                    scores[key] = value
        cells = []
        readbacks = []
        for key, value in sorted(scores.items()):
            if key in units:
                ref = units[key]["input"]
            else:
                require(key[1] == "storage" and key[3] == "read-back")
                ref = digest(
                    {"documents": {d.id: d.meta for d in datasets[key[2]].documents}}
                )
            trace = traces.get(key)
            if (
                trace
                and value["status"] in ("pass", "observed")
                and not value.get("error_type")
            ):
                require(
                    trace.get("sdk_completed") is True
                    and trace["sdk_filters"]
                    and isinstance(trace["sdk_ids"], list)
                )
            if key[2] == "behaviors" and value["status"] == "failure":
                raw = frame["behaviors"][key[0]][key[1] + "/" + key[3]]
                if "exact_control" in value and "conversion" in value[
                    "exact_control"
                ].get("violations", []):
                    raw = raw["exact_control"]
                trace = {
                    k: raw[k] for k in ("sdk_ids", "sdk_completed", "ids") if k in raw
                }
            fingerprint = (
                decisions.fingerprint(value) if value["status"] == "failure" else None
            )
            destination = (
                readbacks if key not in units and value["status"] == "pass" else cells
            )
            destination.append(
                {
                    "key": list(key),
                    "input": ref,
                    "output": digest(value),
                    "comparison": digest(
                        comparable(value) if key[2] == "behaviors" else value
                    ),
                    "actual": projection(value),
                    "trace": trace,
                    "fingerprint": fingerprint,
                }
            )
        name = run + "-" + side
        meta.update(
            run=run,
            attempt=1,
            side=side,
            advisory=d["review"],
            exit=d["exit_code"],
            outcome_root=digest([[c["key"], c["output"]] for c in cells]),
        )
        results[name] = {
            "schema": SCHEMA,
            "id": name,
            "meta": meta,
            "cells": cells,
            "readbacks": readbacks,
        }
    return results


def admit(folder, receipt):
    require(not safe(receipt).resolve().is_relative_to(safe(folder).resolve()))
    pin = decode(read(receipt))
    names = set(pin["members"])
    require(NAMES <= names <= NAMES | {f"failure-{i}.yaml" for i in range(1400)})
    data = {k: read(folder / k, pin["members"][k]) for k in names}
    runs = project(data, pin)
    require(pin["runs"] == {k: digest(v) for k, v in runs.items()})
    return runs
