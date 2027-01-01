from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest

from filter_diff.compat.evidence import decode, encode
from filter_diff.history import engine
from filter_diff.history.diagnosis import locate


def test_direction():
    bad = {"status": "failure", "extra_ids": ["x"]}
    worse = {"status": "failure", "extra_ids": ["x", "y"]}
    good = {"status": "pass"}
    key = ("haystack/chroma/local", "scan", "core", "eq-string")
    assert engine.change(key, bad, worse) == "worsened"
    assert engine.change(key, worse, bad) == "changed_failure"
    assert engine.change(key, bad, good) == "fixed"
    assert engine.change(key, good, bad) == "regression"
    assert engine.change(key, bad, None) == "incomplete"
    assert engine.change(key, bad, {"status": "inapplicable"}) == "capability_lost"
    assert (
        engine.change((key[0], "storage", "core", "read-back"), bad, good)
        == "incomplete"
    )


def test_hosted(tmp_path):
    runs = engine.bundled()
    report = engine.reconcile(runs)
    assert len(report["ledger"]) == 69
    assert len(report["differences"]) == 11
    assert len({r["fingerprint"] for r in report["ledger"]}) == 50
    a, b = "52266425938-base", "52266425938-head"
    with pytest.raises(ValueError, match=a):
        engine.select(runs, "9297250")
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda _: engine.install(tmp_path, runs), range(2)))
    pair = engine.compare(engine.load(tmp_path), a, b, "sdk")
    assert pair["exit_code"] == 3
    assert pair["counts"] == {
        "unchanged": 1131,
        "inapplicable": 116,
        "pre_existing": 69,
    }
    altered = deepcopy(pair)
    altered["results"].pop()
    with pytest.raises(ValueError):
        engine.verify(altered)
    file = tmp_path / (b + ".json")
    changed = decode(file.read_bytes())
    changed["cells"][0]["input"] = "0" * 64
    file.write_bytes(encode(changed))
    with pytest.raises(ValueError):
        engine.load(tmp_path)
    with pytest.raises(ValueError):
        engine.install(tmp_path, runs)


@pytest.mark.parametrize(
    "stage",
    [
        "oracle",
        "write",
        "readback",
        "translation",
        "request",
        "server",
        "sdk",
        "framework",
        "score",
    ],
)
def test_order(stage):
    pairs = {
        s: ([1], [1])
        for s in (
            "oracle",
            "write",
            "readback",
            "translation",
            "request",
            "server",
            "sdk",
            "framework",
            "score",
        )
    }
    pairs[stage] = ([1], [])
    got = locate(pairs, interrupted=True)
    assert got["first"] == stage and got["incomplete"]
    assert locate({"sdk": ([1], [])})["category"] == "unknown"


def test_hardened_boundaries(tmp_path, monkeypatch):
    from importlib.metadata import PackageNotFoundError

    from filter_diff.cli import main
    from filter_diff.compat import capture
    from filter_diff.history import archive, local
    from filter_diff.history.diagnosis import explain

    key = ("haystack/chroma/local", "storage", "core", "read-back")
    fixed = local.projection(
        {"status": "pass", "verified_readback": True, "changes": {}}
    )
    assert engine.change(key, {"status": "failure"}, fixed) == "fixed"
    row = {
        "target": key[0],
        "operation": "scan",
        "dataset": "core",
        "case": "eq-string",
        "head": {"ids": []},
        "trace": {"sdk_ids": ["a"], "sdk_completed": True},
        "changed": False,
        "decision": "regression",
    }
    assert explain(row, {})["category"] == "result_conversion"

    def missing(_):
        raise PackageNotFoundError("qdrant-client")

    monkeypatch.setattr(capture, "environment", missing)
    path = tmp_path / "fixture.json"
    path.write_bytes(encode({}))
    assert main(["history", "replay", "--from", str(path)]) == 2
    path = tmp_path / "history.json"
    path.write_bytes(encode({"units": []}))
    (tmp_path / "manifest.json").write_bytes(
        encode({"history.json": engine.digest({"units": []})})
    )
    monkeypatch.setattr(archive, "DATA", tmp_path)
    with pytest.raises(ValueError, match="digest"):
        archive.catalog()


