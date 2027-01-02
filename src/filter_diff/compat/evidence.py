"""Strict offline framing, plan reconciliation and contract metrics."""

from __future__ import annotations

import hashlib
import io
import json
import math
import stat
import zipfile
from collections import Counter
from pathlib import Path

DATA = Path(__file__).with_name("data")
SCHEMA = "filter-diff/compat-1"
STATES = ("passed", "failed", "unsupported", "incomplete", "untested", "observed")


def require(condition, message="Inconsistent evidence"):
    if not condition:
        raise ValueError(message)


def encode(value):
    return json.dumps(
        value, allow_nan=False, sort_keys=True, separators=(",", ":")
    ).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(value):
    return sha(encode(value))


def unique(items):
    result = {}
    for key, value in items:
        require(key not in result, "Duplicate key")
        result[key] = value
    return result


def number(token):
    value = float(token)
    require(math.isfinite(value), "Non-finite value")
    return value


def decode(data):
    require(len(data) <= 32_000_000, "Oversize JSON")
    return json.loads(
        data, parse_float=number, parse_constant=number, object_pairs_hook=unique
    )


def read(path, expected=None):
    require(path.is_file() and not path.is_symlink(), "Expected regular file")
    with path.open("rb") as stream:
        data = stream.read(32_000_001)
    require(len(data) <= 32_000_000, "Oversize file")
    if expected is not None:
        require(sha(data) == expected, "Unrecognized evidence digest")
    return data


def unpack(data, names, *, optional=None):
    """Read flat regular members in memory. Never materialize archive paths."""
    require(len(data) <= 4_000_000, "Oversize archive")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        actual = set(archive.namelist())
        require(
            len(archive.infolist()) == len(actual)
            and names <= actual <= names | (optional or set())
            and sum(m.file_size for m in archive.infolist()) <= 32_000_000,
            "Unexpected members",
        )
        result = {}
        for member in archive.infolist():
            kind = stat.S_IFMT(member.external_attr >> 16)
            require(
                member.filename not in ("", ".", "..")
                and all(c not in member.filename for c in ("/", "\\", ":"))
                and kind in (0, stat.S_IFREG)
                and member.orig_filename == member.filename,
                "Unsafe member",
            )
            require(
                member.file_size <= 5_000_000
                and member.file_size <= 150 * member.compress_size,
                "Expansion limit",
            )
            require(
                member.compress_type in (0, 8) and not (member.flag_bits & 1),
                "Unsupported ZIP",
            )
            result[member.filename] = archive.read(member)
        return result


def record(index, key, value):
    if key in index:
        require(encode(index[key]) == encode(value), "Conflicting observation")
    else:
        index[key] = value


def reconcile(plan, evidence):
    require(evidence.keys() <= plan.keys(), "Unexpected unit")
    for key, spec in plan.items():
        row = evidence.get(key)
        if spec.get("unsupported"):
            require(row is None, "Executed excluded capability")
            yield key, "unsupported", spec["unsupported"]
        elif spec.get("disabled"):
            require(row is None, "Executed disabled path")
            yield key, "untested", spec["disabled"]
        elif row is None:
            yield key, "incomplete", "Missing observation"
        else:
            require(
                row["status"] in ("passed", "failed", "observed", "incomplete"),
                "Invalid execution status",
            )
            require(
                (row["status"] == "observed")
                == (spec.get("exploratory", False) and row["status"] != "incomplete"),
                "Contract mismatch",
            )
            yield key, row["status"], row.get("reason", "")


def metrics(states, complete_plan=True):
    counts = Counter(states)
    require(counts.keys() <= set(STATES), "Unknown state")
    tested = counts["passed"] + counts["failed"]
    applicable = tested + counts["incomplete"] + counts["untested"]

    def ratio(n, d):
        return {"n": n, "d": d, "percent": f"{100 * n / d:.2f}%" if d else "N/A"}

    return {
        "total": sum(counts.values()),
        "counts": {s: counts[s] for s in STATES},
        "pass_rate": ratio(counts["passed"], tested if complete_plan else None),
        "coverage": ratio(tested, applicable if complete_plan else None),
    }


def compare(before, after):
    a, b = before["status"], after["status"]
    if {a, b} - {"passed", "failed"}:
        return "insufficient evidence"
    if a != b:
        return "regression" if b == "failed" else "fixed"
    if a == "failed":
        return (
            "persistent failure"
            if encode(before) == encode(after)
            else "changed failure"
        )
    return "stable"
