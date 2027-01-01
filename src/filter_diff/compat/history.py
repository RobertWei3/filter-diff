"""Re-evaluate the pinned final Phase 4 captures with the local trusted catalog."""

from __future__ import annotations

import re
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter
from copy import deepcopy
from pathlib import Path

from filter_diff.behaviors import evaluate, identity, mutation, plan
from filter_diff.behaviors import report as behavior_report
from filter_diff.cases import CATALOG, load_suite
from filter_diff.portability import QUERY, REGISTRY, TOP_K
from filter_diff.review import decisions, isolation, report
from filter_diff.review.plan import ALL, MATRIX

from .evidence import DATA, SCHEMA, decode, digest, encode, read, require, sha, unpack

CI, FULL, SDK = "52241935722", "52241948161", "52243248383"
HEAD = "7bd7054ad0af10b93b9b97946c92bfa90a6f03c9"
BASE = "5bf8d7b0b331e62e450a6543cbeb657ab4e7f0af"
STATUS = {
    "pass": "passed",
    "failure": "failed",
    "observed": "observed",
    "inapplicable": "unsupported",
    "error": "incomplete",
}


def archive(folder, run, pins):
    files = {name: read(folder / name, checksum) for name, checksum in pins.items()}
    meta = decode(files["run.json"])
    jobs = decode(files["jobs.json"])["jobs"]
    (artifact,) = decode(files["artifacts.json"])["artifacts"]
    check = decode(files["verification.json"])
    data = files["artifact.zip"]
    checksum = sha(data)
    require(
        meta["run_attempt"] == 1 and meta["head_sha"] == HEAD and meta["id"] == int(run)
    )
    require(
        meta["repository"]["full_name"] == "RobertWei3/filter-diff"
        and meta["head_branch"] == "main"
    )
    require(meta["event"] == ("push" if run == CI else "workflow_dispatch"))
    require(meta["conclusion"] == "success" and len(jobs) == (1 if run == CI else 2))
    require(
        all(
            j["run_id"] == int(run)
            and j["head_sha"] == HEAD
            and j["conclusion"] == "success"
            for j in jobs
        )
    )
    require(
        artifact["workflow_run"]["id"] == int(run)
        and artifact["workflow_run"]["head_sha"] == HEAD
    )
    require(
        artifact["digest"] == check["digest"] == "sha256:" + checksum
        and artifact["size_in_bytes"] == len(data)
    )
    require(check["artifact"] == artifact["id"] and check["run"] == int(run))
    log = files["run.log"].decode()
    require("SHA256 digest of uploaded artifact zip is " + checksum in log)
    if run != CI:
        require("SHA256 digest of downloaded artifact is " + checksum in log)
    names = {"results.json", "report.md", "junit.xml"}
    if run != CI:
        names.update(("base.json", "head.json"))
    members = unpack(data, names)
    for name, body in members.items():
        require(read(folder / "evidence" / name) == body, "Archive copy differs")
    d = decode(members["results.json"])
    require(
        not d["errors"]
        and d["counts"] == check["counts"]
        and d["exit_code"] == check["exit_code"]
    )
    trusted = d["trusted"] if run == CI else d["config"]["trusted"]
    require(identity.verify(trusted, d["replay_identity"]) == check["replay_identity"])
    require(trusted["lock"] == sha(read(isolation.lockfile())))
    source = {
        "run": run,
        "attempt": 1,
        "artifact": artifact["id"],
        "size": len(data),
        "sha256": checksum,
        "members": {k: sha(v) for k, v in members.items()},
        "exit": d["exit_code"],
        "review": d.get("review"),
        "replay_identity": d["replay_identity"],
    }
    if run == CI:
        source["tests"] = [int(i) for i in re.findall(r"Z (\d+) passed in ", log)]
        require(source["tests"] == [280, 3])
    return d, members, source


