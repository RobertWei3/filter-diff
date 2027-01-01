"""Offline coverage for opt-in Phase 7 experiments."""

import sys
from pathlib import Path

import pytest

from filter_diff.compat.evidence import decode, encode
from filter_diff.compat.releases import boundaries


@pytest.fixture
def search(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "scripts"))
    import phase7_search

    return phase7_search


def test_seed_replay_and_oracle(search):
    seen = set()
    for seed in range(1, 65):
        item = search.plan(seed)
        assert encode(item) == encode(search.plan(seed))
        expected = item["expected"]
        assert expected["control"] == sorted(item["docs"])
        assert expected["base"] == expected["reverse"] == expected["duplicate"]
        seen.add(bool(expected["base"]))
    assert seen == {False, True}
    docs = {"a": {"team": "x", "author": {"team": "y"}}}
    assert search.oracle(docs, {"field": "author.team", "op": "==", "value": "x"}) == []
    assert search.oracle(docs, {"field": "team", "op": "in", "value": []}) == []


def test_retry_and_conflicting_checkpoint(search, tmp_path, monkeypatch):
    monkeypatch.setattr(search, "SEEDS", [1])

    def trial(fw, item):
        if fw == "haystack" and not healthy:
            raise KeyboardInterrupt
        return {
            "rows": {k: {"status": "pass"} for k in item["expected"]},
            "relations": {"reverse": True, "duplicate": True},
        }

    monkeypatch.setattr(search, "trial", trial)
    healthy = False
    with pytest.raises(KeyboardInterrupt):
        search.search(tmp_path)
    first = tmp_path / "1-native.json"
    original = first.read_bytes()
    summary = tmp_path / "results.json"
    assert not summary.exists()
    healthy = True
    assert search.search(tmp_path) == search.search(tmp_path) == 0
    assert first.read_bytes() == original
    assert decode(summary.read_bytes())["counts"]["attempted"] == 8
    first.write_bytes(b'{"conflicting":true}')
    with pytest.raises(ValueError, match="Conflicting"):
        search.search(tmp_path)


@pytest.mark.parametrize(
    "change",
    ["status", "selector", "limit", "sdk", "ownership", "score", "server", "operation"],
)
def test_native_evidence_recomputed(search, change):
    pytest.importorskip("qdrant_client")
    from phase7_probes import qdrant, validate_or

    data = qdrant("native")
    assert validate_or(data, "native", "local") == {
        "scan": "failed",
        "vector": "failed",
    }
    row = data["queries"]["vector/empty-or"]
    if change == "status":
        row["status"] = "pass"
    elif change == "selector":
        row["sdk_filters"] = [{"must": []}]
    elif change == "limit":
        row["parameters"][0]["limit"] = 2.0
    elif change == "sdk":
        row["sdk_ids"] = []
    elif change == "ownership":
        row["parameters"][0]["collection"] = "other"
    elif change == "score":
        row["scores"] = [True]
    elif change == "operation":
        row["operation"] = "scan"
    else:
        data["server"] = "1.20.0"
    with pytest.raises(ValueError):
        validate_or(data, "native", "local")


@pytest.mark.parametrize("first,other", [("passed", "failed"), ("failed", "passed")])
def test_reversals_across_gap(first, other):
    series = boundaries(
        "qdrant-haystack", {"14.0.0": first, "14.0.2": other, "15.0.1": first}
    )
    assert series["non_monotonic"]
    assert series["gaps"] == ["14.0.1", "15.0.0"]


def test_missing_installations_are_gaps(search, monkeypatch, tmp_path):
    import phase7_versions

    output = tmp_path / "out"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "probe",
            "--envs",
            str(tmp_path),
            "--versions",
            str(tmp_path),
            "--out",
            str(output),
        ],
    )
    assert phase7_versions.main() == 2
    result = decode((output / "results.json").read_bytes())
    assert len(result["errors"]) == 5
    for axis in result["native"].values():
        assert axis["gaps"] == ["1.20.0", "1.20.1", "1.21.0"]
        assert axis["observations"] == {}


@pytest.mark.parametrize("fault", ["translation", "conversion", "page"])
def test_injected_boundary(search, fault):
    pytest.importorskip("qdrant_client")
    result = search.injected(search.plan(1)["docs"], search.CONTROL, fault)
    assert result["clean"]["status"] == "pass"
    assert search.boundary(result) == fault
