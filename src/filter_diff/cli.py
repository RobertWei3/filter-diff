"""Run differential comparisons or enforce explicit document ID expectations."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from contextlib import ExitStack
from dataclasses import asdict
from pathlib import Path

import yaml

from filter_diff import checks
from filter_diff.adapters.haystack import REFERENCE, TARGETS
from filter_diff.cases import CATALOG, SUITES, CaseFileError, load_suite
from filter_diff.report import render_markdown
from filter_diff.runner import run, source_revision, to_jsonable
from filter_diff.services import handle_termination

DEFAULT_CASES = CATALOG / "core.yaml"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="filter-diff", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p_run = sub.add_parser("run", help="run cases and write a report")
    inputs = p_run.add_mutually_exclusive_group()
    inputs.add_argument("--cases", type=Path)
    inputs.add_argument("--suite", choices=SUITES, default="core")
    p_run.add_argument("--case", help="select one ID from the suite")
    p_run.add_argument(
        "--targets",
        default=",".join(k for k, cls in TARGETS.items() if cls.mode == "embedded"),
        help="comma-separated target keys (default: embedded stores)",
    )
    p_run.add_argument("--out", type=Path, default=Path("report"))
    p_run.add_argument("--check", action="store_true", help="enforce expected_ids and write junit.xml")
    sub.add_parser("targets", help="list available targets")
    args = parser.parse_args(argv)
    if args.command == "targets":
        print(f"{REFERENCE.key}  (reference)")
        for key in TARGETS:
            print(key)
        return 0

    keys = [k.strip() for k in args.targets.split(",") if k.strip()]
    unknown = [k for k in keys if k not in TARGETS]
    if unknown:
        parser.error(f"unknown target(s): {', '.join(unknown)}")
    if not keys or len(set(keys)) != len(keys):
        parser.error("select at least one target and list each target only once")
    try:
        datasets = load_suite(args.suite, args.cases, args.case)
    except (OSError, yaml.YAMLError, CaseFileError) as exc:
        print(f"Invalid case selection: {exc}", file=sys.stderr)
        return 2
    if args.check and not any(c.expected_ids is not None for d in datasets.values() for c in d.cases):
        print("--check requires at least one case with expected_ids", file=sys.stderr)
        return 2

    targets = [TARGETS[k]() for k in keys]
    try:
        with handle_termination(), ExitStack() as stack:
            for target in targets:
                stack.enter_context(target.session())
            runs = {name: run(data, REFERENCE(), targets) for name, data in datasets.items()}
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        print(f"Execution or cleanup failed: {exc}", file=sys.stderr)
        return 2

    args.out.mkdir(parents=True, exist_ok=True)
    reports = []
    results = []
    fixtures = {}
    for name, rr in runs.items():
        reports.append(f"# Dataset `{name}`\n\n" + render_markdown(rr))
        encoded = to_jsonable(rr)
        catalog = args.cases or CATALOG / f"{name}.yaml"
        encoded["case_sha256"] = hashlib.sha256(catalog.read_bytes()).hexdigest()
        results.extend(dict(row, dataset=name) for row in encoded.pop("results"))
        fixtures[name] = encoded
    data = dict(
        next(iter(fixtures.values())),
        datasets=fixtures,
        results=results,
        harness_revision=source_revision(Path(__file__)),
    )
    status = 2 if any(rr.reference.skipped_reason for rr in runs.values()) else 0
    if args.check:
        required = [c for rr in runs.values() for c in checks.evaluate(rr)]
        status = checks.exit_code(required)
        data["checks"] = [asdict(c) for c in required]
        reports.insert(0, checks.markdown(required))
        (args.out / "junit.xml").write_text(checks.junit(required), encoding="utf-8")
        print(f"{len(required)} required checks, {sum(c.status != 'pass' for c in required)} not passed")
    data["exit_code"] = status
    (args.out / "report.md").write_text("\n".join(reports), encoding="utf-8")
    (args.out / "results.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{len(results)} cases x {len(keys)} targets -> {args.out / 'report.md'}")
    return status


if __name__ == "__main__":
    sys.exit(main())
