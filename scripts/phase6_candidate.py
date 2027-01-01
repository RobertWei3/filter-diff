"""Local-only review of a single cleanly exported, uncommitted subject tree."""

import argparse
import io
import os
import shlex
import stat
import subprocess
import zipfile
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from filter_diff.cli import main
from filter_diff.compat.evidence import digest, encode, read, require, sha
from filter_diff.history.archive import NAMES
from filter_diff.history.engine import append
from filter_diff.history.local import project
from filter_diff.history.partial import preserve
from filter_diff.portability import harness_digest
from filter_diff.review import command, observations, plan

BASE = "e7c6ce992375a3e8f5014d301920f4b3c8d0849d"


def snapshot(out):
    require(plan.resolve(Path("."), "HEAD") == BASE)
    repo = out / "subjects.git"
    subprocess.run(["git", "init", "--bare", "--quiet", repo], check=True, timeout=30)
    objects = Path(
        plan.git(".", "rev-parse", "--git-path", "objects").decode().strip()
    ).resolve()
    (repo / "objects/info/alternates").write_text(str(objects) + "\n")
    files = {}
    index = bytearray()
    for name in sorted(
        plan.git(".", "ls-files", "-co", "--exclude-standard", "-z")
        .decode()
        .split("\0")[:-1]
    ):
        path = Path(name)
        require(not name.startswith("report/") and not path.is_symlink())
        content = read(path)
        files[name] = sha(content)
        blob = (
            subprocess.check_output(
                ["git", "-C", repo, "hash-object", "-w", "--stdin"],
                input=content,
                timeout=30,
            )
            .decode()
            .strip()
        )
        mode = "100755" if path.stat().st_mode & stat.S_IXUSR else "100644"
        index.extend(f"{mode} {blob}\t{name}\0".encode())
    subprocess.run(
        ["git", "-C", repo, "update-index", "-z", "--index-info"],
        input=index,
        timeout=30,
        check=True,
    )
    tree = plan.git(repo, "write-tree").decode().strip()
    with zipfile.ZipFile(
        io.BytesIO(plan.git(repo, "archive", "--format=zip", tree))
    ) as z:
        require(
            {n: sha(z.read(n)) for n in z.namelist() if not n.endswith("/")} == files
        )
    (out / "snapshot.json").write_bytes(
        encode(
            {
                "base": BASE,
                "tree": tree,
                "files": files,
                "harness": harness_digest(),
                "launcher": sha(read(Path(__file__))),
            }
        )
    )
    return repo, tree


def verify_snapshot(expected, actual):
    require(
        read(expected) == read(actual),
        "Replay requires the identical tree, launcher and harness",
    )


def execute(out, alternate, expected=None):
    require(Path.cwd().resolve() == Path(__file__).resolve().parents[1])
    require(
        not any(
            os.getenv(k)
            for k in (
                "GIT_INDEX_FILE",
                "GIT_DIR",
                "GIT_WORK_TREE",
                "GIT_OBJECT_DIRECTORY",
            )
        )
    )
    out.mkdir(parents=True)
    repo, tree = snapshot(out)
    manifest = out / "snapshot.json"
    if expected is not None:
        verify_snapshot(expected, manifest)

    def replay(args, data):
        return shlex.join(
            [
                "python",
                "scripts/phase6_candidate.py",
                "--verify-snapshot",
                str(manifest),
                "--alternate-site",
                str(alternate),
                "--out",
                str(out.with_name(out.name + "-replay")),
            ]
        )

    resolve, legacy = plan.resolve, observations.legacy

    def subject(path, ref):
        if ref == tree:
            require(path == repo and plan.git(repo, "cat-file", "-t", ref) == b"tree\n")
            return tree
        return resolve(path, ref)

    def capture(key, dataset, record, server, versions):
        return dict(
            legacy(key, dataset, record, server, versions),
            history_readback=record["stored"],
        )

    original_pair = command.run_pair

    def guarded(args, data, dest, datasets, hashes):
        try:
            return original_pair(args, data, dest, datasets, hashes)
        except (KeyboardInterrupt, SystemExit):
            interrupted = {k: data[k] for k in ("base", "head", "config") if k in data}
            interrupted.update(exit_code=2, errors=["Interrupted"])
            append(dest / "results.json", encode(interrupted))
            preserve(dest, dest.with_suffix(".partial.json"))
            raise

    codes = []
    for label, base in (("full", BASE), ("sweep", tree)):
        dest = out / label
        args = [
            "review",
            "--repo",
            str(repo),
            "--base",
            base,
            "--head",
            tree,
            "--scope",
            "full",
            "--suite",
            "all",
            "--behaviors",
            "64",
            "--timeout",
            "540",
            "--out",
            str(dest),
        ]
        if label == "sweep":
            args += ["--head-site", str(alternate)]
        with (
            patch.object(plan, "resolve", subject),
            patch.object(command, "replay", replay),
            patch.object(command, "run_pair", guarded),
            patch.object(observations, "legacy", capture),
        ):
            code = main(args)
        codes.append(code)
        (out / (label + ".exit")).write_text(str(code))
        if code == 2:
            preserve(dest, out / (label + ".partial.json"))
            continue
        members = {k: read(dest / k) for k in NAMES}
        receipt = {
            "run": "local-" + uuid4().hex,
            "base": base,
            "head": tree,
            "sweep": label == "sweep",
            "exit": code,
            "members": {k: sha(v) for k, v in members.items()},
            "readback_required": True,
        }
        runs = project(members, receipt)
        receipt["runs"] = {k: digest(v) for k, v in runs.items()}
        (out / (label + ".receipt.json")).write_bytes(encode(receipt))
    return next((i for i in (2, 1, 3) if i in codes), 0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--alternate-site", required=True, type=Path)
    parser.add_argument("--verify-snapshot", type=Path)
    options = parser.parse_args()
    try:
        raise SystemExit(
            execute(
                options.out.resolve(),
                options.alternate_site.resolve(strict=True),
                options.verify_snapshot,
            )
        )
    except (
        OSError,
        ValueError,
        RuntimeError,
        LookupError,
        TypeError,
        subprocess.SubprocessError,
    ) as error:
        print("Candidate verification incomplete.", type(error).__name__)
        raise SystemExit(2) from None
