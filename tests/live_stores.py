"""Opt-in real-store verification, independent of the CLI runner."""

import os

import pytest

from filter_diff.adapters.haystack import EMBEDDING_DIM, REFERENCE, TARGETS
from filter_diff.pytest import FilterConformanceTests
from filter_diff.services import handle_termination


@pytest.fixture(scope="module")
def target():
    key = os.environ.get("FILTER_DIFF_TEST_TARGET", REFERENCE.key)
    instance = {**TARGETS, REFERENCE.key: REFERENCE}[key]()
    with handle_termination(), instance.session():
        yield instance


@pytest.fixture
def document_store(target):
    try:
        target.store = target._make_store()
        yield target.store
    finally:
        target.teardown()


class TestLiveStore(FilterConformanceTests):
    filter_diff_dimension = EMBEDDING_DIM
