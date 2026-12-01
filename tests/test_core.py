"""Fast unit tests that need no vector store."""

from pathlib import Path

import pytest

from filter_diff.adapters.haystack import to_haystack
from filter_diff.cases import CaseFileError, load_case_file, validate_filter
from filter_diff.compare import classify, meta_changes
from filter_diff.model import Outcome, Verdict
from filter_diff.report import filter_fields

CORE = Path(__file__).resolve().parents[1] / "cases" / "core.yaml"


def ok(*ids):
    return Outcome(ids=frozenset(ids))


def err(explicit):
    return Outcome(error_type="X", error_message="", explicit_error=explicit)


@pytest.mark.parametrize(
    ("ref", "tgt", "expected"),
    [
        (ok("a"), ok("a"), Verdict.SAME),
        (ok("a"), ok("a", "b"), Verdict.DIFFERENT),
        (ok(), ok(), Verdict.SAME),
        (ok("a"), err(True), Verdict.EXPLICIT_ERROR),
        (ok("a"), err(False), Verdict.UNEXPECTED_ERROR),
        (err(True), err(True), Verdict.SAME),
        (err(True), err(False), Verdict.UNEXPECTED_ERROR),
        (err(True), ok("a"), Verdict.ANSWERS_WHEN_REF_REFUSES),
    ],
)
def test_classify(ref, tgt, expected):
    assert classify(ref, tgt) is expected


def test_to_haystack_nested_logic():
    neutral = {"op": "NOT", "conditions": [{"field": "n", "op": ">", "value": 1}]}
    assert to_haystack(neutral) == {
        "operator": "NOT",
        "conditions": [{"field": "meta.n", "operator": ">", "value": 1}],
    }


def test_meta_changes_is_type_strict():
    assert meta_changes({"n": 2.0, "f": True}, {"n": 2.0, "f": True}) == {}
    changes = meta_changes({"n": 2.0, "f": True, "x": None}, {"n": 2, "f": 1})
    assert set(changes) == {"n", "f", "x"}


def test_filter_fields():
    f = {"op": "OR", "conditions": [{"field": "nested.k", "op": "==", "value": 1}, {"op": "AND", "conditions": []}]}
    assert filter_fields(f) == {"nested"}


def test_validate_rejects_unknown_op():
    with pytest.raises(CaseFileError):
        validate_filter({"field": "a", "op": "~=", "value": 1}, "case")


def test_core_case_file_loads():
    cf = load_case_file(CORE)
    assert len(cf.cases) >= 20
    assert {d.id for d in cf.documents} == {"a", "b", "c", "d", "e"}
