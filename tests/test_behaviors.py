"""Controller invariants, negative controls, bounded replay and fail-closed evidence."""

import json
import shlex
import uuid
import xml.etree.ElementTree as ET
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from filter_diff.adapters.haystack import HaystackTarget
from filter_diff.behaviors import (
    evaluate,
    generate,
    identity,
    mutation,
    operations,
    plan,
)
from filter_diff.behaviors.command import FAULTS
from filter_diff.cases import load_case_file, load_suite
from filter_diff.cli import main
from filter_diff.review import decisions, observations
from filter_diff.runner import _prepare

NATIVE = "native/qdrant/local"


def probe(suite, case):
    return next(p for p in plan.probes(NATIVE, [suite], 1, 1) if p.case == case)


def record(spec, ids=None):
    raw = {
        "collection": "fd_" + uuid.uuid4().hex,
        "condition": spec.request["filter"],
        "before": [
            {
                "id": str(uuid.uuid5(uuid.NAMESPACE_URL, k)),
                "payload": deepcopy(meta),
                "vector": spec.request["vectors"][k],
            }
            for k, meta in spec.request["docs"].items()
        ],
    }
    if ids is not None:

        def sdk(expr):
            if "conditions" in expr:
                key = {"NOT": "must_not", "AND": "must", "OR": "should"}[expr["op"]]
                return {key: [sdk(child) for child in expr["conditions"]]}
            return {"must": [{"key": expr["field"], "match": {"value": expr["value"]}}]}

        condition = sdk(spec.request["filter"])
        raw.update(
            ids=list(ids),
            sdk_ids=list(ids),
            sdk_completed=True,
            condition=condition,
            sdk_filters=[condition],
            parameters=[{"collection": raw["collection"]}],
        )
        if spec.request["action"] == "vector":
            raw["parameters"][0].update(
                query=[1.0, 0.0, 0.0, 0.0],
                limit=2,
                exact=False if spec.request.get("policy") == "approximate" else None,
            )
            raw["scores"] = [spec.request["vectors"][i][0] for i in ids]
            if spec.request.get("policy") == "approximate":
                top = sorted(
                    spec.matches, key=lambda i: -spec.request["vectors"][i][0]
                )[:2]
                raw["exact_control"] = {
                    "parameters": [dict(raw["parameters"][0], exact=True)],
                    "sdk_completed": True,
                    "sdk_filters": [deepcopy(condition)],
                    "ids": top,
                    "sdk_ids": top.copy(),
                    "scores": [spec.request["vectors"][i][0] for i in top],
                }
        else:
            raw["after"] = deepcopy(raw["before"])
    return raw


def test_storage_is_independent_of_query_pass_and_comparison_direction():
    key = (NATIVE, "storage", "core", "read-back")
    clean = {(NATIVE, "scan", "core", "eq-string"): {"status": "pass"}}
    changed = {
        **clean,
        key: {"status": "failure", "changes": {"e": {"nested": "dropped"}}},
    }

    def compare(a, b):
        return [r["decision"] for r in decisions.compare(a, b, {}, "2026-01-01")]

    assert compare(clean, changed) == ["unchanged", "regression"]
    assert compare(changed, changed) == ["unchanged", "pre_existing"]
    assert compare(changed, clean) == ["unchanged", "fixed"]


def test_duplicate_before_set_or_dict_and_extra_write(monkeypatch):
    class Target(HaystackTarget):
        key = title = "fake"

        def setup(self, docs):
            return {}

        def query(self, native_filter):
            return ["a", "a"]

    target = Target()
    result = target.run(plan.ACTIVE)
    assert not result.ok and "Duplicate" in result.error_message
    doc = SimpleNamespace(id="a", meta={})
    target.store = SimpleNamespace(filter_documents=lambda: [doc, doc])
    with pytest.raises(ValueError, match="Duplicate"):
        target.read_back()
    target.store = None
    dataset = load_suite("core")["core"]
    monkeypatch.setattr(
        target,
        "read_back",
        lambda: {**{d.id: d.meta for d in dataset.documents}, "extra": {}},
    )
    assert "unexpected" in _prepare(target, dataset).storage_changes["extra"]["*"]


@pytest.mark.parametrize("fault", ["loss", "extra", "duplicate", "nested", "unicode"])
def test_storage_diagnostics(fault):
    spec = probe("storage", "round-trip")
    raw = record(spec)
    points = raw["before"]
    if fault == "loss":
        points.pop()
    elif fault == "extra":
        points.append(dict(points[0], id="extra"))
    elif fault == "duplicate":
        points.append(points[0])
    elif fault == "nested":
        points[0]["payload"]["list"][1] = 0
    else:
        points[0]["payload"]["nested"]["more"][0]["name"] = "?"
    result = evaluate.score(NATIVE, spec, raw)
    assert result["status"] == "failure" and result["before"]
    if fault == "nested":
        assert result["before"] == [
            {
                "path": ["a", "payload", "list", 1],
                "original": {"type": "bool", "value": False},
                "stored": {"type": "int", "value": 0},
            }
        ]


@pytest.mark.parametrize("action", ["update", "delete"])
def test_full_postimage_including_nonmatches(action):
    spec = probe("consistency", action + "-partial")
    raw = record(spec)
    raw.update(result="completed", after=deepcopy(raw["before"]))
    if action == "delete":
        raw["after"] = [raw["after"][i] for i in (1, 2, 4)]
    else:
        for i in (0, 3):
            raw["after"][i]["payload"].update(plan.PATCH)
    assert evaluate.score(NATIVE, spec, raw)["status"] == "pass"
    raw["after"][0]["payload"].pop("details")
    assert "after_storage" in evaluate.score(NATIVE, spec, raw)["violations"]


