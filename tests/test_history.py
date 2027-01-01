from copy import deepcopy

import pytest


def test_trace_rescore():
    from filter_diff.cases import load_suite
    from filter_diff.history.archive import validate_trace
    from filter_diff.review.observations import inputs

    v = inputs(load_suite("core")["core"])["vectors"]
    expr = {"must": [{"key": "tag", "match": {"value": "x"}}]}
    row = {
        "target": "native/qdrant/local",
        "operation": "scan",
        "case": "eq-string",
        "dataset": "core",
        "filter": {"field": "tag", "op": "==", "value": "x"},
        "expected_ids": ["a"],
        "framework_filter": expr,
        "sdk_filters": [expr],
        "sdk_filter": expr,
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
    validate_trace(row, v)
    altered = deepcopy(row)
    altered["sdk_filter"]["must"][0]["match"]["value"] = "other"
    with pytest.raises(ValueError):
        validate_trace(altered, v)
    for delta in (
        {"calls": True},
        {"calls": 2},
        {"sdk_filters": []},
        {"sdk_ids": []},
        {"sdk_completed": 1},
        {"sdk_filter": {}},
        {"sdk_filter": {}, "sdk_filters": [{}]},
    ):
        with pytest.raises((ValueError, KeyError)):
            validate_trace(dict(row, **delta), v)
