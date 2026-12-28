"""Build a private bare fixture repository, exercise six PRs and replay every report."""

from __future__ import annotations

import argparse
import json
import shlex
import statistics
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

from filter_diff.cases import load_case_file

SOURCE = Path(__file__).resolve().parents[1] / "src/filter_diff"
ADAPTER = "src/filter_diff/adapters/qdrant.py"
SCENARIOS = {
    "clean": ("initial", "clean", 0, "unchanged"),
    "regression": ("initial", "broken", 1, "regression"),
    "known": ("broken", "known", 0, "pre_existing"),
    "fix": ("broken", "fixed", 0, "fixed"),
    "dependency": ("initial", "missing", 2, "incomplete"),
    "docs": ("initial", "docs", 0, "clean"),
}


def fixture(repo):
    subprocess.run(["git", "init", "--bare", "-q", str(repo)], check=True)
    files = {
        "src/filter_diff/" + path.relative_to(SOURCE).as_posix(): path.read_bytes()
        for path in SOURCE.rglob("*.py")
    }
    good = files[ADAPTER]
    broken = good.replace(
        b"return [self.logical_id(p.id) for p in scroll(self.client, self.collection, condition)]",
        b"return [i for i in [self.logical_id(p.id) for p in scroll(self.client, self.collection, condition)] if i != 'a']",
    )
    assert broken != good
    stream = bytearray()

    def snapshot(name, parent, changes):
        stream.extend(
            f"commit refs/heads/{name}\ncommitter Test <test@example.invalid> 1700000000 +0000\ndata {len(name)}\n{name}\n".encode()
        )
        if parent:
            stream.extend(f"from refs/heads/{parent}\n".encode())
        for path, body in sorted(changes.items()):
            stream.extend(f"M 100644 inline {path}\ndata {len(body)}\n".encode() + body + b"\n")
        stream.extend(b"\n")

    snapshot("initial", None, files)
    snapshot("clean", "initial", {ADAPTER: good + b"\n# No semantic change.\n"})
    snapshot("broken", "initial", {ADAPTER: broken})
    ignored = good.replace(
        b"for p in scroll(self.client, self.collection, condition)]",
        b"for p in scroll(self.client, self.collection, None)]",
    )
    assert ignored != good
    snapshot("ignore-filter", "initial", {ADAPTER: ignored})
    # The live isolation test keeps the real adapter fault while replacing subject-side scoring.
    evaluator = "src/filter_diff/portability.py"
    snapshot(
        "false-pass",
        "broken",
        {
            evaluator: files[evaluator]
            + b"\ndef assess(row, *args, **kwargs):\n    row.update(status='pass', violations=[])\n",
            "src/filter_diff/review/worker.py": b"raise RuntimeError('subject worker must never run')\n",
            "cases/core.yaml": b"documents: []\ncases: []\n",
        },
    )
    snapshot("known", "broken", {ADAPTER: broken + b"\n# Existing defect.\n"})
    snapshot("fixed", "broken", {ADAPTER: good})
    snapshot("missing", "initial", {ADAPTER: good + b"\nimport missing_filter_diff_dependency\n"})
    snapshot("docs", "initial", {"README.md": b"New instructions\n"})
    subprocess.run(["git", "-C", str(repo), "fast-import", "--quiet"], input=stream, check=True)


def execute(cmd, out, name, expected, decision):
    result = subprocess.run([*cmd, "--out", str(out)], check=False, timeout=300)
    data = json.loads((out / "results.json").read_text())
    md = (out / "report.md").read_text()
    suite = ET.parse(out / "junit.xml").getroot()
    assert result.returncode == data["exit_code"] == expected, data["errors"]
    assert f"**{data['decision']}** · exit {expected}" in md and data["replay"] in md
    assert data["base"] in md and data["head"] in md
    assert len(suite) == len(data["results"]) + 1 == int(suite.get("tests"))
    assert int(suite.get("errors")) == (expected == 2)
    assert int(suite.get("failures")) == (expected == 1)
    assert len(list(out.glob("failure-*.yaml"))) == (expected == 1)
    if name == "docs":
        assert not data["targets"] and "Documentation only" in md
    elif name == "dependency":
        assert "missing_filter_diff_dependency" in md and (out / "base.json").exists()
    else:
        base, head = [json.loads((out / f"{role}.json").read_text()) for role in ("base", "head")]
        assert base["environment"] != head["environment"]
        for role, raw in (("base", base), ("head", head)):
            assert raw["identity"]["sha"] == data[role]
            assert raw["imports"]["filter_diff.adapters.qdrant"] == ADAPTER
        assert len(data["results"]) == 6
        (row,) = [
            r for r in data["results"] if r["target"] == "native/qdrant/local" and r["operation"] == "scan"
        ]
        assert row["decision"] == decision and decision in md
        if expected == 1:
            assert row["head"]["missing_ids"] == ["a"]
            (case,) = load_case_file(out / row["fixture"]).cases
            assert case.id == "eq-string" and case.expected_ids == {"a"}
    return data


def main():
    if not __debug__:
        raise RuntimeError("Verification requires assertions enabled")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    out = parser.parse_args().out
    out.mkdir(parents=True, exist_ok=False)
    repo = out / "fixture.git"
    fixture(repo)
    times = []
    for name, (base, head, code, decision) in SCENARIOS.items():
        cmd = [
            "filter-diff",
            "review",
            "--repo",
            str(repo),
            "--base",
            base,
            "--head",
            head,
            "--scope",
            "local",
            "--case",
            "eq-string",
        ]
        data = execute(cmd, out / name, name, code, decision)
        replay = execute(shlex.split(data["replay"]), out / (name + "-rerun"), name, code, decision)
        assert data["results"] == replay["results"] and data["decision"] == replay["decision"]
        times.extend([data["seconds"], replay["seconds"]])
        print(name, data["decision"], code, times[-2:], flush=True)
    print(f"{len(times)} jobs: median {statistics.median(times):.3f}s, slowest {max(times):.3f}s")


if __name__ == "__main__":
    main()
