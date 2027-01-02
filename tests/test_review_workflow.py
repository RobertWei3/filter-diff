"""Exercise the hosted summary scripts without a runner or a network connection."""

import json
import os
import shlex
import subprocess
from pathlib import Path

import pytest
import yaml

from filter_diff.cli import main
from filter_diff.compat.evidence import digest, sha
from filter_diff.review import plan


@pytest.fixture
def jobs():
    source = Path(__file__).resolve().parents[1] / ".github/workflows/review.yml"
    return yaml.load(source.read_text(), Loader=yaml.BaseLoader)["jobs"]


def test_replay_uses_local_checkout_without_redirecting_selection(
    tmp_path, monkeypatch, jobs
):
    compare = next(
        step
        for step in jobs["compare"]["steps"]
        if step.get("name") == "Compare revisions"
    )
    repo = tmp_path / "subject"
    seen = []

    def resolve(path, ref):
        seen.append(path)
        return ref

    monkeypatch.setattr(plan, "resolve", resolve)
    monkeypatch.setattr(plan, "changed", lambda *args: ["README.md"])
    for mode in ("local", "hosted"):
        out = tmp_path / mode
        if mode == "local":
            monkeypatch.delenv("FILTER_DIFF_REPLAY_REPO", raising=False)
        else:
            monkeypatch.setenv(
                "FILTER_DIFF_REPLAY_REPO", compare["env"]["FILTER_DIFF_REPLAY_REPO"]
            )
        assert (
            main(
                [
                    "review",
                    "--base",
                    "a",
                    "--head",
                    "b",
                    "--repo",
                    str(repo),
                    "--out",
                    str(out),
                ]
            )
            == 0
        )
        command = json.loads((out / "results.json").read_text())["replay"]
        argv = shlex.split(command)
        assert argv[argv.index("--repo") + 1] == (
            "." if mode == "hosted" else str(repo)
        )
    assert seen == [repo] * 4


@pytest.mark.parametrize(
    ("download", "report", "published"),
    [
        ("success", "incomplete · exit 2", True),
        ("success", "", False),
        ("failure", "unverified", False),
    ],
)
def test_publish_separate_from_incomplete_gate(
    tmp_path, jobs, download, report, published
):
    steps = jobs["summary"]["steps"]
    fetch, publish, gate = steps
    assert fetch["with"]["digest-mismatch"] == "error"
    assert publish["env"]["DOWNLOAD"] == "${{ steps.download.outcome }}"
    assert publish["if"] == "always()"
    assert gate["if"] == "always()"
    assert gate["env"]["EXECUTION"] == "${{ needs.compare.result }}"
    assert gate["env"]["PUBLISHED"] == "${{ steps.publish.outcome }}"
    summary = tmp_path / "summary.md"
    (tmp_path / "evidence").mkdir()
    (tmp_path / "evidence/report.md").write_text(report)
    (tmp_path / "evidence/results.json").write_text('{"exit_code":2,"counts":{}}')
    files = {p.name: sha(p.read_bytes()) for p in (tmp_path / "evidence").iterdir()}
    env = dict(
        os.environ,
        GITHUB_STEP_SUMMARY=str(summary),
        DOWNLOAD=download,
        STATUS="2",
        EXECUTION="failure",
        EVIDENCE="https://example.invalid/artifact",
        DIGEST=digest(files),
    )

    def run(step):
        return subprocess.run(
            ["bash", "-eo", "pipefail", "-c", step["run"]],
            cwd=tmp_path,
            env=env,
            check=False,
            capture_output=True,
            timeout=10,
        ).returncode

    assert run(publish) == (0 if published else 2)
    body = summary.read_text()
    if published:
        assert body.endswith(report)
    else:
        assert "no verified comparison summary" in body and "unverified" not in body
    assert run(gate) == 2


