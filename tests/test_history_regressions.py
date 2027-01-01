"""Adversarial evidence checks independent of private bundles and SDKs."""
import pytest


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
