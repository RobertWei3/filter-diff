"""Verify two complete Phase 2 runs and render their common case matrix."""

from __future__ import annotations

import argparse
import hashlib
import json
import uuid
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

from filter_diff.cases import CATALOG, load_suite
from filter_diff.compare import _strict_equal
from filter_diff.portability import OPERATIONS, REGISTRY, harness_digest
from filter_diff.services import QDRANT

# Stable namespace used by qdrant-haystack's convert_id on the measured versions.
HAYSTACK_NAMESPACE = uuid.UUID("3896d314-1e95-4a3a-b45a-945f9f0b541d")


def check_versions(versions, packages):
    for pkg in packages:
        version = versions.get(pkg)
        assert isinstance(version, str) and version.strip() not in ("", "not installed"), pkg


def check_snapshot(dataset, source, points, prefix):
    """Recompute the fixture from the catalog, independently of storage_changes."""
    documents = {doc.id: doc.meta for doc in dataset.documents}
    vectors = {doc.id: [float(i + 1), 1.0, 0.0, 0.0] for i, doc in enumerate(dataset.documents)}
    assert _strict_equal(source["documents"], documents), "Input metadata differs from YAML"
    assert _strict_equal(source["vectors"], vectors), "Input vectors differ from the fixed fixture"
    assert points.keys() == documents.keys()
    namespace = HAYSTACK_NAMESPACE if prefix == "meta." else uuid.NAMESPACE_URL
    for doc_id, point in points.items():
        assert point["point_id"] == str(uuid.uuid5(namespace, doc_id)), f"{doc_id}: unexpected point ID"
        payload = point["payload"]
        metadata = payload[prefix[:-1]] if prefix else payload
        assert _strict_equal(metadata, documents[doc_id]), f"{doc_id}: stored metadata changed"
        assert _strict_equal(point["vector"], vectors[doc_id]), f"{doc_id}: stored vector changed"


def check_repeat(first, repeat):
    for key in first.keys() | repeat.keys():
        assert key in first and key in repeat and _strict_equal(first[key], repeat[key]), f"Different {key}"