def test_trace_rescore():
    from filter_diff.cases import load_suite
    from filter_diff.history.archive import validate_trace
    from filter_diff.review.observations import inputs

    v = inputs(load_suite("core")["core"])["vectors"]
    expr = {"must": [{"key": "tag", "match": {"value": "x"}}]}
    row = {
        "target": "native/qdrant/local",
        "operation": "scan",
        "case": "eq-string",
        "dataset": "core",
        "filter": {"field": "tag", "op": "==", "value": "x"},
        "expected_ids": ["a"],
        "framework_filter": expr,
        "sdk_filters": [expr],
        "sdk_filter": expr,
        "sdk_ids": ["a"],
        "sdk_metadata": {"a": {"tag": "x"}},
        "calls": 1,
        "sdk_completed": True,
        "ids": ["a"],
        "stage": "result",
        "missing_ids": [],
        "extra_ids": [],
        "violations": [],
        "status": "pass",
    }
    validate_trace(row, v)
    altered = deepcopy(row)
    altered["sdk_filter"]["must"][0]["match"]["value"] = "other"
    with pytest.raises(ValueError):
        validate_trace(altered, v)
    for delta in (
        {"calls": True},
        {"calls": 2},
        {"sdk_filters": []},
        {"sdk_ids": []},
        {"sdk_completed": 1},
        {"sdk_filter": {}},
        {"sdk_filter": {}, "sdk_filters": [{}]},
    ):
        with pytest.raises((ValueError, KeyError)):
            validate_trace(dict(row, **delta), v)


def test_partial_does_not_erase_failure(tmp_path):
    from filter_diff.cli import main
    from filter_diff.history.partial import preserve

    dest = tmp_path / "run"
    dest.mkdir()
    info = {"base": "a" * 40, "head": "b" * 40, "exit_code": 2, "errors": ["timeout"]}
    (dest / "results.json").write_bytes(encode(info))
    receipt = tmp_path / "partial.json"
    preserve(dest, receipt)
    assert (
        main(
            [
                "diagnose",
                "--from",
                str(dest),
                "--receipt",
                str(receipt),
                "--out",
                str(tmp_path / "out"),
            ]
        )
        == 2
    )
    assert decode((tmp_path / "out/results.json").read_bytes())["incomplete"]
    assert (
        engine.change(
            ("native/qdrant/local", "scan", "core", "eq-string"),
            {"status": "inapplicable"},
            {"status": "inapplicable"},
        )
        == "incomplete"
    )


def test_missing_readback_and_runtime():
    runs = engine.bundled()
    a, b = "52264875763-base", "52264875763-head"
    y = runs[b]["meta"]
    y["actual"]["haystack/pgvector/docker"]["server_version"] = "unknown"
    assert engine.compare(runs, a, b, "source")["exit_code"] == 2
    got = locate(
        {"write": (True, False), "framework": (["a"], [])},
        required=["readback"],
        interrupted=True,
    )
    assert (
        got["incomplete"]
        and got["first"] == "write"
        and got["secondary"] == ["framework"]
    )


def test_fixture_tamper(monkeypatch):
    from filter_diff.compat import capture
    from filter_diff.history import experiments

    monkeypatch.setattr(capture, "environment", lambda _: None)
    monkeypatch.setattr(experiments, "replay", lambda *_: True)
    with pytest.raises(ValueError):
        experiments.repeat(
            {
                "schema": experiments.SCHEMA,
                "kind": "storage",
                "documents": {"a": {"tag": "x"}, "e": {"nested": {"k": 1}}},
                "operation": "bogus",
                "control": False,
            }
        )


def test_interrupted_record_survives():
    from filter_diff.cases import load_suite
    from filter_diff.history.partial import violations
    from filter_diff.review import isolation

    ds = load_suite("core")["core"]
    record = {
        "stored": {d.id: dict(d.meta) for d in ds.documents},
        "rejected": {},
        "queries": [],
    }
    del record["stored"]["e"]["nested"]
    for case in ds.cases:
        ids = sorted(case.expected_ids or [])
        record["queries"].append(
            {
                "ids": [] if case.id == "eq-string" else ids,
                "error_type": None,
                "error_message": None,
                "explicit_error": False,
                "stage": "query",
            }
        )
    pins = dict(
        line.split("==") for line in isolation.lockfile().read_text().splitlines()
    )
    t = "haystack/chroma/local"
    for state in ("pending", "interrupted"):
        frame = {
            "identity": {"dependencies": pins},
            "legacy": {},
            state: {"target": t, "records": {"core": record}},
        }
        keys = [key for key, v in violations(frame)]
        assert (t, "storage", "core", "read-back") in keys and (
            t,
            "scan",
            "core",
            "eq-string",
        ) in keys


