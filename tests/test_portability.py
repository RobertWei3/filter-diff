"""Comparison contracts with no optional imports or running services."""

import json
import xml.etree.ElementTree as ET
from contextlib import contextmanager

import pytest

from filter_diff import cli
from filter_diff.adapters.qdrant import Haystack, LangChain, Native, Unsupported, scroll
from filter_diff.cases import load_suite
from filter_diff.portability import REGISTRY, assess, run_matrix


class Fake(Native):
    packages = ()
    closed = False

    def setup(self):
        pass

    def close(self):
        self.closed = True

    def write(self, docs):
        self.docs = docs

    def read_back(self, evidence):
        evidence["points"] = {d.id: {"payload": d.meta, "vector": self.vectors[d.id]} for d in self.docs}

    def translate(self, expr):
        return {"key": expr["field"], "value": expr["value"]}

    @contextmanager
    def observe(self, operation, row):
        self.trace = row
        yield

    def scan(self, condition):
        result = ["a"] if condition["value"] == "x" else []
        self.trace.update(sdk_filter=condition, sdk_ids=result, calls=1)
        return result

    def vector(self, condition):
        return [(i, 1.0) for i in self.scan(condition)]


KEY = ("native", "qdrant", "local")


def fake_run(monkeypatch, cls):
    monkeypatch.setitem(REGISTRY, KEY, cls)
    return run_matrix(load_suite("core", case_id="eq-string"), [KEY], check=True)


def test_adapter_contract(monkeypatch):
    result = fake_run(monkeypatch, Fake)
    assert result["exit_code"] == 0
    assert [r["ids"] for r in result["results"]] == [["a"], ["a"]]
    assert result["results"][1]["expected_top_k"] == ["a"]
    assert Haystack(None, {}).translate({"op": "==", "field": "tag", "value": "x"})["field"] == "meta.tag"
    assert LangChain.scan_unavailable and not hasattr(LangChain, "scan")


@pytest.mark.parametrize("stage", ["setup", "write", "read_back", "translation", "query", "refusal"])
def test_error_stages(monkeypatch, stage):
    def broken(self, *args):
        if stage == "query":
            self.trace.update(calls=1, sdk_completed=False)
        if stage == "refusal":
            raise Unsupported("not mapped")
        raise RuntimeError("unavailable")

    method = {"translation": "translate", "query": "scan", "refusal": "translate"}.get(stage, stage)
    monkeypatch.setattr(Fake, method, broken)
    result = fake_run(monkeypatch, Fake)
    assert result["exit_code"] == (1 if stage in ("refusal", "query") else 2)
    row = result["results"][0]
    assert row["stage"] == {"refusal": "translation"}.get(stage, stage)
    assert row["error_type"] == ("Unsupported" if stage == "refusal" else "RuntimeError")


def test_storage_and_conversion(monkeypatch):
    class Lost(Fake):
        def read_back(self, evidence):
            super().read_back(evidence)
            evidence["points"]["a"]["payload"].pop("tag")

    result = fake_run(monkeypatch, Lost)
    assert result["datasets"]["core"]["documents"]["a"]["tag"] == "x"
    assert result["results"][0]["first_divergence"] == "storage"

    class Dropped(Fake):
        def scan(self, condition):
            super().scan(condition)
            return []

    row = fake_run(monkeypatch, Dropped)["results"][0]
    assert row["first_divergence"] == "result_conversion"
    assert row["missing_ids"] == ["a"] and row["status"] == "failure"


@pytest.mark.parametrize(
    ("hits", "exact", "status"),
    [
        (["a", "b"], True, "pass"),
        (["a", "c"], True, "pass"),
        (["b", "a"], True, "failure"),
        (["a", "a"], True, "failure"),
        (["a", "b", "c"], False, "failure"),
        (["b"], False, "pass"),
        (["d"], False, "failure"),
        ([], True, "failure"),
    ],
)
def test_vector_boundaries(hits, exact, status):
    row = {"operation": "vector", "ids": hits, "expected_ids": ["a", "b", "c"]}
    assess(row, {"a": [3], "b": [2], "c": [2], "d": [4]}, exact)
    assert row["status"] == status


