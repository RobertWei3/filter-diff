"""Check stored CLI/pytest agreement and print the observed matrix as Markdown."""

from __future__ import annotations

import argparse
import hashlib
import json
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

from filter_diff.adapters.haystack import TARGETS
from filter_diff.cases import CATALOG, load_suite


def junit(path: Path) -> dict[str, str]:
    results = {}
    for test in ET.parse(path).iter("testcase"):
        name = test.attrib["name"].split("[")[-1].rstrip("]")
        if name in results:
            raise ValueError(f"{path}: duplicate case {name}")
        results[name] = next((n.tag for n in test if n.tag in ("failure", "error", "skipped")), "pass")
    return results


def matrix(root: Path) -> str:
    datasets = load_suite("all")
    cases = [c for dataset in datasets.values() for c in dataset.cases]
    required = {c.id for c in cases if c.expected_ids is not None}
    if len(cases) != 44 or len(required) != 23:
        raise ValueError("The Phase 1 evidence requires 44 comparisons and 23 checks per target")
    summary = [
        "# Phase 1 verification",
        "",
        "Each cell below comes from a real run. Both JUnit files and the CLI JSON agree on every required case.",
        "An incomplete result means the fixture could not be prepared. It is excluded from query failures.",
        "",
        "| Store | Passed | Failed | Incomplete | CLI exit |",
        "|---|---:|---:|---:|---:|",
    ]
    versions = ["## Run metadata", ""]
    counts = Counter()
    rows = {c.id: [] for c in cases}
    for key, cls in TARGETS.items():
        folder = root / key.split("/")[1]
        data = json.loads((folder / "results.json").read_text())
        (target,) = data["targets"]
        checks = {c["case"]: c["status"] for c in data["checks"]}
        if target["key"] != key or any(c["target"] != key for c in data["checks"]):
            raise ValueError(f"{key}: wrong target")
        if len(data["checks"]) != len(required) or set(checks) != required:
            raise ValueError(f"{key}: missing or duplicated assertions")
        for filename in ("junit.xml", "pytest.xml"):
            actual = junit(folder / filename)
            if actual != checks:
                raise ValueError(f"{key} {filename}: {set(checks.items()) ^ set(actual.items())}")
        for name in datasets:
            digest = hashlib.sha256((CATALOG / f"{name}.yaml").read_bytes()).hexdigest()
            if data["datasets"][name]["case_sha256"] != digest:
                raise ValueError(f"{key}: stale case file {name}")
        totals = Counter(checks.values())
        code = 2 if totals["error"] else 1 if totals["failure"] else 0
        if data["exit_code"] != code:
            raise ValueError(f"{key}: incorrect exit code")
        counts.update(totals)
        summary.append(f"| {cls.title} | {totals['pass']} | {totals['failure']} | {totals['error']} | {code} |")
        versions.extend(
            [
                f"### {cls.title}",
                "",
                f"- {data['started_at']}, Python {data['python']}, {target['mode']}",
                f"- Integration source `{target['source_revision'] or 'installed distribution'}`",
                "- Installed distributions " + ", ".join(f"{k} {v}" for k, v in target["versions"].items()),
            ]
        )
        if target["image"]:
            versions.extend([f"- Server {target['server_version']}", f"- Image `{target['image']}`"])
        versions.extend(f"- {reason}" for reason in target["capabilities"]["limitations"].values())
        versions.append("")
        if [r["case"]["id"] for r in data["results"]] != list(rows):
            raise ValueError(f"{key}: incomplete catalog")
        for row in data["results"]:
            cid = row["case"]["id"]
            result = row["targets"][key]
            status = checks.get(cid)
            if status == "error":
                (info,) = data["datasets"][row["dataset"]]["targets"]
                if not info["rejected"]:
                    raise ValueError(f"{key} {cid}: investigate incomplete fixture")
                cell = "write rejected"
            elif status == "failure":
                cell = result["error_type"] or "wrong IDs"
            elif status == "pass":
                cell = "pass"
            else:
                cell = result["verdict"]
            rows[cid].append(cell)
    summary.extend(
        [
            f"| **Total** | **{counts['pass']}** | **{counts['failure']}** | **{counts['error']}** | |",
            "",
            "## Case results",
            "",
            "Required rows use explicit ID sets. Exploratory rows describe agreement with the live reference.",
            "A rejection or difference alone does not establish a backend bug.",
            "",
            "| Case | Rule | " + " | ".join(t.title for t in TARGETS.values()) + " |",
            "|" + "---|" * (len(TARGETS) + 2),
        ]
    )
    for cid, cells in rows.items():
        rule = "required" if cid in required else "exploratory"
        summary.append(f"| `{cid}` | {rule} | " + " | ".join(cells) + " |")
    return "\n".join([*summary, "", *versions])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    print(matrix(parser.parse_args().root), end="")
