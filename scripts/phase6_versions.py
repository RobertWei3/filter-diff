"""Bounded embedded version probe. Only use operator-prepared trusted environments."""

import argparse
import os
import subprocess
import sys
from pathlib import Path

from filter_diff.adapters.haystack import to_haystack
from filter_diff.compat import capture, releases
from filter_diff.compat.evidence import decode, digest, encode, read, require
from filter_diff.history.archive import SCHEMA
from filter_diff.portability import assess, check_conversion

TARGET = "haystack/qdrant/local"


def probe(axis, version, out):
    pins = capture.requirements("release", axis, version)
    actual = capture.environment(pins)
    raw = {}
    releases.probe(TARGET, None, raw)
    return {
        "axis": axis,
        "version": version,
        "pins": pins,
        "actual": actual,
        "rows": rescore(raw),
        "raw": raw,
        "plan": plan_digest(),
        "runtime": [
            sys.implementation.name,
            sys.version,
            sys.platform,
            os.uname().machine,
        ],
    }


def plan_digest():
    return digest(
        [
            list(k) + [v]
            for k, v in capture.execution_plan("release").items()
            if k[0] == TARGET
        ]
    )


def validate(data, axis, version):
    require(
        data["axis"] == axis
        and data["version"] == version
        and data["plan"] == plan_digest()
    )
    require(
        data["runtime"]
        == [sys.implementation.name, sys.version, sys.platform, os.uname().machine]
    )
    require(
        data["pins"] == data["actual"] == capture.requirements("release", axis, version)
    )
    rows = rescore(data["raw"])
    require(data["rows"] == rows)
    return rows["scan/in-empty-list"]


def check_request(operation, row, request):
    """Only compare completed, owned calls with the pinned embedded settings."""
    expected = {"owned": True}
    if operation == "vector":
        expected.update(query=request["query"], limit=request["k"], exact=None)
        calls = 1
    else:
        calls = max(1, (len(row["sdk_ids"]) + 1) // 2)
    require(
        type(row["calls"]) is int
        and row["calls"] == calls
        and encode(row["parameters"]) == encode([expected] * calls)
    )


def check_response(operation, source, spec):
    """Recompute the contract from returned IDs and actual selectors."""
    request = spec["request"]
    require(
        source["stage"] == "result"
        and source["sdk_completed"] is True
        and not source.get("error_type")
    )
    pages = source["sdk_filters"]
    require(type(pages) is list and pages and len(pages) == source["calls"])
    require(all(type(page) is dict and page for page in pages))
    require(
        encode(source["framework_filter"]) == encode(to_haystack(request["filter"]))
    )
    row = {
        "operation": operation,
        "expected_ids": spec["expected"],
        "ids": source["ids"],
        "sdk_ids": source["sdk_ids"],
        "sdk_filters": pages,
        "sdk_filter": pages[0],
    }
    require(
        all(
            type(row[k]) is list and all(type(i) is str for i in row[k])
            for k in ("sdk_ids", "ids")
        )
    )
    assess(row, request["vectors"])
    check_conversion(row, request["filter"], "meta.")
    for field in ("status", "violations", "missing_ids", "extra_ids"):
        require(
            encode(source[field]) == encode(row[field]), "Contradictory release score"
        )
    if operation == "vector":
        require(
            encode(source["scores"])
            == encode([request["vectors"][i][0] for i in row["ids"]])
        )
    return "passed" if row["status"] == "pass" else "failed"


def rescore(raw):
    require(raw["cleaned"] is True and raw["stage"] == "complete")
    rows = {}
    for key, spec in capture.execution_plan("release").items():
        if key[0] != TARGET:
            continue
        source = raw["queries"]["/".join(key[1:])]
        check_request(key[1], source, spec["request"])
        outcome = check_response(key[1], source, spec)
        row = capture.score("release", key, raw, spec)
        require(
            row is not None
            and row["status"] == outcome
            and not row["actual"].get("error_type")
        )
        rows["/".join(key[1:])] = row["status"]
    require(rows["scan/eq-string"] == rows["vector/eq-string"] == "passed")
    require(rows["scan/in-empty-list"] == rows["vector/in-empty-list"])
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--envs", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True)
    source = Path(__file__).resolve().parents[1] / "src"
    bootstrap = "import sys;sys.path[:0]=sys.argv[1:3];from phase6_versions import probe,encode,Path;Path(sys.argv[5]).write_bytes(encode(probe(sys.argv[3],sys.argv[4],None)))"
    result = {"schema": SCHEMA, "target": TARGET, "axes": {}, "errors": []}
    for axis, versions in releases.AXES.items():
        events = {}
        for version in versions:
            folder = "locked" if version in ("15.0.1", "1.20.0") else version
            output = args.out / (axis + "-" + version + ".json")
            cmd = [
                args.envs / folder / "bin/python",
                "-I",
                "-B",
                "-c",
                bootstrap,
                str(source),
                str(Path(__file__).resolve().parent),
                axis,
                version,
                output,
            ]
            try:
                subprocess.run(
                    cmd,
                    check=True,
                    timeout=60,
                    env={
                        "PATH": os.defpath,
                        "HAYSTACK_TELEMETRY_ENABLED": "false",
                        "ANONYMIZED_TELEMETRY": "False",
                        "HF_HUB_OFFLINE": "1",
                        "OMP_NUM_THREADS": "1",
                    },
                )
                d = decode(read(output))
                events[version] = validate(d, axis, version)
            except (
                subprocess.SubprocessError,
                OSError,
                ValueError,
                LookupError,
                TypeError,
                AttributeError,
            ) as exc:
                result["errors"].append([axis, version, type(exc).__name__])
        result["axes"][axis] = releases.boundaries(axis, events)
    (args.out / "results.json").write_bytes(encode(result))
    print(result)
    return 2 if result["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
