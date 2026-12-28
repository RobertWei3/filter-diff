"""Evaluate explicit case expectations independently of differential verdicts."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Literal

from filter_diff.runner import RunResult, TargetInfo


@dataclass(frozen=True)
class Check:
    target: str
    case: str
    status: Literal["pass", "failure", "error"]
    message: str


def _fixture_error(info: TargetInfo) -> str:
    if info.skipped_reason:
        return f"{info.key} {info.failure_stage}: {info.skipped_reason}"
    if info.rejected:
        return f"{info.key} write rejected: {sorted(info.rejected)}"
    extra = sorted(key for key, changes in info.storage_changes.items() if changes.get("*") == "unexpected document after write")
    if extra:
        return f"Unexpected documents after write: {extra}"
    missing = sorted(key for key, changes in info.storage_changes.items() if "*" in changes)
    return f"Missing documents after write: {missing}" if missing else ""


def evaluate(run: RunResult) -> list[Check]:
    checks = []
    for target in run.targets:
        problem = _fixture_error(run.reference) or _fixture_error(target)
        for result in run.results:
            expected = result.case.expected_ids
            if expected is None:
                continue
            key = target.key
            case = result.case.id
            if problem or not result.reference.ok:
                reason = problem or f"Reference query failed: {result.reference.error_type}"
                checks.append(Check(key, case, "error", reason))
                continue
            actual = result.targets[key]
            if not actual.ok:
                checks.append(
                    Check(key, case, "failure", f"{actual.stage} {actual.error_type}: {actual.error_message}")
                )
            elif actual.ids == expected and result.reference.ids != expected:
                checks.append(
                    Check(
                        key,
                        case,
                        "error",
                        f"Reference returned {sorted(result.reference.ids)}, expected {sorted(expected)}",
                    )
                )
            else:
                message = f"expected {sorted(expected)}, got {sorted(actual.ids)}"
                checks.append(Check(key, case, "pass" if expected == actual.ids else "failure", message))
    return checks


def exit_code(checks: list[Check]) -> int:
    if not checks or any(c.status == "error" for c in checks):
        return 2
    return 1 if any(c.status == "failure" for c in checks) else 0


def markdown(checks: list[Check]) -> str:
    passed = sum(c.status == "pass" for c in checks)
    failures = sum(c.status == "failure" for c in checks)
    summary = f"{passed} passed, {failures} failed, {len(checks) - passed - failures} incomplete. Exit code {exit_code(checks)}."
    lines = ["", "## Required checks", "", summary, "", "| Target | Case | Status | Detail |", "|---|---|---|---|"]
    for c in checks:
        detail = c.message.replace("|", r"\|").replace("\n", " ")
        lines.append(f"| {c.target} | {c.case} | {c.status} | {detail} |")
    return "\n".join(lines) + "\n"


def xml_report(suite: ET.Element) -> str:
    """Keep forbidden XML 1.0 characters visible as escapes in names and messages."""
    return re.sub(
        r"[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]",
        lambda match: match[0].encode("unicode_escape").decode("ascii"),
        ET.tostring(suite, encoding="unicode"),
    )


def junit(checks: list[Check]) -> str:
    suite = ET.Element(
        "testsuite",
        name="filter-diff",
        tests=str(len(checks)),
        failures=str(sum(c.status == "failure" for c in checks)),
        errors=str(sum(c.status == "error" for c in checks)),
    )
    for c in checks:
        test = ET.SubElement(suite, "testcase", classname=c.target, name=c.case)
        if c.status != "pass":
            ET.SubElement(test, c.status, message=c.message)
    return xml_report(suite)