def test_scroll_including_zero_cursor():
    class Client:
        def scroll(self, **kwargs):
            return {None: ([1, 2], 0), 0: ([3], None)}[kwargs["offset"]]

    assert list(scroll(Client(), "example")) == [1, 2, 3]

    class Stuck:
        def scroll(self, **kwargs):
            return [], "same"

    with pytest.raises(RuntimeError, match="cursor"):
        list(scroll(Stuck(), "example"))


def test_compare_cli_reports(monkeypatch, tmp_path):
    monkeypatch.setitem(REGISTRY, KEY, Fake)
    args = ["--framework", "native", "--case", "eq-string", "--check", "--out", str(tmp_path)]
    assert cli.main(["compare", *args]) == 0
    assert json.loads((tmp_path / "results.json").read_text())["summary"]["operation"]["scan"] == {"pass": 1}
    assert ET.parse(tmp_path / "junit.xml").getroot().get("tests") == "2"
    assert "| eq-string | vector | pass |" in (tmp_path / "report.md").read_text()
    assert (
        cli.main(["run", "--targets", "langchain/qdrant", "--operation", "scan", "--out", str(tmp_path)]) == 2
    )
    assert ET.parse(tmp_path / "junit.xml").getroot().get("skipped") == "24"
    assert cli.main(["compare", "--case", "gt-date", "--check"]) == 2
    with pytest.raises(SystemExit) as e:
        cli.main(["compare", "--targets", "haystack/faiss"])
    assert e.value.code == 2


def test_replay_and_exit_precedence(monkeypatch, tmp_path):
    class Unavailable(Fake):
        def setup(self):
            raise ImportError("missing framework")

    class Wrong(Fake):
        def scan(self, condition):
            super().scan(condition)
            return ["b"]

    monkeypatch.setitem(REGISTRY, KEY, Wrong)
    monkeypatch.setitem(REGISTRY, ("haystack", "qdrant", "local"), Unavailable)
    assert (
        cli.main(
            [
                "compare",
                "--framework",
                "haystack,native",
                "--case",
                "eq-string",
                "--check",
                "--out",
                str(tmp_path),
            ]
        )
        == 2
    )
    root = ET.parse(tmp_path / "junit.xml").getroot()
    assert root.get("failures") == root.get("errors") == "2"
    row = json.loads((tmp_path / "results.json").read_text())["results"][-1]
    assert row["missing_ids"] == ["a"] and row["extra_ids"] == ["b"]
    fixture = next((tmp_path / "repro").glob("*.yaml"))
    assert (
        cli.main(
            [
                "compare",
                "--framework",
                "native",
                "--cases",
                str(fixture),
                "--check",
                "--out",
                str(tmp_path / "again"),
            ]
        )
        == 1
    )


def test_no_sdk_response_cannot_pass(monkeypatch):
    class Bypass(Fake):
        def scan(self, condition):
            self.trace.update(calls=0)
            return ["a"]

    result = fake_run(monkeypatch, Bypass)
    assert result["exit_code"] == 2
    assert all(r["stage"] == "adapter" for r in result["results"])


def test_mapping_drift(monkeypatch):
    class Wrong(Fake):
        def translate(self, expr):
            return {"key": "wrong", "value": "missing"}

    result = fake_run(monkeypatch, Wrong)
    assert all(r["first_divergence"] == "field_mapping" for r in result["results"])
    assert all(r["missing_ids"] == ["a"] for r in result["results"])


def test_visibility_deadline_retains_partial_data():
    class Empty:
        def scroll(self, **kwargs):
            return [], None

    adapter = Native(None, {"a": [1.0]})
    adapter.client = Empty()
    evidence = {}
    with pytest.raises(TimeoutError, match="missing"):
        adapter.read_back(evidence, timeout=0)
    assert evidence["points"] == {}