@pytest.mark.parametrize(
    "ids,ok",
    [
        ("da", True),
        ("db", True),
        ("ab", False),
        ("dd", False),
        ("dc", False),
        ("dab", False),
        ("ad", False),
        ("", False),
    ],
)
def test_tie_and_k_boundary(ids, ok):
    spec = probe("retrieval", "tie")
    assert (evaluate.score(NATIVE, spec, record(spec, ids))["status"] == "pass") == ok


def test_bad_scores_and_approximate_recall():
    spec = probe("retrieval", "runtime")
    raw = record(spec, "dc")
    raw["scores"][1] = 100
    assert "score" in evaluate.score(NATIVE, spec, raw)["violations"]
    approx = plan.Probe(
        "retrieval",
        "approximate",
        dict(spec.request, policy="approximate"),
        spec.matches,
    )
    for ids, status in [
        ("", "pass"),
        ("ca", "pass"),
        ("e", "failure"),
        ("ccc", "failure"),
    ]:
        raw = dict(record(approx, ids), indexed=5)
        outcome = evaluate.score(NATIVE, approx, raw)
        assert outcome["status"] == status and "recall_at_k" in outcome


def test_forged_reply_cannot_change_coverage_or_status():
    spec = probe("consistency", "scan-partial")
    raw = record(spec, "ad")
    for invalid in (
        {},
        {spec.key: dict(raw, status="pass")},
        {spec.key: dict(raw, sdk_filters=[])},
        {spec.key: dict(raw, ids=None)},
        {spec.key: dict(raw, after={})},
    ):
        with pytest.raises((ValueError, TypeError)):
            evaluate.evaluate(NATIVE, [spec], invalid)
    row = evaluate.score(NATIVE, spec, record(spec, "add"))
    assert row["status"] == "failure" and "duplicate_ids" in row["violations"]


def test_consistently_wrong_metamorphic_scan_cannot_pass():
    specs = list(plan.probes(NATIVE, ["metamorphic"], 1, 1))
    raw = {s.key: record(s, []) for s in specs}
    assert all(
        r["status"] == "failure" for r in evaluate.evaluate(NATIVE, specs, raw).values()
    )
    raw[specs[1].key]["collection"] = raw[specs[0].key]["collection"]
    with pytest.raises(ValueError, match="Reused"):
        evaluate.evaluate(NATIVE, specs, raw)


def test_generate_bounded_and_reduced():
    for seed in range(100):
        docs, expr = generate.generate(seed)
        assert (docs, expr) == generate.generate(seed)
        assert 3 <= len(docs) <= 6 and generate.size(expr) <= 7
    docs, expr = generate.generate(1)
    assert generate.expected(docs, expr) == {"d2"}
    assert generate.reduce_case(docs, expr, lambda d, e: False, budget=1) == (
        docs,
        expr,
        1,
        False,
    )
    with pytest.raises(ValueError, match="reproduce"):
        generate.reduce_case(
            {"x": {"level": 1}}, dict(plan.TEAM, field="level"), lambda d, e: False
        )


def test_isolated_reduction_only_sends_inputs():
    def submit(options):
        assert "expected_ids" not in json.dumps(options)
        return {
            k: record(plan.Probe("generated", k, v), v["docs"])
            for k, v in options.items()
        }

    spec = probe("generated", "seed-1")
    reduced = observations.reduce_failures(
        NATIVE, 1, {spec.key: record(spec, spec.request["docs"])}, submit
    )
    row = reduced["seed-1"]
    assert (
        row["minimal"]
        and row["input"]["docs"] == {"d0": {"level": 0}}
        and row["expected_ids"] == []
    )


@pytest.mark.parametrize("suite", plan.SUITES)
def test_negative_controls_and_seed_replay(suite, tmp_path):
    pytest.importorskip("qdrant_client")
    cmd = ["behaviors", "--framework", "native", "--suite", suite, "--count", "1"]
    assert main([*cmd, "--out", str(tmp_path / "ok")]) == 0
    assert main([*cmd, "--fault", FAULTS[suite], "--out", str(tmp_path / "bad")]) == 1
    data = json.loads((tmp_path / "bad/results.json").read_text())
    assert data["counts"]["failure"] and data["exit_code"] == 1
    if suite == "generated":
        row = data["results"][-1]
        assert row["reduction"]["minimal"]
        assert (
            load_case_file(tmp_path / "bad" / row["fixture"]).documents
            == load_suite("generated")["generated"].documents
        )
        assert (
            main([*shlex.split(data["replay"])[1:], "--out", str(tmp_path / "replay")])
            == 1
        )
    if suite == "mutation":
        summary = data["results"][0]
        assert summary["score"] == 0.5 and summary["denominator"] == 4


def test_failed_controls_do_not_kill_mutants():
    def fail(spec, request):
        return {"status": "error", "violations": ["exception"]}

    result = mutation.run(NATIVE, fail)
    assert result["status"] == "error" and result["score"] is None
    assert result["counts"]["killed"] == 0


def test_partial_failure_keeps_prior_results(monkeypatch, tmp_path):
    def fail(target, server, request):
        if request["action"] == "duplicate":
            raise AssertionError("forced assertion")
        return record(probe("storage", "round-trip"))

    monkeypatch.setattr(operations, "observe", fail)
    assert (
        main(
            [
                "behaviors",
                "--suite",
                "storage",
                "--framework",
                "native",
                "--out",
                str(tmp_path),
            ]
        )
        == 2
    )
    data = json.loads((tmp_path / "results.json").read_text())
    assert data["counts"] == {"pass": 1} and "forced assertion" in data["errors"][0]
    assert ET.parse(tmp_path / "junit.xml").getroot().get("errors") == "1"
    assert "round-trip" in (tmp_path / "report.md").read_text()


