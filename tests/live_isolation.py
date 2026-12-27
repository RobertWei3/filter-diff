"""Opt-in Docker lifecycle tests. Each worker owns a real pgvector service."""

import json
import os
import signal
import subprocess
import sys
import time

from filter_diff.services import docker

WORKER = """
import json
import sys
import time
from pathlib import Path
from filter_diff.adapters.haystack import PgvectorTarget
from filter_diff.cases import load_suite
from filter_diff.runner import run
from filter_diff.adapters.haystack import REFERENCE
from filter_diff.services import docker, handle_termination

target = PgvectorTarget()
with handle_termination(), target.session():
    data = load_suite("core", case_id="eq-string")["core"]
    result = run(data, REFERENCE(), [target])
    assert result.results[0].targets[target.key].ids == {"a"}
    server = target.sandbox
    mounts = json.loads(docker("inspect", "--format", "{{json .Mounts}}", server.name))
    payload = [server.name, server.ports[5432], [m["Name"] for m in mounts if m["Type"] == "volume"]]
    Path(sys.argv[1]).write_text(json.dumps(payload))
    time.sleep(180)
"""


def test_concurrent_runs_and_interrupts(tmp_path):
    files = [tmp_path / str(i) for i in range(2)]
    workers = []
    try:
        for path in files:
            workers.append(subprocess.Popen([sys.executable, "-c", WORKER, str(path)], env=os.environ))
        deadline = time.monotonic() + 150
        while not all(f.exists() for f in files):
            assert all(p.poll() is None for p in workers)
            assert time.monotonic() < deadline
            time.sleep(0.25)
        first, second = [json.loads(f.read_text()) for f in files]
        assert first[0] != second[0] and first[1] != second[1]
        workers[0].terminate()
        assert workers[0].wait(timeout=45) == 143
        assert not docker("ps", "-aq", "--filter", f"label=filter-diff.owner={first[0]}")
        assert docker("inspect", "--format", "{{.State.Running}}", second[0]) == "true"
        workers[1].send_signal(signal.SIGINT)
        assert workers[1].wait(timeout=45) != 0
        assert not docker("ps", "-aq", "--filter", f"label=filter-diff.owner={second[0]}")
        volumes = set(docker("volume", "ls", "-q").splitlines())
        assert volumes.isdisjoint(first[2] + second[2])
    finally:
        for p in workers:
            if p.poll() is None:
                p.terminate()
                p.wait(timeout=45)
