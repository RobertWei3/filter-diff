"""Write one coherent snapshot, including on partial runs."""

import json
import xml.etree.ElementTree as ET
from collections import Counter

import yaml

from filter_diff.checks import xml_report
from filter_diff.review.report import ann_summary, text


def save(out, name, body):
    tmp = out / (name + ".tmp")
    tmp.write_text(body, encoding="utf-8")
    tmp.replace(out / name)


def fixture(docs, expr, ids, case):
    return {
        "documents": [{"id": key, "meta": meta} for key, meta in docs.items()],
        "cases": [
            {
                "id": case,
                "group": "generated",
                "filter": expr,
                "expected_ids": sorted(ids),
            }
        ],
    }


def write(out, data):
    rows = data["results"]
    counts = Counter(row["status"] for row in rows)
    errors = data["errors"]
    incomplete = bool(
        errors or counts["error"] or not (counts["pass"] + counts["failure"])
    )
    data.update(
        counts=dict(counts), exit_code=2 if incomplete else int(bool(counts["failure"]))
    )
    lines = [
        "# Behavior checks",
        "",
        f"Exit {data['exit_code']} · {dict(counts)}",
        "",
        "## Replay",
        "",
        "```sh",
        data["replay"],
        "```",
        "",
    ]
    xml = ET.Element("testsuite", name="filter-diff behaviors")
    for i, error in enumerate(errors):
        lines.append("- " + text(error))
        case = ET.SubElement(xml, "testcase", classname="execution", name=f"error-{i}")
        ET.SubElement(case, "error", message=error)
    lines += [
        "",
        "| Target | Suite | Case | Status | Evidence |",
        "|---|---|---|---|---|",
    ]
    details = []
    for index, row in enumerate(rows):
        target, suite, label, status = (
            row[k] for k in ("target", "suite", "case", "status")
        )
        case = ET.SubElement(
            xml, "testcase", classname=target + "." + suite, name=label
        )
        note = row.get("reason") or row.get("violations") or row.get("ids", "")
        if "recall_at_k" in row:
            summary = ann_summary(row)
            note = f"{row.get('violations') or ''} {summary}".strip()
            ET.SubElement(case, "system-out").text = summary
        if suite == "mutation":
            note = f"Mutation score {row['score']} · {row['counts']}"
            details += [
                f"### {target}",
                "",
                "| Mutant | Category | Killed by / reason |",
                "|---|---|---|",
            ]
            for mutant in row["mutants"]:
                detail = mutant.get("reason", ", ".join(mutant["killed_by"]))
                details.append(
                    f"| {mutant['mutant']} | {mutant['category']} | {text(detail)} |"
                )
            details.append("")
        if status in ("failure", "error"):
            if "fixture" not in row:
                row["fixture"] = f"failure-{index}.yaml"
                body = {
                    "target": target,
                    "suite": suite,
                    "case": label,
                    "replay": data["replay"],
                    "input": row.get("input", row.get("controls")),
                    "fault": data["fault"],
                }
                if suite == "metamorphic":
                    body["original"] = next(
                        (
                            r["input"]
                            for r in rows
                            if r["target"] == target and r["case"] == "original"
                        ),
                        None,
                    )
                save(
                    out,
                    row["fixture"],
                    yaml.safe_dump(body, sort_keys=False, allow_unicode=True),
                )
            note = f"{note} · {row['fixture']}"
            ET.SubElement(case, status, message=str(note)).text = json.dumps(row)
        elif status == "inapplicable":
            ET.SubElement(case, "skipped", message=note)
        lines.append(f"| {target} | {suite} | {label} | {status} | {text(note)} |")
    xml.attrib.update(
        tests=str(len(xml)),
        errors=str(counts["error"] + len(errors)),
        failures=str(counts["failure"]),
        skipped=str(counts["inapplicable"]),
    )
    save(
        out,
        "results.json",
        json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False),
    )
    save(out, "junit.xml", xml_report(xml))
    save(out, "report.md", "\n".join(lines + ["", *details]) + "\n")
