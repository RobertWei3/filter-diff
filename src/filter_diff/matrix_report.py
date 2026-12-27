"""Render the operation matrix and JUnit decisions from the same observations."""

from __future__ import annotations

import json
import shlex
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from tempfile import NamedTemporaryFile

import yaml

from filter_diff.checks import xml_report

STATUSES = ("pass", "failure", "error", "observed", "inapplicable")


def detail(row):
    if row.get("error_type"):
        return f"{row['error_type']} — {row['error_message']}"
    if row.get("reason"):
        return row["reason"]
    expected = row.get("expected_top_k", row["expected_ids"])
    if expected is None:
        return f"returned {row['ids']}" + (f", violations {row['violations']}" if row["violations"] else "")
    return (
        f"expected {expected}, got {row['ids']}, missing {row['missing_ids']}, "
        f"extra {row['extra_ids']}, violations {row['violations']}"
    )


def junit(data):
    rows = data["results"]
    counts = Counter(r["status"] for r in rows)
    root = ET.Element(
        "testsuite",
        name="filter-diff.compare",
        tests=str(len(rows)),
        failures=str(counts["failure"]),
        errors=str(counts["error"]),
        skipped=str(counts["inapplicable"] + counts["observed"]),
    )
    for r in rows:
        test = ET.SubElement(
            root,
            "testcase",
            classname=r["target"],
            name=f"{r['operation']}.{r['case']}",
        )
        if r["status"] != "pass":
            tag = "skipped" if r["status"] in ("observed", "inapplicable") else r["status"]
            stage = f" ({r['stage']})" if r.get("error_type") else ""
            ET.SubElement(test, tag, message=f"{r['status']}{stage}: {detail(r)}")
    return xml_report(root)


def cell(value):
    return str(value).replace("|", r"\|").replace("\n", " ")


def markdown(data):
    keys = list(data["targets"])
    lines = [
        "# Qdrant compatibility",
        "",
        (f"{data['started_at']} · Python {data['python']} · check={data['check']} · exit {data['exit_code']}"),
        "",
        (
            "The YAML contract determines pass or failure. Observations and unavailable operations "
            "are excluded from passes. A difference does not assign fault."
        ),
        "",
        "## Coverage",
        "",
        "| Dimension | Selection | " + " | ".join(STATUSES) + " |",
        "|---|---|" + "---|" * 5,
    ]
    for axis, groups in data["summary"].items():
        for key, counts in groups.items():
            lines.append(
                f"| {axis} | {cell(key)} | " + " | ".join(str(counts.get(s, 0)) for s in STATUSES) + " |"
            )
    lines.extend(["", "## Capabilities and versions", ""])
    for key, info in data["targets"].items():
        caps = info["capabilities"]
        versions = ", ".join(f"{k} {v}" for k, v in info["versions"].items())
        lines.append(
            f"- **{key}** — {versions}, server {info['server_version'] or 'n/a'}. "
            f"Vector supported. {caps['scan_reason'] or 'Scan supported.'} "
            + " ".join(caps["limitations"].values())
        )
    lines.extend(
        [
            "",
            "## Matrix",
            "",
            "| Case | Operation | " + " | ".join(keys) + " |",
            "|---|---|" + "---|" * len(keys),
        ]
    )
    matrix = {}
    for r in data["results"]:
        matrix.setdefault((r["case"], r["operation"]), {})[r["target"]] = r
    for (case, operation), by_target in matrix.items():
        cells = []
        for key in keys:
            r = by_target[key]
            label = r["status"]
            if "error_type" in r:
                label += " " + r["error_type"]
            elif "differences" in r:
                label += " Δ"
            cells.append(label)
        lines.append(f"| {cell(case)} | {operation} | " + " | ".join(cells) + " |")
    lines.extend(["", "## Storage changes", ""])
    inspected = changed = 0
    for name, dataset in data["datasets"].items():
        for key, fixture in dataset["fixtures"].items():
            if "points" in fixture and "error" not in fixture:
                inspected += 1
            if fixture["storage_changes"]:
                changed += 1
                lines.append(f"- {name} {key} — {fixture['storage_changes']}")
    lines.append(f"Inspected {inspected} collections. Observed storage changes in {changed}.")
    lines.extend(
        [
            "",
            "See results.json for raw points, inputs and SDK traces.",
            "",
            "## Differences, refusals and failures",
            "",
        ]
    )
    for (case, operation), by_target in matrix.items():
        anomalies = [r for r in by_target.values() if r.get("first_divergence")]
        if not anomalies:
            continue
        lines.extend(
            [
                f"### {case} / {operation}",
                "",
                f"`{json.dumps(anomalies[0]['filter'])}`",
                "",
            ]
        )
        for r in anomalies:
            lines.append(f"- {r['target']} — {r['first_divergence']} — {cell(detail(r))}")
            if "divergent_call" in r and r.get("sdk_filters"):
                call = r["divergent_call"]
                lines.append(f"  - SDK filter at call {call} `{json.dumps(r['sdk_filters'][call - 1])}`")
            elif r.get("sdk_filter") is not None:
                lines.append(f"  - SDK filter `{json.dumps(r['sdk_filter'])}`")
            if r.get("metadata_changes"):
                lines.append(f"  - Returned metadata changes `{json.dumps(r['metadata_changes'])}`")
            if r.get("differences"):
                lines.append(f"  - Δ `{json.dumps(r['differences'])}`")
        lines.extend(
            [
                "",
                "~~~sh",
                anomalies[0]["replay"],
                "~~~",
                "",
            ]
        )
    return "\n".join(lines)


def write_reports(data, out: Path):
    out.mkdir(parents=True, exist_ok=True)
    fixtures = {}
    frameworks = ",".join(dict.fromkeys(t["framework"] for t in data["targets"].values()))
    modes = {t["mode"] for t in data["targets"].values()}
    mode = "all" if len(modes) == 2 else next(iter(modes))
    for r in data["results"]:
        if not r.get("first_divergence"):
            continue
        if r["case"] not in fixtures:
            folder = out / "repro"
            folder.mkdir(exist_ok=True)
            docs = data["datasets"][r["dataset"]]["documents"]
            case = {"id": r["case"], "filter": r["filter"]}
            if r["expected_ids"] is not None:
                case["expected_ids"] = r["expected_ids"]
            fixture = {
                "documents": [{"id": i, "meta": m} for i, m in docs.items()],
                "cases": [case],
            }
            # Exclusive creation also protects an existing replay used as input.
            with NamedTemporaryFile(
                "w", dir=folder, prefix="case-", suffix=".yaml", encoding="utf-8", delete=False
            ) as stream:
                yaml.safe_dump(fixture, stream, sort_keys=False)
                fixtures[r["case"]] = folder / Path(stream.name).name
        r["replay"] = shlex.join(
            [
                "filter-diff",
                "compare",
                "--framework",
                frameworks,
                "--mode",
                mode,
                "--cases",
                str(fixtures[r["case"]]),
                "--operation",
                r["operation"],
                "--out",
                str(out / "replay"),
            ]
            + (["--check"] if data["check"] and r["expected_ids"] is not None else [])
        )
    (out / "results.json").write_text(json.dumps(data, indent=2, allow_nan=False), encoding="utf-8")
    (out / "report.md").write_text(markdown(data), encoding="utf-8")
    (out / "junit.xml").write_text(junit(data), encoding="utf-8")
