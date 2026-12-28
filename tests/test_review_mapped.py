"""Only complete, independently checked scans can resolve a mixed write conflict."""

import json
from copy import deepcopy
from types import SimpleNamespace
from xml.etree import ElementTree as ET

import pytest

from filter_diff.cases import load_suite
from filter_diff.review import decisions, mapped, observations, report

ELASTIC = "haystack/elasticsearch/docker"
WEAVIATE = "haystack/weaviate/docker"
INDEX = "a" * 32
MESSAGES = {
    ELASTIC: (
        "DocumentStoreError: Failed to write documents to Elasticsearch. Errors:\n"
        "[{'create': {'_index': 'fd_" + INDEX + "', '_id': 'string_author', "
        "'status': 400, 'error': {'type': 'document_parsing_exception', 'reason': "
        "'[1:11] object mapping for [author] tried to parse field [author] as object, "
        "but found a concrete value'}}}]"
    ),
    WEAVIATE: (
        "DocumentStoreError: Failed to write object with id 'string_author'. Error: "
        "'WeaviateInsertManyAllFailedError(\"Every object failed during insertion. Here is the set of all errors: "
        "invalid object property 'author' on class 'Fd"
        + INDEX
        + "': object must be a map, but got: string\")'"
    ),
}
MESSAGES["haystack/opensearch/docker"] = (
    MESSAGES[ELASTIC]
    .replace("Elasticsearch", "OpenSearch")
    .replace("document_parsing_exception", "mapper_parsing_exception")
    .replace("[1:11] ", "")
)


def query(ids, error=None):
    return {
        "ids": ids,
        "stage": "query",
        "error_type": error,
        "error_message": "failed" if error else None,
        "explicit_error": False,
    }


def probes(key=ELASTIC):
    return {
        "mixed": {
            "stored": {
                "search": {"author": {"team": "search"}},
                "empty_author": {"author": {}},
            },
            "rejected": {"string_author": MESSAGES[key]},
            "queries": [query(["search"]), query(["empty_author"])],
        },
        "scalar": {
            "stored": {"string_author": {"author": "search"}},
            "rejected": {},
            "queries": [query([]), query(["string_author"])],
        },
    }


@pytest.fixture
def odd():
    return load_suite("all")["odd"]


@pytest.mark.parametrize("key", MESSAGES)
def test_native_scans_cover_every_id_without_changing_expectations(key, odd):
    raw = probes(key)
    original = deepcopy(raw)
    assert mapped.required(key, "odd")
    assert not mapped.required(key, "nested")
    assert not mapped.required("haystack/pgvector/docker", "odd")
    record, parts = mapped.combine(key, odd, raw)
    assert record["stored"] == {d.id: d.meta for d in odd.documents}
    assert record["queries"] == [
        query(["search"]),
        query(["empty_author", "string_author"]),
    ]
    for case, result in zip(odd.cases, record["queries"], strict=True):
        assert set(result["ids"]) == case.expected_ids
        assert all(
            not p["missing_ids"] and not p["extra_ids"] for p in parts[case.id].values()
        )
    assert raw == original


@pytest.mark.parametrize(
    "change",
    [
        lambda p: p.pop("scalar"),
        lambda p: p["mixed"]["rejected"].clear(),
        lambda p: p["mixed"]["rejected"].update(
            string_author="TimeoutError: timed out"
        ),
        lambda p: p["mixed"]["rejected"].update(search="another failure"),
        lambda p: p["mixed"]["rejected"].update(
            string_author=MESSAGES[ELASTIC].replace("[author]", "[other]")
        ),
        lambda p: p["mixed"]["rejected"].update(
            string_author=MESSAGES[ELASTIC].replace("400", "503")
        ),
        lambda p: p["mixed"]["rejected"].update(string_author=MESSAGES[WEAVIATE]),
        lambda p: p["mixed"]["stored"].pop("empty_author"),
        lambda p: p["mixed"]["stored"].update(p["scalar"]["stored"]),
        lambda p: p["scalar"]["stored"].clear(),
        lambda p: p["scalar"]["stored"]["string_author"].update(author={}),
        lambda p: p["scalar"]["rejected"].update(string_author=MESSAGES[ELASTIC]),
        lambda p: p["scalar"]["queries"].pop(),
        lambda p: p["mixed"]["queries"][0].update(ids=["search", "search"]),
        lambda p: p["mixed"]["queries"][1].update(
            ids=["empty_author", "string_author"]
        ),
        lambda p: p["scalar"]["queries"][0].update(ids=["other"]),
        lambda p: p["scalar"]["queries"][0].update(ids=None),
        lambda p: p["scalar"]["queries"][0].update(status="pass"),
    ],
)
def test_bad_partition_evidence_is_rejected(change, odd):
    raw = probes()
    change(raw)
    with pytest.raises(ValueError):
        mapped.combine(ELASTIC, odd, raw)


