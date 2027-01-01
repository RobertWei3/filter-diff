"""Explicit offline history commands."""

import os
import sys
from importlib.metadata import PackageNotFoundError
from pathlib import Path
from subprocess import SubprocessError
from unittest.mock import patch
from zipfile import BadZipFile

from filter_diff.compat.evidence import decode, encode, read
from filter_diff.review.report import junit, text

from . import engine
from .diagnosis import diagnose


def register(sub):
    root = sub.add_parser("history", help="import, reconcile and compare evidence")
    commands = root.add_subparsers(dest="action", required=True)
    for action in ("reduce", "replay"):
        cmd = commands.add_parser(action)
        cmd.add_argument("--from", dest="source", type=Path, required=True)
        if action == "reduce":
            cmd.add_argument("--store", type=Path)
            cmd.add_argument("--receipt", type=Path, action="append", default=[])
            cmd.add_argument("--kind", choices=("storage", "semantic"), required=True)
            cmd.add_argument("--out", type=Path, required=True)
    for mode in ("import", "compare", "reconcile"):
        cmd = commands.add_parser(mode)
        cmd.add_argument("--store", type=Path, required=True)
        cmd.add_argument("--receipt", type=Path, action="append", default=[])
        if mode == "import":
            cmd.add_argument(
                "--from",
                dest="source",
                required=True,
                help="bundled, pinned hosted ZIP or private review directory with --receipt",
            )
        else:
            cmd.add_argument("--out", type=Path, required=True)
        if mode == "compare":
            cmd.add_argument("--baseline", required=True)
            cmd.add_argument("--candidate", required=True)
            cmd.add_argument(
                "--axis", choices=("none", "source", "sdk"), default="source"
            )
    cmd = sub.add_parser(
        "diagnose", help="verify comparison and locate observable deviations"
    )
    cmd.add_argument("--receipt", type=Path, action="append", default=[])
    cmd.add_argument("--store", type=Path)
    cmd.add_argument("--from", dest="source", type=Path, required=True)
    cmd.add_argument("--out", type=Path, required=True)


def write(out, data):
    engine.safe(out).mkdir(parents=True)
    lines = ["# Evidence report", "", f"Schema {data['schema']}", ""]
    if "baseline" in data:
        lines.extend(
            [f"{data['baseline']} → {data['candidate']} · exit {data['exit_code']}", ""]
        )
    if data.get("incomplete"):
        lines.append("Incomplete execution. Confirmed violations only.")
        for item in data["confirmed"]:
            lines.append(
                f"- {item['member']} · {' / '.join(item['key'])} · {item['fingerprint']}"
            )
    if "results" in data:
        (out / "junit.xml").write_text(junit(data))
        lines.extend(
            [
                " | ".join(f"{name} {n}" for name, n in sorted(data["counts"].items())),
                "",
                "| Side | Pass | Observed | Failure | Inapplicable | Error |",
                "|---|---:|---:|---:|---:|---:|",
                *[
                    "| "
                    + role
                    + " | "
                    + " | ".join(
                        str(counts.get(k, 0))
                        for k in (
                            "pass",
                            "observed",
                            "failure",
                            "inapplicable",
                            "error",
                        )
                    )
                    + " |"
                    for role, counts in zip(("Baseline", "Candidate"), data["outcomes"])
                ],
                "",
                "Comparison is " + data["comparability"] + ".",
                *[text(v) for v in data["review"]],
                "",
            ]
        )
        for r in data["results"]:
            if r["decision"] != "unchanged" or r["changed"]:
                lines.append(
                    f"- {' / '.join(engine.decisions.identity(r))} · {r['decision']} · {r['outputs'][1]}"
                )
    elif "ledger" in data:
        lines.extend(
            [
                "## Hosted failure ledger",
                "",
                " · ".join(f"{n} {name}" for name, n in sorted(data["kinds"].items())),
                " · ".join(
                    f"{name} {n}" for name, n in sorted(data["backends"].items())
                ),
                "",
                "| Target | Operation | Dataset | Case | Failure | Matches | Fingerprint prefix |",
                "|---|---|---|---|---|---:|---|",
            ]
        )
        for r in data["ledger"]:
            lines.append(
                f"| {' | '.join(r['key'])} | {r['kind']} | {len(r['matches'])}/4 | {r['fingerprint'][:16]} |"
            )
        lines.extend(["", "## Legal ranking differences", ""])
        for d in data["differences"]:
            lines.append(
                f"- {' → '.join(d['pair'])} · {' / '.join(d['key'])} · {d['before']} → {d['after']}"
            )
    elif "diagnoses" in data:
        for r in data["diagnoses"]:
            lines.extend(
                [
                    f"### {' / '.join(r['key'])}",
                    f"{r['category']} ({r['confidence']}) · {r['boundary']} · [evidence](comparison.json{r['evidence']})",
                    "",
                    "Observed " + text(r["observation"])[:400],
                    "",
                    r["next_action"],
                    *([r["related_probe"]["test"]] if r.get("related_probe") else []),
                    "",
                ]
            )
    (out / "report.md").write_text("\n".join(lines) + "\n")
    engine.append(out / "results.json", encode(data))
    return data.get("exit_code", 0)


