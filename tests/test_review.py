"""Review policy, provenance and artifact regression tests."""

import json
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest
import yaml

from filter_diff.cases import load_suite
from filter_diff.cli import main
from filter_diff.review import decisions, isolation, plan, report


@pytest.mark.parametrize(
    ("paths", "targets"),
    [
        (["README.md", "docs/guide.md"], set()),
        (["integrations/faiss/src/f.py"], {"haystack/faiss/local"}),
        (["integrations/pgvector/pyproject.toml"], {plan.SMOKE, "haystack/pgvector/docker"}),
        (["integrations/qdrant/tests/test_filters.py"], {"haystack/qdrant/local", "haystack/qdrant/docker"}),
        (
            ["libs/partners/qdrant/langchain_qdrant/qdrant.py"],
            {"langchain/qdrant/local", "langchain/qdrant/docker"},
        ),
        (["qdrant_client/foo.py"], plan.MATRIX),
        (["src/filter_diff/portability.py"], plan.ALL),
        (["docs/guide.md", "cases/core.yaml"], plan.ALL),
        (["integrations/unknown/file.py"], plan.ALL),
        (["requirements.txt"], plan.ALL),
    ],
)
def test_selection(paths, targets):
    assert set(plan.plan(paths, "auto")["targets"]) == targets


def test_policy_selection():
    assert plan.plan(["cases/core.yaml"], "auto")["review"]
    assert plan.plan(["tests/removed.py"], "auto")["review"]
    assert plan.plan([plan.POLICY], "auto")["review"]
    assert plan.plan(["pyproject.toml"], "auto")["review"]
    assert set(plan.plan([], "full")["targets"]) == plan.ALL
    assert set(plan.plan(["x"], "local")["targets"]) == {k for k in plan.ALL if k.endswith("/local")}


PASS = {"status": "pass", "ids": ["a"]}
FAIL = {"status": "failure", "missing_ids": ["a"], "ids": []}
WORSE = {"status": "failure", "extra_ids": ["b", "c", "d", "e"], "ids": list("abcde")}
ERROR = {"status": "error"}
OBSERVED = {"status": "observed", "ids": ["c"]}


@pytest.mark.parametrize(
    ("old", "new", "expected", "code"),
    [
        (PASS, PASS, "unchanged", 0),
        (FAIL, FAIL, "pre_existing", 0),
        (FAIL, PASS, "fixed", 0),
        (FAIL, WORSE, "worsened", 1),
        (PASS, FAIL, "regression", 1),
        (PASS, {"status": "inapplicable"}, "capability_lost", 1),
        (ERROR, PASS, "incomplete", 2),
        (ERROR, ERROR, "incomplete", 2),
        (FAIL, ERROR, "incomplete", 2),
        (OBSERVED, dict(OBSERVED, ids=[]), "review", 3),
    ],
)
def test_outcomes(old, new, expected, code):
    decision = decisions.classify(old, new)
    assert decision == expected
    data = {"results": [{"decision": decision}], "review": [], "errors": []}
    report.summarize(data)
    assert data["exit_code"] == code


def test_exceptions_are_scoped_and_expire():
    key = (plan.SMOKE, "scan", "core", "eq-string")
    rule = dict(
        zip(decisions.KEY, key),
        fingerprint=decisions.fingerprint(FAIL),
        owner="alice",
        reason="tracked",
        review_by="2027-01-01",
    )
    rules = decisions.exceptions(yaml.safe_dump([rule]))

    def result(old, new, today):
        return next(decisions.compare({key: old}, {key: new}, rules, today))["decision"]

    assert result(PASS, FAIL, "2026-01-01") == "excepted"
    assert result(PASS, FAIL, "2027-01-02") == "regression"
    assert result(FAIL, FAIL, "2027-01-02") == "review"
    assert result(PASS, WORSE, "2026-01-01") == "regression"
    assert result(WORSE, FAIL, "2026-01-01") == "changed_failure"
    with pytest.raises(ValueError):
        decisions.exceptions(yaml.safe_dump([dict(rule, owner="")]))