def test_exploratory_vector_invariants_reach_cli_and_junit(monkeypatch, tmp_path):
    class Overflow(Fake):
        def scan(self, condition):
            if condition.get("value") == 2:
                hits = ["a", "a", "b"]
                self.trace.update(sdk_filter=condition, sdk_ids=hits, calls=1)
                return hits
            return super().scan(condition)

    monkeypatch.setitem(REGISTRY, KEY, Overflow)
    path = tmp_path / "inputs.yaml"
    path.write_text("""
documents: [{id: a, meta: {tag: x}}, {id: b, meta: {n: 2}}]
cases:
- {id: control, filter: {field: tag, op: '==', value: x}, expected_ids: [a]}
- {id: probe, filter: {field: n, op: '==', value: 2}}
""")
    assert (
        cli.main(
            [
                "compare",
                "--framework",
                "native",
                "--operation",
                "vector",
                "--cases",
                str(path),
                "--out",
                str(tmp_path),
                "--check",
            ]
        )
        == 1
    )
    probe = json.loads((tmp_path / "results.json").read_text())["results"][1]
    assert probe["status"] == "failure" and set(probe["violations"]) == {"top_k", "duplicate_ids"}
    assert ET.parse(tmp_path / "junit.xml").find("testcase[@name='vector.probe']/failure") is not None
    assert "| probe | vector | failure" in (tmp_path / "report.md").read_text()


@pytest.mark.parametrize("issue", ["field_mapping", "result_conversion"])
def test_coincidental_negative_cannot_pass(monkeypatch, issue):
    class Wrong(Fake):
        def scan(self, condition):
            result = super().scan(condition)
            if issue == "field_mapping":
                self.trace["sdk_filter"] = {"key": "wrong"}
            else:
                self.trace["sdk_ids"] = ["a"]
            return result

    monkeypatch.setitem(REGISTRY, KEY, Wrong)
    result = run_matrix(load_suite("core", case_id="in-empty-list"), [KEY], check=True)
    assert result["exit_code"] == 1
    for r in result["results"]:
        assert r["ids"] == r["expected_ids"] == []
        assert r["status"] == "failure" and issue in r["violations"]


def test_unavailable_native_keeps_framework_differences(monkeypatch):
    class Offline(Fake):
        def setup(self):
            raise ImportError

    class Other(Fake):
        def scan(self, condition):
            super().scan(condition)
            self.trace["sdk_ids"] = ["b"]
            return ["b"]

    keys = [(framework, "qdrant", "local") for framework in ("haystack", "langchain", "native")]
    for key, cls in zip(keys, (Fake, Other, Offline)):
        monkeypatch.setitem(REGISTRY, key, cls)
    data = run_matrix(load_suite("core", case_id="eq-string"), keys, ("vector",), check=True)
    assert data["exit_code"] == 2
    diff = data["results"][0]["differences"]["langchain"]
    assert diff["missing_ids"] == ["b"] and diff["extra_ids"] == ["a"]


def test_metadata_conversion_loss_without_id_drift(monkeypatch):
    class Loss(Fake):
        def scan(self, condition):
            result = super().scan(condition)
            self.trace["sdk_metadata"] = {"a": {"tag": "x", "v": True}}
            self.trace["framework_metadata"] = {"a": {"v": 1}}
            return result

    result = fake_run(monkeypatch, Loss)
    for row in result["results"]:
        assert row["ids"] == row["sdk_ids"] == ["a"]
        assert row["first_divergence"] == "result_conversion"
        assert set(row["metadata_changes"]["a"]) == {"tag", "v"}