def score(key, odd, raw):
    backend = key.split("/")[1]
    server = SimpleNamespace(service=decisions.SERVICES[backend], version="test")
    versions = dict.fromkeys(
        observations.TARGETS[key.rsplit("/", 1)[0]].packages, "test"
    )
    record, _ = mapped.combine(key, odd, raw)
    run = observations.legacy(key, odd, record, server, versions)
    run["mapping_probes"] = raw
    config = {"targets": [key]}
    evidence = {"identity": dict(config, sha="test"), "legacy": {key: {"odd": run}}}
    return decisions.validate(evidence, config, {"odd": odd}, "test")


def test_missing_hit_blocks_and_masked_hit_is_rejected(odd, monkeypatch):
    monkeypatch.setattr(observations, "REFERENCE", Reference)
    base = score(ELASTIC, odd, probes())
    raw = probes()
    raw["scalar"]["queries"][1]["ids"] = []
    head = score(ELASTIC, odd, raw)
    rows = list(decisions.compare(base, head, {}, "2026-12-27"))
    assert [r["decision"] for r in rows] == ["unchanged", "regression"]
    assert rows[1]["head"]["missing_ids"] == ["string_author"]
    assert rows[1]["head"]["partitions"]["scalar"]["missing_ids"] == ["string_author"]
    original = observations.legacy

    def tamper(*args):
        run = original(*args)
        run["results"][1]["targets"]["haystack/elasticsearch"]["ids"].append(
            "string_author"
        )
        return run

    monkeypatch.setattr(observations, "legacy", tamper)
    with pytest.raises(ValueError, match="Inconsistent partitioned scan"):
        score(ELASTIC, odd, raw)


class Reference:
    key = title = "reference"
    packages = ()
    mode = "local"
    limitations = None

    def setup(self, docs):
        self.docs = docs
        return {}

    def read_back(self):
        return {d.id: d.meta for d in self.docs}

    def run(self, expr):
        from filter_diff.model import Outcome

        return Outcome(
            ids=frozenset(
                ["search"] if expr["op"] == "==" else ["empty_author", "string_author"]
            )
        )

    def teardown(self):
        pass


def test_query_error_cannot_hide_other_partition_or_transport_failure(odd, monkeypatch):
    monkeypatch.setattr(observations, "REFERENCE", Reference)
    raw = probes(WEAVIATE)
    raw["mixed"]["queries"][0] = query(None, "DocumentStoreError")
    raw["scalar"]["queries"][0] = query(["string_author"])
    base = score(WEAVIATE, odd, raw)
    rows = list(decisions.compare(base, base, {}, "2026-12-27"))
    first = rows[0]
    assert first["decision"] == "pre_existing" and first["head"]["status"] == "failure"
    assert first["head"]["partitions"]["scalar"]["extra_ids"] == ["string_author"]
    data = {
        "results": rows,
        "review": [],
        "reasons": [],
        "errors": [],
        "targets": [WEAVIATE],
        "replay": "cmd",
        "seconds": 1,
    }
    report.summarize(data)
    md = report.markdown(data)
    assert (
        "Mixed mapping evidence" in md
        and "string_author" in md
        and "DocumentStoreError" in md
    )
    xml = ET.fromstring(report.junit(data))
    assert (
        json.loads(xml[1].findtext("system-err"))["head"] == first["head"]["partitions"]
    )
    raw["scalar"]["queries"][0] = query(None, "ConnectError")
    head = score(WEAVIATE, odd, raw)
    assert (
        next(decisions.compare(base, head, {}, "2026-12-27"))["decision"]
        == "incomplete"
    )


@pytest.mark.parametrize(
    "message",
    [
        "Deadline Exceeded",
        "failed to connect to all addresses",
        "Connection reset by peer",
        "StatusCode.UNAVAILABLE",
        "ConnectionTimeout",
        "Socket closed",
    ],
)
@pytest.mark.parametrize("side", ["mixed", "scalar"])
def test_wrapped_outage_is_never_a_known_failure(odd, monkeypatch, side, message):
    monkeypatch.setattr(observations, "REFERENCE", Reference)
    raw = probes(WEAVIATE)
    raw["mixed"]["queries"][0] = query(None, "DocumentStoreError")
    raw[side]["queries"][0] = dict(
        query(None, "DocumentStoreError"),
        error_message=f"Failed to query documents in Weaviate. Error: {message}",
    )
    results = score(WEAVIATE, odd, raw)
    rows = list(decisions.compare(results, results, {}, "2026-12-27"))
    data = {"results": rows, "errors": [], "review": []}
    report.summarize(data)
    assert rows[0]["decision"] == "incomplete" and data["exit_code"] == 2


