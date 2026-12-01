"""Run every case on the reference and on each target."""

from __future__ import annotations

import platform
from dataclasses import dataclass, field
from datetime import datetime, timezone
from importlib import metadata
from typing import Any

from filter_diff.adapters.base import Target
from filter_diff.compare import classify, meta_changes
from filter_diff.model import CaseFile, CaseResult


@dataclass
class TargetInfo:
    key: str
    title: str
    versions: dict[str, str] = field(default_factory=dict)
    rejected: dict[str, str] = field(default_factory=dict)  # doc id -> error
    storage_changes: dict[str, dict[str, str]] = field(default_factory=dict)  # doc id -> {key: change}
    skipped_reason: str | None = None  # set if the target could not run at all


@dataclass
class RunResult:
    started_at: str
    python: str
    reference: TargetInfo
    targets: list[TargetInfo]
    results: list[CaseResult]


def _versions(packages: tuple[str, ...]) -> dict[str, str]:
    out = {}
    for p in packages:
        try:
            out[p] = metadata.version(p)
        except metadata.PackageNotFoundError:
            out[p] = "not installed"
    return out


def _prepare(target: Target, case_file: CaseFile) -> TargetInfo:
    info = TargetInfo(key=target.key, title=target.title, versions=_versions(target.packages))
    try:
        info.rejected = target.setup(case_file.documents)
        stored = target.read_back()
    except Exception as exc:  # noqa: BLE001 - missing package, failed connection, ...
        info.skipped_reason = f"{type(exc).__name__}: {exc}"
        return info
    for doc in case_file.documents:
        if doc.id in info.rejected:
            continue
        if doc.id not in stored:
            info.storage_changes[doc.id] = {"*": "document missing after write"}
            continue
        changes = meta_changes(doc.meta, stored[doc.id])
        if changes:
            info.storage_changes[doc.id] = changes
    return info


def run(case_file: CaseFile, reference: Target, targets: list[Target]) -> RunResult:
    ref_info = _prepare(reference, case_file)
    if ref_info.skipped_reason:
        raise RuntimeError(f"reference {reference.key} failed: {ref_info.skipped_reason}")

    infos = [_prepare(t, case_file) for t in targets]
    active = [(t, i) for t, i in zip(targets, infos) if not i.skipped_reason]

    results = []
    for case in case_file.cases:
        cr = CaseResult(case=case, reference=reference.run(case.filter))
        for target, _info in active:
            outcome = target.run(case.filter)
            cr.targets[target.key] = outcome
            cr.verdicts[target.key] = classify(cr.reference, outcome)
        results.append(cr)

    for t in [reference, *targets]:
        t.teardown()

    return RunResult(
        started_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        python=platform.python_version(),
        reference=ref_info,
        targets=infos,
        results=results,
    )


def to_jsonable(run_result: RunResult) -> dict[str, Any]:
    def outcome(o):
        return {
            "ids": sorted(o.ids) if o.ids is not None else None,
            "error_type": o.error_type,
            "error_message": o.error_message,
            "explicit_error": o.explicit_error,
        }

    def info(i: TargetInfo):
        return {
            "key": i.key,
            "title": i.title,
            "versions": i.versions,
            "rejected": i.rejected,
            "storage_changes": i.storage_changes,
            "skipped_reason": i.skipped_reason,
        }

    return {
        "started_at": run_result.started_at,
        "python": run_result.python,
        "reference": info(run_result.reference),
        "targets": [info(i) for i in run_result.targets],
        "results": [
            {
                "case": {"id": r.case.id, "group": r.case.group, "filter": r.case.filter, "why": r.case.why},
                "reference": outcome(r.reference),
                "targets": {k: {**outcome(o), "verdict": r.verdicts[k].value} for k, o in r.targets.items()},
            }
            for r in run_result.results
        ],
    }
