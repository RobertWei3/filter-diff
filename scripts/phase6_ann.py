"""Predeclared build-level screen and optional pinned Docker experiment."""

import argparse
import re
import subprocess
import sys
from pathlib import Path

from filter_diff.compat.evidence import decode, encode, read, require
from filter_diff.history.engine import manifest, safe
from filter_diff.history.experiments import alert, frozen, summary
from filter_diff.services import QDRANT, Sandbox, docker, handle_termination


class ContractFailure(Exception):
    """A verifier persisted a contract violation before exiting."""


def bounded(argv, folder, timeout=1800):
    """Let the verifier unwind first, then recheck only its owned server."""
    with handle_termination():
        process = subprocess.Popen(argv)
        try:
            code = process.wait(timeout=timeout)
            if code == 1 and (folder / "violation.json").is_file():
                finding = decode(read(folder / "violation.json"))
                require(finding["status"] == "failure" and finding["violations"])
                raise ContractFailure(folder.name)
            if code:
                raise subprocess.CalledProcessError(code, argv)
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=50)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=10)
            path = folder / "owner.txt"
            if path.exists():
                name = read(path).decode()
                require(re.fullmatch("filter-diff-qdrant-[a-f0-9]{32}", name))
                server = Sandbox("qdrant")
                server.name = name
                server.close()
                require(
                    not docker(
                        "ps", "-aq", "--filter", "label=filter-diff.owner=" + name
                    )
                )


def live(out, alternate):
    script = Path(__file__).with_name("verify_ann_paths.py")
    builds = []
    reindexed = []
    collections = []
    groups = []
    names = set()
    for i in range(4):
        folder = out / f"round-{i}"
        writer, other = (
            (sys.executable, alternate) if i % 2 == 0 else (alternate, sys.executable)
        )
        bounded(
            [
                writer,
                script,
                "--alternate-python",
                other,
                "--seed",
                str(61 + i),
                "--rebuilds",
                "8",
                "--reindex-cycles",
                "2",
                "--out",
                folder,
            ],
            folder,
        )
        raw = decode(read(folder / "observations.json"))
        require(
            raw["writer_sdk"] == ("1.20.0", "1.21.0")[i % 2]
            and raw["image"] == QDRANT.image
        )
        require(len(raw["rows"]) == 40)
        for row in raw["rows"]:
            require(row["name"] not in names)
            names.add(row["name"])
        ids = [
            [v[0] for v in row["queries"]["ann"]["hits"]]
            for row in raw["rows"]
            if row["profile"] == "langchain/default"
        ]
        require(len(ids) == 8)
        for profile in (
            "langchain/default",
            "langchain/single",
            "native/default",
            "native/batched",
            "langchain/spread",
        ):
            rows = [r for r in raw["rows"] if r["profile"] == profile]
            require(len(rows) == 8)
            ranks = [[v[0] for v in r["queries"]["ann"]["hits"]] for r in rows]
            groups.append(
                dict(
                    session=i,
                    writer=raw["writer_sdk"],
                    profile=profile,
                    **summary(ranks),
                )
            )
            for r in rows:
                collections.append(
                    {
                        "name": r["name"],
                        "profile": profile,
                        "session": i,
                        "writer": raw["writer_sdk"],
                        "points": r["points"],
                    }
                )
                if profile == "langchain/default":
                    require(len(r["states"]) == 4)
                    for state in r["states"][1::2]:
                        require(
                            state["points"] == r["points"]
                            and state["index"]["config"] == r["index"]["config"]
                        )
                        reindexed.append(
                            [v[0] for v in state["queries"]["ann"]["hits"]]
                        )
        builds.extend(ids)
    dependent = summary(reindexed)
    dependent.pop("independent_interval")
    return {
        "groups": groups,
        "collections": collections,
        "restored": dependent,
        "default": summary(builds),
        "rankings": builds,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument(
        "--alternate-python", type=Path, help="Opt in to a fresh Docker experiment"
    )
    args = parser.parse_args()
    path = Path(__file__).resolve().parents[1] / "docs/repro/phase5-ann.json"
    data = decode(read(path, manifest()[path.name]))
    report = frozen(data)
    safe(args.out).mkdir(parents=True)
    (args.out / "frozen.json").write_bytes(encode(report))
    if args.alternate_python:
        try:
            result = live(args.out, args.alternate_python)
        except ContractFailure as failure:
            (args.out / "failure.json").write_bytes(
                encode(
                    {
                        "exit_code": 1,
                        "evidence": f"{failure.args[0]}/violation.json",
                        "statistics": "not evaluated",
                    }
                )
            )
            return 1
        except (
            subprocess.SubprocessError,
            ValueError,
            OSError,
            RuntimeError,
            LookupError,
        ) as exc:
            (args.out / "incomplete.json").write_bytes(
                encode(
                    {
                        "exit_code": 2,
                        "error": type(exc).__name__,
                        "confirmed": [
                            str(p.relative_to(args.out))
                            for p in sorted(args.out.glob("round-*/violation.json"))
                        ],
                    }
                )
            )
            return 2
        before = [
            ids for r in data["runs"][:4] for ids in r["profiles"]["langchain/default"]
        ]
        result["independence_assumed_screen"] = alert(before, result["rankings"])
        result["alert"] = alert(before, result["rankings"], confounded=True)
        result["confounders"] = [
            "Writer assignment is clustered by server session. Independent graph construction cannot identify an SDK effect."
        ]
        result["delta"] = result["default"]["mean"] - report["default"]["mean"]
        (args.out / "fresh.json").write_bytes(encode(result))
    print(report["default"], report["restored"])


if __name__ == "__main__":
    raise SystemExit(main())