@pytest.mark.parametrize(
    "name",
    [
        "generator",
        "recipe",
        "harness",
        "controller",
        "lock",
        "catalog",
        "server",
        "python",
    ],
)
def test_replay_binds_trusted_environment(name):
    inputs = identity.manifest()
    original = identity.verify(inputs, None)
    inputs[name] = "changed"
    with pytest.raises(ValueError, match="identity"):
        identity.verify(inputs, original)


@pytest.mark.parametrize(
    "args",
    [
        ["--count", "0"],
        ["--count", "257"],
        ["--seed", "-1"],
        ["--replay-identity", "stale"],
    ],
)
def test_invalid_run_never_green(args, tmp_path):
    assert main(["behaviors", *args, "--out", str(tmp_path)]) == 2
    assert not json.loads((tmp_path / "results.json").read_text())["results"]


def test_budget_includes_builds_and_revisions():
    workflow = Path(__file__).parents[1] / ".github/workflows/review.yml"
    job = yaml.safe_load(workflow.read_text())["jobs"]["compare"]
    step = next(s for s in job["steps"] if s.get("name") == "Compare revisions")
    assert (
        2 * 480 + 2 * 540 < step["timeout-minutes"] * 60 < job["timeout-minutes"] * 60
    )
    assert "seeds=4" in step["run"] and "seeds=64" in step["run"]


def test_all_pages_need_complete_effective_filters():
    spec = probe("consistency", "scan-partial")
    raw = record(spec, "ad")
    assert evaluate.score(NATIVE, spec, raw)["status"] == "pass"
    for corrupt in (
        dict(raw, condition=None),
        dict(raw, sdk_filters=[None]),
        dict(
            raw, sdk_filters=[raw["condition"], None], parameters=raw["parameters"] * 2
        ),
        dict(raw, sdk_filters=[{"should": raw["condition"]["must"]}]),
    ):
        assert (
            "filter_translation" in evaluate.score(NATIVE, spec, corrupt)["violations"]
        )
    with pytest.raises(ValueError, match="Incomplete SDK trace"):
        evaluate.score(NATIVE, spec, dict(raw, sdk_completed=False))


@pytest.mark.parametrize("framework", ["haystack", "langchain"])
def test_framework_loss_independent_of_sdk_snapshot(framework):
    pytest.importorskip("qdrant_client")
    pytest.importorskip(
        "haystack_integrations.document_stores.qdrant"
        if framework == "haystack"
        else "langchain_qdrant"
    )
    target = framework + "/qdrant/local"
    spec = probe("storage", "round-trip")
    raw = operations.observe(target, None, spec.request)
    assert evaluate.score(target, spec, raw)["status"] == "pass"
    raw["public_before"][0]["meta"]["flag"] = 1
    assert evaluate.score(target, spec, raw)["violations"] == ["public_before_storage"]


@pytest.mark.parametrize(
    "change",
    [
        ["--seed", "2"],
        ["--count", "2"],
        ["--suite", "storage"],
        ["--fault", "ignore-filter"],
    ],
)
def test_replay_binds_workload(tmp_path, change):
    pytest.importorskip("qdrant_client")
    args = [
        "behaviors",
        "--suite",
        "generated",
        "--seed",
        "1",
        "--count",
        "1",
        "--framework",
        "native",
    ]
    assert main([*args, "--out", str(tmp_path / "original")]) == 0
    data = json.loads((tmp_path / "original/results.json").read_text())
    assert (
        main(
            [
                *shlex.split(data["replay"])[1:],
                *change,
                "--out",
                str(tmp_path / "changed"),
            ]
        )
        == 2
    )
    assert "Incompatible replay" in (tmp_path / "changed/report.md").read_text()


@pytest.mark.parametrize("fault", ["raise", "nan"])
def test_mutation_keeps_completed_controls(monkeypatch, tmp_path, fault):
    pytest.importorskip("qdrant_client")
    observe = operations.observe
    calls = 0

    def interrupt(*args):
        nonlocal calls
        calls += 1
        result = observe(*args)
        if calls == 3:
            if fault == "raise":
                raise RuntimeError("third control")
            result["before"][0]["payload"]["team"] = float("nan")
        return result

    monkeypatch.setattr(operations, "observe", interrupt)
    assert (
        main(
            [
                "behaviors",
                "--suite",
                "mutation",
                "--framework",
                "native",
                "--out",
                str(tmp_path),
            ]
        )
        == 2
    )
    row = json.loads((tmp_path / "results.json").read_text())["results"][0]
    assert row["score"] is None and row["controls"]["positive"]["status"] == "pass"
    assert row["controls"]["conjunction"]["status"] == "error"
    assert row["controls"]["negation"]["status"] == "pass"
    assert ET.parse(tmp_path / "junit.xml").getroot().get("errors") == "1"