def behaviors(d):
    trusted = d["trusted"]
    identity.verify(trusted, d["replay_identity"])
    require(not d["errors"] and d["exit_code"] == 0 and not d["fault"])
    rebuilt = []
    totals = Counter()
    for target in trusted["targets"]:
        rows = {
            r["suite"] + "/" + r["case"]: r
            for r in d["results"]
            if r["target"] == target
        }
        specs = list(plan.probes(target, plan.SUITES, 1, d["count"]))
        raw = {s.key: rows[s.key]["observation"] for s in specs if not s.reason}
        scores = evaluate.evaluate(target, specs, raw)
        for s in specs:
            rebuilt.append(
                dict(
                    target=target,
                    suite=s.suite,
                    case=s.case,
                    input=s.request,
                    fault=None,
                    observation=raw.get(s.key),
                    **scores[s.key],
                )
            )
        row = rows["mutation/score"]
        experiments = {m["mutant"]: m["tests"] for m in row["mutants"]}

        def observe(spec, request, experiments=experiments, row=row, target=target):
            tests = (
                experiments[request["mutant"]]
                if "mutant" in request
                else row["controls"]
            )
            ob = tests[spec.case]["observation"]
            outcome = evaluate.score(target, spec, ob)
            # Phase 4 stored the entire observation, before derived request digests existed.
            # Keep every original field in the byte comparison below.
            outcome.pop("request_evidence", None)
            return dict(outcome, input=request, observation=ob)

        score = mutation.run(target, observe)
        totals.update(score["counts"])
        rebuilt.append(dict(target=target, suite="mutation", case="score", **score))
    require(encode(rebuilt) == encode(d["results"]), "Behavior rescore mismatch")
    counts = Counter(r["status"] for r in rebuilt)
    require(counts == d["counts"])
    return {
        "counts": dict(counts),
        "mutations": dict(totals),
        "suites": dict(Counter(r["suite"] for r in rebuilt if r["status"] == "pass")),
    }


def historical_plan(datasets):
    units = {}
    for key, case in decisions.required(datasets, ALL).items():
        t, op, ds, _ = key
        request = {
            "documents": {d.id: d.meta for d in datasets[ds].documents},
            "filter": case.filter,
        }
        if t in MATRIX:
            request.update(
                vectors={
                    d.id: [float(i + 1), 1.0, 0.0, 0.0]
                    for i, d in enumerate(datasets[ds].documents)
                }
            )
            if op == "vector":
                request.update(query=QUERY, k=TOP_K, distance="dot")
        reason = (
            REGISTRY[tuple(t.split("/"))].scan_unavailable
            if op == "scan" and t in MATRIX
            else None
        )
        units[key] = (
            request,
            None if case.expected_ids is None else sorted(case.expected_ids),
            reason,
        )
    for t in MATRIX:
        for s in plan.probes(t, plan.SUITES, 1, 64):
            expected = list(s.matches)
            request = dict(s.request)
            action = request["action"]
            if action == "read":
                expected = "Strict metadata, ID and vector round trip"
            elif action == "duplicate":
                expected = "reject" if t.startswith("haystack/") else "overwrite"
            elif action in ("count", "update", "delete"):
                expected = {
                    "matches": list(s.matches),
                    "result": "completed"
                    if action != "count" and t.startswith("native/")
                    else len(s.matches),
                }
            elif action == "vector":
                request.update(query=QUERY, k=TOP_K, distance="dot")
                expected = {
                    "eligible": list(s.matches),
                    "ranking": "Same-index exact control and approximate eligibility"
                    if request.get("policy") == "approximate"
                    else "Descending dot product, allow cutoff ties",
                }
            if s.case.startswith("seed-"):
                request["seed"] = int(s.case.split("-")[1])
            units[t, s.suite, "behaviors", s.case] = (request, expected, s.reason)
    return units


def public(outcome):
    """Only called after matching the reviewed archive bytes. Omit diagnostic prose."""
    fields = (
        "status",
        "ids",
        "scores",
        "expected_ids",
        "expected_top_k",
        "error_type",
        "stage",
        "violations",
        "missing_ids",
        "extra_ids",
        "changes",
        "mixed_write",
        "expected",
        "actual",
        "reason",
        "recall_at_k",
        "shortfall",
        "operation",
        "before",
        "after",
    )
    result = {k: outcome[k] for k in fields if k in outcome}
    if "partitions" in outcome:
        result["partitions"] = {k: public(v) for k, v in outcome["partitions"].items()}
    return result


