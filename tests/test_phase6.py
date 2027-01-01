import pytest

from filter_diff.history import experiments as ex


def test_replay_controls():
    assert not ex.matches_storage({}, {})
    assert not ex.matches_storage({"e": {"nested": {"k": 1}}}, {"e": {}})
    assert ex.matches_storage(
        {"a": {"tag": "x"}, "e": {"nested": {"k": 1}}}, {"a": {"tag": "x"}, "e": {}}
    )
    assert not ex.matches_storage(
        {"a": {"tag": "x"}, "e": {"nested": {"k": 1}}}, {"a": {"tag": "x"}}
    )


def test_build_units():
    stable = [[2046, 2044]] * 32
    degraded = [[]] * 32
    assert ex.alert(stable, stable) == "stable"
    assert ex.alert(stable, degraded) == "advisory"
    assert ex.alert(stable, degraded[:29]) == "insufficient"
    assert ex.alert(stable, degraded, confounded=True) == "confounded"
    for bad in ([2046, 2046], [2048], [-2], [True], [1], [10, 20], [4, 2, 0]):
        with pytest.raises(ValueError):
            ex.summary([bad])


def test_nonmonotone_and_gap():
    from filter_diff.compat.releases import boundaries

    result = boundaries(
        "qdrant-haystack", {"14.0.0": "failed", "14.0.2": "passed", "15.0.0": "failed"}
    )
    assert result["gaps"] == ["14.0.1", "15.0.1"]
    assert result["non_monotonic"]


def test_frozen_sample():
    from pathlib import Path

    from filter_diff.compat.evidence import decode, read
    from filter_diff.history.engine import manifest

    path = Path(__file__).parents[1] / "docs/repro/phase5-ann.json"
    result = ex.frozen(decode(read(path, manifest()[path.name])))
    assert (result["main_builds"], result["client_reads"]) == (160, 640)
    assert result["default"]["distribution"] == {"0.0": 7, "0.5": 23, "1.0": 2}
    assert result["default"]["short"] == 8
    assert result["restored"]["distribution"] == {"0.0": 17, "0.5": 31}
    assert result["acorn_misses"] == [43]


def test_bounded_cleanup(tmp_path, monkeypatch):
    import subprocess
    import sys
    from unittest.mock import Mock

    from scripts import phase6_ann

    name = "filter-diff-qdrant-" + "a" * 32
    (tmp_path / "owner.txt").write_text(name)
    calls = Mock()
    monkeypatch.setattr(phase6_ann.Sandbox, "close", lambda self: calls(self.name))
    monkeypatch.setattr(phase6_ann, "docker", lambda *args: "")
    with pytest.raises(subprocess.TimeoutExpired):
        phase6_ann.bounded(
            [sys.executable, "-c", "import time; time.sleep(3)"], tmp_path, 0.05
        )
    calls.assert_called_once_with(name)