def test_timed_out_worker_retains_flushed_frames(tmp_path, monkeypatch):
    from filter_diff.review import isolation

    def timeout(*args, **kwargs):
        request = json.loads(kwargs["request"])
        frame = {
            "nonce": request["nonce"],
            "imports": {},
            "observations": {"core": {"queries": []}},
        }
        kwargs["progress"].extend(json.dumps(frame).encode() + b'\n{"partial":')
        raise TimeoutError("injected timeout")

    monkeypatch.setattr(isolation, "container", timeout)
    config = {
        "targets": [NATIVE],
        "timeout": 10,
        "top_k": 2,
        "query": [1.0, 0.0, 0.0, 0.0],
        "distance": "dot",
        "page_size": 2,
        "cases": {"core": "sha"},
    }
    partial = tmp_path / "base-partial.json"
    with pytest.raises(TimeoutError):
        observations.collect(
            tmp_path,
            {"src/filter_diff": ("src", [])},
            config,
            load_suite("core"),
            "sha",
            "image",
            {},
            partial=partial,
        )
    assert json.loads(partial.read_text())["interrupted"]["records"] == {
        "core": {"queries": []}
    }
    assert not (tmp_path / "base.json").exists()


def test_duplicate_and_stale_worker_frames_are_refused(tmp_path):
    request = {
        "nonce": "new",
        "roots": {},
        "datasets": {"behaviors": {"experiments": {"a": {}}}},
    }
    frame = {"nonce": "new", "imports": {}, "observations": {"behaviors": {"a": {}}}}
    line = json.dumps(frame).encode() + b"\n"
    for corrupt in (
        line + line,
        line.replace(b"new", b"old"),
        line.replace(b'"a"', b'"wrong"'),
    ):
        with pytest.raises(ValueError):
            observations.read_frames(corrupt, request, tmp_path, {})


def test_physical_id_change_survives_successful_query():
    pytest.importorskip("qdrant_client")
    from filter_diff.portability import PAGE, QUERY, TOP_K
    from filter_diff.review.worker import observe

    datasets = load_suite("core", case_id="eq-string")
    dataset = datasets["core"]
    inputs = observations.inputs(dataset)
    raw = observe(NATIVE, inputs, None)
    raw["points"]["a"]["point_id"] = raw["points"]["b"]["point_id"]
    config = {"targets": [NATIVE], "cases": {"core": "rev"}}
    matrix = {
        "top_k": TOP_K,
        "query": QUERY,
        "page_size": PAGE,
        "distance": "dot",
        "targets": {},
        "results": [],
        "datasets": {
            "core": {"case_sha256": "rev", "vectors": inputs["vectors"], "fixtures": {}}
        },
    }
    observations.matrix_target(
        matrix, NATIVE, dataset, "core", raw, None, {"qdrant-client": "test"}
    )
    results = decisions.validate(
        {"matrix": matrix, "legacy": {}, "identity": dict(config, sha="s")},
        config,
        datasets,
        "s",
    )
    assert results[NATIVE, "scan", "core", "eq-string"]["status"] == "pass"
    assert (
        "$point_id" in results[NATIVE, "storage", "core", "read-back"]["changes"]["a"]
    )


def test_storage_diagnostics_ignore_only_object_key_order():
    from filter_diff.compare import meta_changes

    before = {"author": {"team": "search", "level": 1, "address": {"city": "Berlin"}}}
    first = {"author": {"level": 1.0, "team": "search", "address": {"city": "Berlin"}}}
    second = {"author": {"address": {"city": "Berlin"}, "level": 1.0, "team": "search"}}
    assert meta_changes(before, first) == meta_changes(before, second) != {}
    assert meta_changes(first, second) == {}
    assert meta_changes({"values": [1, 2]}, {"values": [2, 1]})


@pytest.mark.parametrize(
    ("case", "first", "second"), [("tie", "da", "db"), ("approximate", "dc", "a")]
)
def test_legal_vector_variation_with_independent_storage_failure(case, first, second):
    spec = probe("retrieval", "tie" if case == "tie" else "runtime")
    if case == "approximate":
        spec = plan.Probe(
            "retrieval", case, dict(spec.request, policy=case), spec.matches
        )

    def failure(ids):
        raw = record(spec, ids)
        if case == "approximate":
            raw["indexed"] = 5
        raw["before"][0]["payload"]["corruption"] = True
        return evaluate.comparable(evaluate.score(NATIVE, spec, raw))

    assert failure(first)["violations"] == ["before_storage"]
    assert decisions.classify(failure(first), failure(second)) == "pre_existing"
    assert decisions.classify(failure(first), failure("e")) == "worsened"


def test_reduction_budget_cannot_certify_transient_failure():
    spec = probe("generated", "seed-1")
    calls = []

    def healthy(options):
        calls.append(len(options))
        return {
            k: record(
                plan.Probe("generated", k, v), generate.expected(v["docs"], v["filter"])
            )
            for k, v in options.items()
        }

    with pytest.raises(ValueError, match="Non-reproducible"):
        observations.reduce_failures(
            NATIVE, 1, {spec.key: record(spec, spec.request["docs"])}, healthy
        )
    assert calls == [96, 1]


def test_normalization_failure_keeps_all_completed_frames(tmp_path, monkeypatch):
    from filter_diff.review import isolation

    def reply(*args, **kwargs):
        request = json.loads(kwargs["request"])
        return b"\n".join(
            json.dumps(
                {
                    "nonce": request["nonce"],
                    "imports": {},
                    "observations": {name: {"invalid": name}},
                }
            ).encode()
            for name in request["datasets"]
        )

    monkeypatch.setattr(isolation, "container", reply)
    catalog = load_suite("all")
    config = {
        "targets": [NATIVE],
        "timeout": 10,
        "top_k": 2,
        "query": [1.0, 0.0, 0.0, 0.0],
        "distance": "dot",
        "page_size": 2,
        "cases": dict.fromkeys(catalog, "sha"),
    }
    partial = tmp_path / "partial.json"
    with pytest.raises(ValueError, match="observation fields"):
        observations.collect(
            tmp_path,
            {"src/filter_diff": ("src", [])},
            config,
            catalog,
            "s",
            "image",
            {},
            partial=partial,
        )
    records = json.loads(partial.read_text())["pending"]["records"]
    assert set(records) == set(catalog)
    assert records["filterable"] == {"invalid": "filterable"}