def test_independent_triggers_and_read_only_jobs(jobs):
    root = Path(__file__).resolve().parents[1] / ".github/workflows"
    ci, review, matrix = [
        yaml.load((root / name).read_text(), Loader=yaml.BaseLoader)
        for name in ("ci.yml", "review.yml", "matrix.yml")
    ]
    assert set(ci["on"]) == {"push", "pull_request"}
    assert set(review["on"]) == {"pull_request", "workflow_call"}
    assert set(matrix["on"]) == {"schedule", "workflow_dispatch"}
    assert matrix["on"]["schedule"] == [{"cron": "13 2 * * *"}, {"cron": "43 5 * * 0"}]
    sweep = matrix["on"]["workflow_dispatch"]["inputs"]["dependency-sweep"]
    assert sweep["type"] == "boolean" and sweep["default"] == "false"
    assert sweep.get("required", "false") == "false"
    call = matrix["jobs"]["matrix"]
    assert call["uses"] == "./.github/workflows/review.yml"
    assert (
        call["with"]["dependency-sweep"]
        == "${{ github.event.schedule == '43 5 * * 0' || "
        "(github.event_name == 'workflow_dispatch' && inputs.dependency-sweep) }}"
    )
    assert (
        jobs["compare"]["env"]["SCOPE"]
        == "${{ github.event.pull_request && 'auto' || 'full' }}"
    )
    assert (
        review["on"]["workflow_call"]["inputs"]["dependency-sweep"]["default"]
        == "false"
    )
    assert jobs["compare"]["env"]["SWEEP"] == "${{ inputs.dependency-sweep || false }}"
    for workflow in (ci, review, matrix):
        assert workflow["permissions"] == {"contents": "read"}
        assert "pull_request_target" not in workflow["on"]
        for job in workflow["jobs"].values():
            assert "secrets" not in job and "continue-on-error" not in job
            for step in job.get("steps", []):
                assert "continue-on-error" not in step
                if step.get("uses", "").startswith("actions/checkout"):
                    assert step["with"]["persist-credentials"] == "false"
    commands = "\n".join(step.get("run", "") for step in ci["jobs"]["quality"]["steps"])
    for command in (
        "pip wheel",
        "pip check",
        "ruff check .",
        "python -m pytest -q\n",
        "tests/live_review_isolation.py",
    ):
        assert command in commands
    assert "filter-diff review --repo" not in commands
    upload = jobs["compare"]["steps"][-1]
    assert upload["if"] == "always()" and upload["with"]["if-no-files-found"] == "error"


@pytest.mark.parametrize(
    ("code", "missing", "success"),
    [
        (0, "", True),
        (1, "", True),
        (2, "", False),
        (3, "", True),
        (137, "", False),
        (0, "base.json", False),
        (1, "head.json", False),
        (0, "report.md", False),
        (3, "junit.xml", False),
        (1, "results.json", False),
        (0, "mismatch", False),
    ],
)
def test_compare_script_requires_matching_artifacts(
    jobs, tmp_path, code, missing, success
):
    import sys

    step = next(
        s for s in jobs["compare"]["steps"] if s.get("name") == "Compare revisions"
    )
    folder = tmp_path / ".venv/bin"
    folder.mkdir(parents=True)
    (folder / "python").symlink_to(sys.executable)
    cli = folder / "filter-diff"
    cli.write_text(f"#!/bin/sh\nexit {code}\n")
    cli.chmod(0o755)
    out = tmp_path / "evidence"
    out.mkdir()
    for name in ("results.json", "report.md", "junit.xml", "base.json", "head.json"):
        if missing != name:
            (out / name).write_text(
                json.dumps(
                    {
                        "targets": ["target"],
                        "errors": [],
                        "exit_code": 2 if missing == "mismatch" else code,
                    }
                )
            )
    result = subprocess.run(
        ["bash", "-eo", "pipefail", "-c", step["run"]],
        cwd=tmp_path,
        env=dict(
            os.environ,
            BASE="a",
            HEAD_REV="b",
            SCOPE="full",
            SWEEP="false",
            **step["env"],
        ),
        capture_output=True,
        timeout=10,
        check=False,
    )
    assert (result.returncode == 0) == success
    if code == 2:
        assert b"Comparison incomplete" in result.stdout and result.returncode == 2


@pytest.mark.parametrize(
    ("supported", "scope", "seeds", "sweep"),
    [
        (False, "auto", None, False),
        (True, "auto", 4, False),
        (True, "full", 64, False),
        (True, "full", 64, True),
    ],
)
def test_bootstrap_uses_only_the_trusted_cli(
    tmp_path, jobs, supported, scope, seeds, sweep
):
    import sys

    step = next(
        s for s in jobs["compare"]["steps"] if s.get("name") == "Compare revisions"
    )
    bin_dir = tmp_path / ".venv/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "python").symlink_to(sys.executable)
    help_text = "review --behaviors" if supported else "review --base"
    cli = bin_dir / "filter-diff"
    cli.write_text(f"""#!/bin/bash
if [[ "$2" == --help ]]; then echo '{help_text}'; exit 0; fi
echo "$@" > args
mkdir evidence
echo '{{"targets":[],"exit_code":0,"errors":[]}}' > evidence/results.json
echo results > evidence/report.md
echo tests > evidence/junit.xml
""")
    cli.chmod(0o755)
    result = subprocess.run(
        ["bash", "-eo", "pipefail", "-c", step["run"]],
        cwd=tmp_path,
        env=dict(
            os.environ,
            BASE="b" if sweep else "a",
            HEAD_REV="b",
            SCOPE=scope,
            SWEEP=str(sweep).lower(),
            **step["env"],
        ),
        timeout=10,
        check=True,
        capture_output=True,
        text=True,
    )
    args = shlex.split((tmp_path / "args").read_text())
    assert ("--head-site" in args) == sweep
    if sweep:
        assert args[args.index("--head-site") + 1] == "sweep"
        assert args[args.index("--base") + 1] == args[args.index("--head") + 1] == "b"
    assert ("--behaviors" in args) == supported
    assert ("::warning::" in result.stdout) == (not supported)
    if supported:
        assert args[args.index("--behaviors") + 1] == str(seeds)


