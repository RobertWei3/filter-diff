"""Validate independently supplied matrix policy and raw observations."""

import json
import re
from datetime import date
from itertools import islice
from pathlib import Path
from types import SimpleNamespace

from filter_diff.behaviors import evaluate, generate, identity
from filter_diff.behaviors import plan as behaviors
from filter_diff.cases import CATALOG, load_suite
from filter_diff.compat.evidence import digest, encode, read, require, sha
from filter_diff.portability import PAGE, QUERY, TOP_K
from filter_diff.review import command, decisions, isolation, observations, plan
from filter_diff.services import QDRANT


def policy(record):
    require(record["schema"] == "filter-diff/run-1", "Unsupported run schema")
    require(record["policy"] == "review-1", "Unsupported evaluation policy")
    require(record["repository"] == "RobertWei3/filter-diff")
    require(
        record["workflow"]
        in (".github/workflows/matrix.yml", "local/snapshot", "local/control")
    )
    for name in ("run", "attempt", "artifact", "size"):
        require(type(record[name]) is int and record[name] > 0)
    require(type(record["exit"]) is int and record["exit"] in range(4))
    for name in ("base", "head", "revision"):
        require(re.fullmatch("[a-f0-9]{40}", record[name]))
    require(record["revision"] == record["head"])
    for name in ("config", "sha256", "harness", "catalog", "lock"):
        require(re.fullmatch("[a-f0-9]{64}", record[name]))
    require(record["axis"] in ("full", "sdk"))
    require(date.fromisoformat(record["date"]).isoformat() == record["date"])
    require(
        encode(record["seeds"]) == encode([1, 64])
        and record["targets"] == sorted(plan.ALL)
    )
    require(
        type(record["changed"]) is list
        and all(type(p) is str for p in record["changed"])
    )
    return decisions.exceptions(json.dumps(record["exceptions"]))


def replay(data, sweep):
    args = SimpleNamespace(
        scope="full",
        suite="all",
        case=None,
        behaviors=64,
        timeout=data["config"]["timeout"],
        head_site="sweep" if sweep else None,
        base=data["base"],
        head=data["head"],
        replay_identity=None,
        case_revision=None,
    )
    return command.replay(args, data, repo=".")


def check_plan(record, data, reviewed):
    cfg = data["config"]
    trusted = cfg["trusted"]
    require(digest(cfg) == record["config"])
    require(data["base"] == record["base"] and data["head"] == record["head"])
    for name in ("harness", "catalog", "lock", "server"):
        require(trusted[name] == record[name])
    require(cfg["harness"] == record["harness"] and cfg["python"] == trusted["python"])
    require(trusted["generator"] == sha(read(Path(generate.__file__))))
    require(trusted["recipe"] == sha(read(isolation.HERE / "Dockerfile")))
    require(record["catalog"] == sha(read(CATALOG / "generated.yaml")))
    require(
        record["lock"] == sha(read(isolation.lockfile()))
        and record["server"] == QDRANT.image
    )
    require(
        encode([cfg[k] for k in ("top_k", "page_size", "query", "distance")])
        == encode([TOP_K, PAGE, QUERY, "dot"])
    )
    require(type(cfg["timeout"]) is int and cfg["timeout"] > 0)
    require(
        data["case_revision"] == sha(json.dumps(cfg["cases"], sort_keys=True).encode())
    )
    require(data["replay_identity"] == identity.verify(trusted, None))
    require(cfg["suite"] == "all" and cfg["scope"] == "full" and cfg["case"] is None)
    require(trusted["base"] == record["base"] and trusted["head"] == record["head"])
    require(cfg["targets"] == record["targets"] and encode(cfg["behaviors"]) == b"64")
    sweep = record["axis"] == "sdk"
    require(
        len(cfg["worker_images"]) == 2 and len(set(cfg["worker_images"])) == 1 + sweep
    )
    require(len(trusted["layers"]) == 1 + sweep)
    for layers in [cfg["worker_images"], *trusted["layers"]]:
        require(
            isinstance(layers, list)
            and layers
            and all(re.fullmatch("sha256:[a-f0-9]{64}", v) for v in layers)
        )
    expected = plan.plan(record["changed"], "full")
    if sweep:
        require(record["base"] == record["head"] and not record["changed"])
        expected["review"].append("Explicit head dependency environment")
    require(data["changed"] == record["changed"])
    require(all(data[k] == v for k, v in expected.items()))
    if not reviewed:
        fields = (
            ("policy", "run", "attempt")
            if record["exit"] == 2 and "date" not in data["execution"]
            else ("policy", "run", "attempt", "date")
        )
        require(encode(data["execution"]) == encode({k: record[k] for k in fields}))
    require(data["replay"] == replay(data, sweep))
    if record["exit"] != 2:
        keys = {
            "base",
            "head",
            "base_seconds",
            "head_seconds",
            "seconds",
            "targets",
            "changed",
            "config",
            "case_revision",
            "replay_identity",
            "replay",
            "reductions",
            "decision",
            "exit_code",
            "errors",
            "review",
            "results",
            "counts",
            "reasons",
        }
        require(data.keys() == keys | (set() if reviewed else {"execution"}))
        require(
            all(
                type(data[k]) in (int, float) and data[k] >= 0
                for k in ("base_seconds", "head_seconds", "seconds")
            )
        )


