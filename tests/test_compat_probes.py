import asyncio
from copy import deepcopy
from types import SimpleNamespace

import pytest

from filter_diff.compat import file_search, memory, vectors
from filter_diff.compat.capture import score
from filter_diff.compat.evidence import encode
from filter_diff.compat.releases import boundaries, series
from filter_diff.compat.report import build, load


@pytest.mark.parametrize("fault", ["empty", "ignore-app", "ignore-user", "none"])
def test_memory_scopes(fault):
    async def search(app, user, term):
        return [
            [token]
            for (a, u), token in memory.SCOPES.items()
            if token == term
            and fault != "empty"
            and (app == a or fault == "ignore-app")
            and (user == u or fault == "ignore-user")
        ]

    data = {}
    asyncio.run(memory.challenge(search, data))
    assert all(memory.check_adk(k, v) for k, v in data.items()) == (fault == "none")


@pytest.mark.parametrize(
    "fault", ["duplicate", "omitted", "extra", "leak", "cross-page", "empty"]
)
def test_pages(fault):
    data = next(x for x in load() if x["kind"] == "memory")
    store = {
        u["operation"]: next(iter(u["executions"].values()))["actual"]
        for u in data["units"]
        if u["target"] == "langgraph/store/memory"
    }
    assert all(memory.check_store(store).values())
    p = store["prefix"]
    if fault == "duplicate":
        p[1][0] = p[0][0]
    if fault == "omitted":
        p[2].clear()
    if fault == "extra":
        p[3].append(p[0][0])
    if fault == "leak":
        p[0][0] = store["exact"][-2]
    if fault == "cross-page":
        p[2][0] = store["exact"][-3]
    if fault == "empty":
        p.clear()
    assert not memory.check_store(store)["prefix"]


def test_shared_faults():
    bundle = next(b for b in load() if b["kind"] == "ecosystem")
    for u in bundle["units"]:
        receipt = next(iter(u["executions"].values()))
        row = receipt["actual"]
        t = u["target"]
        if u["case"] == "positive":
            assert not vectors.assess(t, "red", row)
            for ids in ([], ["a", "a"], ["x", "a"], ["b", "a"]):
                fault = deepcopy(row)
                fault.update(ids=ids)
                fault["trace"]["scores"] = fault["trace"]["scores"][: len(ids)]
                assert vectors.assess(t, "red", fault)
            for condition in (None, {"wrong": "red"}):
                fault = deepcopy(row)
                fault["trace"]["sdk_filters"] = [condition]
                assert "translation" in vectors.assess(t, "red", fault)
        if u["case"] == "read-back":
            points = row["points"]
            backend = t.split("/")[1]
            assert vectors.check_storage(backend, points)
            for bad in (points[:-1], points + [points[0]]):
                assert not vectors.check_storage(backend, bad)
            points[0]["metadata"]["level"] = float(points[0]["metadata"]["level"])
            assert not vectors.check_storage(backend, points)
            assert (
                score(
                    "ecosystem",
                    (t, "storage", "read-back"),
                    {"acknowledged": False},
                    {},
                )
                is None
            )


def test_series_gaps_and_incomparability():
    axis = "qdrant-haystack"
    values = boundaries(
        axis, {"14.0.0": "failed", "14.0.2": "passed", "15.0.0": "failed"}
    )
    assert (
        values["non_monotonic"]
        and values["first_recovery"] == "14.0.2"
        and "14.0.1" in values["gaps"]
    )
    bundles = load()
    assert all(r["comparable"] for r in series(bundles))
    b = next(b for b in bundles if b["kind"] == "release")
    next(iter(b["runs"].values()))["python"] = "different"
    assert any(not r["comparable"] for r in series(bundles))


class Fake:
    def __init__(self, fault):
        self.items = {}
        self.fault = fault
        self.calls = []

    def reserve(self, lease, credential, **kwargs):
        assert (
            kwargs["endpoint"] == file_search.ENDPOINT and kwargs["test_only"] is True
        )
        return True

    def create(self, name):
        self.items[name] = None

    def upload(self, name, title, body):
        if self.fault == "interrupt":
            raise KeyboardInterrupt
        self.items[name] = SimpleNamespace(store=name, title=title, text=body.decode())

    def ready(self, name):
        return self.fault != "timeout"

    def wait(self, n):
        self.calls.append(n)

    def search(self, store, query):
        if self.fault == "exception":
            raise TimeoutError
        if self.fault == "leak":
            return list(self.items.values())
        return (
            [self.items[store]]
            if self.items[store].text == query and self.fault != "empty"
            else []
        )

    def delete_if_present(self, name):
        if self.fault == "cleanup":
            raise TimeoutError
        self.items.pop(name, None)

    def exists(self, name):
        return name in self.items


