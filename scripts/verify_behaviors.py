"""Verify live Phase 4 controls, failures and replay from an installed CLI."""

import argparse
import json
import shlex
import subprocess
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

from filter_diff.behaviors import plan
from filter_diff.behaviors.command import FAULTS
from filter_diff.cases import load_case_file, load_suite
from filter_diff.portability import REGISTRY


def execute(folder, command, code):
    result = subprocess.run([*command, "--out", str(folder)], check=False, timeout=480)
    data = json.loads((folder / "results.json").read_text())
    md = (folder / "report.md").read_text()
    xml = ET.parse(folder / "junit.xml").getroot()
    assert data["exit_code"] == result.returncode == code, data["errors"]
    assert not data["errors"] and data["replay"] in md and f"Exit {code} " in md
    assert len(xml) == len(data["results"]) == int(xml.get("tests"))
    assert data["counts"] == Counter(r["status"] for r in data["results"])
    for case, row in zip(xml, data["results"], strict=True):
        name = row["case"]
        status = row["status"]
        assert (
            case.get("name") == name
            and case.get("classname") == row["target"] + "." + row["suite"]
        )
        assert f"| {row['target']} | {row['suite']} | {name} | {status} |" in md
        tags = []
        if name in {"approximate", "approximate-spread"} and status == "pass":
            tags.append("system-out")
            raw = row["observation"]
            top = ["p2046", "p2044"]
            assert raw["indexed"] == 2048 and raw["exact_control"]["ids"] == top
            assert row["expected_top_k"] == top
            assert row["recall_at_k"] == len(set(raw["ids"]).intersection(top)) / 2
            assert row["shortfall"] == 2 - len(raw["ids"])
            note = f"returned {len(raw['ids'])}/2 · shortfall {row['shortfall']}"
            assert note in case.findtext("system-out") and note in md
        assert [c.tag for c in case] == tags + {
            "pass": [],
            "inapplicable": ["skipped"],
            "failure": ["failure"],
        }[status]
        if status == "failure":
            assert (folder / row["fixture"]).is_file() and row["fixture"] in md
    return data


def verify(out):
    cli = ["filter-diff", "behaviors"]
    data = execute(out / "positive", cli + ["--mode", "all", "--count", "64"], 0)
    names = set()
    for key in REGISTRY:
        target = "/".join(key)
        rows = [r for r in data["results"] if r["target"] == target]
        suites = Counter(r["suite"] for r in rows if r["status"] == "pass")
        assert (
            suites["generated"] == 65
            and suites["storage"] == 2
            and suites["metamorphic"] == 4
        )
        assert suites["consistency"] == (0 if key[0] == "langchain" else 8)
        assert suites["retrieval"] == {"haystack": 6, "langchain": 5, "native": 3}[
            key[0]
        ] + 2 * (key[0] != "haystack" and key[2] == "docker")
        for row in rows:
            if row["status"] == "inapplicable":
                assert row["reason"]
            elif row["suite"] == "mutation":
                assert row["score"] == 1 and row["denominator"] == 4
                assert row["counts"] == {
                    "killed": 4,
                    "surviving": 0,
                    "equivalent": 1,
                    "invalid": 1,
                    "incomplete": 0,
                }
                assert all(
                    m["killed_by"] if m["category"] == "killed" else m["reason"]
                    for m in row["mutants"]
                )
            else:
                name = row["observation"]["collection"]
                assert name not in names
                names.add(name)
        assert suites["mutation"] == 1
    for suite in plan.SUITES:
        command = cli + [
            "--suite",
            suite,
            "--framework",
            "native",
            "--fault",
            FAULTS[suite],
            "--count",
            "1",
        ]
        first = execute(out / suite, command, 1)
        second = execute(out / (suite + "-replay"), shlex.split(first["replay"]), 1)
        for path, data in ((out / suite, first), (out / (suite + "-replay"), second)):
            failed = {r["case"]: r for r in data["results"] if r["status"] == "failure"}
            if suite == "storage":
                assert any(
                    c["original"]["type"] == "bool" and c["stored"]["type"] == "int"
                    for c in failed["round-trip"]["before"]
                )
            elif suite == "consistency":
                assert len(failed) == 8
                for op in ("update", "delete"):
                    assert failed[op + "-partial"]["after"]
            elif suite == "retrieval":
                assert failed["runtime"]["outside_filter"] == ["e"]
            elif suite == "generated":
                assert failed["seed-1"]["reduction"]["minimal"]
                reduced = load_case_file(path / failed["seed-1"]["fixture"])
                catalog = load_suite("generated")["generated"]
                assert reduced.documents == catalog.documents
                actual, promoted = reduced.cases[0], catalog.cases[0]
                assert (actual.id, actual.filter, actual.expected_ids) == (
                    promoted.id,
                    promoted.filter,
                    promoted.expected_ids,
                )
            elif suite == "metamorphic":
                assert "relation" in failed["reordered"]["violations"]
            else:
                assert (
                    failed["score"]["score"] == 0.5
                    and failed["score"]["counts"]["surviving"] == 2
                )

        def decisions(data):
            return [
                (r["case"], r["status"], r.get("ids"), r.get("violations"))
                for r in data["results"]
            ]

        assert decisions(first) == decisions(second)
    print(
        f"Verified {len(names)} independent snapshots, six negative controls and six replays."
    )


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Verification requires assertions enabled")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    verify(parser.parse_args().out)