def verify(folder):
    data = json.loads((folder / "results.json").read_text())
    md = (folder / "report.md").read_text()
    xml = ET.parse(folder / "junit.xml").getroot()
    catalog = load_suite("all")
    keys = ["/".join(k) for k in REGISTRY]
    assert data["check"] and list(data["targets"]) == keys and len(keys) == 6
    assert data["harness_sha256"] == harness_digest(), "Stale harness source"
    assert data["python"] and data["page_size"] == 2 and data["top_k"] == 2
    assert data["distance"] == "dot" and data["query"] == [1, 0, 0, 0]
    for (framework, backend, mode), cls in REGISTRY.items():
        target = data["targets"][f"{framework}/{backend}/{mode}"]
        assert (target["framework"], target["backend"], target["mode"]) == (framework, backend, mode)
        assert target["payload_prefix"] == cls.prefix
        assert target["capabilities"]["scan"] == (not cls.scan_unavailable)
        assert target["capabilities"]["vector"] is True
        check_versions(target["versions"], cls.packages)
        if mode == "docker":
            assert target["image"] == QDRANT.image
            assert target["server_version"] == QDRANT.image.split("@")[0].split(":v")[1]
        else:
            assert target["image"] is None and target["server_version"] is None
    cases = {(case.id, op): case for dataset in catalog.values() for case in dataset.cases for op in OPERATIONS}
    rows = {(r["target"], r["case"], r["operation"]): r for r in data["results"]}
    assert len(rows) == len(data["results"]) == len(xml) == int(xml.get("tests")) == 528
    for test, r in zip(xml, data["results"]):
        assert test.get("classname") == r["target"] and test.get("name") == r["operation"] + "." + r["case"]
        tag = next(iter(test)).tag if len(test) else "pass"
        expected_tag = "skipped" if r["status"] in ("observed", "inapplicable") else r["status"]
        assert tag == expected_tag, r
    counts = Counter(r["status"] for r in rows.values())
    assert counts["error"] == int(xml.get("errors")) == 0
    assert counts["inapplicable"] == 88 and counts["observed"] == 210
    assert int(xml.get("skipped")) == 298
    assert int(xml.get("failures")) == counts["failure"]
    assert data["exit_code"] == int(bool(counts["failure"]))
    assert f"exit {data['exit_code']}" in md
    for axis, groups in data["summary"].items():
        assert set(groups) == {r[axis] for r in rows.values()}
        for group, totals in groups.items():
            assert totals == Counter(r["status"] for r in rows.values() if r[axis] == group)
    names = set()
    for name, dataset in catalog.items():
        source = data["datasets"][name]
        assert source["case_sha256"] == hashlib.sha256((CATALOG / f"{name}.yaml").read_bytes()).hexdigest()
        for key in keys:
            fixture = source["fixtures"][key]
            assert not fixture["storage_changes"] and not fixture.get("error")
            assert fixture["exact"] is True
            check_snapshot(dataset, source, fixture["points"], data["targets"][key]["payload_prefix"])
            names.add(fixture.pop("collection"))
    assert len(names) == 24
    table = []
    for (case, op), spec in cases.items():
        cells = []
        (line,) = [line for line in md.splitlines() if line.startswith(f"| {case} | {op} |")]
        labels = line.split("|")[3:-1]
        assert len(labels) == len(keys)
        for key, label in zip(keys, labels):
            r = rows[key, case, op]
            assert label.split()[0] == r["status"] and _strict_equal(r["filter"], spec.filter)
            assert key == f"{r['framework']}/{r['backend']}/{r['mode']}"
            assert r["expected_ids"] == (None if spec.expected_ids is None else sorted(spec.expected_ids))
            if op == "scan" and key.startswith("langchain/"):
                assert r["status"] == "inapplicable" and r["reason"] and r["ids"] is None
                cells.append("N/A")
                continue
            if case in ("eq-string", "in-empty-list"):
                assert r["status"] == "pass" and r["ids"] == (["a"] if case == "eq-string" else []), r
            if r["ids"] is not None:
                assert r["calls"] and r["sdk_completed"] and "sdk_filter" in r
                assert len(r["sdk_filters"]) == r["calls"]
                assert all(_strict_equal(f, r["sdk_filter"]) for f in r["sdk_filters"])
                assert Counter(r["ids"]) == Counter(r["sdk_ids"])
                assert len(set(r["ids"])) == len(r["ids"])
                metadata = data["datasets"][r["dataset"]]["documents"]
                assert _strict_equal(r["sdk_metadata"], {i: metadata[i] for i in r["ids"]})
                if r["framework"] != "native":
                    assert _strict_equal(r["framework_metadata"], r["sdk_metadata"])
                    assert not r["metadata_changes"]
                if op == "vector":
                    assert r["ids"] == r["sdk_ids"] and len(r["ids"]) <= data["top_k"]
                if case == "draft-not-in-empty-list" and op == "scan":
                    assert r["calls"] >= 9 and len(r["ids"]) == 18
            if spec.expected_ids is not None:
                scores = data["datasets"][r["dataset"]]["vectors"]
                expected = sorted(spec.expected_ids)
                if op == "vector":
                    expected = sorted(expected, key=lambda i: -scores[i][0])[:2]
                assert r["status"] == ("pass" if r["ids"] == expected else "failure"), r
                if r["ids"] is not None:
                    assert r["missing_ids"] == sorted(set(expected) - set(r["ids"]))
                    assert r["extra_ids"] == sorted(set(r["ids"]) - set(expected))
            elif r["status"] != "observed":
                raise ValueError(r)
            cells.append(r.get("error_type") or ("wrong IDs" if r["status"] == "failure" else r["status"]))
        table.append(f"| {case} | {op} | " + " | ".join(cells) + " |")
    # Only time, collection names and command paths vary across equivalent runs.
    data.pop("started_at")
    for row in data["results"]:
        row.pop("replay", None)
    return names, data, table


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path)
    parser.add_argument("repeat", type=Path)
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("Verification requires assertions enabled")
    first, results, table = verify(args.first)
    second, repeated, _ = verify(args.repeat)
    assert first.isdisjoint(second), "Collection names were reused"
    check_repeat(results, repeated)
    print(
        "| Case | Operation | Haystack Local | Haystack Docker | LangChain Local | LangChain Docker | Native Local | Native Docker |"
    )
    print("|" + "---|" * 8)
    print("\n".join(table))


if __name__ == "__main__":
    main()
