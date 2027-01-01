"""Fixed synthetic local replays. No imported instructions or external endpoints."""

from time import monotonic

from filter_diff.adapters.haystack import ChromaTarget
from filter_diff.behaviors.generate import reduce_case
from filter_diff.cases import load_suite
from filter_diff.compare import meta_changes
from filter_diff.compat.evidence import digest, encode, require
from filter_diff.model import Case, CaseFile, DocSpec
from filter_diff.portability import REGISTRY, exercise, prepare
from filter_diff.review import decisions, isolation

from .archive import SCHEMA

KEYS = {
    "storage": ("haystack/chroma/local", "storage", "core", "read-back"),
    "semantic": ("native/qdrant/local", "scan", "filterable", "draft-or-empty"),
}


def matches_storage(docs, stored):
    return (
        docs.get("a", {}).get("tag") == "x"
        and docs.get("e", {}).get("nested") == {"k": 1}
        and docs.keys() == stored.keys()
        and stored["a"].get("tag") == "x"
        and "nested" not in stored["e"]
    )


def replay(kind, docs, expr):
    documents = [DocSpec(k, v) for k, v in docs.items()]
    if kind == "storage":
        adapter = ChromaTarget()
        try:
            require(not adapter.setup(documents))
            stored = adapter.read_back()
            require(
                matches_storage(docs, stored),
                "Expected nested loss with intact scalar control",
            )
            return {"stage": "readback", "missing": "e.nested", "stored": stored}
        finally:
            adapter.teardown()
    adapter = REGISTRY["native", "qdrant", "local"](
        None, {k: [float(i + 1), 1.0, 0.0, 0.0] for i, k in enumerate(docs)}
    )
    try:
        fixture = {"storage_changes": {}, "exact": True}
        prepare(adapter, CaseFile(documents, []), fixture)
        require("error" not in fixture and not fixture["storage_changes"])
        ids = sorted(k for k, v in docs.items() if v.get("page") == "100")
        require(ids and expr == {"op": "OR", "conditions": []})
        results = []
        for f, expected in (
            ({"field": "page", "op": "==", "value": "100"}, ids),
            (expr, []),
        ):
            row = {"operation": "scan", "expected_ids": expected}
            exercise(
                adapter,
                Case("probe", "fixture", f, "", frozenset(expected)),
                row,
                fixture,
            )
            require(
                row["stage"] == "result"
                and row["sdk_completed"] is True
                and row["status"] == ("pass" if expected else "failure")
            )
            require(sorted(row["sdk_ids"]) == row["ids"] == (expected or sorted(docs)))
            if not expected:
                require(
                    row["sdk_filters"] == [{"should": []}] * row["calls"]
                    and row["calls"] > 0
                )
            results.append(
                {k: row[k] for k in ("ids", "sdk_filters", "stage", "status")}
            )
        return {"stage": "result", "queries": results}
    finally:
        adapter.close()


def checked_lock():
    from filter_diff.compat.capture import environment

    pins = isolation.lockfile().read_text()
    environment(dict(line.split("==") for line in pins.splitlines()))
    return pins


def verify_witness(kind, row, original):
    """Match the observed failure before reducing a trusted catalog case."""
    head = row["head"]
    require(head["status"] == "failure" and not head.get("error_type"))
    if kind == "semantic":
        require(
            head.get("stage") == original["stage"] == "result"
            and head.get("violations") == ["wrong_ids"]
        )
        observed = original["queries"][-1]
        require(
            head["ids"] == head["extra_ids"] == observed["ids"]
            and head["expected_ids"] == head["missing_ids"] == []
        )
        require(
            row["trace"]["sdk_completed"] is True
            and row["trace"]["sdk_filters"] == observed["sdk_filters"]
        )
    else:
        require(original["stage"] == "readback" and original["missing"] == "e.nested")
        docs = load_suite("all")["core"].documents
        changes = {
            d.id: diff
            for d in docs
            if (diff := meta_changes(d.meta, original["stored"][d.id]))
        }
        require(encode(head["changes"]) == encode(changes))


def trim_fields(docs, reproduce):
    """Delete one field at a time and recheck the retained witness and control."""
    attempts = 0
    while True:
        removed = False
        for name, fields in docs.items():
            for field in fields:
                candidate = dict(docs)
                candidate[name] = {k: v for k, v in fields.items() if k != field}
                if attempts == 128:
                    return docs, attempts, False
                attempts += 1
                if reproduce(candidate):
                    docs = candidate
                    removed = True
                    break
            if removed:
                break
        if not removed:
            return docs, attempts, True


