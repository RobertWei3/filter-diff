"""Verify archived evidence or build a local report."""

import argparse
import sys
from pathlib import Path

from .evidence import DATA, encode, read, require
from .report import build, load


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, prog="filter-diff-compat")
    cmds = parser.add_subparsers(dest="action", required=True)
    audit = cmds.add_parser("audit")
    audit.add_argument("root", type=Path)
    render = cmds.add_parser("build")
    render.add_argument("--from", dest="bundle", type=Path, default=DATA)
    probe = cmds.add_parser("capture")
    probe.add_argument("profile", choices=("ecosystem", "memory", "release"))
    probe.add_argument("--axis")
    probe.add_argument("--version")
    probe.add_argument("--ledger", type=Path)
    render.add_argument("--ledger", type=Path)
    render.add_argument("--capture", type=Path, action="append")
    for p in (render, audit, probe):
        p.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == "capture":
            from .capture import execute

            return execute(args)
        if args.action == "audit":
            from .history import audit

            result = audit(args.root)
            require(
                encode(result) == read(DATA / "history.json"),
                "Reviewed history differs",
            )
            print(result["audit"])
            return build(args.out, [result])
        if args.capture or args.ledger:
            from .capture import imported

            require(args.capture and args.ledger and args.bundle == DATA)
            return build(
                args.out, imported(args.capture, args.ledger), private_capture=True
            )
        return build(args.out, load(args.bundle))
    except Exception as error:  # noqa: BLE001 - never echo private paths or error messages
        print(
            "Incomplete evidence or output error:",
            type(error).__name__,
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