def test_replay_never_overwrites_inputs(monkeypatch, tmp_path):
    monkeypatch.setitem(REGISTRY, KEY, Fake)
    path = tmp_path / "repro" / "case-001.yaml"
    path.parent.mkdir()
    original = """
documents: [{id: a, meta: {tag: x}}]
cases:
- {id: mismatch, filter: {field: tag, op: '==', value: y}, expected_ids: [a]}
- {id: correct, filter: {field: tag, op: '==', value: x}, expected_ids: [a]}
"""
    path.write_text(original)
    args = ["compare", "--framework", "native", "--cases", str(path), "--out", str(tmp_path), "--check"]
    assert cli.main(args) == 1
    assert path.read_text() == original
    assert len(list(path.parent.glob("*.yaml"))) == 2
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "results.json").symlink_to(path)
    assert cli.main([*args, "--out", str(tmp_path / "other")]) == 2
    assert path.read_text() == original


def test_xml_forbidden_characters_in_name_and_error(monkeypatch, tmp_path):
    from filter_diff.checks import Check, junit

    class Broken(Fake):
        def setup(self):
            raise RuntimeError("invalid\x00 and \x1b[1m<&>")

    monkeypatch.setitem(REGISTRY, KEY, Broken)
    path = tmp_path / "custom.yaml"
    path.write_text(r"""
documents: [{id: a, meta: {tag: x}}]
cases:
- {id: "input\x01", filter: {field: tag, op: '==', value: x}, expected_ids: [a]}
""")
    assert cli.main(["compare", "--framework", "native", "--cases", str(path), "--out", str(tmp_path)]) == 2
    test = ET.parse(tmp_path / "junit.xml").find("testcase")
    assert test.get("name").startswith("scan.input") and "<&>" in test.find("error").get("message")
    assert json.loads((tmp_path / "results.json").read_text())["results"][0]["case"] == "input\x01"
    ET.fromstring(junit([Check("test", "\x00", "failure", "\ufffe")]))


def test_native_error_with_partial_ids_does_not_block_fallback():
    from filter_diff.portability import compare_rows

    rows = [
        {
            "target": f"{framework}/qdrant/local",
            "backend": "qdrant",
            "mode": "local",
            "framework": framework,
            "case": "probe",
            "operation": "vector",
            "ids": ids,
            "status": status,
        }
        for framework, ids, status in [
            ("haystack", ["a"], "pass"),
            ("langchain", ["b"], "pass"),
            ("native", ["a"], "error"),
        ]
    ]
    compare_rows(rows)
    assert rows[0]["differences"]["langchain"]["ids"] == ["b"]


def test_swapped_fields_with_same_negative_answer():
    from filter_diff.portability import check_conversion

    expr = {
        "op": "AND",
        "conditions": [
            {"field": "tag", "op": "==", "value": "x"},
            {"field": "label", "op": "==", "value": "y"},
        ],
    }
    for swap in (False, True):
        terms = [
            {"key": "label", "match": {"value": "x" if swap else "y"}},
            {"key": "tag", "match": {"value": "y" if swap else "x"}},
        ]
        row = {"operation": "scan", "ids": [], "sdk_ids": [], "expected_ids": [], "sdk_filter": {"must": terms}}
        assess(row, {})
        check_conversion(row, expr, "")
        assert row["status"] == ("failure" if swap else "pass")


def test_non_mapping_sdk_metadata_is_visible(monkeypatch):
    class Coercion(Fake):
        def scan(self, condition):
            result = super().scan(condition)
            self.trace.update(sdk_metadata={"a": None}, framework_metadata={"a": {}})
            return result

    row = fake_run(monkeypatch, Coercion)["results"][0]
    assert row["first_divergence"] == "result_conversion"
    assert "*" in row["metadata_changes"]["a"]


def test_changed_filter_on_second_page():
    from filter_diff.portability import check_conversion

    expr = {"field": "tag", "op": "==", "value": "x"}
    pages = [{"key": "tag", "match": {"value": v}} for v in ("x", "y")]
    row = {
        "operation": "scan",
        "ids": [],
        "sdk_ids": [],
        "expected_ids": [],
        "sdk_filter": pages[0],
        "sdk_filters": pages,
    }
    assess(row, {})
    check_conversion(row, expr, "")
    assert row["status"] == "failure" and row["divergent_call"] == 2