def generate(pair, kind, out):

    key = KEYS[kind]
    row = next(r for r in pair["results"] if decisions.identity(r) == key)
    require(row["head"]["status"] == "failure" and row["fingerprint"])
    pins = checked_lock()
    dataset = load_suite("all")[key[2]]
    docs = {d.id: d.meta for d in dataset.documents}
    # Read-back has no predicate. Use an empty field set for document enumeration.
    expr = (
        next(c.filter for c in dataset.cases if c.id == "draft-or-empty")
        if kind == "semantic"
        else {"op": "AND", "conditions": []}
    )
    start = monotonic()
    original = replay(kind, docs, expr)
    verify_witness(kind, row, original)

    def reproduce(sample, tree):
        if kind == "storage":
            if sample.get("a", {}).get("tag") != "x" or sample.get("e", {}).get(
                "nested"
            ) != {"k": 1}:
                return False
        elif not any(v.get("page") == "100" for v in sample.values()):
            return False
        return replay(kind, sample, tree)["stage"] == original["stage"]

    small, tree, attempts, reduced = reduce_case(docs, expr, reproduce, 256)
    require(reduced, "Document search exhausted its budget")
    small, edits, exhausted = trim_fields(small, lambda sample: reproduce(sample, tree))
    require(exhausted, "Field search exhausted its budget")
    require(
        all(
            not reproduce({k: v for k, v in small.items() if k != name}, tree)
            for name in small
        )
    )
    fixture = {
        "schema": SCHEMA,
        "kind": kind,
        "documents": small,
        "operation": tree if kind == "semantic" else "readback",
        "control": "page=100" if kind == "semantic" else "a.tag=x",
    }
    records = [replay(kind, small, tree) for _ in range(2)]
    require(encode(records[0]) == encode(records[1]))
    out.mkdir(parents=True)
    (out / "fixture.json").write_bytes(encode(fixture))
    (out / "requirements.txt").write_text(pins)
    (out / "README.md").write_text(
        "Use CPython 3.14.8, the adjacent lock and the same filter-diff wheel. The CLI disables telemetry before loading integrations. Run `HAYSTACK_TELEMETRY_ENABLED=false ANONYMIZED_TELEMETRY=False filter-diff history replay --from fixture.json`. Exit 1 confirms the violation.\n"
    )
    result = {
        "schema": SCHEMA,
        "key": key,
        "source": pair["candidate"],
        "output": row["outputs"][1],
        "fixture": digest(fixture),
        "before": [len(docs), sum(map(len, docs.values()))],
        "after": [len(small), sum(map(len, small.values()))],
        "seconds": monotonic() - start,
        "attempts": attempts + edits + len(small),
        "search": {
            "document_candidates": attempts,
            "field_deletions": edits,
            "document_deletions": len(small),
            "predicate": "Empty OR has no children"
            if kind == "semantic"
            else "No predicate for storage",
            "required_steps": ["write", "readback"]
            + (["positive scan", "empty OR scan"] if kind == "semantic" else []),
        },
        "stop": "No single document or field deletion preserves both the control and the witness",
        "original": original,
        "replays": records,
    }
    (out / "results.json").write_bytes(encode(result))
    return 0


def repeat(fixture):
    checked_lock()
    kind = fixture["kind"]
    expected = (
        {"a": {"tag": "x"}, "e": {"nested": {"k": 1}}}
        if kind == "storage"
        else {"foo0": {"page": "100"}}
    )
    require(
        kind in KEYS
        and fixture["schema"] == SCHEMA
        and encode(fixture)
        == encode(
            {
                "kind": kind,
                "schema": SCHEMA,
                "documents": expected,
                "operation": "readback"
                if kind == "storage"
                else {"op": "OR", "conditions": []},
                "control": "a.tag=x" if kind == "storage" else "page=100",
            }
        )
    )
    print(replay(kind, expected, fixture["operation"]))
    return 1


def summary(builds):
    import math
    from collections import Counter

    n = len(builds)
    require(n > 0)
    for ids in builds:
        require(
            type(ids) is list
            and len(ids) <= 2
            and all(type(i) is int and 0 <= i < 2048 and i % 2 == 0 for i in ids)
        )
        require(ids == sorted(set(ids), reverse=True))
    recalls = [len({2046, 2044}.intersection(ids)) / 2 for ids in builds]
    mean = sum(recalls) / n
    radius = math.sqrt(math.log(40) / (2 * n))
    short = sum(len(ids) < 2 for ids in builds)
    return {
        "builds": n,
        "distribution": dict(Counter(map(str, recalls))),
        "mean": mean,
        "short": short,
        "short_rate": short / n,
        "independent_interval": [max(0, mean - radius), min(1, mean + radius)],
    }


def alert(before, after, confounded=False):
    import math

    a, b = summary(before), summary(after)
    if confounded:
        return "confounded"
    if min(len(before), len(after)) < 30:
        return "insufficient"
    decline = a["mean"] - b["mean"]
    bound = math.sqrt(math.log(40) * (1 / len(before) + 1 / len(after)) / 2)
    return "advisory" if decline >= 0.20 and decline > bound else "stable"


def frozen(data):
    main = data["runs"][:4]
    require(len(main) == 4 and [r["seed"] for r in main] == [41, 42, 43, 44])
    groups = []
    for row in main:
        for profile, ids in row["profiles"].items():
            require(len(ids) == 8)
            groups.append(
                dict(
                    session=row["seed"],
                    writer=row["writer"],
                    profile=profile,
                    **summary(ids),
                )
            )
    default = [x for row in main for x in row["profiles"]["langchain/default"]]
    restored = []
    for k in ("pilot_rebuild", "confirmation"):
        for r in data[k]:
            require(
                len(r["optimized"]) == 2 * len(r["restored"])
                and all(b > a for a, b in zip(r["optimized"], r["optimized"][1:]))
            )
            restored.extend(r["restored"])
    dependent = summary(restored)
    dependent.pop("independent_interval")
    return {
        "schema": SCHEMA,
        "main_builds": sum(g["builds"] for g in groups),
        "client_reads": sum(r["checks"]["sdk_matches"] for r in main),
        "groups": groups,
        "default": summary(default),
        "restored": dependent,
        "acorn_misses": [
            r["seed"] for r in main if r["checks"]["acorn_full_recall"] < 40
        ],
        "confirmation": {
            p: summary(ids) for p, ids in data["runs"][4]["profiles"].items()
        },
        "http": data["controls"],
        "hosted": data["hosted"],
        "warning": "Projected rankings. Sessions cluster builds. Reindex cycles share collections. No SDK attribution.",
    }