@pytest.mark.parametrize(
    "drift",
    [
        {"collection": "foreign"},
        {"query": [0.0, 1.0, 0.0, 0.0]},
        {"limit": 3},
        {"exact": True},
    ],
)
def test_correct_hits_cannot_mask_sdk_parameter_drift(drift):
    spec = probe("retrieval", "runtime")
    approx = plan.Probe(
        "retrieval",
        "approximate",
        dict(spec.request, policy="approximate"),
        spec.matches,
    )
    raw = dict(record(approx, "dc"), indexed=5)
    raw["parameters"][0].update(drift)
    assert evaluate.score(NATIVE, approx, raw)["violations"] == ["request_parameters"]


def test_manifest_binds_installed_transitive_versions(monkeypatch):
    baseline = identity.manifest()
    assert {"protobuf", "pydantic"} <= baseline["controller"].keys()
    original = identity._versions
    monkeypatch.setattr(
        identity,
        "_versions",
        lambda packages: dict(original(packages), protobuf="other"),
    )
    with pytest.raises(ValueError, match="Incompatible replay"):
        identity.verify(identity.manifest(), identity.verify(baseline, None))


def test_same_violation_despite_legal_hit_variation():
    tie = probe("retrieval", "tie")

    def bad_score(ids, value):
        raw = record(tie, ids)
        raw["scores"][0] = value
        return evaluate.comparable(evaluate.score(NATIVE, tie, raw))

    assert (
        decisions.classify(bad_score("da", 100), bad_score("db", 100)) == "pre_existing"
    )
    assert (
        decisions.classify(bad_score("da", 100), bad_score("db", 101))
        == "changed_failure"
    )
    assert (
        decisions.classify(bad_score("da", 100), bad_score("bd", 100))
        == "changed_failure"
    )

    spec = probe("retrieval", "runtime")
    approx = plan.Probe(
        "retrieval",
        "approximate",
        dict(spec.request, policy="approximate"),
        spec.matches,
    )

    def outside(ids):
        raw = dict(record(approx, ids), indexed=5)
        return evaluate.comparable(evaluate.score(NATIVE, approx, raw))

    assert decisions.classify(outside("ed"), outside("ea")) == "pre_existing"
    assert decisions.classify(outside("ed"), outside("ba")) == "changed_failure"
    assert decisions.classify(outside("ed"), outside("eb")) == "worsened"


def test_ann_geometry_control_preserves_the_original_oracle():
    def fixtures():
        return {
            spec.case: spec
            for spec in plan.probes("native/qdrant/docker", ["retrieval"], 1, 1)
            if spec.request["policy"] == "approximate"
        }

    cases = fixtures()
    assert cases == fixtures()
    original = cases["approximate"]
    spread = cases["approximate-spread"]
    assert original.matches == spread.matches == [f"p{i}" for i in range(0, 2048, 2)]
    assert original.request["docs"] == spread.request["docs"]
    assert original.request["filter"] == spread.request["filter"]
    for i, (key, vector) in enumerate(original.request["vectors"].items()):
        other = spread.request["vectors"][key]
        assert vector == [i + 1, 1, 0, 0] and other[0] == vector[0]
        assert all(v.is_integer() for v in other)
        assert abs(sum(v * v for v in other) ** 0.5 - 2048) < 1


def test_ann_control_and_response_are_checked_independently():
    spec = probe("retrieval", "runtime")
    approx = plan.Probe(
        "retrieval",
        "approximate",
        dict(spec.request, policy="approximate"),
        spec.matches,
    )
    raw = dict(record(approx, "a"), indexed=5)
    result = evaluate.score(NATIVE, approx, raw)
    assert result["ids"] == ["a"] and result["expected_top_k"] == ["d", "c"]
    assert result["shortfall"] == 1 and result["recall_at_k"] == 0
    assert result["status"] == "pass"
    for drift in ({"collection": "foreign"}, {"limit": 3}, {"exact": False}):
        broken = deepcopy(raw)
        broken["exact_control"]["parameters"][0].update(drift)
        assert evaluate.score(NATIVE, approx, broken)["violations"] == ["exact_control"]
    raw["exact_control"].update(ids=["c"], sdk_ids=["c"], scores=[3.0])
    broken = evaluate.score(NATIVE, approx, raw)
    assert broken["status"] == "failure"
    assert "ranking_or_count" in broken["exact_control"]["violations"]
    del raw["exact_control"]
    with pytest.raises(ValueError):
        evaluate.score(NATIVE, approx, raw)
    wrong = dict(record(approx, "dc"), indexed=5, scores=[400, 300])
    assert "score" in evaluate.score(NATIVE, approx, wrong)["violations"]
    assert (
        "score_order"
        in evaluate.score(NATIVE, approx, dict(record(approx, "cd"), indexed=5))[
            "violations"
        ]
    )


