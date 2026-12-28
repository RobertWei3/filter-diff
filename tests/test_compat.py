import io
import stat
import zipfile

import pytest

from filter_diff.compat.evidence import (
    DATA,
    compare,
    decode,
    metrics,
    reconcile,
    record,
    unpack,
)
from filter_diff.compat.report import load


def test_contract_denominators_and_loss():
    plan = {i: {} for i in range(7)}
    plan[4] = plan[5] = {"disabled": "not authorized"}
    plan[6] = {"unsupported": "no scan"}
    rows = {}
    for i in (0, 1, 1, 2):
        record(rows, i, {"status": "passed" if i != 2 else "failed"})
    with pytest.raises(ValueError):
        record(rows, 2, {"status": "passed"})

    def states():
        return [v for _, v, _ in reconcile(plan, rows)]

    stats = metrics(states() + ["observed"] * 11)
    assert stats["pass_rate"]["percent"] == "66.67%"
    assert stats["coverage"]["percent"] == "50.00%"
    assert stats["counts"]["passed"] == 2
    del rows[2]
    assert states().count("incomplete") == 2
    assert metrics(states())["coverage"]["n"] == 2
    assert metrics([])["pass_rate"]["percent"] == "N/A"
    assert metrics(["failed"], False)["coverage"]["percent"] == "N/A"
    assert metrics(["failed"], False)["pass_rate"]["percent"] == "N/A"
    rows[2] = {"status": "skipped"}
    with pytest.raises(ValueError):
        states()


def test_transitions():
    p, f = {"status": "passed"}, {"status": "failed"}
    assert compare(p, f) == "regression"
    assert compare(f, f) == "persistent failure"
    assert compare(f, dict(f, ids=[])) == "changed failure"
    assert compare(f, p) == "fixed"
    assert compare(p, {"status": "incomplete"}) == "insufficient evidence"


@pytest.mark.parametrize("data", [b'{"a":1,"a":2}', b"NaN", b"1e999", b"-Infinity"])
def test_json_rejected(data):
    with pytest.raises(ValueError):
        decode(data)


@pytest.mark.parametrize(
    "name,mode,size", [("../a", 0, 4), ("a", stat.S_IFLNK, 4), ("a", 0, 100000)]
)
def test_unsafe_archive(name, mode, size):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        f = zipfile.ZipInfo(name)
        f.external_attr = mode << 16
        archive.writestr(f, b"b" * size, compress_type=zipfile.ZIP_DEFLATED)
    with pytest.raises(ValueError):
        unpack(buf.getvalue(), {"a"})


def test_pinned_history(tmp_path):
    history = next(b for b in load() if b["kind"] == "history")
    assert len(history["units"]) == 1316
    failures = [
        u
        for u in history["units"]
        if all(r["status"] == "failed" for r in u["executions"].values())
    ]
    assert len(failures) == 69
    assert (
        len({next(iter(u["executions"].values()))["fingerprint"] for u in failures})
        < 69
    )
    for path in DATA.glob("*.json"):
        (tmp_path / path.name).write_bytes(path.read_bytes())
    (tmp_path / "history.json").write_text('{"units": []}')
    with pytest.raises(ValueError):
        load(tmp_path)


@pytest.mark.parametrize(
    "payload",
    [
        "/Users/private/person",
        "https://secret.invalid",
        "fake@example.invalid",
        "../../escape",
        "</script><script>alert(1)</script>",
        "api_key=synthetic",
    ],
)
def test_unreviewed_input_never_exported(tmp_path, payload):
    from filter_diff.compat.command import main

    for p in DATA.glob("*.json"):
        (tmp_path / p.name).write_bytes(p.read_bytes())
    path = tmp_path / "memory.json"
    path.write_bytes(path.read_bytes().replace(b"zircon", payload.encode()))
    out = tmp_path / "result"
    assert main(["build", "--from", str(tmp_path), "--out", str(out)]) == 2
    assert not out.exists()


def test_reviewed_incomplete_exit(monkeypatch, tmp_path):
    from filter_diff.compat import command

    sample = next(b for b in load() if b["kind"] == "memory")
    receipt = next(iter(sample["units"][0]["executions"].values()))
    receipt["status"] = "incomplete"
    monkeypatch.setattr(command, "load", lambda root: [sample])
    assert command.main(["build", "--out", str(tmp_path / "out")]) == 2


def test_manifest_substitution(tmp_path):
    for p in DATA.glob("*.json"):
        (tmp_path / p.name).write_bytes(p.read_bytes())
    (tmp_path / "manifest.json").write_text("{}")
    with pytest.raises(ValueError, match="manifest"):
        load(tmp_path)


def test_archived_failures_reconcile_by_unit():
    from collections import Counter

    from filter_diff.compat.history import FULL, SDK

    history = next(b for b in load() if b["kind"] == "history")
    keyed = {}
    kinds = Counter()
    for unit in history["units"]:
        key = tuple(unit[k] for k in ("target", "operation", "dataset", "case"))
        assert key not in keyed
        executions = keyed[key] = unit["executions"]
        assert set(executions) == {
            run + "/" + side for run in (FULL, SDK) for side in ("base", "head")
        }
        assert len({v["status"] for v in executions.values()}) == 1
        receipt = executions[FULL + "/head"]
        if receipt["status"] != "failed":
            continue
        assert set(unit["comparisons"].values()) == {"pre_existing"}
        assert len({(v["fingerprint"], v["output"]) for v in executions.values()}) == 1
        for value in executions.values():
            actual = value["actual"]
            if key[1] == "storage":
                assert actual["changes"]
                kinds["storage"] += 1
            elif actual.get("error_type"):
                assert actual["stage"]
                kinds["exception"] += 1
            else:
                assert actual["missing_ids"] or actual["extra_ids"]
                kinds["ids"] += 1
    assert len(keyed) == 1316
    assert kinds == {"storage": 6 * 4, "exception": 43 * 4, "ids": 20 * 4}
