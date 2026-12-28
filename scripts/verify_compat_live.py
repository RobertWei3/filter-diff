"""Exercise actual SDK faults in private collections in the ecosystem environment."""

import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from filter_diff.compat import capture, vectors
from filter_diff.services import docker, handle_termination


def verify():
    for key, cls in vectors.PATHS.items():
        if key[0] != "llamaindex" and key[1] != "chroma":
            continue
        target = "/".join(key)
        original = cls.translate

        def wrong_field(self, expr, translate=original):
            if self.backend == "qdrant":
                return translate(dict(expr, field="wrong"))
            return translate(self, dict(expr, field="wrong"))

        raw = {}
        with patch.object(cls, "translate", wrong_field):
            capture.collect_vector(target, raw, {})
        assert raw["acknowledged"] and raw["cleaned"] and raw["sandbox_closed"]
        row = raw["queries"]["positive"]
        assert row["ids"] == [] and row["trace"]["sdk_ids"] == []
        assert "translation" in vectors.assess(target, "red", row)
        print(
            target, "detected wrong field and verified collection cleanup", flush=True
        )

    from haystack_integrations.document_stores.chroma import ChromaDocumentStore

    original_count = ChromaDocumentStore.count_documents

    def fail_initialization(store):
        original_count(store)
        assert store._client is not None
        raise RuntimeError("after collection creation")

    adapter = vectors.Chroma("haystack")
    with patch.object(ChromaDocumentStore, "count_documents", fail_initialization):
        try:
            adapter.setup()
        except RuntimeError as error:
            assert str(error) == "after collection creation"
            assert adapter.client is not None
        else:
            raise AssertionError("Initialization fault was lost")
        finally:
            adapter.close()
    assert adapter.client is None and adapter.store is None
    adapter.close()
    print("Chroma partial initialization cleanup verified", flush=True)

    def interrupted(adapter, points):
        raise AssertionError("after write")

    raw = {}
    with patch.object(vectors, "snapshot", interrupted):
        try:
            capture.collect_vector("llamaindex/qdrant/docker", raw, {})
        except AssertionError as error:
            assert str(error) == "after write"
        else:
            raise AssertionError("Fault was lost")
    assert raw["acknowledged"] and raw["cleaned"] and raw["sandbox_closed"]
    print("Post-write assertion verified", flush=True)


def interruptions():
    program = """
import sys,time
from pathlib import Path
from filter_diff.compat import capture, vectors
from filter_diff.services import Sandbox, handle_termination
def wait(adapter,points):
    Path(sys.argv[1]).write_text("ready")
    time.sleep(100)
def start(self):
    original(self)
    Path(sys.argv[1]+".name").write_text(self.name)
original=Sandbox.start
Sandbox.start=start
vectors.snapshot=wait
data={}
try:
    with handle_termination():
        capture.collect_vector("llamaindex/qdrant/docker",data,{})
finally:
    if data.get("cleaned") and data.get("sandbox_closed"):
        Path(sys.argv[1]+".done").touch()
"""
    with tempfile.TemporaryDirectory() as tmp:
        jobs = []
        try:
            for sig in (signal.SIGINT, signal.SIGTERM):
                flag = Path(tmp, str(sig))
                process = subprocess.Popen(
                    [sys.executable, "-c", program, str(flag)], stderr=subprocess.PIPE
                )
                jobs.append((process, flag, sig))
            deadline = time.monotonic() + 45
            while not all(f.exists() for _, f, _ in jobs):
                if time.monotonic() > deadline or any(
                    p.poll() is not None for p, _, _ in jobs
                ):
                    raise TimeoutError("Failed to reach post-write barrier")
                time.sleep(0.1)
            names = [f.with_suffix(".name").read_text() for _, f, _ in jobs]
            assert len(set(names)) == 2
            for (p, f, sig), name in zip(jobs, names, strict=True):
                p.send_signal(sig)
                p.communicate(timeout=30)
                assert p.returncode != 0 and f.with_suffix(".done").exists()
                assert not docker(
                    "ps", "-aq", "--filter", "label=filter-diff.owner=" + name
                )
        finally:
            for p, _, _ in jobs:
                if p.poll() is None:
                    p.terminate()
                    p.communicate(timeout=40)
    print("Concurrent post-write SIGINT and SIGTERM cleanup verified")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Verification requires assertions")
    os.environ.update(HAYSTACK_TELEMETRY_ENABLED="false", ANONYMIZED_TELEMETRY="False")
    with handle_termination():
        verify()
        interruptions()
        with patch.object(vectors, "snapshot", side_effect=TimeoutError):
            partial = {}
            try:
                capture.collect_vector("llamaindex/qdrant/docker", partial, {})
            except TimeoutError:
                assert (
                    partial["acknowledged"]
                    and partial["cleaned"]
                    and partial["sandbox_closed"]
                )
            else:
                raise AssertionError("Timeout was lost")
        print("Injected post-write timeout cleanup verified")