def test_mapping_before_conversion():
    from filter_diff.history.diagnosis import explain

    r = {
        "target": "native/qdrant/local",
        "operation": "scan",
        "dataset": "core",
        "case": "eq-string",
        "decision": "regression",
        "changed": True,
        "trace": {
            "sdk_ids": ["a"],
            "sdk_completed": True,
            "sdk_filters": [{"must": []}],
        },
        "head": {
            "status": "failure",
            "ids": [],
            "violations": ["field_mapping", "result_conversion"],
        },
    }
    result = explain(r, {})
    assert result["first"] == "translation" and result["secondary"] == ["framework"]


def test_signal_and_receipt_boundary(tmp_path, monkeypatch):
    import signal
    from pathlib import Path

    from filter_diff.cli import main
    from filter_diff.history.partial import check
    from filter_diff.review import command, plan
    from scripts import phase6_candidate as launch

    monkeypatch.chdir(Path(launch.__file__).resolve().parents[1])
    monkeypatch.setattr(launch, "snapshot", lambda out: (out / "repo", "b" * 40))
    monkeypatch.setattr(plan, "resolve", lambda repo, ref: ref)
    monkeypatch.setattr(plan, "changed", lambda *args: ["tests/test_history.py"])
    monkeypatch.setattr(plan, "git", lambda *args: b"tree\n")

    def interrupt(args, data, dest, *_):
        data["config"] = {"dependencies": {}}
        frame = {"identity": dict(data["config"], sha=data["base"]), "legacy": {}}
        (dest / "base-partial.json").write_bytes(encode(frame))
        signal.raise_signal(signal.SIGTERM)

    monkeypatch.setattr(command, "run_pair", interrupt)
    root = tmp_path / "run"
    with pytest.raises(SystemExit) as exc:
        launch.execute(root, tmp_path)
    assert exc.value.code == 143
    receipt = root / "full.partial.json"
    assert "base-partial.json" in check(root / "full", receipt)["members"]
    assert (
        main(
            [
                "history",
                "import",
                "--from",
                str(root / "full"),
                "--receipt",
                str(receipt),
                "--store",
                str(root),
            ]
        )
        == 2
    )
    assert not list(root.glob("local-*"))


def test_same_count_replacement_and_coverage():
    runs = engine.bundled()
    a, b = "52264875763-base", "52264875763-head"
    old = runs[b]["cells"]
    one = next(c for c in old if c["actual"]["status"] == "failure")
    one["key"][-1] = "replaced"
    result = engine.compare(runs, a, b, "source")
    assert result["exit_code"] == 2 and result["counts"]["incomplete"] == 2


def test_reject_links_and_unapproved_bytes(tmp_path):
    from filter_diff.cli import main
    from filter_diff.history.archive import HERE

    file = tmp_path / "input"
    file.write_bytes(b"<script>alert(1)</script> https://example.org/?secret=123")
    link = tmp_path / "linked"
    link.symlink_to(file)
    for path in (file, link, HERE / "hosted.json"):
        assert (
            main(
                [
                    "history",
                    "import",
                    "--from",
                    str(path),
                    "--store",
                    str(tmp_path / "store"),
                ]
            )
            == 2
        )
    assert not (tmp_path / "store").exists()


def test_projection_and_diagnoses():
    from collections import Counter

    from filter_diff.compat.report import UNSAFE
    from filter_diff.history.diagnosis import diagnose

    pair = engine.compare(
        engine.bundled(), "52264875763-base", "52264875763-head", "source"
    )
    result = diagnose(pair)
    assert Counter(r["category"] for r in result["diagnoses"]) == {
        "unknown": 51,
        "storage_change": 6,
        "translation": 12,
        "ann_variation": 2,
    }
    assert (
        sum(
            not v
            for probe in result["controls"]["weaviate"]
            for v in probe["outcomes"].values()
        )
        == 8
    )
    assert not UNSAFE.search(encode(result))
    failures = {
        tuple(r["key"]) for r in result["diagnoses"] if r["decision"] == "pre_existing"
    }
    assert len(failures) == 69
    assert all(
        r["related_probe"] is not None
        for r in result["diagnoses"]
        if r["key"][3] == "draft-or-empty" and "qdrant" in r["key"][0]
    )


def test_store_interruption(tmp_path, monkeypatch):
    runs = engine.bundled()
    first = next(iter(runs))
    with monkeypatch.context() as patch:

        def stop(*args):
            raise KeyboardInterrupt

        patch.setattr(engine.os, "link", stop)
        with pytest.raises(KeyboardInterrupt):
            engine.install(tmp_path, runs)
    assert not list(tmp_path.iterdir())
    engine.install(tmp_path, {first: runs[first]})
    with pytest.raises(ValueError, match="paired"):
        engine.load(tmp_path)
    engine.install(tmp_path, runs)
    assert set(engine.load(tmp_path)) == set(runs)
