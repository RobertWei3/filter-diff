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
from filter_diff.behaviors import command as behaviors
from filter_diff.cases import CATALOG, SUITES, CaseFileError, load_suite
from filter_diff.history import command as history
from filter_diff.matrix_report import write_reports
from filter_diff.portability import OPERATIONS, REGISTRY, run_matrix
from filter_diff.report import render_markdown
from filter_diff.review import command as review
from filter_diff.runner import run, source_revision, to_jsonable
from filter_diff.services import handle_termination

DEFAULT_CASES = CATALOG / "core.yaml"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="filter-diff", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for command, help_text in (
        ("run", "run selected stores"),
        ("compare", "compare framework operations"),
    ):
        cmd = sub.add_parser(command, help=help_text)
        inputs = cmd.add_mutually_exclusive_group()
        inputs.add_argument("--cases", type=Path)
        inputs.add_argument("--suite", choices=SUITES, default="core")
        cmd.add_argument("--case", help="select one ID from the suite")
        selection = cmd.add_mutually_exclusive_group()
        selection.add_argument("--targets", help="comma-separated framework/backend keys")
        selection.add_argument("--framework", help="comma-separated comparison frameworks")
        cmd.add_argument("--mode", choices=("local", "docker", "all"))
        cmd.add_argument("--backend", choices=sorted({b for _, b, _ in REGISTRY}))
        cmd.add_argument("--operation", choices=(*OPERATIONS, "all"))
        cmd.add_argument("--out", type=Path, default=Path("report"))
        cmd.add_argument(
            "--check",
            action="store_true",
            help="enforce expected_ids and write junit.xml",
        )
    sub.add_parser("targets", help="list available targets")
    review.register(sub)
    behaviors.register(sub)
    history.register(sub)
    args = parser.parse_args(argv)
    if args.command in ("history", "diagnose"):
        return history.main(args)
    if args.command == "behaviors":
        return behaviors.main(args)
    if args.command == "review":
        return review.main(args)
    if args.command == "targets":
        print(f"{REFERENCE.key}  (reference)")
        for key in TARGETS:
            print(key)
        print("Comparison targets:")
        for (framework, backend, mode), cls in REGISTRY.items():
            operations = "vector" if cls.scan_unavailable else "scan, vector"
            print(f"{framework}/{backend}  {mode}  {operations}")
        return 0

    compare = args.command == "compare" or any(
        x is not None for x in (args.framework, args.mode, args.backend, args.operation)
    )
    available = list(dict.fromkeys(f"{f}/{b}" for f, b, _ in REGISTRY))
    if args.targets is not None:
        keys = [k.strip() for k in args.targets.split(",") if k.strip()]
        compare |= any(k in available and k not in TARGETS for k in keys)
    elif compare:
        backend = args.backend or "qdrant"
        keys = (
            [f"{f.strip()}/{backend}" for f in args.framework.split(",")]
            if args.framework is not None
            else [k for k in available if k.endswith("/" + backend)]
        )
    else:
        keys = [k for k, cls in TARGETS.items() if cls.mode == "embedded"]
    if not keys or len(set(keys)) != len(keys):
        parser.error("select at least one target and list each target only once")
    unknown = [k for k in keys if k not in (available if compare else TARGETS)]
    if unknown:
        parser.error(f"unknown target(s) for this operation: {', '.join(unknown)}")
    try:
        datasets = load_suite(args.suite, args.cases, args.case)
        inputs = [args.cases] if args.cases else [CATALOG / f"{name}.yaml" for name in datasets]
        outputs = ["results.json", "report.md"]
        if compare or args.check:
            outputs.append("junit.xml")
        for name in outputs:
            path = args.out / name
            if path.exists() and any(path.samefile(source) for source in inputs):
                raise CaseFileError(f"Output would overwrite a case file: {path}")
    except (OSError, yaml.YAMLError, CaseFileError) as exc:
        print(f"Invalid case selection: {exc}", file=sys.stderr)
        return 2
    if args.check and not any(c.expected_ids is not None for d in datasets.values() for c in d.cases):
        print("--check requires at least one case with expected_ids", file=sys.stderr)
        return 2

    if compare:
        modes = ("local", "docker") if args.mode == "all" else (args.mode or "local",)
        selection = [(*key.split("/"), mode) for key in keys for mode in modes]
        operations = OPERATIONS if args.operation in (None, "all") else (args.operation,)
        try:
            for dataset in datasets.values():
                if not dataset.documents:
                    raise ValueError("comparison requires a nonempty dataset")
                json.dumps(
                    [d.meta for d in dataset.documents] + [c.filter for c in dataset.cases],
                    allow_nan=False,
                )
            with handle_termination():
                matrix = run_matrix(datasets, selection, operations, check=args.check, custom=args.cases)
            write_reports(matrix, args.out)
        except (
            TypeError,
            ValueError,
            RuntimeError,
            OSError,
            subprocess.SubprocessError,
        ) as exc:
            print(f"Comparison or cleanup failed: {exc}", file=sys.stderr)
            return 2
        print(f"{len(matrix['results'])} cells across {len(selection)} targets -> {args.out / 'report.md'}")
        return matrix["exit_code"]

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
