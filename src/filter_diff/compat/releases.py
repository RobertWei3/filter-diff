"""One-axis release controls, with separate negative and positive fixtures."""

import itertools
from dataclasses import replace

from filter_diff.behaviors.operations import parameters
from filter_diff.cases import load_suite
from filter_diff.portability import OPERATIONS, REGISTRY, exercise, prepare
from filter_diff.review.decisions import unavailable

from .evidence import encode, require

AXES = {
    "qdrant-haystack": ("14.0.0", "14.0.1", "14.0.2", "15.0.0", "15.0.1"),
    "qdrant-client": ("1.20.0", "1.20.1", "1.21.0"),
}
TARGETS = [("haystack", "qdrant", m) for m in ("local", "docker")]


def fixture():
    core = load_suite("core")["core"]
    return replace(
        core, cases=[c for c in core.cases if c.id in ("eq-string", "in-empty-list")]
    )


def probe(target, server, receipt):
    core = fixture()
    cls = REGISTRY[tuple(target.split("/"))]
    adapter = cls(
        server,
        {d.id: [float(i + 1), 1.0, 0.0, 0.0] for i, d in enumerate(core.documents)},
    )
    storage = {"storage_changes": {}, "exact": cls.exact}
    receipt.update(stage="setup", queries={}, cleaned=False, read_back=False)
    try:
        prepare(adapter, core, storage)
        if "error" in storage:
            receipt["stage"] = storage["error"]["stage"]
            for case in core.cases:
                for op in OPERATIONS:
                    receipt["queries"][op + "/" + case.id] = {
                        "stage": receipt["stage"],
                        "error_type": storage["error"]["error_type"],
                    }
            return
        receipt.update(stage="query", read_back=not storage["storage_changes"])
        for case in core.cases:
            for op in OPERATIONS:
                row = {"operation": op, "expected_ids": sorted(case.expected_ids)}
                try:
                    with parameters(adapter, op, row):
                        exercise(adapter, case, row, storage)
                finally:
                    for call in row.get("parameters", []):
                        call["owned"] = call.pop("collection") == adapter.collection
                    item = receipt["queries"][op + "/" + case.id] = {
                        k: row[k]
                        for k in (
                            "framework_filter",
                            "sdk_filters",
                            "sdk_completed",
                            "sdk_ids",
                            "ids",
                            "stage",
                            "status",
                            "scores",
                            "error_type",
                            "missing_ids",
                            "extra_ids",
                            "violations",
                            "calls",
                            "parameters",
                        )
                        if k in row
                    }
                    if row.get("error_type"):
                        item["infrastructure"] = unavailable(row)
        receipt["stage"] = "complete"
    finally:
        try:
            adapter.close()
            receipt["cleaned"] = True
        except Exception as error:  # noqa: BLE001 - keep query and cleanup failures separate
            receipt["close_error"] = type(error).__name__
        receipt["points"] = {
            i: {"vector": p["vector"], "metadata": p["payload"].get("meta")}
            for i, p in storage.get("points", {}).items()
        }


def intact(spec, points):
    request = spec["request"]
    expected = {
        i: {"metadata": meta, "vector": request["vectors"][i]}
        for i, meta in request["documents"].items()
    }
    return encode(points) == encode(expected)


def matches(op, spec, row):
    """Rescore the two pinned release controls independently of the driver verdict."""
    request = spec["request"]
    expr = request["filter"]
    ids = spec["expected"]
    pages = row.get("sdk_filters")
    if (
        row.get("sdk_completed") is not True
        or row.get("stage") != "result"
        or row.get("status") not in ("pass", "failure")
        or not isinstance(pages, list)
        or not pages
        or type(row.get("calls")) is not int
        or row["calls"] != len(pages)
        or len(row["parameters"]) != len(pages)
    ):
        return None
    field = "meta." + expr["field"]
    translated = {"field": field, "operator": expr["op"], "value": expr["value"]}
    match = {"any" if expr["op"] == "in" else "value": expr["value"]}
    condition = {"must": [{"key": field, "match": match}]}
    if op == "vector":
        params = row["parameters"][0]
        if (
            len(pages) != 1
            or encode(params["query"]) != encode(request["query"])
            or type(params["limit"]) is not int
            or params["limit"] != request["k"]
            or encode(row["scores"]) != encode([request["vectors"][i][0] for i in ids])
        ):
            return False
    return (
        row["status"] == "pass"
        and row["violations"] == []
        and row["missing_ids"] == []
        and row["extra_ids"] == []
        and row["framework_filter"] == translated
        and all(p == condition for p in pages)
        and all(p["owned"] is True for p in row["parameters"])
        and row["ids"] == ids
        and isinstance(row["sdk_ids"], list)
        and (sorted(row["sdk_ids"]) if op == "scan" else row["sdk_ids"]) == ids
    )


def boundaries(axis, events):
    versions = AXES[axis]
    require(events.keys() <= set(versions))
    passed = [v for v in versions if events.get(v) == "passed"]
    failed = [v for v in versions if events.get(v) == "failed"]
    restored = [
        p for p in passed if failed and versions.index(p) > versions.index(failed[0])
    ]
    observed = [events[v] for v in versions if v in passed + failed]
    return {
        "axis": axis,
        "direction": "ascending",
        "observations": events,
        "first_failure": next(iter(failed), None),
        "last_pass": passed[-1] if passed else None,
        "last_failure": failed[-1] if failed else None,
        "first_recovery": next(iter(restored), None),
        "gaps": [v for v in versions if v not in passed + failed],
        "non_monotonic": sum(a != b for a, b in itertools.pairwise(observed)) > 1,
    }


def series(bundles):
    result = []
    for axis, versions in AXES.items():
        groups = {}
        for bundle in bundles:
            if bundle["kind"] != "release" or "packages" not in next(
                iter(bundle["runs"].values())
            ):
                continue
            (run,) = bundle["runs"].values()
            packages = dict(run["packages"])
            v = packages.pop(axis)
            if (
                v not in versions
                or packages.get("qdrant-client", "1.20.0") != "1.20.0"
                or packages.get("qdrant-haystack", "15.0.1") != "15.0.1"
            ):
                continue
            for u in bundle["units"]:
                (receipt,) = u["executions"].values()
                key = (u["target"], u["operation"], u["case"])
                context = (
                    packages,
                    run["python"],
                    run["platform"],
                    run["executor"],
                    run["plan"],
                    u["input"],
                    u["expected"],
                    run["servers"],
                )
                groups.setdefault(key, []).append((v, context, receipt["status"]))
        for key, rows in sorted(groups.items()):
            comparable = all(c == rows[0][1] for _, c, _ in rows) and len(
                {r[0] for r in rows}
            ) == len(rows)
            result.append(
                dict(
                    target=key[0],
                    operation=key[1],
                    case=key[2],
                    comparable=comparable,
                    **boundaries(
                        axis, {v: s for v, _, s in rows} if comparable else {}
                    ),
                )
            )
    return result
