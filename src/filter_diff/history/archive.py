"""Controller-owned archive identities. Never execute or extract a member."""

import json
import xml.etree.ElementTree as ET
from copy import deepcopy
from pathlib import Path

from filter_diff.adapters.haystack import TARGETS, to_haystack
from filter_diff.behaviors import identity
from filter_diff.cases import CATALOG, load_suite
from filter_diff.compat.evidence import (
    DATA,
    decode,
    digest,
    encode,
    read,
    require,
    sha,
    unpack,
)
from filter_diff.compat.history import BASE, FULL, HEAD, SDK, historical_plan, public
from filter_diff.portability import (
    REGISTRY,
    bindings,
    operands,
    sdk_operands,
)
from filter_diff.review import decisions, isolation, observations, report
from filter_diff.review.plan import ALL, MATRIX
from filter_diff.services import QDRANT

HERE = Path(__file__).parent
V5 = "929725065e53c7e85d4a132f0b671348563e7e71"
PAIRS = {FULL: "52264875763", SDK: "52266425938"}
PINS = {
    FULL: (
        18029845209,
        755496,
        "efea16d4da58b3cbe854dce96c7ea5bfad30ab158f8f0d8e9a369d3eb14792c6",
    ),
    SDK: (
        18028599576,
        755708,
        "1427a93f4f70c67e2ade637b2936c9763ac8e67279e02ba5805e50f60cb3334e",
    ),
    PAIRS[FULL]: (
        18036997875,
        755826,
        "20dfcb6cb0ecac03e5625d8d5d2ae4bcd12a1809046de399245a311be48746d8",
    ),
    PAIRS[SDK]: (
        18038147209,
        755671,
        "c079cf879fe24028458dc8a7b50a0bc4a0eb8d2bf2098253d2e09c1a24f66805",
    ),
}
NAMES = {"results.json", "base.json", "head.json", "report.md", "junit.xml"}
SCHEMA = "filter-diff/history-1"


def catalog():
    data = decode(
        read(
            DATA / "history.json", decode(read(HERE / "manifest.json"))["history.json"]
        )
    )
    datasets = load_suite("all")
    plan = historical_plan(datasets)
    units = {}
    for u in data["units"]:
        key = decisions.identity(u)
        t, op, ds, case = key
        if key not in plan:
            require(
                t in ALL and op == "storage" and ds in datasets and case == "read-back"
            )
            plan[key] = (
                {"documents": {d.id: d.meta for d in datasets[ds].documents}},
                "strict read-back",
                None,
            )
        request, expected, reason = plan[key]
        require(
            key not in units
            and digest(request) == u["input"] == digest(data["inputs"][u["input"]]),
            "Input mismatch",
        )
        require(
            encode(expected) == encode(u["expected"])
            and (reason or None) == u["unsupported"]
        )
        units[key] = u
    require(plan.keys() == units.keys() and len(plan) == 1316)
    return units


def check_selector(expr, selector, prefix, *, child=False):
    """Verify each logical node against its own typed operands, including empty groups."""
    require(type(selector) is dict)
    haystack = prefix == "meta."
    op = expr["op"]
    if "conditions" in expr:
        if op == "NOT":
            require(
                set(selector) == {"must_not"}
                and type(selector["must_not"]) is list
                and len(selector["must_not"]) == 1
            )
            selector = selector["must_not"][0]
        group = "should" if op == "OR" else "must"
        require(set(selector) == {group} and type(selector[group]) is list)
        for term, node in zip(expr["conditions"], selector[group], strict=True):
            check_selector(term, node, prefix, child=True)
        return

    field = prefix + expr["field"]
    value = expr["value"]
    if haystack and op in ("in", "not in") and (op == "not in" or value):
        group = "must_not" if op == "not in" else "should"
        require(
            encode(selector)
            == encode({group: [{"key": field, "match": {"value": v}} for v in value]})
        )
        return
    if not (child and haystack and op not in ("!=", "not in")):
        group = "must_not" if op in ("!=", "not in") else "must"
        require(
            set(selector) == {group}
            and type(selector[group]) is list
            and len(selector[group]) == 1
        )
        selector = selector[group][0]
    if value is None:
        require(selector == {"is_null": {"key": field}})
    elif op in ("in", "not in"):
        require(encode(selector) == encode({"key": field, "match": {"any": value}}))
    elif "match" in selector:
        require(
            op in ("==", "!=")
            and encode(selector) == encode({"key": field, "match": {"value": value}})
        )
    else:
        require(set(selector) == {"key", "range"} and selector["key"] == field)
        require(
            type(selector["range"]) is dict
            and all(
                type(bound) in (int, float)
                if type(value) in (int, float)
                else type(value) is str
                and op in (">", ">=", "<", "<=")
                and type(bound) is str
                for bound in selector["range"].values()
            )
        )
        require(
            bindings(operands(expr)) == bindings(sdk_operands([selector], prefix)),
            "Selector operand mismatch",
        )