def main(args):
    try:
        if args.command == "diagnose":
            if args.source.is_dir():
                from .partial import check

                (receipt,) = args.receipt
                return write(args.out, check(args.source, receipt))
            pair = engine.verify(
                decode(read(engine.safe(args.source))),
                engine.load(args.store, args.receipt) if args.store else None,
            )
            result = diagnose(pair)
            code = write(args.out, result)
            engine.append(args.out / "comparison.json", encode(pair))
            return code
        if args.action in ("replay", "reduce"):
            with patch.dict(
                os.environ,
                HAYSTACK_TELEMETRY_ENABLED="false",
                ANONYMIZED_TELEMETRY="False",
                LANGSMITH_TRACING="false",
                LANGCHAIN_TRACING_V2="false",
                HF_HUB_OFFLINE="1",
            ):
                from . import experiments

                data = decode(read(engine.safe(args.source)))
                if args.action == "replay":
                    return experiments.repeat(data)
                return experiments.generate(
                    engine.verify(
                        data,
                        engine.load(args.store, args.receipt) if args.store else None,
                    ),
                    args.kind,
                    engine.safe(args.out),
                )
        if args.action == "import":
            if args.receipt:
                from .local import admit

                (receipt,) = args.receipt
                if (
                    engine.safe(receipt)
                    .resolve()
                    .is_relative_to(engine.safe(args.store).resolve())
                ):
                    raise ValueError("Receipt must be independent")
                runs = admit(Path(args.source), receipt)
                engine.install(args.store, runs)
                print("Imported", *runs)
                return 0
            blob = (
                None
                if args.source == "bundled"
                else read(engine.safe(Path(args.source)))
            )
            runs = engine.bundled(blob)
            engine.install(args.store, runs)
            print("Imported", *runs)
            return 0
        runs = engine.load(args.store, args.receipt)
        if args.action == "reconcile":
            return write(args.out, engine.reconcile(runs))
        return write(
            args.out, engine.compare(runs, args.baseline, args.candidate, args.axis)
        )
    except (
        ValueError,
        TypeError,
        OSError,
        KeyError,
        IndexError,
        AttributeError,
        RecursionError,
        BadZipFile,
        ImportError,
        PackageNotFoundError,
        SubprocessError,
        RuntimeError,
        OverflowError,
    ) as exc:
        print(
            "Incomplete evidence.",
            str(exc)
            if isinstance(exc, ValueError) and str(exc).startswith("Expected one run")
            else type(exc).__name__,
            file=sys.stderr,
        )
        return 2
