"""Run every case on the reference and on each target."""

from __future__ import annotations

import inspect
import platform
import subprocess
from contextlib import ExitStack
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path
from typing import Any

from filter_diff.adapters.base import Target
from filter_diff.compare import classify, meta_changes
from filter_diff.model import CaseFile, CaseResult, Outcome


@dataclass
class TargetInfo:
    key: str
    title: str
    mode: str = "embedded"
    limitations: dict[str, str] = field(default_factory=dict)
    source_revision: str | None = None
    image: str | None = None
    server_version: str | None = None
    failure_stage: str | None = None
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


def source_revision(source: Path) -> str | None:
    try:
        return subprocess.check_output(
            ["git", "-C", str(source.parent), "rev-parse", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=3,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return None


def _prepare(target: Target, case_file: CaseFile) -> TargetInfo:
    info = TargetInfo(
        key=target.key,
        title=target.title,
        mode=target.mode,
        limitations=target.limitations,
        versions=_versions(target.packages),
    )
    stage = "setup"
    try:
        info.rejected = target.setup(case_file.documents)
        if getattr(target, "store", None) is not None:
            source = Path(inspect.getfile(type(target.store)))
            if "site-packages" not in source.parts and source.is_file():
                info.source_revision = source_revision(source)
        stage = "read_back"
        stored = target.read_back()
    except Exception as exc:  # noqa: BLE001 - missing package, failed connection, ...
        info.failure_stage = stage
        info.skipped_reason = f"{type(exc).__name__}: {exc}"
        return info
    finally:
        server = getattr(target, "sandbox", None)
        if server:
            info.image = server.service.image
            info.server_version = server.version
    for extra in stored.keys() - {doc.id for doc in case_file.documents}:
        info.storage_changes[extra] = {"*": "unexpected document after write"}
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
    started_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    with ExitStack() as cleanup:
        for t in [reference, *targets]:
            cleanup.callback(t.teardown)
        ref_info = _prepare(reference, case_file)
        infos = [_prepare(t, case_file) for t in targets]
        results = []
        for case in case_file.cases:
            ref = (
                Outcome(error_type="ReferenceUnavailable", error_message=ref_info.skipped_reason, stage="setup")
                if ref_info.skipped_reason
                else reference.run(case.filter)
            )
            cr = CaseResult(case=case, reference=ref)
            for target, info in zip(targets, infos):
                if info.skipped_reason:
                    continue
                outcome = target.run(case.filter)
                cr.targets[target.key] = outcome
                cr.verdicts[target.key] = classify(ref, outcome)
            results.append(cr)

    return RunResult(
        started_at=started_at,
        python=platform.python_version(),
        reference=ref_info,
        targets=infos,
        results=results,
    )


def to_jsonable(run_result: RunResult) -> dict[str, Any]:
    def outcome(o):
        return {
            "stage": o.stage,
            "ids": sorted(o.ids) if o.ids is not None else None,
            "error_type": o.error_type,
            "error_message": o.error_message,
            "explicit_error": o.explicit_error,
        }

    def info(i: TargetInfo):
        details = asdict(i)
        details["capabilities"] = {
            "metadata_filter": True,
            "read_back": True,
            "limitations": details.pop("limitations"),
        }
        return details

    return {
        "started_at": run_result.started_at,
        "python": run_result.python,
        "reference": info(run_result.reference),
        "targets": [info(i) for i in run_result.targets],
        "results": [
            {
                "case": {
                    "id": r.case.id,
                    "group": r.case.group,
                    "filter": r.case.filter,
                    "why": r.case.why,
                    "expected_ids": sorted(r.case.expected_ids) if r.case.expected_ids is not None else None,
                },
                "reference": outcome(r.reference),
                "targets": {k: {**outcome(o), "verdict": r.verdicts[k].value} for k, o in r.targets.items()},
            }
            for r in run_result.results
        ],
    }
