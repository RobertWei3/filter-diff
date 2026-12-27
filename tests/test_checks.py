"""Exercise the CLI without database dependencies."""

import json
import xml.etree.ElementTree as ET

import pytest

from filter_diff import cli
from filter_diff.adapters.base import Target
from filter_diff.cases import CaseFileError, load_case_file


class Store(Target):
    key = "test"
    title = "Test"
    packages = ()

    def setup(self, docs):
        self.docs = docs
        return {}

    def read_back(self):
        return {d.id: d.meta for d in self.docs}

    def translate(self, f):
        return f

    def query(self, f):
        return ["a"] if f["value"] == "x" else []

    def is_explicit_error(self, exc):
        return False


@pytest.fixture
def invoke(monkeypatch, tmp_path):
    path = tmp_path / "cases.yaml"
    path.write_text("""
documents:
  - {id: a, meta: {tag: x}}
cases:
  - id: positive
    filter: {field: tag, op: '==', value: x}
    expected_ids: [a]
  - id: negative
    filter: {field: tag, op: in, value: []}
    expected_ids: []
  - id: exploratory
    filter: {field: tag, op: '==', value: y}
""")
    monkeypatch.setattr(cli, "REFERENCE", Store)
    monkeypatch.setattr(cli, "TARGETS", {"test": Store})
    return lambda *opts: cli.main(["run", "--out", str(tmp_path), "--cases", str(path), *opts])


def test_check_ignores_exploratory_difference(invoke, tmp_path, monkeypatch):
    class ExtraMatch(Store):
        def query(self, f):
            return ["a"] if f["value"] == "y" else super().query(f)

    monkeypatch.setitem(cli.TARGETS, "test", ExtraMatch)
    assert invoke("--check") == 0
    data = json.loads((tmp_path / "results.json").read_text())
    assert data["results"][-1]["targets"]["test"]["verdict"] == "different"
    assert len(data["checks"]) == 2
    assert ET.parse(tmp_path / "junit.xml").getroot().get("tests") == "2"


def test_check_detects_wrong_ids_even_if_reference_agrees(invoke, tmp_path, monkeypatch):
    monkeypatch.setattr(Store, "query", lambda self, f: ["a"])
    assert invoke() == 0
    assert invoke("--check") == 1
    data = json.loads((tmp_path / "results.json").read_text())
    assert data["results"][1]["targets"]["test"]["verdict"] == "same"
    assert data["checks"][1]["status"] == "failure"
    assert "negative" in (tmp_path / "report.md").read_text()
    failure = ET.parse(tmp_path / "junit.xml").find("testcase/failure")
    assert "expected []" in failure.get("message")


@pytest.mark.parametrize("failure", ["setup", "write", "readback", "query"])
def test_incomplete_and_failed_checks(invoke, tmp_path, monkeypatch, failure):
    class Broken(Store):
        def setup(self, docs):
            if failure == "setup":
                raise RuntimeError("missing package")
            super().setup(docs)
            return {"a": "rejected"} if failure == "write" else {}

        def read_back(self):
            return {} if failure == "readback" else super().read_back()

        def query(self, f):
            raise RuntimeError("query failed")

    monkeypatch.setitem(cli.TARGETS, "test", Broken)
    assert invoke("--check") == (1 if failure == "query" else 2)
    suite = ET.parse(tmp_path / "junit.xml").getroot()
    assert suite.get("failures" if failure == "query" else "errors") == "2"


def test_no_assertions(invoke, tmp_path):
    path = tmp_path / "cases.yaml"
    path.write_text(path.read_text().replace("expected_ids:", "comment:"))
    assert invoke("--check") == 2


def test_reference_query_error_is_incomplete(invoke, monkeypatch):
    class BrokenReference(Store):
        def query(self, f):
            raise RuntimeError("reference unavailable")

    monkeypatch.setattr(cli, "REFERENCE", BrokenReference)
    assert invoke("--check") == 2


def test_incomplete_takes_precedence_over_failure(invoke, tmp_path, monkeypatch):
    class Unavailable(Store):
        key = "unavailable"

        def setup(self, docs):
            raise RuntimeError("service unavailable")

    monkeypatch.setattr(Store, "query", lambda self, f: [])
    monkeypatch.setitem(cli.TARGETS, "unavailable", Unavailable)
    assert invoke("--check") == 2
    suite = ET.parse(tmp_path / "junit.xml").getroot()
    assert suite.get("failures") == "1"
    assert suite.get("errors") == "2"


@pytest.mark.parametrize("ids", ["null", "a", "[b]", "[a, a]", "[true]"])
def test_invalid_expectation(invoke, tmp_path, ids):
    path = tmp_path / "cases.yaml"
    path.write_text(path.read_text().replace("expected_ids: [a]", f"expected_ids: {ids}"))
    with pytest.raises(CaseFileError, match="expected_ids"):
        load_case_file(path)