def matrix(d, members, folder, run, datasets):
    cfg = d["config"]
    pins = dict(
        line.split("==") for line in isolation.lockfile().read_text().splitlines()
    )
    require(
        len(pins) == 140 and cfg["dependencies"] == pins == cfg["trusted"]["controller"]
    )
    require(
        cfg["head_dependencies"]
        == (dict(pins, **{"qdrant-client": "1.21.0"}) if run == SDK else pins)
    )
    require(d["base"] == (HEAD if run == SDK else BASE) and d["head"] == HEAD)
    require(
        cfg["behaviors"] == 64
        and set(cfg["targets"]) == ALL
        and len(cfg["targets"]) == 12
    )
    require(cfg["cases"] == {k: sha(read(CATALOG / (k + ".yaml"))) for k in datasets})
    sides = {}
    actual = {}
    traces = {}
    for role in ("base", "head"):
        frame = decode(members[role + ".json"])
        scores = decisions.validate(frame, cfg, datasets, d[role])
        require(sum(len(v) for v in frame["behaviors"].values()) == 490)
        versions = {}
        for t in sorted(ALL):
            info = (
                frame["matrix"]["targets"][t]
                if t in MATRIX
                else frame["legacy"][t]["core"]["targets"][0]
            )
            requested = cfg["head_dependencies" if role == "head" else "dependencies"]
            require(all(requested[k] == v for k, v in info["versions"].items()))
            if t in MATRIX and t.endswith("/docker"):
                require(
                    info["server_version"] == "1.20.0"
                    and info["image"] == cfg["trusted"]["server"]
                )
            versions[t] = {k: info[k] for k in ("versions", "server_version", "image")}
        actual[role] = {"source": d[role], "targets": versions, "requested": requested}
        sides[role] = scores
        traces[role] = {
            decisions.identity(r): {
                k: r[k]
                for k in ("framework_filter", "sdk_filters", "sdk_ids", "sdk_completed")
                if k in r
            }
            for r in frame["matrix"]["results"]
        }
        for t, probes in frame["behaviors"].items():
            for key, ob in probes.items():
                suite, name = key.split("/", 1)
                fields = (
                    "ids",
                    "scores",
                    "indexed",
                    "sdk_ids",
                    "sdk_filters",
                    "sdk_completed",
                    "condition",
                )
                trace = {k: ob[k] for k in fields if k in ob}
                if "exact_control" in ob:
                    trace.update(
                        exact_control={
                            k: v for k, v in ob["exact_control"].items() if k in fields
                        },
                        eligible=1024,
                        duplicates=len(ob["ids"]) - len(set(ob["ids"])),
                        requested_index={
                            "full_scan_threshold": 10,
                            "indexing_threshold": 1,
                            "default_segment_number": 1,
                        },
                    )
                traces[role][t, suite, "behaviors", name] = trace
    rows = list(decisions.compare(*sides.values(), {}, "2026-12-28"))
    require(encode(rows) == encode(d["results"]), "Review rescore mismatch")
    rebuilt = deepcopy(d)
    report.summarize(rebuilt)
    require(rebuilt == d and d["exit_code"] == 3)
    require(
        report.markdown(d).encode() == members["report.md"]
        and report.junit(d).encode() == members["junit.xml"]
    )
    xml = ET.fromstring(members["junit.xml"])
    require(len(xml) == 1317 and len(xml.findall("*/skipped")) == 186)
    failures = [r for r in rows if r["decision"] == "pre_existing"]
    require(encode(failures) == encode(decode(read(folder / "failures.json"))))
    ann = [
        dict(target=r["target"], case=r["case"], side=s, **v)
        for r in rows
        for s, v in r.get("ann", {}).items()
    ]
    require(len(ann) == 8 and encode(ann) == encode(decode(read(folder / "ann.json"))))
    return rows, sides, actual, traces


