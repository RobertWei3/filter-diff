"""Verify an explicitly authorized matrix without admitting it to history."""

from collections import Counter
from pathlib import Path

from filter_diff.behaviors.evaluate import comparable
from filter_diff.compat.evidence import (
    decode,
    digest,
    encode,
    read,
    require,
    sha,
    unpack,
)
from filter_diff.portability import harness_digest
from filter_diff.review import decisions

from . import archive, engine, local, partial, validation


def reference(run):
    records = decode(read(archive.HERE / "reviews.json"))
    require(run in records, "Unknown reviewed run")
    return records[run]


def changes(sides, frames):
    before, after = (sides[side][1] for side in ("base", "head"))
    for key in sorted(before.keys() | after.keys()):
        a, b = before.get(key), after.get(key)
        if encode(a) == encode(b):
            continue
        row = {"key": list(key), "base": a, "head": b}
        target, op, dataset, case = key
        if dataset == "behaviors" and op == "retrieval":
            for side in ("base", "head"):
                raw = frames[side]["behaviors"][target][op + "/" + case]
                row[side] = dict(
                    row[side],
                    **{
                        k: raw[k]
                        for k in ("ids", "scores", "exact_control")
                        if k in raw
                    },
                )
        yield row


def historical(sides, deltas, record):
    ledger = archive.catalog()
    for _, scores, _ in sides.values():
        require(scores.keys() == ledger.keys())
        for key, value in scores.items():
            prior = ledger[key]["executions"][archive.FULL + "/base"]
            fingerprint = (
                decisions.fingerprint(value) if value["status"] == "failure" else None
            )
            require(fingerprint == prior.get("fingerprint"))
    require(sorted(sides["base"][2]) == sorted(sides["head"][2]))
    require(
        all(
            encode(v) == encode(sides["head"][2][k])
            for k, v in sides["base"][2].items()
        )
    )
    for item in deltas:
        key = tuple(item["key"])
        a, b = (sides[s][1][key] for s in ("base", "head"))
        require(key[1:3] == ("retrieval", "behaviors"))
        require(a["status"] == b["status"] == "pass")
        require(encode(comparable(a)) == encode(comparable(b)))
    require(
        Counter(d["key"][3] for d in deltas)
        == {"tie": 3 if record["axis"] == "sdk" else 2, "approximate": 2}
    )


def incomplete(record, members, data):
    confirmed = []
    invalid = []
    for side in ("base", "head"):
        for name in (side + ".json", side + "-partial.json"):
            if name not in members:
                continue
            try:
                frame = decode(members[name])
                require(
                    encode(frame["identity"])
                    == encode(dict(data["config"], sha=record[side]))
                )
                bad = []
                for key, value in partial.violations(frame, bad):
                    confirmed.append(
                        {
                            "key": list(key),
                            "member": name,
                            "fingerprint": decisions.fingerprint(value),
                        }
                    )
                if bad:
                    invalid.append(name)
            except (
                ValueError,
                TypeError,
                LookupError,
                AttributeError,
                OverflowError,
                RecursionError,
            ):
                invalid.append(name)
    return {
        "incomplete": True,
        "exit_code": 2,
        "decision": "incomplete",
        "record": record,
        "confirmed": confirmed,
        "invalid": invalid,
    }


def verify(source, *, run=None, record_path=None, attempt=None):
    reviewed = record_path is None
    record = reference(run) if reviewed else decode(read(engine.safe(record_path)))
    rules = validation.policy(record)
    require(run is None or str(record["run"]) == run)
    require(attempt is None or record["attempt"] == attempt)
    blob = read(engine.safe(source), record["sha256"])
    require(len(blob) == record["size"])
    optional = {f"failure-{i}.yaml" for i in range(1400)}
    optional.update(
        {
            "head-partial.json",
            "base-partial.json",
            "head-invalid-mapping.json",
            "base-invalid-mapping.json",
        }
    )
    members = unpack(blob, {"results.json"}, optional=archive.NAMES | optional)
    data = decode(members["results.json"])
    validation.check_plan(record, data, reviewed)
    try:
        require(record["exit"] != 2 and archive.NAMES <= members.keys())
        data, sides = archive.score(
            members,
            record["base"],
            record["head"],
            record["axis"] == "sdk",
            rules=rules,
            today=record["date"],
        )
        require(data["exit_code"] == record["exit"])
        frames = {s: decode(members[s + ".json"]) for s in sides}
        deltas = list(changes(sides, frames))
        if reviewed:
            historical(sides, deltas, record)
        run_id = f"matrix-{record['run']}-{record['attempt']}"
        runs = local.project_scores(members, data, sides, run_id, not reviewed)
    except (
        ValueError,
        TypeError,
        LookupError,
        AttributeError,
        OverflowError,
        RecursionError,
    ):
        return incomplete(record, members, data), {}
    origin = "reviewed" if reviewed else "run-record"
    if record["workflow"].startswith("local/"):
        origin = record["workflow"]
    for entry in runs.values():
        entry["meta"].update(
            origin=origin,
            attempt=record["attempt"],
            archive=record["sha256"],
            artifact=record["artifact"],
            authority=digest(record),
            replay_command=validation.replay(data, record["axis"] == "sdk"),
        )
    summary = {
        "schema": "filter-diff/verification-1",
        "origin": origin,
        "record": record,
        "verifier": harness_digest(),
        "members": {k: sha(v) for k, v in members.items()},
        "outcomes": {
            s: Counter(
                r["status"] for r in scores.values() if not r.get("verified_readback")
            )
            for s, (_, scores, _) in sides.items()
        },
        "environment": {s: meta for s, (meta, _, _) in sides.items()},
        "changes": deltas,
        "original_exit": record["exit"],
        **{
            k: data[k]
            for k in ("exit_code", "decision", "counts", "results", "review", "replay")
        },
    }
    return summary, runs


def load(evidence):
    runs = {}
    for source, authority in evidence:
        options = (
            {"run": authority}
            if authority.isdecimal()
            else {"record_path": Path(authority)}
        )
        _, pair = verify(Path(source), **options)
        require(
            pair and not runs.keys() & pair.keys(), "Incomplete or duplicate matrix"
        )
        runs.update(pair)
    return runs


def publish(out, summary):
    engine.safe(out).mkdir(parents=True, exist_ok=True)
    filename = "incomplete.json" if summary.get("incomplete") else "results.json"
    engine.append(out / "identity.json", encode(summary["record"]))
    engine.append(out / filename, encode(summary))
    print(summary["decision"], "->", out / filename)
    return summary["exit_code"]
