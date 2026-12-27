"""Replay two pinned fixes from a trusted local haystack-core-integrations clone."""

from __future__ import annotations

import argparse
import io
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

FIXES = {
    "faiss": ("2c67c4d9ec7cb8ff43efe835b20b9e2f4eaafd36", "nested-key", []),
    "qdrant": ("01d363fb874baaf90917325312a0cf22bc212084", "in-empty-list", list("abcde")),
}


def run_revision(repo: Path, out: Path, store: str, revision: str) -> tuple[str, int, dict]:
    git = ["git", "-C", str(repo)]
    sha = subprocess.check_output([*git, "rev-parse", revision], text=True).strip()
    path = f"integrations/{store}/src"
    archive = subprocess.check_output([*git, "archive", "--format=zip", sha, path])
    with tempfile.TemporaryDirectory() as temp:
        with zipfile.ZipFile(io.BytesIO(archive)) as source:
            source.extractall(temp)
        src = Path(temp, path)
        # Import in the same interpreter as the CLI to guard against accidentally testing the installed wheel.
        entry = """
import importlib, sys
from pathlib import Path
source, store = sys.argv[1:3]
sys.path.insert(0, source)
module = importlib.import_module(f'haystack_integrations.document_stores.{store}')
if not Path(module.__file__).resolve().is_relative_to(Path(source).resolve()):
    raise RuntimeError(f'Unexpected source: {module.__file__}')
from filter_diff.cli import main
raise SystemExit(main(sys.argv[3:]))
"""
        destination = out / store / sha
        command = [
            sys.executable,
            "-c",
            entry,
            str(src),
            store,
            "run",
            "--check",
            "--targets",
            f"haystack/{store}",
            "--out",
            str(destination),
        ]
        env = dict(os.environ, OMP_NUM_THREADS="1", HAYSTACK_TELEMETRY_ENABLED="false")
        result = subprocess.run(command, env=env, cwd=temp, timeout=120, check=False)
        if result.returncode not in (0, 1):
            raise RuntimeError(f"{store} {sha} did not complete (exit {result.returncode})")
        data = json.loads((destination / "results.json").read_text())
        for run in (data, *data["datasets"].values()):
            run["targets"][0]["source_revision"] = sha
        (destination / "results.json").write_text(json.dumps(data, ensure_ascii=False, indent=2))
        return sha, result.returncode, data


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path, help="trusted haystack-core-integrations checkout")
    parser.add_argument("--out", type=Path, default=Path("report/replay"))
    args = parser.parse_args()
    out = args.out.resolve()
    for store, (fix, case, old_ids) in FIXES.items():
        for revision, expected_exit in [(fix + "^", 1), (fix, 0)]:
            sha, code, data = run_revision(args.repo.resolve(), out, store, revision)
            row = next(r for r in data["results"] if r["case"]["id"] == case)
            actual = row["targets"][f"haystack/{store}"]["ids"]
            expected = old_ids if expected_exit else (["e"] if store == "faiss" else [])
            failed = [c["case"] for c in data["checks"] if c["status"] != "pass"]
            if code != expected_exit or actual != expected or failed != ([case] if expected_exit else []):
                raise RuntimeError(f"{store} {sha}: unexpected exit {code}, IDs {actual}, failures {failed}")
            print(f"{store} {sha[:9]} {case}: IDs {actual}, exit {code} (verified)", flush=True)


if __name__ == "__main__":
    main()
