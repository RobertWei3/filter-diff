"""Adversarial evidence checks independent of private bundles and SDKs."""
from copy import deepcopy

import pytest

from filter_diff.behaviors import evaluate, plan
from filter_diff.cases import load_suite
from filter_diff.compat.evidence import digest
from filter_diff.history import archive, engine, local, partial
from filter_diff.history.diagnosis import explain
from filter_diff.review import observations

TARGET = "native/qdrant/local"


def test_changed_score_blocks_even_without_advisories():
    runs = engine.bundled()
    a, b = "52264875763-base", "52264875763-head"
    for name, score in [(a, 5.0), (b, 999.0)]:
        runs[name]["meta"]["advisory"] = []
        cell = next(
            c
            for c in runs[name]["cells"]
            if c["key"] == [TARGET, "retrieval", "behaviors", "runtime"]
        )
        value = {
            "status": "failure",
            "operation": "vector",
            "violations": ["score"],
            "incorrect_scores": {"d": score},
        }
        cell.update(
            actual=local.projection(value),
            output=digest(value),
            fingerprint=digest(value),
        )
    report = engine.compare(runs, a, b, "source")
    assert report["exit_code"] == 1 and report["counts"]["changed_failure"] == 1


@pytest.mark.parametrize(
    "error", ["wrong_ids", "ranking_or_count", "score", "request_parameters"]
)
def test_exact_cause(error):
    value = {
        "status": "failure",
        "violations": ["exact_control"],
        "exact_control": {"violations": [error]},
    }
    row = {
        "target": TARGET,
        "operation": "retrieval",
        "dataset": "behaviors",
        "case": "approximate",
        "base": {"status": "pass"},
        "head": local.projection(value),
        "trace": None,
        "changed": True,
        "decision": "regression",
    }
    actual = explain(row, {})
    assert actual["category"] == (
        "request_mismatch" if error == "request_parameters" else "unknown"
    )
    assert error in actual["observation"]["exact_control"]["violations"]


def test_storage_records_and_interrupt():
    data = load_suite("core")
    ds = data["core"]
    points = {
        d.id: {
            "point_id": evaluate.expected_point_id(TARGET, d.id),
            "vector": [float(i + 1), 1.0, 0.0, 0.0],
            "payload": d.meta,
        }
        for i, d in enumerate(ds.documents)
    }
    points["a"]["vector"][0] = 9.0
    points["b"]["point_id"] = "other"
    frame = {
        "matrix": {"datasets": {"core": {"fixtures": {TARGET: {"points": points}}}}}
    }
    key = (TARGET, "storage", "core", "read-back")
    result = local.readback(frame, key, ds)
    assert "$vector" in result["changes"]["a"] and "$point_id" in result["changes"]["b"]
    assert list(
        partial.flushed(TARGET, {"core": {"points": points, "queries": {}}}, data)
    ) == [(key, result)]


def test_partial_behavior_retains_confirmed_storage(monkeypatch):
    spec = next(
        s
        for s in plan.probes(TARGET, plan.SUITES, 1, 64)
        if s.key == "retrieval/runtime"
    )
    monkeypatch.setattr(
        evaluate,
        "score",
        lambda *_: {
            "status": "error",
            "violations": ["before_storage", "exception"],
            "before": [{"path": ["b", "team"]}],
        },
    )
    [(key, value)] = partial.flushed(TARGET, {"behaviors": {spec.key: {}}}, {})
    assert key[-1] == "runtime" and value["violations"] == ["before_storage"]


def test_nested_negation():
    term = {"key": "tag", "match": {"value": "x"}}
    selector = {"must": [{"must": [term]}]}
    row = {
        "target": TARGET,
        "case": "and",
        "dataset": "core",
        "operation": "scan",
        "filter": {
            "op": "AND",
            "conditions": [{"field": "tag", "op": "==", "value": "x"}],
        },
        "expected_ids": ["a"],
        "framework_filter": selector,
        "sdk_filters": [selector],
        "sdk_filter": selector,
        "sdk_ids": ["a"],
        "sdk_metadata": {"a": {"tag": "x"}},
        "calls": 1,
        "sdk_completed": True,
        "ids": ["a"],
        "stage": "result",
        "missing_ids": [],
        "extra_ids": [],
        "violations": [],
        "status": "pass",
    }
    vectors = observations.inputs(load_suite("core")["core"])["vectors"]
    archive.validate_trace(row, vectors)
    altered = deepcopy(row)
    altered["sdk_filter"]["must"][0] = {"must_not": [term]}
    with pytest.raises(ValueError):
        archive.validate_trace(altered, vectors)


def test_reduction_rejects_wrong_witness():
    from filter_diff.history.experiments import verify_witness

    with pytest.raises(ValueError):
        verify_witness(
            "semantic",
            {"head": {"status": "failure", "stage": "query", "error_type": "Error"}},
            {"stage": "result"},
        )