def test_ann_metrics_survive_review_without_masking_regressions():
    from filter_diff.review import report

    spec = probe("retrieval", "runtime")
    approx = plan.Probe(
        "retrieval",
        "approximate",
        dict(spec.request, policy="approximate"),
        spec.matches,
    )
    key = (NATIVE, "retrieval", "behaviors", "approximate")

    def side(hits):
        return {
            key: evaluate.score(NATIVE, approx, dict(record(approx, hits), indexed=5))
        }

    (row,) = decisions.compare(side("dc"), side("a"), {}, "2026-12-28")
    assert row["decision"] == "unchanged"
    assert row["ann"]["base"]["recall_at_k"] == 1
    assert row["ann"]["head"]["ids"] == ["a"]
    assert row["ann"]["head"]["shortfall"] == 1
    data = {
        "results": [row],
        "review": [],
        "errors": [],
        "reasons": [],
        "seconds": 1,
        "replay": "test",
        "targets": [NATIVE],
    }
    report.summarize(data)
    assert "returned 1/2 · shortfall 1" in report.markdown(data)
    assert "shortfall" in report.junit(data)
    for invalid in ("dd", "e", "cd"):
        (failure,) = decisions.compare(side("dc"), side(invalid), {}, "2026-12-28")
        assert failure["decision"] == "regression"


def test_ann_experiment_uses_independent_truth_and_preserves_short_results():
    import runpy

    script = Path(__file__).resolve().parents[1] / "scripts/verify_ann.py"
    measure = runpy.run_path(str(script))["measure"]
    hits = [[2044, 2045.0]]
    assert measure(hits, 2, True) == {
        "hits": hits,
        "truth": [2046, 2044],
        "recall": 0.5,
        "shortfall": 1,
    }
    assert measure([], 2, False)["truth"] == [2047, 2045]
    assert measure([], 2, None)["truth"] == [2047, 2046]
    assert measure([], 10, True)["truth"][-1] == 2028
    for bad in (
        hits * 2,
        [[2047, 2048]],
        [[2046, 0]],
        hits + [[2046, 2047]],
        [[6, 7], [4, 5], [2, 3]],
    ):
        with pytest.raises(ValueError):
            measure(bad, 2, True)


def failed_at(stage, **fields):
    return dict(
        fields, stage=stage, error_type="RuntimeError", error_message="controlled"
    )


def test_same_scan_exception_cannot_hide_real_write_loss(monkeypatch):
    pytest.importorskip("qdrant_client")
    from filter_diff.adapters.qdrant import Native
    from filter_diff.review import report

    spec = probe("consistency", "scan-partial")
    key = (NATIVE, spec.suite, "behaviors", spec.case)
    write = Native.write

    def fail(self, condition):
        raise RuntimeError(f"failed scan on {self.collection}")

    def observe():
        raw = operations.observe(NATIVE, None, spec.request)
        assert raw["stage"] == "scan"
        return {key: evaluate.score(NATIVE, spec, raw)}

    monkeypatch.setattr(Native, "scan", fail)
    base = observe()
    assert base[key]["violations"] == ["exception"]
    assert decisions.classify(base[key], observe()[key]) == "pre_existing"
    monkeypatch.setattr(Native, "write", lambda self, docs: write(self, docs[:-1]))
    head = observe()
    data = {
        "results": list(decisions.compare(base, head, {}, "2026-12-28")),
        "errors": [],
        "review": [],
    }
    report.summarize(data)
    assert data["exit_code"] == 1 and data["counts"] == {"changed_failure": 1}
    assert "before_storage" in head[key]["violations"]
    assert head[key]["before"][0]["path"] == ["e"]


@pytest.mark.parametrize("field", ["before", "indexed", "condition", "parameters"])
def test_late_vector_error_requires_prior_evidence(field):
    spec = next(
        p
        for p in plan.probes("native/qdrant/docker", ["retrieval"], 1, 1)
        if p.case == "approximate"
    )
    raw = failed_at("vector", **record(spec), indexed=2048, parameters=[])
    del raw[field]
    with pytest.raises(ValueError):
        evaluate.score("native/qdrant/docker", spec, raw)


def test_incomplete_read_after_action_retains_result_and_postimage():
    spec = probe("consistency", "count-partial")
    raw = failed_at("after", **record(spec), result=5)
    result = evaluate.score(NATIVE, spec, raw)
    assert result["status"] == "error" and "count_or_ack" in result["violations"]
    assert decisions.classify(result, result) == "incomplete"
    del raw["result"]
    with pytest.raises(ValueError):
        evaluate.score(NATIVE, spec, raw)
    spec = probe("storage", "duplicate")
    raw = record(spec)
    raw.update(public_before=[], result="overwrite", after=[])
    result = evaluate.score(
        "langchain/qdrant/local", spec, failed_at("public_after", **raw)
    )
    assert result["status"] == "error"
    assert {"after_storage", "public_before_storage"} <= set(result["violations"])
    del raw["public_before"]
    with pytest.raises(ValueError):
        evaluate.score("langchain/qdrant/local", spec, failed_at("public_after", **raw))


def test_error_stage_cannot_claim_later_evidence_or_skip_a_snapshot():
    spec = probe("consistency", "scan-partial")
    raw = record(spec)
    for stage in ("setup", "write", "read"):
        result = evaluate.score(
            NATIVE, spec, failed_at(stage, collection=raw["collection"])
        )
        assert result["status"] == "error"
        with pytest.raises(ValueError):
            evaluate.score(NATIVE, spec, failed_at(stage, **raw))
    del raw["condition"]
    raw["before"].pop()
    result = evaluate.score(NATIVE, spec, failed_at("translation", **raw))
    assert "before_storage" in result["violations"]
    with pytest.raises(ValueError):
        evaluate.score(
            NATIVE, spec, failed_at("translation", collection=raw["collection"])
        )


