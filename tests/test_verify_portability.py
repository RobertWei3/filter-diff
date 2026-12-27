"""Exercise the evidence checks without needing real services or saved reports."""

import runpy
import uuid
from copy import deepcopy
from pathlib import Path

import pytest

from filter_diff.cases import load_suite

verify = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "verify_portability.py"))


@pytest.mark.parametrize("key", ["harness_sha256", "python", "targets", "query", "top_k"])
def test_repeat_requires_same_environment(key):
    run = {
        "python": "3.14",
        "targets": {"native/qdrant/docker": {"server_version": "1.20.0"}},
        "query": [1, 0],
        "top_k": 2,
        "harness_sha256": "a" * 64,
        "datasets": {},
        "results": [],
    }
    repeat = deepcopy(run)
    if key == "targets":
        repeat[key]["native/qdrant/docker"]["server_version"] = "1.0.0"
    else:
        repeat[key] = "changed"
    with pytest.raises(AssertionError):
        verify["check_repeat"](run, repeat)


@pytest.mark.parametrize("key", ["payload", "vector", "documents", "point_id"])
def test_snapshot_checks_actual_payload_types_and_vectors(key):
    data = load_suite("core")["core"]
    docs = {d.id: d.meta for d in data.documents}
    vectors = {d.id: [float(i + 1), 1.0, 0.0, 0.0] for i, d in enumerate(data.documents)}
    points = {
        d.id: {
            "point_id": str(uuid.uuid5(uuid.NAMESPACE_URL, d.id)),
            "payload": deepcopy(d.meta),
            "vector": vectors[d.id].copy(),
        }
        for d in data.documents
    }
    source = {"documents": deepcopy(docs), "vectors": vectors}
    verify["check_snapshot"](data, source, points, "")
    if key == "point_id":
        points["a"]["point_id"] = points["b"]["point_id"]
    elif key == "payload":
        points["a"]["payload"]["flag"] = 1
    elif key == "vector":
        points["a"]["vector"][0] = 99.0
    else:
        source["documents"]["b"]["n"] = 2
    with pytest.raises(AssertionError):
        verify["check_snapshot"](data, source, points, "")


@pytest.mark.parametrize("version", [None, " ", "not installed", 123])
def test_missing_dependency_version(version):
    with pytest.raises(AssertionError):
        verify["check_versions"]({"client": version}, ("client",))
