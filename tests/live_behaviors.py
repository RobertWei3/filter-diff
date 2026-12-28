"""Live assertion teardown and trusted Phase 4 regression evidence."""

import json
import runpy
import shlex
from pathlib import Path

from filter_diff.behaviors import operations
from filter_diff.cli import main
from filter_diff.services import Sandbox, docker


def test_assertion_failure_reclaims_server(tmp_path, monkeypatch):
    names = []
    start = Sandbox.start
    snapshot = operations.snapshot

    def capture(self):
        names.append(self.name)
        start(self)

    def fail(adapter):
        assert len(snapshot(adapter)) == 2
        raise AssertionError("forced after real write")

    monkeypatch.setattr(Sandbox, "start", capture)
    monkeypatch.setattr(operations, "snapshot", fail)
    args = [
        "behaviors",
        "--framework",
        "native",
        "--mode",
        "docker",
        "--suite",
        "storage",
    ]
    assert main([*args, "--out", str(tmp_path)]) == 2
    data = json.loads((tmp_path / "results.json").read_text())
    assert len(data["results"]) == 2
    assert all(r["error_message"] == "forced after real write" for r in data["results"])
    assert len(names) == 1
    assert not docker("ps", "-aq", "--filter", f"label=filter-diff.owner={names[0]}")


def test_trusted_review_and_replay(tmp_path):
    script = Path(__file__).resolve().parents[1] / "scripts/verify_review.py"
    repo = tmp_path / "fixture.git"
    runpy.run_path(str(script))["fixture"](repo)
    args = [
        "review",
        "--repo",
        str(repo),
        "--base",
        "initial",
        "--head",
        "false-pass",
        "--scope",
        "local",
        "--case",
        "eq-string",
        "--behaviors",
        "1",
    ]
    results = []
    for name in ("original", "repeat"):
        out = tmp_path / name
        assert main([*args, "--out", str(out)]) == 1
        data = json.loads((out / "results.json").read_text())
        assert not data["errors"]
        assert data["config"]["trusted"]["layers"]
        args = shlex.split(data["replay"])[1:]
        results.append(data["results"])
        broken = [
            r
            for r in data["results"]
            if r["dataset"] == "behaviors" and r["decision"] == "regression"
        ]
        assert {r["operation"] for r in broken} == {"consistency", "metamorphic"}
        for row in broken:
            assert (out / row["fixture"]).is_file()
            assert row["head"]["missing_ids"] == ["a"]
    assert results[0] == results[1]


def test_isolated_generated_failure_has_reduced_fixture(tmp_path):
    from filter_diff.cases import load_case_file, load_suite

    repo = tmp_path / "fixture.git"
    script = Path(__file__).resolve().parents[1] / "scripts/verify_review.py"
    runpy.run_path(str(script))["fixture"](repo)
    out = tmp_path / "evidence"
    assert (
        main(
            [
                "review",
                "--repo",
                str(repo),
                "--base",
                "initial",
                "--head",
                "ignore-filter",
                "--scope",
                "local",
                "--case",
                "eq-string",
                "--behaviors",
                "1",
                "--out",
                str(out),
            ]
        )
        == 1
    )
    data = json.loads((out / "results.json").read_text())
    (failure,) = [
        r
        for r in data["results"]
        if r["decision"] == "regression" and r["case"] == "seed-1"
    ]
    assert failure["head"]["extra_ids"] == ["d0", "d1", "d3"]
    reduced = load_case_file(out / failure["fixture"])
    promoted = load_suite("generated")["generated"]
    assert reduced.documents == promoted.documents
    assert reduced.cases[0].filter == promoted.cases[0].filter
    assert reduced.cases[0].expected_ids == set()
    assert data["reductions"]["head"]["native/qdrant/local"]["seed-1"]["minimal"]
