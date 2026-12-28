"""Run bounded contracts on trusted installed clients and owned Qdrant instances."""

import json
import shlex
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path

import yaml

from filter_diff.behaviors import generate, identity, mutation, operations, plan, report
from filter_diff.behaviors.evaluate import Evaluation, score
from filter_diff.portability import REGISTRY
from filter_diff.runner import _versions, source_revision
from filter_diff.services import Sandbox, handle_termination

FAULTS = {
    "storage": "coerce",
    "consistency": "ignore-filter",
    "retrieval": "ignore-filter",
    "generated": "ignore-filter",
    "metamorphic": "order-sensitive",
    "mutation": "weak-suite",
}


def register(sub):
    parser = sub.add_parser(
        "behaviors",
        description=__doc__,
        help="test Qdrant behavior and mutation coverage",
    )
    parser.add_argument("--suite", choices=("all", *plan.SUITES), default="all")
    parser.add_argument("--mode", choices=("local", "docker", "all"), default="local")
    parser.add_argument(
        "--framework",
        choices=("all", *sorted({key[0] for key in REGISTRY})),
        default="all",
    )
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument(
        "--count", type=int, default=4, help="consecutive seeds (1–256)"
    )
    parser.add_argument(
        "--fault",
        choices=sorted(set(FAULTS.values())),
        help="explicit negative control",
    )
    parser.add_argument("--replay-identity")
    parser.add_argument("--out", type=Path)


def replay(args, digest):
    command = [
        "filter-diff",
        "behaviors",
        "--suite",
        args.suite,
        "--mode",
        args.mode,
        "--framework",
        args.framework,
        "--seed",
        str(args.seed),
        "--count",
        str(args.count),
    ]
    if args.fault:
        command.extend(["--fault", args.fault])
    if digest:
        command.extend(["--replay-identity", digest])
    return shlex.join(command)


def minimize(out, row, run):
    seed = int(row["case"].removeprefix("seed-"))
    request = row["input"]

    def test(docs, expr):
        probe = plan.generated(seed, docs, expr, request["action"])
        observation = run(probe)
        row["partial"] = observation
        result = score(row["target"], probe, observation)
        del row["partial"]
        return result, observation

    def same(result):
        return generate.same_failure(row, result)

    docs, expr, attempts, minimal = generate.reduce_case(
        request["docs"], request["filter"], lambda d, f: same(test(d, f)[0])
    )
    reduced, raw = test(docs, expr)
    if not same(reduced):
        raise ValueError("Reduced input did not reproduce the same failure")
    name = f"{row['target'].replace('/', '-')}-{seed}.yaml"
    fixture = report.fixture(
        docs,
        expr,
        generate.expected(docs, expr),
        f"reduced-{row.get('fault') or 'real'}-{seed}",
    )
    report.save(out, name, yaml.safe_dump(fixture, sort_keys=False, allow_unicode=True))
    row.update(
        fixture=name,
        reduction={
            "attempts": attempts,
            "minimal": minimal,
            "result": reduced,
            "observation": raw,
        },
    )


def run_target(target, server, args, out, data):
    suites = plan.SUITES if args.suite == "all" else [args.suite]
    plans = list(plan.probes(target, suites, args.seed, args.count))
    evaluation = Evaluation(target)

    def run(spec):
        request = mutation.mutate(spec, args.fault) if args.fault else spec.request
        raw = operations.observe(target, server, request)
        json.dumps(raw, allow_nan=False, ensure_ascii=False).encode()
        return raw

    for spec in plans:
        raw = None
        try:
            raw = None if spec.reason else run(spec)
            result = evaluation.add(spec, raw)
        except Exception as exc:  # noqa: BLE001 - preserve unrelated operation evidence
            if raw is not None:
                data.setdefault("partial", {}).setdefault(target, {})[spec.key] = raw
            data["errors"].append(f"{target} {spec.key}: {type(exc).__name__}: {exc}")
            continue
        row = dict(
            target=target,
            suite=spec.suite,
            case=spec.case,
            input=spec.request,
            fault=args.fault,
            observation=raw,
            **result,
        )
        data["results"].append(row)
        if (
            spec.suite == "generated"
            and spec.case.startswith("seed-")
            and row["status"] == "failure"
        ):
            try:
                minimize(out, row, run)
            except Exception as exc:  # noqa: BLE001 - incomplete runs retain evidence
                data["errors"].append(f"{target} reduction: {exc}")
    if "mutation" in suites:

        def check(spec, request):
            evidence = {}
            try:
                raw = operations.observe(target, server, request)
                json.dumps(raw, allow_nan=False, ensure_ascii=False).encode()
                evidence["partial"] = raw
                return dict(score(target, spec, raw), input=request, observation=raw)
            except Exception as exc:  # noqa: BLE001 - a failed experiment cannot discard sibling evidence
                return {
                    **evidence,
                    "status": "error",
                    "input": request,
                    "violations": ["exception"],
                    "error_type": type(exc).__name__,
                    "error_message": str(exc)[:800],
                }

        summary = mutation.run(target, check, args.fault == "weak-suite")
        data["results"].append(
            dict(target=target, suite="mutation", case="score", **summary)
        )


def main(args):
    out = args.out
    if out is None:
        Path("report").mkdir(exist_ok=True)
        out = Path(tempfile.mkdtemp(prefix="behaviors-", dir="report"))
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        print("Behavior output must be empty", file=sys.stderr)
        return 2
    data = {
        "results": [],
        "errors": [],
        "servers": {},
        "fault": args.fault,
        "seed": args.seed,
        "count": args.count,
        "replay": replay(args, args.replay_identity),
    }
    try:
        if not 1 <= args.count <= 256 or not 0 <= args.seed <= 2**63 - args.count:
            raise ValueError(
                "Expected 1–256 seeds in the signed 64-bit nonnegative range"
            )
        if args.fault and FAULTS.get(args.suite) != args.fault:
            raise ValueError("Select a single matching negative control suite")
        targets = {
            "/".join(k): _versions(c.packages)
            for k, c in REGISTRY.items()
            if args.framework in ("all", k[0]) and args.mode in ("all", k[2])
        }
        manifest = data["trusted"] = dict(
            identity.manifest(),
            targets=targets,
            suite=args.suite,
            seed=args.seed,
            count=args.count,
            fault=args.fault,
        )
        data["source_revision"] = source_revision(Path(__file__))
        data["replay_identity"] = identity.verify(manifest, args.replay_identity)
        data["replay"] = replay(args, data["replay_identity"])
        with handle_termination():
            for target in targets:
                try:
                    with ExitStack() as cleanup:
                        server = None
                        if target.endswith("/docker"):
                            server = Sandbox("qdrant")
                            cleanup.callback(server.close)
                            server.start()
                            data["servers"][target] = {
                                "name": server.name,
                                "version": server.version,
                            }
                        run_target(target, server, args, out, data)
                except Exception as exc:  # noqa: BLE001 - incomplete runs retain evidence
                    data["errors"].append(f"{target}: {type(exc).__name__}: {exc}")
    except (KeyboardInterrupt, SystemExit):
        data["errors"].append("Execution interrupted")
        raise
    except Exception as exc:  # noqa: BLE001 - incomplete runs retain evidence
        data["errors"].append(f"{type(exc).__name__}: {exc}")
    finally:
        if not any(r["status"] != "inapplicable" for r in data["results"]):
            data["errors"].append("No applicable checks")
        report.write(out, data)
    print(f"{data['counts']} -> {out / 'report.md'}")
    return data["exit_code"]