def audit(root):
    pins = decode(read(DATA / "sources.json"))
    hosted = root / "hosted" / HEAD[:7]
    local = root / "hardening-final"
    saved = {k: read(local / k, v) for k, v in pins["local"].items()}
    proof = {}
    for name in ("unit", "live"):
        tests = list(ET.fromstring(saved[name + ".xml"]).iter("testcase"))
        require(
            all(
                not any(
                    t.find(tag) is not None for tag in ("error", "failure", "skipped")
                )
                for t in tests
            )
        )
        proof[name] = len(tests)
    local_run = decode(saved["controls/positive/results.json"])
    require(
        all(
            local_run["trusted"][k] == v
            for k, v in decode(saved["manifest.json"]).items()
        )
    )
    proof["behavior"] = behaviors(local_run)
    datasets = load_suite("all")
    specs = historical_plan(datasets)
    runs = {}
    catalog = {}
    units = {}
    ledger = {}
    for run in (CI, FULL, SDK):
        folder = hosted / run
        d, members, source = archive(folder, run, pins[run])
        runs[run] = source
        if run == CI:
            source["behavior"] = behaviors(d)
            with tempfile.TemporaryDirectory() as tmp:
                behavior_report.write(Path(tmp), deepcopy(d))
                require(all(read(Path(tmp) / k) == v for k, v in members.items()))
            continue
        rows, sides, source["sides"], traces = matrix(d, members, folder, run, datasets)
        source["runtime"] = {
            k: d["config"]["trusted"][k]
            for k in (
                "python",
                "platform",
                "harness",
                "generator",
                "lock",
                "server",
                "catalog",
            )
        }
        source["cases"] = d["config"]["cases"]
        source["counts"] = dict(Counter(r["head"]["status"] for r in rows))
        source["phase4"] = dict(
            Counter(r["head"]["status"] for r in rows if r["dataset"] == "behaviors")
        )
        source["junit"] = {"rows": 1317, "skipped": 186}
        require(
            source["counts"]
            == dict(observed=336, **{"pass": 795}, failure=69, inapplicable=116)
        )
        failed = {}
        for row in rows:
            key = decisions.identity(row)
            t, op, ds, case = key
            if key in specs:
                request, expected, reason = specs[key]
            else:
                require(ds in datasets and op == "storage" and case == "read-back")
                request = {"documents": {d.id: d.meta for d in datasets[ds].documents}}
                expected, reason = "strict read-back", None
            require(bool(reason) == (row["head"]["status"] == "inapplicable"))
            if reason:
                require(row["head"]["reason"] == reason)
            ref = digest(request)
            catalog[ref] = request
            unit = units.setdefault(
                key,
                {
                    "target": t,
                    "operation": op,
                    "dataset": ds,
                    "case": case,
                    "suite": op if ds == "behaviors" else "legacy-" + op,
                    "input": ref,
                    "expected": expected,
                    "unsupported": reason or None,
                    "executions": {},
                    "comparisons": {},
                },
            )
            unit["comparisons"][run] = row["decision"]
            for side, scores in sides.items():
                value = scores[key]
                status = STATUS[value["status"]]
                if status == "failed":
                    fingerprint = decisions.fingerprint(value)
                    require(
                        fingerprint == row["fingerprint"]
                        and encode(row["base"]) == encode(row["head"])
                    )
                    failed[key] = encode(value)
                result = {
                    "status": status,
                    "original": value["status"],
                    "output": digest(value),
                    "actual": public(value),
                    "trace": traces[side].get(key),
                }
                if status == "failed":
                    result["fingerprint"] = fingerprint
                unit["executions"][run + "/" + side] = result
        if ledger:
            require(failed == ledger, "Historical failures changed")
        ledger = failed
        require(
            len(units) == len(rows) == 1316
            and specs.keys() <= units.keys()
            and len(ledger) == 69
        )
    require(all(len(u["executions"]) == 4 for u in units.values()))
    proof["backend"] = dict(Counter(k[0].split("/")[1] for k in ledger))
    proof["failure_kind"] = dict(
        Counter(
            "storage"
            if k[1] == "storage"
            else "exception"
            if decode(v).get("error_type")
            else "ids"
            for k, v in ledger.items()
        )
    )
    require(proof["failure_kind"] == {"storage": 6, "exception": 43, "ids": 20})
    return {
        "schema": SCHEMA,
        "kind": "history",
        "audit": proof,
        "runs": runs,
        "inputs": catalog,
        "units": [units[k] for k in sorted(units)],
    }
