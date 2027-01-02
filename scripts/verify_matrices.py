"""Exercise offline decisions with injected faults in a private, receipt-checked Full run."""

import argparse
import json
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from filter_diff.behaviors import identity
from filter_diff.cases import load_suite
from filter_diff.compat.evidence import decode, digest, encode, read, sha
from filter_diff.history import local, validation
from filter_diff.review import decisions, observations, plan, report

KEY = (plan.SMOKE, "scan", "core", "eq-string")
DAY = "2027-01-01"


def inject(frame, datasets):
    rows = frame["matrix"]["results"]
    index = next(i for i, row in enumerate(rows) if decisions.identity(row) == KEY)
    row = rows[index]
    assert row["ids"] == ["a"]
    result = {k: row[k] for k in (*decisions.KEY, "filter", "expected_ids")}
    trace = {k: row[k] for k in observations.TRACE if k in row}
    observations.query(
        result,
        {"trace": trace, "ids": []},
        decisions.REGISTRY[tuple(plan.SMOKE.split("/"))],
        observations.inputs(datasets["core"])["vectors"],
    )
    rows[index] = result


def build(folder, source, pair, number, *, rules=(), date=DAY, advisory=False):
    folder.mkdir()
    datasets = load_suite("all")
    data = decode(read(source / "results.json"))
    base, head = (v.lower() * 40 for v in pair)
    changed = ["tests/control.py" if advisory else "src/filter_diff/adapters/qdrant.py"]
    data.update(plan.plan(changed, "full"))
    data.update(
        base=base,
        head=head,
        changed=changed,
        execution={"run": number, "attempt": 1, "date": date, "policy": "review-1"},
    )
    cfg = data["config"]
    trusted = cfg["trusted"]
    trusted.update(base=base, head=head)
    data["replay_identity"] = identity.verify(trusted, None)
    data["replay"] = validation.replay(data, False)
    scores = []
    for role, version in zip(("base", "head"), pair, strict=True):
        frame = decode(read(source / "base.json"))
        frame.update(
            identity=dict(cfg, sha=data[role]), environment=version.lower() * 32
        )
        if version in "BC":
            inject(frame, datasets)
        scores.append(decisions.validate(frame, cfg, datasets, data[role]))
        (folder / (role + ".json")).write_text(json.dumps(frame, ensure_ascii=False))
        data["reductions"][role] = frame["reductions"]
    data["results"] = list(
        decisions.compare(*scores, decisions.exceptions(json.dumps(rules)), date)
    )
    report.write(folder, data, datasets)
    record = dict(
        schema="filter-diff/run-1",
        repository="RobertWei3/filter-diff",
        workflow="local/control",
        revision=head,
        artifact=number + 100,
        axis="full",
        base=base,
        head=head,
        config=digest(cfg),
        targets=sorted(plan.ALL),
        seeds=[1, 64],
        changed=changed,
        exceptions=list(rules),
        exit=data["exit_code"],
        **data["execution"],
        **{k: trusted[k] for k in ("harness", "catalog", "server", "lock")},
    )
    return record, next(r for r in data["results"] if decisions.identity(r) == KEY)


def pack(folder, record, name):
    source = folder.parent / (name + ".zip")
    authority = source.with_suffix(".json")
    with ZipFile(source, "w", ZIP_DEFLATED) as z:
        for path in sorted(folder.iterdir()):
            z.write(path, path.name)
    blob = read(source)
    authority.write_bytes(encode(dict(record, size=len(blob), sha256=sha(blob))))
    return str(source), str(authority)


def cli(args, code):
    result = subprocess.run(
        [sys.executable, "-m", "filter_diff", "history", *args], timeout=45, check=False
    )
    assert result.returncode == code, (args, result.returncode, code)


def exercise(source, receipt, out):
    local.admit(source, receipt)
    out.mkdir()
    pairs = {}
    rule = None
    for n, (label, pair, code, decision) in enumerate(
        [
            ("broken", "AB", 1, "regression"),
            ("known", "BC", 0, "pre_existing"),
            ("fixed", "CD", 0, "fixed"),
            ("valid", "AB", 0, "excepted"),
            ("expired", "AB", 1, "regression"),
            ("due", "BC", 3, "review"),
            ("review", "AD", 3, "unchanged"),
            ("both", "AB", 1, "regression"),
        ],
        1,
    ):
        folder = out / label
        record, row = build(
            folder,
            source,
            pair,
            n,
            rules=[rule] if label in ("valid", "expired", "due") else [],
            date="2027-01-02" if label in ("expired", "due") else DAY,
            advisory=label in ("review", "both"),
        )
        if n == 1:
            rule = dict(
                zip(decisions.KEY, KEY),
                fingerprint=row["fingerprint"],
                owner="test",
                reason="control",
                review_by=DAY,
            )
        assert row["decision"] == decision and record["exit"] == code
        pairs[label] = pack(folder, record, label)
        zip_path, pin = pairs[label]
        dest = out / (label + "-check")
        cli(["verify", "--from", zip_path, "--record", pin, "--out", dest], code)
        assert decode(read(dest / "results.json"))["exit_code"] == code
        if n == 1:
            for fault in ("report.md", row["fixture"], "head.json"):
                path = folder / fault
                saved = read(path)
                path.unlink()
                try:
                    z, p = pack(folder, record, "missing-" + fault)
                    dest = out / ("missing-" + fault + "-check")
                    cli(["verify", "--from", z, "--record", p, "--out", dest], 2)
                    assert not (dest / "results.json").exists()
                    assert decode(read(dest / "incomplete.json"))["confirmed"]
                finally:
                    path.write_bytes(saved)
    return pairs


def compare(out, pairs):
    for name, left, right, code, expected in [
        ("ab", "1-base", "1-head", 1, "regression"),
        ("bc", "2-base", "2-head", 0, "pre_existing"),
        ("ac", "1-base", "2-head", 1, "regression"),
        ("cd", "3-base", "3-head", 0, "fixed"),
        ("ad", "1-base", "3-head", 0, "unchanged"),
        ("dc", "3-head", "3-base", 1, "regression"),
    ]:
        dest = out / name
        options = []
        for index in sorted({int(left[0]), int(right[0])}):
            options += ["--evidence", *pairs[("broken", "known", "fixed")[index - 1]]]
        cli(
            [
                "compare",
                *options,
                "--baseline",
                "matrix-" + left.replace("-", "-1-"),
                "--candidate",
                "matrix-" + right.replace("-", "-1-"),
                "--out",
                dest,
            ],
            code,
        )
        data = decode(read(dest / "results.json"))
        assert (
            data["exit_code"] == code
            and f"exit {code}" in (dest / "report.md").read_text()
        )
        assert (
            next(r for r in data["results"] if decisions.identity(r) == KEY)["decision"]
            == expected
        )
        assert int(ET.parse(dest / "junit.xml").getroot().get("failures")) == code


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    compare(args.out, exercise(args.source, args.receipt, args.out))
