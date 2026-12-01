"""Command line entry point: `filter-diff run` and `filter-diff targets`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from filter_diff.adapters.haystack import REFERENCE, TARGETS
from filter_diff.cases import load_case_file
from filter_diff.report import render_markdown
from filter_diff.runner import run, to_jsonable

DEFAULT_CASES = Path(__file__).resolve().parents[2] / "cases" / "core.yaml"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="filter-diff", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="run cases and write a report")
    p_run.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    p_run.add_argument(
        "--targets",
        default=",".join(TARGETS),
        help="comma-separated target keys (default: all). See `filter-diff targets`.",
    )
    p_run.add_argument("--out", type=Path, default=Path("report"))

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

    case_file = load_case_file(args.cases)
    result = run(case_file, REFERENCE(), [TARGETS[k]() for k in keys])

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "report.md").write_text(render_markdown(result), encoding="utf-8")
    (args.out / "results.json").write_text(
        json.dumps(to_jsonable(result), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"{len(case_file.cases)} cases x {len(keys)} targets -> {args.out / 'report.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
