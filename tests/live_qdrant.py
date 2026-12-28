"""Opt-in real adapter tests. Run explicitly in a compare environment."""

import json
import signal
import subprocess
import sys
import time

import pytest

from filter_diff.adapters.qdrant import LangChain
from filter_diff.cases import load_suite
from filter_diff.portability import REGISTRY, run_matrix
from filter_diff.services import Sandbox, docker


def test_broken_mapping(monkeypatch):
    class Broken(LangChain):
        def translate(self, expr):
            return super().translate({**expr, "field": "wrong"})

    monkeypatch.setitem(REGISTRY, ("langchain", "qdrant", "local"), Broken)
    local = [k for k in REGISTRY if k[2] == "local"]
    data = run_matrix(load_suite("core", case_id="eq-string"), local, check=True)
    assert data["exit_code"] == 1
    failures = [r for r in data["results"] if "first_divergence" in r]
    assert len(failures) == 1
    row = failures[0]
    assert (row["framework"], row["operation"], row["status"]) == ("langchain", "vector", "failure")
    assert row["first_divergence"] == "field_mapping"
    assert row["sdk_filter"]["must"][0]["key"] == "metadata.wrong"
    assert row["missing_ids"] == ["a"] and row["sdk_ids"] == []
    assert sum(r["status"] == "pass" for r in data["results"]) == 4


WORKER = """
import json, sys, time
from pathlib import Path
from filter_diff.adapters.qdrant import Native
from filter_diff.services import Sandbox
from filter_diff.cli import main

start = Sandbox.start
def capture(self):
    global server
    server = self
    start(self)
Sandbox.start = capture
query = Native.vector
def hold(self, condition):
    result = query(self,condition)
    if sys.argv[2] == 'compare':
        assert result == [('a',1.0)]
    else:
        assert result == [('d',4.0),('c',3.0)]
    Path(sys.argv[1]).write_text(json.dumps([server.name,server.ports[6333],self.collection]))
    time.sleep(200)
Native.vector = hold
options = ['--case','eq-string'] if sys.argv[2] == 'compare' else ['--suite','retrieval']
main([sys.argv[2],'--mode','docker','--framework','native',*options,'--out',sys.argv[1]+'.out'])
"""


def owned(name):
    return docker("ps", "-aq", "--filter", f"label=filter-diff.owner={name}")


@pytest.mark.parametrize("command", ["compare", "behaviors"])
def test_docker_concurrent_interrupts(tmp_path, command):
    files = [tmp_path / str(i) for i in range(2)]
    workers = []
    try:
        for path in files:
            workers.append(subprocess.Popen([sys.executable, "-c", WORKER, str(path), command]))
        deadline = time.monotonic() + 150
        while not all(f.exists() and f.stat().st_size for f in files):
            assert all(p.poll() is None for p in workers) and time.monotonic() < deadline
            time.sleep(0.2)
        first, second = [json.loads(f.read_text()) for f in files]
        assert all(a != b for a, b in zip(first, second))
        mounts = [json.loads(docker("inspect", "--format", "{{json .Mounts}}", s[0])) for s in (first, second)]
        workers[0].terminate()
        assert workers[0].wait(timeout=45) == 143
        assert not owned(first[0])
        assert docker("inspect", "--format", "{{.State.Running}}", second[0]) == "true"
        workers[1].send_signal(signal.SIGINT)
        assert workers[1].wait(timeout=45) != 0
        assert not owned(second[0])
        if command == "behaviors":
            for path in files:
                data = json.loads((path.with_suffix(".out") / "results.json").read_text())
                assert data["exit_code"] == 2 and "Execution interrupted" in data["errors"]
        volumes = set(docker("volume", "ls", "-q").splitlines())
        assert volumes.isdisjoint(m["Name"] for group in mounts for m in group if m["Type"] == "volume")
    finally:
        for proc in workers:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=45)


def test_docker_setup_failure(monkeypatch):
    names = []
    start = Sandbox.start

    def fail(self):
        names.append(self.name)
        start(self)
        raise RuntimeError("injected startup failure")

    monkeypatch.setattr(Sandbox, "start", fail)
    result = run_matrix(load_suite("core", case_id="eq-string"), [("native", "qdrant", "docker")], check=True)
    assert result["exit_code"] == 2 and not owned(names[0])
    assert all(r["stage"] == "service" for r in result["results"])


def test_negative_control_detects_misrouted_filter(monkeypatch):
    class Broken(LangChain):
        def translate(self, expr):
            return super().translate({**expr, "field": "wrong"})

    key = ("langchain", "qdrant", "local")
    monkeypatch.setitem(REGISTRY, key, Broken)
    result = run_matrix(load_suite("core", case_id="in-empty-list"), [key], ("vector",), check=True)
    (row,) = result["results"]
    assert row["ids"] == row["expected_ids"] == []
    assert row["violations"] == ["field_mapping"]
    assert result["exit_code"] == 1


def test_langchain_returned_metadata_is_independent(monkeypatch):
    from langchain_qdrant import QdrantVectorStore

    original = QdrantVectorStore.similarity_search_with_score_by_vector

    def lose_field(self, *args, **kwargs):
        hits = original(self, *args, **kwargs)
        hits[0][0].metadata.pop("tag")
        return hits

    monkeypatch.setattr(QdrantVectorStore, "similarity_search_with_score_by_vector", lose_field)
    result = run_matrix(
        load_suite("core", case_id="eq-string"), [("langchain", "qdrant", "local")], ("vector",), check=True
    )
    (row,) = result["results"]
    assert row["first_divergence"] == "result_conversion"
    assert row["sdk_metadata"]["a"]["tag"] == "x"
    assert "tag" not in row["framework_metadata"]["a"]
    assert set(row["metadata_changes"]["a"]) == {"tag"}
    assert row["ids"] == row["sdk_ids"] == ["a"]


def test_wrong_filter_on_earlier_page(monkeypatch):
    from filter_diff.adapters.qdrant import Native

    class WrongPage(Native):
        def scan(self, condition):
            wrong = self.translate({"field": "wrong", "op": "==", "value": "x"})
            return super().scan(wrong) + super().scan(condition)

    key = ("native", "qdrant", "local")
    monkeypatch.setitem(REGISTRY, key, WrongPage)
    result = run_matrix(load_suite("core", case_id="eq-string"), [key], ("scan",), check=True)
    (row,) = result["results"]
    assert row["ids"] == ["a"] and row["calls"] == 2
    assert result["exit_code"] == 1 and row["first_divergence"] == "field_mapping"
    assert [f["must"][0]["key"] for f in row["sdk_filters"]] == ["wrong", "tag"]