def check_legacy(target, run, dataset):
    (info,) = run["targets"]
    require(info["capabilities"]["read_back"] is True)
    checks = {c["case"]: c for c in run["checks"]}
    require(len(checks) == len(run["checks"]))
    require(
        checks.keys() == {c.id for c in dataset.cases if c.expected_ids is not None}
    )
    for case, result in zip(dataset.cases, run["results"], strict=True):
        require(
            case.id == result["case"]["id"]
            and result["targets"].keys() == {info["key"]}
        )
        actual = result["targets"][info["key"]]
        if actual["error_type"] is None:
            ids = observations.ids(actual["ids"])
            require(ids == sorted(set(ids)))
        else:
            require(
                actual["ids"] is None
                and isinstance(actual["error_type"], str)
                and actual["error_type"]
            )
        if case.expected_ids is not None:
            expected = sorted(case.expected_ids)
            require(
                result["reference"]["ids"] == expected
                and not result["reference"]["error_type"]
            )
            check = checks[case.id]
            require(check["target"] == target.rsplit("/", 1)[0])
            require(
                check["status"] == ("pass" if actual["ids"] == expected else "failure")
            )


def check_reductions(frame, scores):
    for target, reductions in frame["reductions"].items():
        wanted = {
            k[3]
            for k, value in scores.items()
            if k[:2] == (target, "generated")
            and k[3].startswith("seed-")
            and value["status"] == "failure"
        }
        require(reductions.keys() == wanted)
        if not wanted:
            continue
        for spec in behaviors.probes(target, ["generated"], 1, 64):
            if spec.case not in wanted:
                continue
            item = reductions[spec.case]
            request = spec.request
            options = list(
                islice(generate.candidates(request["docs"], request["filter"]), 96)
            )
            n = item["attempts"]
            require(
                type(n) is int
                and 1 <= n <= len(options)
                and type(item["minimal"]) is bool
            )
            if item["minimal"]:
                docs, expr = options[n - 1]
                probe = behaviors.generated(
                    int(spec.case[5:]), docs, expr, request["action"]
                )
            else:
                require(n == len(options))
                probe = spec
            require(
                encode(item["input"]) == encode(probe.request)
                and item["expected_ids"] == probe.matches
            )
            original = scores[target, "generated", "behaviors", spec.case]
            require(
                generate.same_failure(
                    original, evaluate.score(target, probe, item["raw"])
                )
            )


def check_frames(data, frames, sides):
    datasets = load_suite("all")
    require(frames["base"]["environment"] != frames["head"]["environment"])
    for side, frame in frames.items():
        require(re.fullmatch("[a-f0-9]{32}", frame["environment"]))
        require(frame["legacy"].keys() == plan.LEGACY)
        require(
            encode(
                [
                    frame["matrix"][k]
                    for k in ("top_k", "page_size", "query", "distance")
                ]
            )
            == encode([TOP_K, PAGE, QUERY, "dot"])
        )
        require(
            frame.keys()
            == {
                "identity",
                "environment",
                "image",
                "imports",
                "legacy",
                "matrix",
                "behaviors",
                "reductions",
            }
        )
        require(frame["matrix"]["datasets"].keys() == datasets.keys())
        require(
            frame["matrix"]["targets"].keys()
            == frame["behaviors"].keys()
            == plan.MATRIX
        )
        require(frame["reductions"].keys() == plan.MATRIX)
        require(encode(frame["reductions"]) == encode(data["reductions"][side]))
        check_reductions(frame, sides[side][1])
        for target, runs in frame["legacy"].items():
            require(runs.keys() == datasets.keys())
            for name, run in runs.items():
                check_legacy(target, run, datasets[name])