def test_failed_exact_control_keeps_completed_ann_checks():
    template = probe("retrieval", "runtime")
    spec = plan.Probe(
        "retrieval",
        "approximate",
        dict(template.request, policy="approximate"),
        template.matches,
    )
    raw = failed_at("exact_control", **record(spec, "e"), indexed=5)
    raw["exact_control"] = {"parameters": []}
    result = evaluate.score(NATIVE, spec, raw)
    assert result["status"] == "error" and result["shortfall"] == 1
    assert result["extra_ids"] == ["e"] and result["ids"] == ["e"]
    for change in (
        {"indexed": 4},
        {"indexed": 5.0},
        {"sdk_completed": False},
        {"exact_control": {}},
    ):
        with pytest.raises(ValueError):
            evaluate.score(NATIVE, spec, dict(raw, **change))
    with pytest.raises(ValueError):
        evaluate.score(NATIVE, spec, dict(raw, stage="vector"))


def test_malformed_error_keeps_partial_observation_and_fails_closed(
    monkeypatch, tmp_path
):
    pytest.importorskip("qdrant_client")
    observe = operations.observe

    def corrupt(target, server, request):
        raw = observe(target, server, request)
        if request["action"] == "duplicate":
            return failed_at(
                "duplicate", collection=raw["collection"], before=raw["before"]
            )
        return raw

    monkeypatch.setattr(operations, "observe", corrupt)
    args = [
        "behaviors",
        "--framework",
        "native",
        "--suite",
        "storage",
        "--out",
        str(tmp_path),
    ]
    assert main(args) == 2
    data = json.loads((tmp_path / "results.json").read_text())
    assert data["counts"] == {"pass": 1} and len(data["errors"]) == 1
    assert len(data["partial"][NATIVE]["storage/duplicate"]["before"]) == 2
    assert ET.parse(tmp_path / "junit.xml").getroot().get("errors") == "1"


def test_partial_scan_checks_translation_parameters_and_error_precedence():
    spec = probe("consistency", "scan-partial")
    raw = record(spec, "ad")
    error = failed_at(
        "scan",
        **{
            k: raw[k]
            for k in (
                "collection",
                "parameters",
                "condition",
                "before",
                "sdk_filters",
                "sdk_completed",
                "sdk_ids",
            )
        },
    )
    assert evaluate.score(NATIVE, spec, error)["violations"] == ["exception"]
    broken = evaluate.score(NATIVE, spec, dict(error, condition=None))
    assert "filter_translation" in broken["violations"]
    with pytest.raises(ValueError):
        evaluate.score(NATIVE, spec, dict(error, parameters=[{}]))
    assert (
        evaluate.score(NATIVE, spec, dict(error, error_type="TimeoutError"))["status"]
        == "error"
    )
    original, changed, *_ = plan.probes(NATIVE, ["metamorphic"], 1, 1)
    evaluation = evaluate.Evaluation(NATIVE)
    evaluation.add(original, record(original, "ad"))
    raw = record(changed, "a")
    del raw["after"]
    result = evaluation.add(changed, failed_at("after", **raw))
    assert result["status"] == "error" and "relation" in result["violations"]


def test_driver_separates_failed_exact_control_from_ann(monkeypatch):
    pytest.importorskip("qdrant_client")
    from filter_diff.adapters.qdrant import Native

    # Only exercise driver sequencing here. Live Docker controls verify the real index.
    template = probe("retrieval", "runtime")
    spec = plan.Probe(
        "retrieval",
        "approximate",
        dict(template.request, policy="approximate"),
        template.matches,
    )
    monkeypatch.setattr(operations, "index", lambda adapter: len(adapter.vectors))

    def fail_exact(self, condition):
        raise RuntimeError("unavailable exact control")

    monkeypatch.setattr(Native, "vector", fail_exact)
    raw = operations.observe(NATIVE, None, spec.request)
    assert raw["stage"] == "exact_control"
    result = evaluate.score(NATIVE, spec, raw)
    assert result["status"] == "error"
    assert result["ids"] == raw["sdk_ids"] == ["d", "c"]
    assert result["recall_at_k"] == 1


@pytest.mark.parametrize("failed", ["index", "read", "public_before", "public_after"])
def test_only_completed_read_stages_are_required(failed):
    if failed in ("index", "read"):
        target = "native/qdrant/docker"
        spec = next(
            p
            for p in plan.probes(target, ["retrieval"], 1, 1)
            if p.case == "approximate"
        )
        fields = {"indexed": 2048} if failed == "read" else {}
    else:
        target = "langchain/qdrant/local"
        spec = probe("storage", "duplicate")
        fields = {"before": []}
        if failed == "public_after":
            fields.update(
                public_before=[], condition=None, result="overwrite", after=[]
            )
    raw = failed_at(failed, collection="fd_" + "0" * 32, **fields)
    assert evaluate.score(target, spec, raw)["status"] == "error"
    for key in fields:
        with pytest.raises(ValueError):
            evaluate.score(target, spec, {k: v for k, v in raw.items() if k != key})


def test_completed_scroll_survives_framework_exception(monkeypatch):
    pytest.importorskip("qdrant_client")
    from filter_diff.adapters.qdrant import Native

    spec = probe("consistency", "scan-partial")

    def observe(ignore):
        def broken(self, condition):
            self.client.scroll(
                self.collection, scroll_filter=None if ignore else condition
            )
            raise RuntimeError("conversion failed")

        monkeypatch.setattr(Native, "scan", broken)
        return operations.observe(NATIVE, None, spec.request)

    base, head = observe(False), observe(True)
    old, new = (evaluate.score(NATIVE, spec, raw) for raw in (base, head))
    assert decisions.classify(old, new) in decisions.BLOCK
    assert sorted(base["sdk_ids"]) == ["a", "d"]
    assert head["sdk_completed"] is True and head["sdk_filters"] == [None]
    assert "filter_translation" in new["violations"]
    assert new["partial_query"]["extra_ids"] == ["b", "c", "e"]
    for field in ("sdk_filters", "sdk_completed", "sdk_ids"):
        with pytest.raises(ValueError):
            evaluate.score(NATIVE, spec, {k: v for k, v in head.items() if k != field})