@pytest.mark.parametrize("code", range(4))
def test_controller_outputs_summary_and_gate(tmp_path, jobs, code):
    import sys

    step = next(s for s in jobs["compare"]["steps"] if s.get("id") == "controller")
    _, publish, gate = jobs["summary"]["steps"]
    folder = tmp_path / ".venv/bin"
    folder.mkdir(parents=True)
    (folder / "python").symlink_to(sys.executable)
    cli = folder / "filter-diff"
    cli.write_text(f"#!/bin/sh\nexit {code}\n")
    cli.chmod(0o755)
    out = tmp_path / "evidence"
    out.mkdir()
    data = {
        "base": "a" * 40,
        "head": "b" * 40,
        "exit_code": code,
        "targets": ["test"],
        "errors": [],
        "results": [],
        "counts": {},
        "config": {
            "dependencies": {"qdrant-client": "1.20.0"},
            "head_dependencies": {"qdrant-client": "1.21.0"},
        },
    }
    if code == 1:
        data.update(
            counts={"regression": 1},
            results=[{"fixture": "failure-0.yaml"}],
            replay="filter-diff review --base a --head b",
        )
        (out / "failure-0.yaml").write_text("control")
    for name in ("base.json", "head.json", "junit.xml", "report.md"):
        (out / name).write_text("controlled")
    (out / "results.json").write_text(json.dumps(data))
    outputs, summary = tmp_path / "outputs", tmp_path / "summary"
    env = dict(
        os.environ,
        BASE=data["base"],
        HEAD_REV=data["head"],
        SCOPE="full",
        SWEEP="false",
        GITHUB_OUTPUT=str(outputs),
        GITHUB_STEP_SUMMARY=str(summary),
        EXECUTION="failure" if code == 2 else "success",
        DOWNLOAD="success",
        EVIDENCE="https://example.invalid/artifact",
        PUBLISHED="success",
    )

    def run(step, **kwargs):
        return subprocess.run(
            ["bash", "-eo", "pipefail", "-c", step["run"]],
            cwd=tmp_path,
            env=dict(env, **kwargs),
            timeout=10,
            check=False,
            capture_output=True,
        ).returncode

    assert run(step) == (2 if code == 2 else 0)
    env.update(
        {
            k.upper(): v
            for k, v in (
                line.split("=", 1) for line in outputs.read_text().splitlines()
            )
        }
    )
    assert run(publish) == 0
    body = summary.read_text()
    for part in (
        data["base"],
        data["head"],
        "1.20.0",
        "1.21.0",
        f"CLI exit {code}",
        env["EVIDENCE"],
    ):
        assert part in body
    if code == 1:
        assert "failure-0.yaml" in body and data["replay"] in body
    if code == 3:
        assert "review required" in body and "approved" not in body
    for enforce in ("true", "false"):
        assert run(gate, ENFORCE=enforce) == (
            2 if code == 2 else int(code == 1 and enforce == "true")
        )
        assert run(gate, ENFORCE=enforce, PUBLISHED="failure") == 2
        assert run(gate, ENFORCE=enforce, EXECUTION="skipped") == 2
    assert run(publish, STATUS="9") == 2
    assert run(publish, DOWNLOAD="failure") == 2
    assert run(publish, EVIDENCE="") == 2
    (out / "head.json").write_text("changed")
    assert run(publish) == 2


def test_opt_in_and_concurrency():
    root = Path(__file__).resolve().parents[1] / ".github/workflows"
    matrix, review = [
        yaml.load((root / name).read_text(), Loader=yaml.BaseLoader)
        for name in ("matrix.yml", "review.yml")
    ]
    for workflow, trigger in ((matrix, "workflow_dispatch"), (review, "workflow_call")):
        option = workflow["on"][trigger]["inputs"]["fail-on-regression"]
        assert option["default"] == "false" and option["type"] == "boolean"
    assert (
        matrix["jobs"]["matrix"]["with"]["fail-on-regression"]
        == "${{ inputs.fail-on-regression || false }}"
    )
    assert review["concurrency"]["cancel-in-progress"] == "true"
    group = review["concurrency"]["group"]
    assert "github.event.pull_request.number || github.ref" in group
    assert (
        "!github.event.pull_request && inputs.dependency-sweep && 'sdk' || 'full'"
        in group
    )