def test_required_evidence_and_independent_assessment():
    datasets = load_suite("core", case_id="eq-string")
    dataset = datasets["core"]
    (case,) = dataset.cases
    row = dict(PASS, expected_ids=["a"], filter=case.filter, target=plan.SMOKE, operation="scan")

    def normalize(**kw):
        return decisions.normalize(dict(row, **kw), {}, case, dataset)

    assert normalize(ids=[])["status"] == "failure"
    assert normalize(first_divergence="query") == normalize()
    assert normalize(error_type="ImportError")["status"] == "error"
    with pytest.raises(ValueError, match="expectations"):
        normalize(expected_ids=[])
    with pytest.raises(ValueError, match="actual IDs"):
        normalize(ids=None)
    config = {"targets": [plan.SMOKE]}
    raw = {"identity": dict(config, sha="old"), "legacy": {}}
    with pytest.raises(ValueError, match="Stale"):
        decisions.validate(raw, config, datasets, "new")
    with pytest.raises(ValueError, match="Missing cells"):
        decisions.validate(raw, config, datasets, "old")


def test_incomplete_report(tmp_path):
    out = tmp_path / "results"
    assert main(["review", "--base", "missing", "--repo", str(tmp_path), "--out", str(out)]) == 2
    data = json.loads((out / "results.json").read_text())
    assert data["errors"] and data["decision"] == "incomplete"
    assert "incomplete" in (out / "report.md").read_text()
    assert ET.parse(out / "junit.xml").getroot().get("errors") == "1"
    assert main(["review", "--base", "HEAD", "--out", str(out)]) == 2
    assert data == json.loads((out / "results.json").read_text())


def test_timeout_stops_child(tmp_path, monkeypatch):
    worker = tmp_path / "worker.py"
    worker.write_text("import time\ntime.sleep(30)")
    monkeypatch.chdir(tmp_path)
    with pytest.raises(subprocess.TimeoutExpired):
        isolation.capture([sys.executable, str(worker)], b"", 1)


def test_weaviate_ephemeral_error_fields_are_not_changes():
    dataset = load_suite("core", case_id="eq-bool-vs-int")["core"]
    (case,) = dataset.cases

    def outcome(identifier, message):
        row = {
            "target": "haystack/weaviate/docker",
            "status": "observed",
            "expected_ids": None,
            "error_type": "DocumentStoreError",
            "error_message": f"search fd{identifier * 32}_AbcX12: {message}",
            "filter": case.filter,
        }
        info = {"image": decisions.SERVICES["weaviate"].image, "server_version": "1.41.3"}
        return decisions.normalize(row, info, case, dataset)

    assert outcome("a", "int") == outcome("d", "int")
    assert outcome("a", "int") != outcome("a", "bool")


def test_stale_catalog_and_failed_job_precedence():
    data = {
        "top_k": decisions.TOP_K,
        "query": decisions.QUERY,
        "page_size": decisions.PAGE,
        "distance": "dot",
        "datasets": {"core": {"case_sha256": "stale"}},
        "results": [{"target": plan.SMOKE, "dataset": "core"}],
    }
    with pytest.raises(ValueError, match="Incompatible case"):
        list(decisions.matrix_rows(data, {"cases": {"core": "current"}}))
    result = {"results": [{"decision": "regression"}], "errors": ["head timed out"], "review": []}
    report.summarize(result)
    assert result["exit_code"] == 2


