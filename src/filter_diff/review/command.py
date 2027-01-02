"""Compare two immutable revisions using isolated Docker workers."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shlex
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import yaml

from filter_diff.behaviors import identity
from filter_diff.cases import CATALOG, SUITES, load_suite
from filter_diff.portability import PAGE, QUERY, TOP_K, harness_digest
from filter_diff.review import decisions, isolation, mapped, observations, plan, report
from filter_diff.services import handle_termination


def register(sub):
    parser = sub.add_parser("review", description=__doc__, help="compare base and proposed Git revisions")
    parser.add_argument("--repo", type=Path, default=Path("."))
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--scope", choices=("auto", "local", "full"), default="auto")
    parser.add_argument("--suite", choices=SUITES, default="all")
    parser.add_argument("--case")
    parser.add_argument("--out", type=Path, help="new or empty directory")
    parser.add_argument("--timeout", type=int, default=540, help="seconds per revision")
    parser.add_argument(
        "--head-site", type=Path, help="read alternate version pins from a trusted site-packages directory"
    )
    parser.add_argument("--case-revision", help="require this trusted catalog digest")
    parser.add_argument("--replay-identity", help="require this trusted execution manifest digest")
    parser.add_argument("--behaviors", type=int, metavar="COUNT", help="include behavior probes and 1–64 seeds")
    return parser


def replay(args, data, *, repo=None):
    command = [
        "filter-diff",
        "review",
        "--repo",
        repo or os.environ.get("FILTER_DIFF_REPLAY_REPO") or str(args.repo),
        "--base",
        data.get("base", args.base),
        "--head",
        data.get("head", args.head),
        "--scope",
        args.scope,
        "--suite",
        args.suite,
    ]
    for name, value in (
        ("--case", args.case),
        ("--behaviors", args.behaviors),
        ("--replay-identity", data.get("replay_identity", args.replay_identity)),
        ("--case-revision", data.get("case_revision", args.case_revision)),
        ("--timeout", args.timeout),
        ("--head-site", args.head_site),
    ):
        if value is not None:
            command.extend((name, str(value)))
    return shlex.join(command)


def catalog(args, data):
    cases = {name: (CATALOG / f"{name}.yaml").read_bytes() for name in SUITES[args.suite]}
    hashes = {name: hashlib.sha256(raw).hexdigest() for name, raw in cases.items()}
    digest = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
    if args.case_revision and args.case_revision != digest:
        raise ValueError("Incompatible case revision")
    data["case_revision"] = digest
    return hashes


def run_pair(args, data, out, datasets, hashes):
    base, head, targets = data["base"], data["head"], data["targets"]
    if args.head_site:
        args.head_site.resolve(strict=True)
    stable = isolation.build()
    alternate = isolation.build(args.head_site) if args.head_site else stable
    roots = plan.sources(args.repo, base, head, targets)
    config = data["config"] = {
        "cases": hashes,
        "targets": targets,
        "suite": args.suite,
        "case": args.case,
        "scope": args.scope,
        "python": platform.python_version(),
        "dependencies": stable[1],
        "worker_images": [stable[0], alternate[0]],
        "head_dependencies": alternate[1],
        "harness": harness_digest(),
        "top_k": TOP_K,
        "query": QUERY,
        "page_size": PAGE,
        "distance": "dot",
        "timeout": args.timeout,
    }
    config["behaviors"] = args.behaviors
    config["trusted"] = dict(identity.manifest(), base=base, head=head,
        selection={k: v for k, v in config.items() if k != "worker_images"},
        layers=[isolation.runtime(img) for img in dict.fromkeys(config["worker_images"])])
    data["replay_identity"] = identity.verify(config["trusted"], args.replay_identity)
    if args.scope == "full" and args.behaviors == 64:
        data["execution"] = {
            "run": int(os.environ.get("GITHUB_RUN_ID", "0")),
            "attempt": int(os.environ.get("GITHUB_RUN_ATTEMPT", "1")),
            "policy": "review-1",
        }
    rules = {}
    if plan.git(args.repo, "ls-tree", base, "--", plan.POLICY):
        rules = decisions.exceptions(plan.git(args.repo, "show", f"{base}:{plan.POLICY}"))
    results = {}
    for role, sha in (("base", base), ("head", head)):
        start = time.monotonic()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve() / "input"
                plan.export(args.repo, sha, roots, root / "tree")
                runtime = stable if role == "base" else alternate
                partial = out / f"{role}-partial.json"
                raw = observations.collect(root, roots, config, datasets, sha, *runtime, partial=partial)
                results[role] = decisions.validate(raw, config, datasets, sha)
                if raw.get("reductions"):
                    data.setdefault("reductions", {})[role] = raw["reductions"]
                (out / f"{role}.json").write_text(json.dumps(raw, ensure_ascii=False, allow_nan=False))
                partial.unlink(missing_ok=True)
        except mapped.InvalidMapping as exc:
            diagnostic = out / f"{role}-invalid-mapping.json"
            diagnostic.write_text(json.dumps(exc.evidence, allow_nan=False))
            data["errors"].append(f"{role}: {exc}. See {diagnostic.name}")
        except (
            OSError,
            RuntimeError,
            ValueError,
            LookupError,
            TypeError,
            AttributeError,
            OverflowError,
            subprocess.SubprocessError,
        ) as exc:
            data["errors"].append(f"{role}: {type(exc).__name__}: {exc}")
        data[f"{role}_seconds"] = round(time.monotonic() - start, 3)
    if len(results) == 2:
        today = datetime.now(timezone.utc).date().isoformat()
        if "execution" in data:
            data["execution"]["date"] = today
        data["results"] = list(decisions.compare(results["base"], results["head"], rules, today))


def main(args):
    started = time.monotonic()
    out = args.out
    if out is None:
        Path("report").mkdir(exist_ok=True)
        out = Path(tempfile.mkdtemp(prefix="review-", dir="report"))
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        print("Review output must be empty to avoid stale artifacts", file=sys.stderr)
        return 2
    data = {"results": [], "errors": [], "targets": [], "reasons": [], "review": []}
    datasets = {}
    try:
        if args.timeout is not None and args.timeout <= 0:
            raise ValueError("Timeout must be positive")
        if args.behaviors is not None and not 1 <= args.behaviors <= 64:
            raise ValueError("Expected 1–64 behavior seeds")
        data["base"] = plan.resolve(args.repo, args.base)
        data["head"] = plan.resolve(args.repo, args.head)
        paths = data["changed"] = plan.changed(args.repo, data["base"], data["head"])
        data.update(plan.plan(paths, args.scope))
        if args.head_site:
            if not data["targets"]:
                data.update(plan.plan(["ci/review.txt"], args.scope))
            data["review"].append("Explicit head dependency environment")
        hashes = catalog(args, data)
        datasets = load_suite(args.suite, case_id=args.case)
        if data["targets"]:
            with handle_termination():
                run_pair(args, data, out, datasets, hashes)
        else:
            data["replay_identity"] = identity.verify(
                dict(identity.manifest(), base=data["base"], head=data["head"], suite=args.suite,
                     scope=args.scope, case=args.case, behaviors=args.behaviors), args.replay_identity)
    except (
        OSError,
        RuntimeError,
        ValueError,
        LookupError,
        TypeError,
        subprocess.SubprocessError,
        yaml.YAMLError,
    ) as exc:
        data["errors"].append(f"{type(exc).__name__}: {exc}")
    data["seconds"] = round(time.monotonic() - started, 3)
    data["replay"] = replay(args, data)
    report.write(out, data, datasets)
    print(f"{data['decision']} -> {out / 'report.md'}")
    return data["exit_code"]