@pytest.mark.parametrize(
    ("value", "bounds"), [(1, [1, True]), ("x", ["x", "x"]), (True, [1.0, 1.0])]
)
def test_ranges_are_numeric_not_bool_or_string(value, bounds):
    from filter_diff.behaviors import trace

    term = {"key": "n", "range": {"gte": bounds[0], "lte": bounds[1]}}
    with pytest.raises(ValueError):
        archive.check_selector(
            {"field": "n", "op": "==", "value": value}, {"must": [term]}, ""
        )
    assert trace.sdk(term) != ("n", "eq", value) or type(value) is bool


@pytest.mark.parametrize(
    "change",
    [{"top_k": 2.0}, {"page_size": 2.0}, {"query": [True, False, False, False]}],
)
def test_reject_weak_numeric_equivalence(change):
    from filter_diff.review import decisions

    data = {
        "query": [1.0, 0.0, 0.0, 0.0],
        "top_k": 2,
        "page_size": 2,
        "distance": "dot",
        "results": [],
    }
    with pytest.raises(ValueError):
        list(decisions.matrix_rows(data | change, {}))


@pytest.mark.parametrize(
    ("stage", "boundary"),
    [
        ("after", "after_readback"),
        ("public_before", "public_before"),
        ("public_after", "public_after"),
    ],
)
def test_postimage_explanation(stage, boundary):
    result = {
        "status": "failure",
        "violations": [stage + "_storage"],
        stage: [{"path": ["b", "tag"]}],
    }
    row = {
        "target": TARGET,
        "operation": "consistency",
        "dataset": "behaviors",
        "case": "update-partial",
        "trace": None,
        "head": local.projection(result),
        "decision": "regression",
        "changed": True,
    }
    assert explain(row, {})["first"] == boundary


def test_invalid_sibling_partial(tmp_path):
    from filter_diff.compat.evidence import encode

    ds = load_suite("core")["core"]
    record = {
        "stored": {d.id: dict(d.meta) for d in ds.documents},
        "queries": [],
        "rejected": {},
    }
    del record["stored"]["e"]["nested"]
    frame = {
        "identity": {"sha": "head"},
        "legacy": {},
        "matrix": {"results": [{}]},
        "interrupted": {"target": "haystack/chroma/local", "records": {"core": record}},
    }
    (tmp_path / "head-partial.json").write_bytes(encode(frame))
    (tmp_path / "results.json").write_bytes(
        encode({"base": "base", "head": "head", "config": {}, "exit_code": 2})
    )
    receipt = partial.salvage(tmp_path)
    assert receipt["invalid"] and receipt["confirmed"][0]["key"][1] == "storage"


def test_cross_run_readback_only_expands_for_failures():
    runs = engine.bundled()
    a, b = "52264875763-base", "52264875763-head"
    key = [TARGET, "storage", "core", "read-back"]
    intact = {"status": "pass", "changes": {}, "verified_readback": True}
    stored = {"key": key, "input": "core", "actual": intact, "output": digest(intact)}
    runs[a]["readbacks"] = [stored]
    assert len(engine.compare(runs, a, b, "source")["results"]) == 1316
    failure = {"status": "failure", "changes": {"a": {"$vector": "changed"}}}
    runs[b]["cells"].append(dict(stored, actual=failure, output=digest(failure)))
    assert engine.compare(runs, a, b, "source")["counts"]["regression"] == 1
    assert engine.compare(runs, b, a, "source")["counts"]["fixed"] == 1
    del runs[a]["readbacks"]
    assert engine.compare(runs, a, b, "source")["exit_code"] == 2


@pytest.mark.parametrize("corrupt_first", [True, False])
def test_bad_point_does_not_erase_another_point(corrupt_first):
    datasets = load_suite("core")
    a, b = ("a", "b") if corrupt_first else ("b", "a")
    points = {
        a: {},
        b: {
            "point_id": evaluate.expected_point_id(TARGET, b),
            "payload": {},
            "vector": [999.0, 1.0, 0.0, 0.0],
        },
    }
    invalid = []
    found = list(
        partial.flushed(TARGET, {"core": {"points": points}}, datasets, invalid)
    )
    assert invalid and "$vector" in found[0][1]["changes"][b]


@pytest.mark.parametrize(
    ("operation", "size", "count"), [("scan", 5, 2), ("vector", 2, 2), ("scan", 1, 2)]
)
def test_completed_call_coverage(operation, size, count):
    from filter_diff.review import decisions

    raw = {
        "sdk_completed": True,
        "sdk_ids": list(map(str, range(size))),
        "parameters": [{}] * count,
        "sdk_filters": [{}] * count,
    }
    with pytest.raises(ValueError):
        decisions.check_calls(operation, raw)