def validate_trace(row, vectors):
    cls = REGISTRY[tuple(row["target"].split("/"))]
    rebuilt = {k: row[k] for k in (*decisions.KEY, "filter", "expected_ids")}
    trace = {k: row[k] for k in observations.TRACE if k in row}
    if row["status"] == "inapplicable":
        require(row["operation"] == "scan")
        rebuilt.update(
            status="inapplicable",
            reason=cls.scan_unavailable or "Scan capability withdrawn",
        )
        require(encode(row) == encode(rebuilt))
        return
    if row.get("error_type"):
        stage = row["stage"]
        if stage == "translation":
            require(not trace)
        else:
            require(
                type(trace["calls"]) is int
                and trace["calls"] == len(trace["sdk_filters"])
            )
            observations.ids(trace["sdk_ids"])
        observations.query(
            rebuilt,
            {
                "trace": trace,
                "stage": "translation" if stage == "translation" else "query",
                "error_type": row["error_type"],
                "error_message": row["error_message"],
                "refused": row["kind"] == "unsupported",
            },
            cls,
            vectors,
        )
        require(encode(row) == encode(rebuilt))
        return
    observations.query(rebuilt, {"trace": trace, "ids": row["ids"]}, cls, vectors)
    require(encode(rebuilt) == encode(row), "Inconsistent SDK and framework evidence")
    if not {"field_mapping", "filter_translation"}.intersection(row["violations"]):
        if row["target"].startswith("haystack/"):
            require(
                encode(trace["framework_filter"]) == encode(to_haystack(row["filter"])),
                "Framework filter mismatch",
            )
        for selector in trace["sdk_filters"]:
            check_selector(row["filter"], selector, cls.prefix)
        if not row["target"].startswith("haystack/"):
            require(
                encode(trace["framework_filter"]) == encode(trace["sdk_filter"]),
                "Selector mismatch",
            )
    if row["operation"] == "vector":
        require(row["calls"] == 1)
    else:
        require(
            row["calls"] == max(1, (len(row["sdk_ids"]) + 1) // 2), "Missing scan page"
        )


def score(members, base, head, sweep, *, rules=None, today="2026-12-28"):
    d = decode(members["results.json"])
    cfg = d["config"]
    trusted = cfg["trusted"]
    require(identity.verify(trusted, None) == d["replay_identity"])
    datasets = load_suite("all")
    pins = dict(
        line.split("==") for line in isolation.lockfile().read_text().splitlines()
    )
    require(len(pins) == 140 and cfg["dependencies"] == pins == trusted["controller"])
    require(
        cfg["head_dependencies"]
        == (dict(pins, **{"qdrant-client": "1.21.0"}) if sweep else pins)
    )
    require(cfg["cases"] == {n: sha(read(CATALOG / (n + ".yaml"))) for n in datasets})
    require(
        trusted["server"] == QDRANT.image
        and trusted["lock"] == sha(read(isolation.lockfile()))
    )
    require(
        d["base"] == trusted["base"] == base and d["head"] == trusted["head"] == head
    )
    require(
        d["targets"] == cfg["targets"]
        and cfg["scope"] == "full"
        and cfg["suite"] == "all"
        and cfg["case"] is None
    )
    require(
        type(cfg["behaviors"]) is int
        and cfg["behaviors"] == 64
        and set(cfg["targets"]) == ALL
        and len(cfg["targets"]) == 12
        and not d["errors"]
    )
    require(
        encode(trusted["selection"])
        == encode(
            {k: v for k, v in cfg.items() if k not in ("trusted", "worker_images")}
        )
    )
    sides = {}
    frames = {}
    for i, side in enumerate(("base", "head")):
        frame = frames[side] = decode(members[side + ".json"])
        require(encode(frame["identity"]) == encode(dict(cfg, sha=d[side])))
        require(
            frame["image"] == cfg["worker_images"][i]
            and frame["imports"]
            == {
                "filter_diff": "src/filter_diff/__init__.py",
                "filter_diff.adapters.haystack": "src/filter_diff/adapters/haystack.py",
                "filter_diff.adapters.qdrant": "src/filter_diff/adapters/qdrant.py",
                "filter_diff.portability": "src/filter_diff/portability.py",
            }
        )
        requested = cfg["head_dependencies" if i else "dependencies"]
        actual = {}
        for target in sorted(ALL):
            infos = (
                [frame["matrix"]["targets"][target]]
                if target in MATRIX
                else [frame["legacy"][target][ds]["targets"][0] for ds in datasets]
            )
            packages = (
                REGISTRY[tuple(target.split("/"))].packages
                if target in MATRIX
                else TARGETS[target.rsplit("/", 1)[0]].packages
            )
            for info in infos:
                require(
                    set(info["versions"]) == set(packages), "Missing required package"
                )
                require(
                    info["versions"]
                    and all(requested[k] == v for k, v in info["versions"].items())
                )
                require(
                    all(
                        encode(info[k]) == encode(infos[0][k])
                        for k in ("versions", "image", "server_version")
                    ),
                    "Inconsistent runtime",
                )
                if target.endswith("/docker"):
                    require(
                        type(info["server_version"]) is str
                        and info["server_version"] not in ("", "unknown")
                    )
                else:
                    require(info["server_version"] is None and info["image"] is None)
                if target in MATRIX and target.endswith("/docker"):
                    require(
                        info["server_version"] == "1.20.0"
                        and info["image"] == QDRANT.image
                    )
            actual[target] = {
                k: info[k] for k in ("versions", "image", "server_version")
            }
        for name, dataset in datasets.items():
            fixtures = frame["matrix"]["datasets"][name]["fixtures"]
            require(
                set(fixtures) == MATRIX
                and all(f["exact"] is True for f in fixtures.values()),
                "Exact retrieval not verified",
            )
            vectors = frame["matrix"]["datasets"][name]["vectors"]
            require(
                encode(vectors) == encode(observations.inputs(dataset)["vectors"]),
                "Vector input drift",
            )
        for row in frame["matrix"]["results"]:
            validate_trace(row, frame["matrix"]["datasets"][row["dataset"]]["vectors"])
        scores = decisions.validate(frame, cfg, datasets, d[side])
        traces = {
            decisions.identity(r): {
                k: r[k]
                for k in ("framework_filter", "sdk_filters", "sdk_ids", "sdk_completed")
                if k in r
            }
            for r in frame["matrix"]["results"]
        }
        meta = {
            "source": d[side],
            "requested": requested,
            "actual": actual,
            "imports": digest(frame["imports"]),
            "worker": frame["image"],
            "layers": digest(trusted["layers"][i if sweep else 0]),
            "frame": sha(members[side + ".json"]),
            "config": digest(cfg),
            "controller": trusted["harness"],
            "generator": trusted["generator"],
            "platform": trusted["platform"],
            "python": trusted["python"],
            "contract": d["case_revision"],
            "seeds": [1, 64],
            "replay": d["replay_identity"],
        }
        sides[side] = (meta, scores, traces)
    from .validation import check_frames

    check_frames(d, frames, sides)
    rows = list(
        decisions.compare(sides["base"][1], sides["head"][1], rules or {}, today)
    )
    fixtures = dict(report.fixtures(dict(d, results=rows), datasets))
    require(members.keys() == NAMES | fixtures.keys(), "Unexpected fixtures")
    require(all(members[k] == v for k, v in fixtures.items()), "Fixture mismatch")
    require(encode(rows) == encode(d["results"]), "Decision mismatch")
    rebuilt = deepcopy(d)
    report.summarize(rebuilt)
    require(encode(rebuilt) == encode(d))
    require(
        json.dumps(d, indent=2, ensure_ascii=False).encode() == members["results.json"]
    )
    require(
        report.markdown(d).encode() == members["report.md"]
        and report.junit(d).encode() == members["junit.xml"]
    )
    return d, sides


def audit(blob, units):
    run = next(
        (
            r
            for r, (_, size, pin) in PINS.items()
            if len(blob) == size and sha(blob) == pin
        ),
        None,
    )
    require(run, "Unrecognized hosted archive")
    members = unpack(blob, NAMES)
    ref = next(k for k, v in PAIRS.items() if run in (k, v))
    head = HEAD if run == ref else V5
    base = head if ref == SDK else BASE if run == ref else HEAD
    d, sides = score(members, base, head, ref == SDK)
    xml = ET.fromstring(members["junit.xml"])
    require(
        len(xml) == 1317
        and len(xml.findall("*/skipped")) == 186
        and d["exit_code"] == 3
    )
    require(d["counts"] == {"unchanged": 1131, "pre_existing": 69, "inapplicable": 116})
    output = {}
    for side, (meta, scores, traces) in sides.items():
        require(scores.keys() == units.keys())
        changes = []
        for key, value in sorted(scores.items()):
            prior = units[key]["executions"][ref + "/" + side]
            if key in traces:
                require(
                    encode(traces[key]) == encode(prior["trace"]), "Changed SDK trace"
                )
            if digest(value) != prior["output"]:
                require(
                    run != ref
                    and key[2] == "behaviors"
                    and key[3] in ("approximate", "tie")
                    and value["status"] == "pass"
                )
                changes.append(
                    {"key": list(key), "output": digest(value), "actual": public(value)}
                )
            else:
                require(encode(public(value)) == encode(prior["actual"]))
            if value["status"] == "failure":
                require(decisions.fingerprint(value) == prior["fingerprint"])
        output[run + "-" + side] = dict(
            run=run,
            side=side,
            attempt=1,
            artifact=PINS[run][0],
            archive=sha(blob),
            reference=ref + "/" + side,
            advisory=d["review"],
            exit=d["exit_code"],
            changes=changes,
            outcome_root=digest([[list(k), digest(scores[k])] for k in sorted(scores)]),
            **meta,
        )
    return output
