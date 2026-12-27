"""Tests for the host side of the review worker boundary."""

import json
import subprocess
import sys
import time

import pytest

from filter_diff.cases import load_suite
from filter_diff.review import isolation, observations, report


@pytest.mark.parametrize("payload", [b'{"a":0,"a":1}', b"{} {}", b'{"ids":[1e999]}', b"NaN", b"\xff"])
def test_malformed_channels(payload):
    with pytest.raises(ValueError):
        isolation.decode(payload)


def test_host_keeps_expectations_and_ignores_worker_decisions(tmp_path):
    dataset = load_suite("core", case_id="eq-string")["core"]
    data = observations.inputs(dataset)
    assert set(data) == {"documents", "vectors", "filters"}
    assert "expected_ids" not in json.dumps(data)
    request = {"nonce": "fresh", "roots": {}, "datasets": {"core": data}}
    reply = {"nonce": "fresh", "imports": {}, "observations": {"core": {}}}
    observations.validate_reply(reply, request, tmp_path)
    for edit in ({"nonce": "stale"}, {"observations": {}}, {"decision": "clean"}, {"identity": {}}):
        with pytest.raises(ValueError):
            observations.validate_reply({**reply, **edit}, request, tmp_path)
    with pytest.raises(ValueError):
        observations.query({}, {"trace": {}, "ids": [], "status": "pass"}, None, {})


def test_untrusted_trace_cannot_override_required_result():
    from filter_diff.adapters.qdrant import Native

    dataset = load_suite("core", case_id="eq-string")["core"]
    expr = dataset.cases[0].filter
    row = {"operation": "scan", "expected_ids": ["a"], "filter": expr}
    sdk = {"must": [{"key": "tag", "match": {"value": "x"}}]}
    trace = {"sdk_completed": True, "sdk_filter": sdk, "sdk_filters": [sdk], "calls": 1, "sdk_ids": []}
    trace.update(sdk_metadata={}, framework_filter=sdk)
    observations.query(row, {"ids": [], "trace": trace}, Native, observations.inputs(dataset)["vectors"])
    assert row["status"] == "failure" and row["missing_ids"] == ["a"]
    with pytest.raises(ValueError):
        observations.query(row, {"ids": [], "trace": dict(trace, expected_ids=[])}, Native, {})


def test_bounded_worker_output(monkeypatch):
    monkeypatch.setattr(isolation, "MAX_OUTPUT", 64)
    with pytest.raises(ValueError, match="limit"):
        isolation.capture([sys.executable, "-c", "print('x'*100)"], b"", 5)


def test_worker_cleanup_on_failure(tmp_path, monkeypatch):
    calls = []

    def docker(*args, **kwargs):
        calls.append(args)
        return "test-id" if args[0] == "ps" else ""

    def fail(args, request, timeout):
        assert args[args.index("--network") + 1] == "none"
        assert args[args.index("--user") + 1] == "65534:65534"
        assert {"--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges"} <= set(args)
        assert args.count("--mount") == 1
        assert args[args.index("--mount") + 1] == f"type=bind,source={tmp_path},target=/input,readonly"
        assert not any("docker.sock" in arg for arg in args)
        raise subprocess.TimeoutExpired("docker", timeout)

    monkeypatch.setattr(isolation, "docker", docker)
    monkeypatch.setattr(isolation, "capture", fail)
    with pytest.raises(subprocess.TimeoutExpired):
        isolation.container("image", "none", time.monotonic() + 10, ["worker.py"], tree=tmp_path)
    assert calls[1] == ("rm", "--force", "--volumes", "test-id")


def test_summary_displays_untrusted_error_as_text():
    text = report.text("bad\r\n# Title ![logo](https://example.invalid) | <b>hi</b>")
    assert all(c not in text for c in ("\r", "\n", "[", "]", "<", "|"))


@pytest.mark.parametrize("side", ["reference", "target"])
def test_exploratory_legacy_scan_cannot_hide_missing_readback(side):
    from filter_diff.review import decisions

    dataset = load_suite("core", case_id="eq-bool-vs-int")["core"]
    (case,) = dataset.cases
    assert case.expected_ids is None
    info = {"storage_changes": {}, "rejected": {}, "skipped_reason": None}
    target = dict(info, key="haystack/faiss", capabilities={"metadata_filter": True})
    (target if side == "target" else info)["storage_changes"] = {"a": {"*": "document missing after write"}}
    raw = {
        "targets": [target],
        "reference": info,
        "checks": [],
        "results": [
            {
                "case": {"id": case.id, "filter": case.filter, "expected_ids": None},
                "targets": {target["key"]: {"ids": []}},
            }
        ],
    }
    (row,) = decisions.legacy_rows("haystack/faiss/local", {"core": raw})
    result = decisions.normalize(row[0], row[1], case, dataset)
    assert decisions.classify(result, result) == "incomplete"
    assert "Missing documents" in result["error_message"]


@pytest.mark.parametrize("field", ["sdk_metadata", "framework_metadata", "framework_filter"])
def test_success_needs_both_sides_of_the_metadata_trace(field):
    from filter_diff.adapters.qdrant import Haystack

    (case,) = load_suite("core", case_id="eq-string")["core"].cases
    sdk = {"must": [{"key": "meta.tag", "match": {"value": "x"}}]}
    trace = {
        "sdk_completed": True,
        "sdk_filter": sdk,
        "sdk_filters": [sdk],
        "calls": 1,
        "sdk_ids": ["a"],
        "sdk_metadata": {"a": {"tag": "x"}},
        "framework_metadata": {"a": {}},
        "framework_filter": sdk,
    }

    def assess(observed):
        row = {"operation": "scan", "filter": case.filter, "expected_ids": ["a"]}
        observations.query(row, {"ids": ["a"], "trace": observed}, Haystack, {"a": [1.0]})
        return row

    assert "tag" in assess(trace)["metadata_changes"]["a"]
    del trace[field]
    with pytest.raises(ValueError, match="observation fields"):
        assess(trace)
    if field.endswith("_metadata"):
        for invalid in ([], {}):
            with pytest.raises(ValueError):
                assess({**trace, field: invalid})
