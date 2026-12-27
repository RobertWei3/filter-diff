"""Mixin for Haystack test classes providing a clean document_store fixture."""

from __future__ import annotations

import pytest

from filter_diff.adapters.haystack import make_document, to_haystack
from filter_diff.cases import load_suite


def _contracts():
    for name, dataset in load_suite("all").items():
        for case in dataset.cases:
            if case.expected_ids is not None:
                yield pytest.param((name, dataset.documents, case), id=case.id)


class FilterConformanceTests:
    """Inherit before a store's own test class to reuse its fixtures and assertions."""

    # Upstream Haystack store fixtures typically use 768 dimensions.
    filter_diff_dimension = 768

    @pytest.fixture(params=list(_contracts()))
    def filter_diff_input(self, request, document_store):
        from haystack.utils.filters import document_matches_filter

        dataset, specs, case = request.param
        docs = [make_document(d, i, self.filter_diff_dimension) for i, d in enumerate(specs)]
        filters = to_haystack(case.filter)
        expected = [d for d in docs if d.id in case.expected_ids]
        assert {d.id for d in docs if document_matches_filter(filters, d)} == case.expected_ids
        # Fixture errors must not become successful empty-result assertions.
        document_store.write_documents(docs)
        stored_ids = sorted(d.id for d in document_store.filter_documents())
        assert stored_ids == sorted(d.id for d in docs), f"Incomplete {dataset} fixture"
        return filters, expected

    def test_filter_diff(self, document_store, filter_diff_input):
        filters, expected = filter_diff_input
        actual = document_store.filter_documents(filters=filters)
        assert sorted(d.id for d in actual) == sorted(d.id for d in expected)
        compare = getattr(self, "assert_documents_are_equal", None)
        if compare is not None:
            compare(actual, expected)