def test_unacknowledged_delete_cannot_pass_as_existing_exception(monkeypatch):
    pytest.importorskip("qdrant_client")
    spec = probe("consistency", "delete-partial")

    def attempt(destroy):
        def broken(adapter, action, condition, patch):
            if destroy:
                adapter.client.delete(
                    adapter.collection,
                    points_selector=list(adapter.ids.values()),
                    wait=True,
                )
                assert not operations.snapshot(adapter)
            raise RuntimeError("lost acknowledgement")

        monkeypatch.setattr(operations, "filtered", broken)
        raw = operations.observe(NATIVE, None, spec.request)
        assert (
            raw["stage"] == "delete" and raw["error_message"] == "lost acknowledgement"
        )
        return evaluate.score(NATIVE, spec, raw)

    assert decisions.classify(attempt(False), attempt(True)) == "incomplete"


def test_invalid_mutation_observation_retained(monkeypatch, tmp_path):
    pytest.importorskip("qdrant_client")
    observe = operations.observe

    def corrupt(*args):
        raw = observe(*args)
        if args[-1].get("mutant") == "ignore-filter":
            del raw["before"]
        return raw

    monkeypatch.setattr(operations, "observe", corrupt)
    assert (
        main(
            [
                "behaviors",
                "--framework",
                "native",
                "--suite",
                "mutation",
                "--out",
                str(tmp_path),
            ]
        )
        == 2
    )
    row = json.loads((tmp_path / "results.json").read_text())["results"][0]
    assert row["score"] is None
    mutant = next(m for m in row["mutants"] if m["mutant"] == "ignore-filter")
    assert mutant["category"] == "incomplete"
    assert len(mutant["tests"]["positive"]["partial"]["sdk_ids"]) == 5


def test_failed_second_page_retains_first_page_and_checks_every_selector(monkeypatch):
    pytest.importorskip("qdrant_client")
    from qdrant_client import QdrantClient

    from filter_diff.adapters.qdrant import Native

    spec = probe("consistency", "scan-partial")
    original = QdrantClient.scroll

    def fail_next(self, *args, **kwargs):
        if kwargs.get("offset") == "next":
            raise RuntimeError("second page")
        return original(self, *args, **kwargs)

    def scan(self, condition):
        self.client.scroll(self.collection, scroll_filter=condition, limit=1)
        self.client.scroll(self.collection, scroll_filter=None, offset="next")

    monkeypatch.setattr(QdrantClient, "scroll", fail_next)
    monkeypatch.setattr(Native, "scan", scan)
    raw = operations.observe(NATIVE, None, spec.request)
    assert raw["sdk_filters"] == [raw["condition"], None]
    assert len(raw["sdk_ids"]) == 1 and not raw["sdk_completed"]
    outcome = evaluate.score(NATIVE, spec, raw)
    assert outcome["partial_query"]["sdk_ids"] == raw["sdk_ids"]
    assert set(outcome["violations"]) == {"filter_translation", "exception"}
    with pytest.raises(ValueError):
        evaluate.score(NATIVE, spec, dict(raw, sdk_filters=raw["sdk_filters"][:1]))


def test_interrupted_vector_validates_returned_ids_and_rank():
    spec = probe("retrieval", "runtime")
    raw = record(spec, "dc")
    del raw["ids"], raw["scores"]
    error = failed_at("vector", **raw)
    base = evaluate.score(NATIVE, spec, error)
    assert base["violations"] == ["exception"]
    broken = evaluate.score(NATIVE, spec, dict(error, sdk_ids=["c", "d"]))
    assert "ranking_or_count" in broken["partial_query"]["invalid_vector"]["violations"]
    assert decisions.classify(base, broken) in decisions.BLOCK


def test_wrong_requests_remain_distinct_and_random_collection_is_ignored():
    from filter_diff.history.diagnosis import explain
    from filter_diff.history.local import projection

    spec = probe("retrieval", "runtime")

    def result(**kwargs):
        raw = record(spec, "dc")
        raw["parameters"][0].update(kwargs)
        return evaluate.score(NATIVE, spec, raw)

    a, b = result(limit=1), result(exact=False)
    assert a == result(limit=1)
    assert decisions.classify(a, b) == decisions.classify(b, a) == "changed_failure"
    raw = record(spec, "dc")
    raw["sdk_filters"] = deepcopy(raw["sdk_filters"])
    raw["sdk_filters"][0]["must"][0]["match"]["value"] = False
    row = {
        "target": NATIVE,
        "operation": "retrieval",
        "case": "runtime",
        "dataset": "behaviors",
        "trace": None,
        "changed": True,
        "decision": "regression",
        "head": projection(evaluate.score(NATIVE, spec, raw)),
    }
    assert explain(row, {})["first"] == "request"


def test_checkpoint_keeps_snapshot_when_request_malformed():
    from filter_diff.history.partial import flushed

    spec = probe("retrieval", "runtime")
    raw = deepcopy(record(spec, "dc"))
    raw["before"][0]["vector"][0] = 999
    raw["parameters"][0]["limit"] = 1
    raw.update(
        stage="vector",
        error_type="TimeoutError",
        error_message="timeout",
        sdk_completed=False,
        sdk_ids=[],
    )
    del raw["ids"], raw["scores"]
    bad = []
    findings = list(flushed(NATIVE, {"behaviors": {spec.key: raw}}, {}, bad))
    assert bad and "before_storage" in findings[0][1]["violations"]