def test_full_native_write_is_reviewed_and_still_requires_correct_control(
    odd, monkeypatch
):
    monkeypatch.setattr(observations, "REFERENCE", Reference)
    base = score(ELASTIC, odd, probes())
    raw = probes()
    raw["mixed"]["stored"].update(raw["scalar"]["stored"])
    raw["mixed"]["rejected"].clear()
    raw["mixed"]["queries"][1]["ids"].append("string_author")
    head = score(ELASTIC, odd, raw)
    assert all(
        o["status"] == "pass" and o["mixed_write"] == "accepted" for o in head.values()
    )

    def compare(a, b):
        return [r["decision"] for r in decisions.compare(a, b, {}, "2026-12-27")]

    assert compare(base, head) == ["review", "review"]
    assert compare(head, base) == ["capability_lost", "capability_lost"]
    assert compare(head, head) == ["unchanged", "unchanged"]
    raw["scalar"]["queries"][1]["ids"].clear()
    bad_control = score(ELASTIC, odd, raw)
    assert compare(head, bad_control) == ["unchanged", "regression"]
    raw["scalar"]["queries"][1]["ids"].append("string_author")
    raw["mixed"]["queries"][1]["ids"].remove("string_author")
    wrong = score(ELASTIC, odd, raw)
    assert compare(head, wrong) == ["unchanged", "regression"]


def test_normalized_partition_errors_and_partial_worsening(odd, monkeypatch):
    monkeypatch.setattr(observations, "REFERENCE", Reference)
    raw = probes(WEAVIATE)
    error = raw["mixed"]["queries"][0] = query(None, "DocumentStoreError")
    error["error_message"] = "class Fd" + "a" * 32 + " is not filterable"
    base = score(WEAVIATE, odd, raw)
    assert "a" * 32 in error["error_message"]
    error["error_message"] = "class Fd" + "b" * 32 + " is not filterable"
    assert base == score(WEAVIATE, odd, raw)
    raw["scalar"]["queries"][0]["ids"].append("string_author")
    head = score(WEAVIATE, odd, raw)
    assert (
        next(decisions.compare(base, head, {}, "2026-12-27"))["decision"] == "worsened"
    )


def test_failed_mapping_preserves_both_probes_without_creating_a_baseline(
    tmp_path, monkeypatch
):
    from contextlib import nullcontext

    from filter_diff.cli import main
    from filter_diff.review import isolation, plan

    raw = probes()
    for part in raw.values():
        part["queries"].pop()
    raw["mixed"]["rejected"]["string_author"] = "DocumentStoreError: no disk space"
    server = SimpleNamespace(
        service=decisions.SERVICES["elasticsearch"], version="test"
    )
    requests = []

    def observe(*args, **kwargs):
        request = json.loads(kwargs["request"])
        requests.append(request)
        return json.dumps(
            {
                "nonce": request["nonce"],
                "imports": {},
                "observations": {"odd": raw["mixed"], mapped.CONTROL: raw["scalar"]},
            }
        ).encode()

    def export(repo, sha, roots, destination):
        destination.mkdir(parents=True)

    monkeypatch.setattr(plan, "resolve", lambda repo, ref: ref)
    monkeypatch.setattr(plan, "changed", lambda *args: ["path"])
    monkeypatch.setattr(plan, "plan", lambda *args: {"targets": [ELASTIC]})
    monkeypatch.setattr(plan, "sources", lambda *args: {"src/filter_diff": ("src", [])})
    monkeypatch.setattr(plan, "export", export)
    monkeypatch.setattr(plan, "git", lambda *args: b"")
    monkeypatch.setattr(isolation, "build", lambda: ("image", {}))
    monkeypatch.setattr(isolation, "runtime", lambda image: ["test-layer"])
    monkeypatch.setattr(
        isolation, "database", lambda *args: nullcontext(("net", server))
    )
    monkeypatch.setattr(isolation, "container", observe)
    out = tmp_path / "result"
    assert (
        main(
            [
                "review",
                "--base",
                "base",
                "--head",
                "head",
                "--case",
                "nested-eq-odd-shapes",
                "--out",
                str(out),
            ]
        )
        == 2
    )
    assert len(requests) == 2
    for req in requests:
        mixed, scalar = req["datasets"]["odd"], req["datasets"][mapped.CONTROL]
        assert mixed["filters"] == scalar["filters"] and len(scalar["filters"]) == 1
        assert scalar["documents"] == [mixed["documents"][1]]
        assert len(mixed["documents"]) == 3
        assert "expected_ids" not in json.dumps(req)
    for role in ("base", "head"):
        assert not (out / f"{role}.json").exists()
        assert (
            json.loads((out / f"{role}-invalid-mapping.json").read_text())[
                "mapping_probes"
            ]
            == raw
        )
    assert "invalid-mapping.json" in (out / "report.md").read_text()
