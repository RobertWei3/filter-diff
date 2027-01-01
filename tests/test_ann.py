"""Regression controls for the standalone ANN diagnostics and their public sample."""

import json
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

from filter_diff.compat.evidence import decode
from filter_diff.compat.report import UNSAFE
from filter_diff.services import QDRANT

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def ann(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import verify_ann

    return verify_ann


@pytest.mark.parametrize("field", ["active", "metadata.active"])
def test_ann_replay_uses_the_writer_payload_path(ann, field, monkeypatch):
    row = {"name": "test", "field": field, "queries": {}}

    def capture(port, method, path, body):
        assert body["filter"] == {"must": [{"key": field, "match": {"value": True}}]}
        return {"points": [{"id": next(iter(ann.IDS)), "score": 1.0}]}

    monkeypatch.setattr(ann, "request", capture)
    ann.query(1234, row, "ann")
    assert row["queries"]["ann"]["recall"] == 0
    assert row["queries"]["ann"]["shortfall"] == 1


def test_ann_client_comparison_rejects_different_results_on_same_index(
    ann, monkeypatch
):
    verify = ann.verify_clients
    name = "fd_" + "1" * 32
    hits = [[960, 961.0]]
    row = {
        "name": name,
        "field": "metadata.active",
        "queries": {key: {"hits": hits} for key in ("ann", "repeat", "after")},
    }

    def run(args, **kwargs):
        assert json.loads(kwargs["input"]) == {name: "metadata.active"}
        result = {
            "sdk": args[0],
            "langchain": "1.1.0",
            "results": {
                name: {"native": hits, "langchain": [] if args[0] == "1.21.0" else hits}
            },
        }
        return SimpleNamespace(returncode=0, stdout=json.dumps(result))

    monkeypatch.setattr(ann, "subprocess", SimpleNamespace(run=run))
    monkeypatch.setattr(ann, "query", lambda *args: None)
    with pytest.raises(ValueError, match="SDK disagreement: 1.21.0"):
        verify(1234, [row], ["1.20.0", "1.21.0"])
    with pytest.raises(ValueError, match="reused collection"):
        verify(1234, [row, row], ["1.20.0", "1.21.0"])


@pytest.fixture
def ann_paths(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import verify_ann_paths

    return verify_ann_paths


def test_ann_snapshot_rejects_duplicate_ids_at_full_count(ann_paths, monkeypatch):
    fetch = ann_paths.point_digest
    ids = list(ann_paths.IDS)
    points = [{"id": key} for key in ids]
    points[-1] = points[0]
    page = {"points": points, "next_page_offset": None}
    monkeypatch.setattr(ann_paths, "request", lambda *args: page)
    with pytest.raises(ValueError, match="point snapshot"):
        fetch(1234, "/test")


def test_ann_rebuild_rejects_drift_before_first_patch(ann_paths, monkeypatch):
    reindex = ann_paths.reindex
    monkeypatch.setattr(ann_paths, "point_digest", lambda *args: "new")
    monkeypatch.setattr(
        ann_paths, "optimized", lambda *args: pytest.fail("started rebuild")
    )
    row = {
        "name": "test",
        "index": {"config": {"hnsw_config": {"m": 16}}},
        "points": "scored",
    }
    with pytest.raises(ValueError, match="before reindexing"):
        reindex(1234, row, 1)


@pytest.mark.parametrize(
    "wrong", ["m", "ef_construct", "indexing_threshold", "default_segment_number"]
)
def test_ann_writer_rejects_wrong_index_settings(ann_paths, monkeypatch, wrong):
    trial = ann_paths.trial
    graph = {"m": 16, "ef_construct": 100, "full_scan_threshold": 10}
    optimizer = {"indexing_threshold": 1, "default_segment_number": 1}
    (graph if wrong in graph else optimizer)[wrong] += 1
    info = {
        "status": "green",
        "indexed_vectors_count": 2048,
        "points_count": 2048,
        "payload_schema": {},
        "config": {"hnsw_config": graph, "optimizer_config": optimizer},
    }
    monkeypatch.setattr(
        ann_paths, "capture", lambda *args: ({"collection": "test"}, {}, 64)
    )
    monkeypatch.setattr(ann_paths, "request", lambda *args: info)
    monkeypatch.setattr(
        ann_paths,
        "query",
        lambda *args, **kw: pytest.fail("queried wrong index"),
    )
    with pytest.raises(ValueError, match="Unexpected index"):
        trial(SimpleNamespace(ports={6333: 1234}), "langchain/default")


def test_invalid_ann_types_are_not_valid_scores_or_ids(ann):
    for hits in ([[False, 1.0]], [[0, True]], [[0.0, 1.0]]):
        with pytest.raises(ValueError, match="Bad IDs"):
            ann.measure(hits, 2, True)


def test_ann_rebuild_requires_optimization_progress(ann_paths, monkeypatch):
    config = {"hnsw_config": {"m": 16}}
    row = {"name": "test", "points": "fixed", "index": {"config": config}}
    info = {
        "status": "green",
        "indexed_vectors_count": 2048,
        "config": {"hnsw_config": {"m": 32}},
    }
    clock = iter((0, 21))
    monkeypatch.setattr(
        ann_paths, "time", SimpleNamespace(monotonic=lambda: next(clock))
    )
    monkeypatch.setattr(ann_paths, "point_digest", lambda *args: "fixed")
    monkeypatch.setattr(ann_paths, "optimized", lambda *args: 2048)
    monkeypatch.setattr(
        ann_paths,
        "request",
        lambda port, method, *args: True if method == "PATCH" else info,
    )
    with pytest.raises(TimeoutError, match="complete index rebuild"):
        ann_paths.reindex(1234, row, 1)


def test_distributed_ann_sample_reproduces_the_report():
    """Check this fixed sample only. Fresh builds may produce different rankings."""
    data = (ROOT / "docs/repro/phase5-ann.json").read_bytes()
    assert not UNSAFE.search(data)
    sample = decode(data)
    assert sample["image"] == QDRANT.image
    runs = sample["runs"]
    assert [r["seed"] for r in runs] == [41, 42, 43, 44, 45]
    expected = {
        "langchain/default": (7, 23, 2, 8),
        "langchain/single": (12, 20, 0, 14),
        "native/default": (15, 15, 2, 15),
        "native/batched": (11, 19, 2, 13),
        "langchain/spread": (0, 0, 32, 0),
    }

    def matches(ids):
        assert len(ids) <= 2 and ids == sorted(set(ids), reverse=True)
        assert all(type(i) is int and 0 <= i < 2048 and i % 2 == 0 for i in ids)
        return len({2046, 2044}.intersection(ids))

    assert sample["schema"] == "filter-diff/ann-paths-1"
    assert [r["writer"] for r in runs] == ["1.20.0", "1.21.0"] * 2 + ["1.20.0"]
    hosted = sample["hosted"]
    assert set(hosted) == {"52241948161", "52243248383", "52264875763", "52266425938"}
    snapshots = set()
    for run, source in hosted.items():
        current = run in ("52264875763", "52266425938")
        assert source["head_sha"] == (
            sample["reference_commit"]
            if current
            else "7bd7054ad0af10b93b9b97946c92bfa90a6f03c9"
        )
        for side in ("base", "head"):
            row = source[side]
            snapshots.add(row["snapshot"])
            ids = [int(i.removeprefix("p")) for i in row["ids"]]
            assert matches(ids) / 2 == row["recall"] == (0 if current else 0.5)
            assert 2 - len(ids) == row["shortfall"] == int(current)
    assert len(snapshots) == 1
    for r in runs:
        size = 4 if r["seed"] == 45 else 8
        assert r["profiles"].keys() == expected.keys()
        assert all(len(rows) == size for rows in r["profiles"].values())
        n = 5 * size
        assert r["checks"] == {
            "sdk_matches": 4 * n,
            "repeat_matches": n,
            "exact_full_recall": n,
            "unfiltered_full_recall": n,
            "ef2048_matches": n,
            "acorn_full_recall": n - len(r.get("acorn_exceptions", [])),
        }
    assert [e for r in runs for e in r.get("acorn_exceptions", [])] == [
        {"profile": "langchain/single", "build": 8, "ids": [2046, 2042]}
    ]
    for key, totals in expected.items():
        rows = [ids for r in runs[:4] for ids in r["profiles"][key]]
        counts = Counter(map(matches, rows))
        assert (
            counts[0],
            counts[1],
            counts[2],
            sum(len(ids) < 2 for ids in rows),
        ) == totals
    for phase, zeros in (("pilot_rebuild", 7), ("confirmation", 10)):
        groups = sample[phase]
        assert len(groups) == 4 and len({g["points"] for g in groups}) == 1
        assert sum(matches(ids) == 0 for g in groups for ids in g["restored"]) == zeros
        for g in groups:
            assert len(g["restored"]) == 6 and set(map(matches, g["restored"])) == {
                0,
                1,
            }
            assert g["optimized"] == list(range(4096, 26625, 2048))
    assert (
        set(sample["control_rankings"])
        == set(sample["controls"])
        == {"1.17.0", "1.20.0"}
    )
    for version, profiles in sample["control_rankings"].items():
        assert set(profiles) == {"original", "shuffled", "payload", "scan", "spread"}
        for profile, rows in profiles.items():
            stats = sample["controls"][version][profile]
            assert len(rows) == stats["builds"] == 4
            assert sum(map(matches, rows)) / 8 == stats["mean_recall"]
            assert sum(len(ids) < 2 for ids in rows) == stats["underfilled"]
            assert len(set(map(tuple, rows))) == stats["distinct_rankings"]


def test_ann_foreign_sdk_identifier(ann):
    hit = ann.logical_hit("foreign", 1.0)
    with pytest.raises(ann.ContractViolation):
        ann.measure([hit], 2, True)


def test_ann_interrupted_violation(ann_paths):
    scored = {
        "status": "error",
        "violations": ["before_storage", "exception"],
        "stage": "exact_control",
    }
    with pytest.raises(ann_paths.ContractViolation) as caught:
        ann_paths.check_outcome(scored)
    assert caught.value.observation["interrupted"] and caught.value.observation[
        "violations"
    ] == ["before_storage"]


def test_ann_invalid_hit_checked_before_next_client(ann):
    with pytest.raises(ann.ContractViolation) as error:
        ann.checked_read("fd_example", "native", [ann.logical_hit("unexpected", 1.0)])
    assert error.value.observation["client"] == "native"