def test_job_summary_always_runs_read_only():
    from pathlib import Path

    source = Path(__file__).resolve().parents[1] / ".github/workflows/review.yml"
    workflow = yaml.load(source.read_text(), Loader=yaml.BaseLoader)
    assert workflow["permissions"] == {"contents": "read"}
    assert "pull_request_target" not in workflow["on"]
    assert set(workflow["on"]) == {"pull_request", "workflow_call"}
    matrix = yaml.load(source.with_name("matrix.yml").read_text(), Loader=yaml.BaseLoader)
    assert set(matrix["on"]) == {"schedule", "workflow_dispatch"}
    assert matrix["jobs"]["matrix"]["uses"] == "./.github/workflows/review.yml"
    assert workflow["jobs"]["summary"]["if"] == "always()"
    assert workflow["concurrency"]["cancel-in-progress"] == "true"
    steps = workflow["jobs"]["compare"]["steps"]
    for step in steps:
        if step.get("uses", "").startswith("actions/checkout"):
            assert step["with"]["persist-credentials"] == "false"


@pytest.mark.parametrize(
    "error_type", ["ConnectError", "ResponseHandlingException", "ConnectionError", "ReadTimeout"]
)
def test_connection_failures_are_incomplete_on_both_sides(error_type):
    dataset = load_suite("core", case_id="eq-string")["core"]
    (case,) = dataset.cases
    row = {
        "target": "haystack/faiss/local",
        "status": "failure",
        "error_type": error_type,
        "filter": case.filter,
        "expected_ids": ["a"],
    }
    outcome = decisions.normalize(row, {}, case, dataset)
    assert decisions.classify(outcome, outcome) == "incomplete"


def test_missing_required_capability_on_baseline_never_passes():
    unavailable = {"status": "inapplicable"}
    for target, op, decision in [
        (plan.SMOKE, "scan", "incomplete"),
        (plan.SMOKE, "vector", "incomplete"),
        ("langchain/qdrant/local", "scan", "inapplicable"),
    ]:
        key = (target, op, "core", "eq-string")
        values = {key: unavailable}
        (row,) = decisions.compare(values, values, {}, "2026-12-27")
        assert row["decision"] == decision
        (row,) = decisions.compare({key: PASS}, values, {}, "2026-12-27")
        assert row["decision"] == "capability_lost"


def test_contradictory_capability_is_invalid():
    raw = {
        "top_k": decisions.TOP_K,
        "query": decisions.QUERY,
        "page_size": decisions.PAGE,
        "distance": "dot",
        "datasets": {"core": {"case_sha256": "abc", "fixtures": {plan.SMOKE: {}}}},
        "targets": {plan.SMOKE: {"capabilities": {"scan": True}}},
        "results": [{"target": plan.SMOKE, "operation": "scan", "dataset": "core", "status": "inapplicable"}],
    }
    with pytest.raises(ValueError, match="Inconsistent capability"):
        list(decisions.matrix_rows(raw, {"cases": {"core": "abc"}}))


@pytest.mark.parametrize("option", ["--head-site", "--case-revision", "--case"])
def test_empty_diff_still_validates_inputs(tmp_path, monkeypatch, option):
    monkeypatch.setattr(plan, "resolve", lambda repo, ref: "abc")
    monkeypatch.setattr(plan, "changed", lambda *args: [])
    assert main(["review", "--base", "HEAD", "--out", str(tmp_path), option, "nonexistent"]) == 2
    data = json.loads((tmp_path / "results.json").read_text())
    assert data["errors"]
    if option == "--head-site":
        assert set(data["targets"]) == plan.ALL
        assert data["review"]


def test_worker_timeout_removes_surviving_children(tmp_path, monkeypatch):
    import os
    import time

    if os.name != "posix":
        pytest.skip("POSIX process group test")
    worker = tmp_path / "worker.py"
    worker.write_text(
        "import subprocess,sys,time\n"
        "subprocess.Popen([sys.executable,'-c',\"import time; time.sleep(1.4); open('leak','w').close()\"])\n"
        "time.sleep(20)"
    )
    monkeypatch.chdir(tmp_path)
    with pytest.raises(subprocess.TimeoutExpired):
        isolation.capture([sys.executable, str(worker)], b"", 1)
    time.sleep(1)
    assert not (tmp_path / "leak").exists()
