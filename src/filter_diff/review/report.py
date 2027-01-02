"""Produce all advisory outputs from the same classified rows."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from collections import Counter
from html import escape

import yaml

from filter_diff.checks import xml_report
from filter_diff.review.decisions import BLOCK, identity

LABELS = ("clean", "block", "incomplete", "review")


def summarize(data):
    counts = Counter(row["decision"] for row in data["results"])
    if data["errors"] or counts["incomplete"]:
        code = 2
    elif BLOCK.intersection(counts):
        code = 1
    elif data["review"] or counts["review"]:
        code = 3
    else:
        code = 0
    data.update(counts=dict(counts), exit_code=code, decision=LABELS[code])


def text(value):
    return (
        escape(" ".join(str(value).splitlines()))
        .replace("[", "&#91;")
        .replace("]", "&#93;")
        .replace("|", "&#124;")
        .replace("\n", " ")
        .replace("`", "&#96;")
    )


def outcome(row):
    return text(row["status"] + " " + str(row.get("ids", row.get("error_type", row.get("reason", ""))))[:140])


def partition_summary(outcome):
    if "partitions" not in outcome:
        return ""
    details = [f"Mixed write {outcome['mixed_write']}"]
    for name, part in outcome["partitions"].items():
        if part["error_type"]:
            result = part["error_type"]
        else:
            result = f"IDs {part['ids']}, missing {part.get('missing_ids')}, extra {part.get('extra_ids')}"
        details.append(f"{name}: {result}")
    return " / ".join(details)


def ann_summary(metrics):
    if metrics is None:
        return "unavailable"
    k = len(metrics["expected_top_k"])
    return (
        f"{metrics['ids']} · Recall@{k} {metrics['recall_at_k']} · "
        f"returned {len(metrics['ids'])}/{k} · shortfall {metrics['shortfall']}"
    )


def markdown(data):
    lines = [
        "# filter-diff review",
        "",
        f"**{data['decision']}** · exit {data['exit_code']} · {len(data['results'])} cells · {data['seconds']} s",
        "",
        f"Base `{text(data.get('base'))}` → head `{text(data.get('head'))}`",
        "",
        *[f"- {text(message)}" for message in data["reasons"] + data["review"] + data["errors"]],
        "",
        "Targets: " + ", ".join(data["targets"]),
        "",
        " · ".join(f"{n} {k}" for k, n in sorted(data["counts"].items())),
        "",
        "## Replay",
        "",
    ]
    if "--head-site " in data["replay"]:
        lines.extend([
            (
                "Prepare the trusted alternate site-packages directory at the indicated path first. "
                "Use the head dependency versions in `results.json`."
            ),
            "",
        ])
    lines += [
        "```sh",
        data["replay"],
        "```",
        "",
        "| Decision | Target | Operation | Case | Base | Head | Missing / extra | Evidence |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for row in data["results"]:
        if row["decision"] in {"inapplicable", "unchanged"}:
            continue
        target, op, dataset, case = identity(row)
        after = row["head"]
        impact = text([after.get("missing_ids"), after.get("extra_ids")])
        note = row.get("exception", row.get("fixture", after.get("error_message", "")))
        if not note:
            note = after.get("changes") or after.get("violations", "")
        lines.append(
            f"| {row['decision']} | {target} | {op} | {text(dataset)}/{text(case)} | "
            f"{outcome(row['base'])} | {outcome(after)} | {impact} | {text(note)[:250]} |"
        )
    approximate = [r for r in data["results"] if "ann" in r]
    if approximate:
        lines += [
            "", "## Approximate retrieval", "",
            "Recall and shortfall are measurements. The decision checks the filter, scores, order and K limit.",
            "", "| Target | Case | Base | Head |", "|---|---|---|---|",
        ]
        for row in approximate:
            first, second = (text(ann_summary(row["ann"].get(side))) for side in ("base", "head"))
            lines.append(f"| {row['target']} | {text(row['case'])} | {first} | {second} |")
    mapped = [row for row in data["results"] if "partitions" in row["head"] or "partitions" in row["base"]]
    if mapped:
        lines += [
            "",
            "## Mixed mapping evidence",
            "",
            (
                "The mixed write must succeed or reject only `string_author` with a verified mapping conflict. "
                "A fresh scalar index must store that document. Both indexes run the original filter. "
                "See `mapping_probes` in each revision for the native write errors and read-back."
            ),
            "",
            "| Target | Case | Base | Head |",
            "|---|---|---|---|",
        ]
        for row in mapped:
            lines.append(
                f"| {row['target']} | {text(row['case'])} | {text(partition_summary(row['base']))} "
                f"| {text(partition_summary(row['head']))} |"
            )
    return "\n".join(lines) + "\n"


def junit(data):
    suite = ET.Element("testsuite", name="filter-diff review")
    gate = ET.SubElement(suite, "testcase", classname="review", name="summary")
    if data["errors"]:
        ET.SubElement(gate, "error", message="; ".join(data["errors"]))
    elif data["review"]:
        ET.SubElement(gate, "skipped", message="; ".join(data["review"]))
    for row in data["results"]:
        target, op, name, case = identity(row)
        test = ET.SubElement(suite, "testcase", classname=f"{target}.{op}", name=f"{name}/{case}")
        decision = row["decision"]
        if decision in BLOCK:
            ET.SubElement(test, "failure", message=decision).text = json.dumps(row)
        elif decision == "incomplete":
            ET.SubElement(test, "error", message=decision).text = json.dumps(row)
        elif decision in {"review", "excepted", "inapplicable", "pre_existing"}:
            ET.SubElement(test, "skipped", message=decision)
        if "partitions" in row["head"]:
            ET.SubElement(test, "system-err").text = json.dumps(
                {side: row[side].get("partitions") for side in ("base", "head")}
            )
        detail = "\n" + json.dumps(row["ann"]) if "ann" in row else ""
        ET.SubElement(test, "system-out").text = decision + detail
    suite.attrib.update(
        tests=str(len(suite)),
        errors=str(len(suite.findall("*/error"))),
        failures=str(len(suite.findall("*/failure"))),
        skipped=str(len(suite.findall("*/skipped"))),
    )
    return xml_report(suite)


def fixtures(data, datasets):
    """Render only controller-derived members, shared by writer and verifier."""
    for index, row in enumerate(data["results"]):
        if row["decision"] not in BLOCK | {"excepted"}:
            continue
        if row["dataset"] == "behaviors":
            from filter_diff.behaviors.plan import probes
            specs = probes(row["target"], [row["operation"]], 1, data["config"]["behaviors"])
            inputs = {s.case: s.request for s in specs if s.case in ("original", row["case"])}
            row["fixture"] = f"failure-{index}.yaml"
            body = {"inputs": inputs, "replay": data["replay"]}
            reduced = data.get("reductions", {}).get("head", {}).get(row["target"], {}).get(row["case"])
            if reduced:
                from filter_diff.behaviors.report import fixture as generated_fixture
                spec = reduced["input"]
                body = generated_fixture(spec["docs"], spec["filter"], reduced["expected_ids"], row["case"])
            yield row["fixture"], yaml.safe_dump(body).encode()
            continue
        dataset = datasets[row["dataset"]]
        if row["operation"] == "storage":
            row["fixture"] = f"failure-{index}.yaml"
            fixture = {"documents": [{"id": d.id, "meta": d.meta} for d in dataset.documents], "cases": []}
            yield row["fixture"], yaml.safe_dump(fixture, sort_keys=False).encode()
            continue
        case = next(c for c in dataset.cases if c.id == row["case"])
        spec = {"id": case.id, "group": case.group, "filter": case.filter, "why": case.why}
        if case.expected_ids is not None:
            spec["expected_ids"] = sorted(case.expected_ids)
        fixture = {"documents": [{"id": d.id, "meta": d.meta} for d in dataset.documents], "cases": [spec]}
        row["fixture"] = f"failure-{index}.yaml"
        yield row["fixture"], yaml.safe_dump(fixture, sort_keys=False).encode()


def write(out, data, datasets):
    summarize(data)
    for name, content in fixtures(data, datasets):
        (out / name).write_bytes(content)
    (out / "results.json").write_text(json.dumps(data, indent=2, ensure_ascii=False))
    (out / "report.md").write_text(markdown(data))
    (out / "junit.xml").write_text(junit(data))
