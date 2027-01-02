"""Matrix authorization, directional evidence and retry boundaries."""

from concurrent.futures import ThreadPoolExecutor

import pytest

from filter_diff.cli import main
from filter_diff.compat.evidence import encode, read, sha
from filter_diff.history import archive, validation, verification
from filter_diff.review import observations
from filter_diff.review.plan import SMOKE

RUN = "53121203173"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("repository", "fork/filter-diff"),
        ("revision", "0" * 40),
        ("workflow", "review.yml"),
        ("policy", "unknown"),
        ("schema", "other"),
        ("exit", True),
        ("artifact", 0),
        ("attempt", 1.0),
        ("seeds", [True, 64]),
        ("targets", [SMOKE]),
        ("date", "2027-01-32"),
    ],
)
def test_untrusted_plan(field, value):
    record = verification.reference(RUN)
    assert not validation.policy(record)
    with pytest.raises(ValueError):
        validation.policy({**record, field: value})


def test_outer_identity_precedes_zip_and_never_autoloads(tmp_path, monkeypatch):
    path = tmp_path / "archive.zip"
    path.write_bytes(b"fake")
    record = verification.reference(RUN)
    pin = path.with_suffix(".json")
    pin.write_bytes(encode(dict(record, sha256=sha(b"fake"), size=4)))
    monkeypatch.setattr(
        verification, "unpack", lambda *_a, **_kw: pytest.fail("opened")
    )
    args = ["history", "verify", "--from", str(path), "--out", str(tmp_path / "result")]
    assert main([*args, "--run", RUN]) == 2
    assert main([*args, "--record", str(pin), "--attempt", "2"]) == 2
    assert not (tmp_path / "result").exists()
    assert RUN not in archive.PINS


def test_atomic_retries(tmp_path):
    out = tmp_path / "check"
    summary = {
        "record": verification.reference(RUN),
        "exit_code": 3,
        "decision": "review",
    }
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert (
            list(pool.map(lambda _: verification.publish(out, summary), range(4)))
            == [3] * 4
        )
    with pytest.raises(ValueError, match="Conflicting"):
        verification.publish(out, dict(summary, exit_code=0))
    assert read(out / "results.json") == encode(summary)


def test_four_part_changes_preserve_order_and_duplicate_scores():
    keys = [(SMOKE, "retrieval", "behaviors", k) for k in ("tie", "approximate")]
    before = {key: {"ids": ["a", "b"]} for key in keys}
    after = {key: {"ids": ["b", "b"]} for key in keys}
    frames = {
        side: {
            "behaviors": {
                SMOKE: {
                    "retrieval/" + key[3]: dict(value, scores=[2.0, 2.0])
                    for key, value in rows.items()
                }
            }
        }
        for side, rows in (("base", before), ("head", after))
    }
    changes = list(
        verification.changes({"base": ({}, before), "head": ({}, after)}, frames)
    )
    assert [row["key"] for row in changes] == [list(key) for key in sorted(keys)]
    assert changes[0]["head"] == {"ids": ["b", "b"], "scores": [2.0, 2.0]}


@pytest.mark.parametrize("score", [True, "1", 2.0, 1.0])
def test_matrix_score_type_and_value(score):
    from filter_diff.portability import REGISTRY

    selector = {"must": [{"key": "tag", "match": {"value": "x"}}]}
    trace = {
        "framework_filter": selector,
        "sdk_filters": [selector],
        "sdk_filter": selector,
        "sdk_ids": ["a"],
        "sdk_metadata": {"a": {"tag": "x"}},
        "calls": 1,
        "sdk_completed": True,
        "scores": [score],
    }
    row = {
        "target": SMOKE,
        "case": "eq-string",
        "dataset": "core",
        "operation": "vector",
        "filter": {"field": "tag", "op": "==", "value": "x"},
        "expected_ids": ["a"],
    }
    vectors = {"a": [1.0, 1.0, 0.0, 0.0]}

    def check():
        observations.query(
            row,
            {"trace": trace, "ids": ["a"]},
            REGISTRY[tuple(SMOKE.split("/"))],
            vectors,
        )

    if type(score) is not float:
        with pytest.raises(ValueError, match="Invalid score"):
            check()
        return
    check()
    archive.validate_trace(row, vectors)
    assert ("score" in row["violations"]) == (score != 1.0)
