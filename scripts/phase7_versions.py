"""Apply the Phase 6 release protocol to the reduced native empty OR."""

import argparse
import os
import subprocess
import sys
from pathlib import Path

from phase6_versions import validate
from phase7_probes import qdrant, validate_or

from filter_diff.compat import capture, releases
from filter_diff.compat.evidence import decode, encode, read, require
from filter_diff.history.engine import append

AXIS = "qdrant-client"


def probe(version):
    pins = capture.requirements("release", AXIS, version)
    return {
        "actual": capture.environment(pins),
        "runtime": [sys.version, sys.platform, os.uname().machine],
        "raw": qdrant("native"),
    }


def check(data, version):
    require(data["actual"] == capture.requirements("release", AXIS, version))
    require(data["runtime"] == [sys.version, sys.platform, os.uname().machine])
    return validate_or(data["raw"], "native", "local")


def verify_membership(root, version):
    axis = "qdrant-haystack"
    data = decode(read(root / f"{axis}-{version}.json"))
    outcome = validate(data, axis, version)
    failed = version == "14.0.1"
    require(outcome == ("failed" if failed else "passed"))
    for op, observed in (("scan", list("abcde")), ("vector", ["e", "d"])):
        row = data["raw"]["queries"][op + "/in-empty-list"]
        selector = (
            {"should": []}
            if failed
            else {"must": [{"key": "meta.tag", "match": {"any": []}}]}
        )
        require(row["sdk_filters"] == [selector] * row["calls"])
        require(
            row["ids"] == (observed if failed else [])
            and sorted(row["sdk_ids"]) == sorted(row["ids"])
        )
    return outcome


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--envs", type=Path, required=True)
    parser.add_argument("--versions", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True)
    script = Path(__file__).resolve().parent
    bootstrap = (
        "import sys; sys.path[:0]=sys.argv[1:3]; from phase7_versions import probe,encode,Path; "
        "Path(sys.argv[4]).write_bytes(encode(probe(sys.argv[3])))"
    )
    events = {}
    errors = {}
    controls = {}
    for version in ("14.0.1", "14.0.2"):
        try:
            controls[version] = verify_membership(args.versions, version)
        except (OSError, ValueError, LookupError, TypeError, AttributeError) as exc:
            errors[version] = type(exc).__name__
    for version in releases.AXES[AXIS]:
        dest = args.out / (version + ".json")
        python = (
            args.envs / ("locked" if version == "1.20.0" else version) / "bin/python"
        )
        try:
            subprocess.run(
                [
                    python,
                    "-I",
                    "-B",
                    "-c",
                    bootstrap,
                    script,
                    script.parent / "src",
                    version,
                    dest,
                ],
                check=True,
                timeout=60,
                env={
                    "PATH": os.defpath,
                    "OMP_NUM_THREADS": "1",
                    "HAYSTACK_TELEMETRY_ENABLED": "false",
                    "ANONYMIZED_TELEMETRY": "False",
                    "HF_HUB_OFFLINE": "1",
                },
            )
            events[version] = check(decode(read(dest)), version)
        except (
            OSError,
            subprocess.SubprocessError,
            ValueError,
            LookupError,
            TypeError,
            AttributeError,
        ) as exc:
            errors[version] = type(exc).__name__
    result = {
        "membership": controls,
        "native": {
            op: releases.boundaries(AXIS, {v: r[op] for v, r in events.items()})
            for op in ("scan", "vector")
        },
        "errors": errors,
    }
    append(args.out / "results.json", encode(result))
    print(result)
    return 2 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