@pytest.mark.parametrize(
    "fault,status",
    [
        ("none", "passed"),
        ("empty", "failed"),
        ("leak", "failed"),
        ("exception", "incomplete"),
        ("timeout", "incomplete"),
        ("cleanup", "incomplete"),
    ],
)
def test_file_search_offline(fault, status):
    client = Fake(fault)
    result = file_search.run(client, authorized=True, credential="synthetic-only")
    assert result["status"] == status and b"synthetic-only" not in encode(result)
    assert bool(client.items) == (fault == "cleanup")
    assert len(client.calls) <= 6


def test_file_search_disabled_and_interrupt():
    client = Fake("interrupt")
    assert file_search.run(client, credential="test")["status"] == "untested"
    assert file_search.run(client, authorized=True)["status"] == "untested"
    with pytest.raises(KeyboardInterrupt):
        file_search.run(client, authorized=True, credential="fake")
    assert not client.items


def test_reproducible_reports(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    build(a, load())
    build(b, load())
    for p in a.iterdir():
        assert p.read_bytes() == (b / p.name).read_bytes()


def test_partial_memory_operations():
    from filter_diff.compat.capture import checkpoint

    store = {
        "exact": [
            [list(ns), key, {"marker": value}] for ns, key, value in memory.RECORDS
        ]
        + [None],
        "exact_complete": True,
    }
    t = "langgraph/store/memory"
    assert score("memory", (t, "exact", "initial"), store, {})["status"] == "passed"
    store["prefix"] = [store["exact"][:2]]
    assert score("memory", (t, "prefix", "initial"), store, {}) is None
    store["prefix"][0].append([float("nan"), object()])
    assert b"invalid_sdk_value" in encode(checkpoint(store))
    assert checkpoint(store)["exact"] == store["exact"]


def test_cleanup_and_extra_metadata():
    from filter_diff.compat.capture import decide, execution_plan

    bundle = next(b for b in load() if b["kind"] == "ecosystem")
    unit = bundle["units"][0]
    t = unit["target"]
    points = next(iter(unit["executions"].values()))["actual"]["points"]
    key = t, "storage", "read-back"
    meta = {"errors": {t: {"cleanup": True}}, "run": "fault"}
    raw = {t: {"stage": "complete", "acknowledged": True, "points": points}}
    result = decide("ecosystem", {key: execution_plan("ecosystem")[key]}, raw, meta)
    assert result["units"][0]["executions"]["fault"]["status"] == "incomplete"
    points[0]["metadata"] = vectors.project(
        dict(points[0]["metadata"], extra=1), "llamaindex"
    )
    assert not vectors.check_storage("qdrant", points)


def test_detached_receipt(monkeypatch, tmp_path):
    from filter_diff.compat import capture
    from filter_diff.compat.evidence import decode

    sample = next(b for b in load() if b["kind"] == "memory")

    def replay(t, raw):
        for u in sample["units"]:
            if u["target"] != t:
                continue
            data = next(iter(u["executions"].values()))["actual"]
            item = raw.setdefault(u["case"], {}) if t.endswith("sqlite") else raw
            if u["operation"] == "recall":
                item[u["case"]] = data
            else:
                item[u["operation"]] = data
                item[u["operation"] + "_complete"] = True

    monkeypatch.setattr(memory, "probe", replay)
    monkeypatch.setattr(capture, "environment", lambda pins: pins)
    monkeypatch.setattr(capture.platform, "python_version", lambda: "3.14.8")
    a, b, ledger = [tmp_path / p for p in ("a", "b", "ledger")]
    for folder in (a, b):
        assert capture.capture("memory", folder, ledger=ledger) == 0
    first, repeat = capture.imported([a, a, b], ledger)
    assert first["runs"].keys() != repeat["runs"].keys()
    assert "stable" in repeat["units"][0]["comparisons"].values()
    path = a / "capture.json"
    data = decode(path.read_bytes())
    data["units"].pop()
    path.write_bytes(encode(data))
    with pytest.raises(ValueError):
        capture.imported([a], ledger)


def test_export_controls(tmp_path):
    from filter_diff.compat.report import UNSAFE, html

    attack = "</script><script>alert(1)</script>"
    assert attack.encode() not in html({"value": attack})
    for item in (
        b"../../escape",
        b"fake@example.invalid",
        b"/Users/private",
        b"api_key=synthetic",
        b"javascript:alert()",
    ):
        assert UNSAFE.search(item)
    sample = next(b for b in load() if b["kind"] == "memory")
    next(iter(sample["units"][0]["executions"].values()))["actual"] = [
        "arbitrary private prose"
    ]
    with pytest.raises(ValueError, match="Unreviewed"):
        build(tmp_path / "unsafe", [sample])


def test_scoped_gateway():
    ns = SimpleNamespace
    stores = {}
    calls = []

    def factory(**kw):
        calls.append(kw["http_options"])

        def create(config):
            name = "fileSearchStores/" + config["display_name"].split("-")[-1]
            stores[name] = ns(
                name=name, display_name=config["display_name"], active_documents_count=1
            )
            return stores[name]

        def get(name):
            if name not in stores:
                exc = LookupError()
                exc.code = 404
                raise exc
            return stores[name]

        def upload(file_search_store_name, file, config):
            stores[file_search_store_name].text = file.read().decode()
            return ns(done=True, error=None)

        def query(model, contents, config):
            (store,) = config["tools"][0]["file_search"]["file_search_store_names"]
            context = ns(
                file_search_store=store,
                title=store.split("/")[-1],
                text=stores[store].text,
            )
            return ns(
                candidates=[
                    ns(
                        grounding_metadata=ns(
                            grounding_chunks=[ns(retrieved_context=context)]
                        )
                    )
                ]
            )

        return ns(
            file_search_stores=ns(
                create=create,
                get=get,
                upload_to_file_search_store=upload,
                delete=lambda name, config: stores.pop(name),
            ),
            models=ns(generate_content=query),
        )

    def grant(lease, key):
        return ns(
            scope="file-search-test",
            lease=lease,
            endpoint=file_search.ENDPOINT,
            hard_cap_micros=1,
            api_key=key,
            model="fake",
        )

    def bad(lease, key):
        g = grant(lease, key)
        g.hard_cap_micros = 100001
        return g

    assert (
        file_search.trusted_run(credential="fake", issue_grant=grant)["status"]
        == "untested"
    )
    assert (
        file_search.run(
            file_search.TestGateway(bad, factory), authorized=True, credential="fake"
        )["status"]
        == "incomplete"
    )
    assert not calls
    gateway = file_search.TestGateway(grant, factory)
    assert (
        file_search.run(gateway, authorized=True, credential="synthetic")["status"]
        == "passed"
    )
    assert calls[0]["timeout"] == 5000 and calls[0]["base_url"] == file_search.ENDPOINT
    assert not stores and gateway.queries == 4
    with pytest.raises(ValueError):
        gateway.search("unknown", "zircon731")


@pytest.mark.parametrize("environment_failure", [True, False])
def test_incomplete_report(monkeypatch, tmp_path, environment_failure):
    from filter_diff.compat import capture
    from filter_diff.compat.command import main
    from filter_diff.compat.evidence import decode

    def setup(pins):
        if environment_failure:
            raise ModuleNotFoundError("private setup details")
        return pins

    def probe(t, raw):
        if t.endswith("/memory"):
            raw.update(
                exact=[[list(ns), k, {"marker": v}] for ns, k, v in memory.RECORDS]
                + [None],
                exact_complete=True,
            )
            raw["prefix"] = [raw["exact"][:2]]
            raise KeyboardInterrupt
        raise TimeoutError("private transport details")

    monkeypatch.setattr(capture.platform, "python_version", lambda: "3.14.8")
    monkeypatch.setattr(capture, "environment", setup)
    monkeypatch.setattr(memory, "probe", probe)
    folder, ledger, out = [tmp_path / p for p in ("run", "ledger", "site")]
    if environment_failure:
        assert capture.capture("memory", folder, ledger=ledger) == 2
    else:
        with pytest.raises(KeyboardInterrupt):
            capture.capture("memory", folder, ledger=ledger)
    assert (
        main(
            [
                "build",
                "--ledger",
                str(ledger),
                "--capture",
                str(folder),
                "--out",
                str(out),
            ]
        )
        == 2
    )
    results = (out / "results.json").read_bytes()
    assert b"private" not in results
    units = decode(results)["units"]
    assert sum(u["status"] == "untested" for u in units) == 2
    assert sum(u["status"] == "incomplete" for u in units) == (
        10 if environment_failure else 9
    )
    if not environment_failure:
        exact, prefix = [u for u in units if u["target"] == "langgraph/store/memory"]
        assert exact["status"] == "passed"
        assert len(next(iter(prefix["executions"].values()))["actual"][0]) == 2


def test_translation_and_transport_failures():
    from filter_diff.compat.capture import query_error

    for stage in ("translation", "framework_translation", "result_conversion", "query"):
        error = {"stage": stage, "error_type": "ValueError"}
        assert query_error(error)["status"] == "failed"
        assert query_error(dict(error, infrastructure=True))["status"] == "incomplete"
        assert (
            query_error(dict(error, error_type="ReadTimeout"))["status"] == "incomplete"
        )
    assert (
        query_error(dict(error, error_type="PersonalIdentifier"))["actual"][
            "error_type"
        ]
        == "OtherError"
    )


def test_unreviewed_number_and_sdk_replay(tmp_path):
    from filter_diff.compat.history import SDK
    from filter_diff.compat.report import describe

    data = load()
    history = next(b for b in data if b["kind"] == "history")
    command = describe(history, history["units"][0])["replay"][SDK]
    assert "--head-site" in command and "qdrant-client==1.21.0" in command
    bundle = next(b for b in data if b["kind"] == "ecosystem")
    next(iter(bundle["units"][0]["executions"].values()))["actual"]["points"][0][
        "metadata"
    ]["level"] = 987654321987654
    with pytest.raises(ValueError, match="Unreviewed"):
        build(tmp_path / "unreviewed", [bundle])


def test_gateway_close_and_source_receipts():
    def broken_close():
        raise OSError

    assert file_search.trusted_run(authorized=True)["status"] == "untested"
    client = Fake("none")
    client.client = SimpleNamespace(close=broken_close)
    evidence = {}
    file_search.execute(client, "synthetic", evidence)
    assert evidence["cleanup_errors"] == ["client"]
    for label, token in file_search.DOCUMENTS.items():
        result = file_search.result(label, evidence)
        assert result["status"] == "incomplete"
        assert result["actual"][0]["sources"] == [
            {"title": label, "marker": token, "store": label}
        ]
    assert not client.items


def test_offline_file_search_import(monkeypatch, tmp_path):
    import socket

    from filter_diff.compat import capture
    from filter_diff.compat.evidence import decode

    def deny(*args, **kwargs):
        pytest.fail("A local test attempted network access")

    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setattr(socket, "getaddrinfo", deny)
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-private-key")
    assert (
        file_search.trusted_run(authorized=True, issue_grant=deny)["status"]
        == "untested"
    )
    monkeypatch.setattr(capture.platform, "python_version", lambda: "3.14.8")
    monkeypatch.setattr(capture, "environment", lambda pins: pins)

    def managed(raw):
        file_search.run(
            Fake("none"),
            authorized=True,
            credential="synthetic-private-key",
            output=raw,
        )

    folder, ledger, out = [tmp_path / p for p in ("mock", "ledger", "site")]
    assert capture.capture("file-search", folder, ledger=ledger, managed=managed) == 0
    assert build(out, capture.imported([folder], ledger)) == 0
    data = decode((out / "results.json").read_bytes())
    assert len(data["units"]) == 2
    for u in data["units"]:
        (run,) = u["executions"]
        assert run in data["runs"] and u["input"] in data["inputs"]
        assert len(u["executions"][run]["actual"]) == 2
    for file in tmp_path.rglob("*"):
        if file.is_file():
            assert b"synthetic-private-key" not in file.read_bytes()


def test_release_receipt_rescored():
    from filter_diff.compat.capture import execution_plan

    sample = next(
        b
        for b in load()
        if b["kind"] == "release"
        and next(iter(b["runs"].values()))["version"] == "15.0.1"
    )
    plan = execution_plan("release")
    for u in sample["units"]:
        op, case = u["operation"], u["case"]
        key = (u["target"], op, case)
        observation = deepcopy(next(iter(u["executions"].values()))["actual"])
        points = observation.pop("read_back")

        def decision(row, snapshot=points, key=key):
            raw = {
                "queries": {key[1] + "/" + key[2]: row},
                "points": snapshot,
                "read_back": True,
            }
            return (score("release", key, raw, plan[key]) or {}).get(
                "status", "incomplete"
            )

        assert decision(observation) == "passed"
        assert decision(observation, {}) == "incomplete"
        damaged = deepcopy(points)
        damaged["a"]["metadata"]["flag"] = 1
        assert decision(observation, damaged) == "incomplete"
        assert decision(dict(observation, sdk_filters=[])) == "incomplete"
        assert decision(dict(observation, sdk_completed=1)) == "incomplete"
        assert decision(dict(observation, sdk_filters=[{"should": []}])) == "failed"
        assert (
            decision(dict(observation, violations=["filter_translation"])) == "failed"
        )
        assert (
            decision(
                dict(
                    observation,
                    parameters=[{"owned": False, "limit": 2, "query": vectors.QUERY}],
                )
            )
            == "failed"
        )
        if op == "vector":
            assert decision(dict(observation, scores=[True])) == "failed"
            assert decision(dict(observation, scores=[9999.0])) == "failed"


def test_partial_leak_is_a_failure():
    key = ("adk/memory/local", "recall", "zircon")
    partial = {"zircon": {"zircon": [["zircon"]]}}
    assert score("memory", key, partial, {}) is None
    partial["zircon"]["cobalt"] = [["cobalt"]]
    assert score("memory", key, partial, {})["status"] == "failed"
    t = "langgraph/store/memory"
    for op, rows in (
        ("prefix", [[[["probe", "ab"], "same", {"marker": "neighbor"}]]]),
        ("exact", [None]),
    ):
        assert score("memory", (t, op, "initial"), {op: rows}, {})["status"] == "failed"


def test_file_search_rechecks_sources_and_partial_completion():
    evidence = file_search.run(Fake("none"), authorized=True, credential="offline")
    evidence["results"].pop()
    evidence["status"] = "incomplete"
    assert file_search.result("north", evidence)["status"] == "passed"
    assert file_search.result("south", evidence)["status"] == "incomplete"
    evidence["results"][-1] = deepcopy(evidence["results"][0])
    assert file_search.result("north", evidence)["status"] == "incomplete"
    evidence["results"][0]["sources"][0]["store"] = "foreign"
    assert file_search.result("north", evidence)["status"] == "failed"
    evidence["results"][0]["sources"][0]["store"] = "unknown"
    assert file_search.result("north", evidence)["status"] == "incomplete"


def test_scoped_source_unavailable():
    class Unattributed(Fake):
        def search(self, store, query):
            return [SimpleNamespace(store=None, title="north", text="zircon731")]

    client = Unattributed("none")
    result = file_search.run(client, authorized=True, credential="offline")
    assert result["status"] == "incomplete" and result["stage"] == "source"
    assert not client.items


def test_release_close_error(monkeypatch):
    from filter_diff.compat import capture, releases

    class BrokenClose:
        exact = True

        def __init__(self, server, vectors):
            self.collection = "scoped"

        def close(self):
            raise OSError

    target = "haystack/qdrant/local"
    monkeypatch.setitem(releases.REGISTRY, tuple(target.split("/")), BrokenClose)

    def setup(adapter, core, storage):
        storage["error"] = {"error_type": "TimeoutError", "stage": "write"}

    monkeypatch.setattr(releases, "prepare", setup)
    item = {}
    releases.probe(target, None, item)
    assert not item["cleaned"] and item["close_error"] == "OSError"
    assert item["queries"]["scan/eq-string"]["error_type"] == "TimeoutError"
    assert item["stage"] == "write"
    assert (
        capture.query_error(item["queries"]["scan/eq-string"])["status"] == "incomplete"
    )


def test_private_capture_withholds_only_unknown_payload(tmp_path, monkeypatch):
    from filter_diff.compat import capture, command
    from filter_diff.compat.evidence import decode

    def probe(t, raw):
        if t == "adk/memory/local":
            for token in memory.SCOPES.values():
                raw[token] = {
                    k: [[k]] if token == k else [] for k in memory.SCOPES.values()
                }
            raw["zircon"]["cobalt"] = [[987654321987654]]

    monkeypatch.setattr(capture.platform, "python_version", lambda: "3.14.8")
    monkeypatch.setattr(capture, "environment", lambda pins: pins)
    monkeypatch.setattr(memory, "probe", probe)
    folder, ledger, out = [tmp_path / p for p in ("run", "ledger", "site")]
    assert capture.capture("memory", folder, ledger=ledger) == 2
    assert (
        command.main(
            [
                "build",
                "--capture",
                str(folder),
                "--ledger",
                str(ledger),
                "--out",
                str(out),
            ]
        )
        == 2
    )
    units = decode((out / "results.json").read_bytes())["units"]
    assert sum(u["status"] == "passed" for u in units) == 3
    receipt = next(
        iter(next(u for u in units if u["case"] == "zircon")["executions"].values())
    )
    assert receipt["status"] == "failed" and receipt["actual"] is None
    assert "withheld" in receipt["reason"]
    assert all(b"987654321987654" not in f.read_bytes() for f in out.iterdir())
