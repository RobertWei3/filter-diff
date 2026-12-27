"""Phase 1 acceptance checks that do not need servers."""

import json
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import ClassVar

import pytest

from filter_diff import cli, services
from filter_diff.adapters.base import Target
from filter_diff.adapters.haystack import DOCKER, EMBEDDED
from filter_diff.cases import CaseFileError, load_suite
from filter_diff.runner import run


def test_inventory_and_exact_contracts():
    catalog = load_suite("all")
    assert {name: len(d.cases) for name, d in catalog.items()} == {
        "core": 24,
        "nested": 7,
        "odd": 2,
        "filterable": 11,
    }
    expected = {c.id: c.expected_ids for d in catalog.values() for c in d.cases if c.expected_ids is not None}
    assert len(expected) == 23
    assert expected["in-empty-list"] == expected["draft-in-empty-list"] == set()
    assert expected["strong-and-operator"] == {"foo0"}
    assert expected["strong-not-operator"] == {d.id for d in catalog["filterable"].documents} - {"foo0"}
    inventory = (Path(__file__).parents[1] / "docs" / "CASE_INVENTORY.md").read_text()
    assert inventory.count("test_draft_") == 20
    for name, data in catalog.items():
        for case in data.cases:
            assert f"| `{case.id}` | [{name}]" in inventory


def test_single_case_selection_keeps_full_fixture():
    data = load_suite("all", case_id="nested-eq")["nested"]
    assert len(data.documents) == 5 and len(data.cases) == 1
    with pytest.raises(CaseFileError):
        load_suite("core", case_id="nested-eq")


def test_all_targets_have_defined_modes():
    assert len(EMBEDDED) == 3
    assert {cls.key.split("/")[-1] for cls in DOCKER} == services.SERVICES.keys()
    for cls in DOCKER:
        assert cls.mode == "docker"
    assert all("@sha256:" in spec.image for spec in services.SERVICES.values())


class Fake(Target):
    key = "fake"
    title = "Fake"
    closed = False
    limitations: ClassVar[dict[str, str]] = {"nested": "No nested support"}

    def setup(self, docs):
        self.docs = docs
        return {}

    def read_back(self):
        return {d.id: d.meta for d in self.docs}

    def translate(self, neutral_filter):
        return neutral_filter

    def query(self, native_filter):
        return ["search_3", "search_1_berlin"]

    def is_explicit_error(self, exc):
        return False

    def teardown(self):
        self.closed = True


def test_translation_failure_reports_agree(monkeypatch, tmp_path):
    class Broken(Fake):
        def translate(self, neutral_filter):
            raise ValueError("translation refused")

    monkeypatch.setattr(cli, "REFERENCE", Fake)
    monkeypatch.setattr(cli, "TARGETS", {"fake": Broken})
    assert cli.main(["run", "--suite", "kit", "--case", "nested-eq", "--check", "--out", str(tmp_path)]) == 1
    data = json.loads((tmp_path / "results.json").read_text())
    assert data["exit_code"] == 1
    assert data["results"][0]["targets"]["fake"]["stage"] == "translation"
    assert data["targets"][0]["capabilities"]["limitations"] == Fake.limitations
    assert data["checks"][0]["status"] == "failure"
    assert "0 passed, 1 failed, 0 incomplete. Exit code 1." in (tmp_path / "report.md").read_text()
    assert ET.parse(tmp_path / "junit.xml").find("testcase/failure").get("message").startswith("translation")


def test_cleanup_on_interrupted_query():
    class Stop(Fake):
        def query(self, native_filter):
            raise KeyboardInterrupt

    ref, target = Fake(), Stop()
    with pytest.raises(KeyboardInterrupt):
        run(load_suite("core")["core"], ref, [target])
    assert target.closed and ref.closed


def test_start_failure_and_scoped_cleanup(monkeypatch):
    calls = []

    def fake_docker(*args, **kwargs):
        calls.append(args)
        if args[0] == "run":
            raise TimeoutError
        if args[0] == "ps":
            return "owned-id"
        return ""

    monkeypatch.setattr(services, "docker", fake_docker)
    target = DOCKER[0]()
    with pytest.raises(TimeoutError), target.session():
        target._server()
    assert "127.0.0.1::5432" in calls[0]
    assert calls[1][-1].startswith("label=filter-diff.owner=filter-diff-pgvector-")
    assert calls[2] == ("rm", "--force", "--volumes", "owned-id")
