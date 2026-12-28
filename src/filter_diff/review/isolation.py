"""Host-owned container lifecycle and bounded observation transport."""

from __future__ import annotations

import json
import os
import re
import selectors
import shutil
import signal
import subprocess
import tempfile
import time
import uuid
from contextlib import contextmanager, suppress
from importlib import metadata
from pathlib import Path

from filter_diff.services import Sandbox, docker

HERE = Path(__file__).resolve().parent
MAX_OUTPUT = 8 * 1024 * 1024
LIMITS = (
    "--read-only",
    "--user",
    "65534:65534",
    "--cap-drop=ALL",
    "--security-opt=no-new-privileges",
    "--pids-limit=192",
    "--memory=2g",
    "--cpus=2",
    "--log-driver=none",
    "--tmpfs",
    "/tmp:rw,nosuid,nodev,noexec,size=256m,mode=1777",
    "--env",
    "HOME=/tmp",
    "--env",
    "OMP_NUM_THREADS=1",
    "--env",
    "OPENBLAS_NUM_THREADS=1",
    "--env",
    "HAYSTACK_TELEMETRY_ENABLED=false",
    "--env",
    "ANONYMIZED_TELEMETRY=False",
    "--env",
    "LANGSMITH_TRACING=false",
    "--env",
    "LANGCHAIN_TRACING_V2=false",
    *(
        s
        for k in ("http", "https", "ftp", "all", "no")
        for v in (k + "_proxy", k.upper() + "_PROXY")
        for s in ("--env", v + "=")
    ),
)


def lockfile():
    lock = HERE / "review.txt"
    if not lock.exists():
        lock = HERE.parents[2] / "ci/review.txt"
    return lock


def build(site=None):
    """Only the trusted recipe and exact version pins enter the build context."""
    pins = dict(line.split("==") for line in lockfile().read_text().splitlines())
    if site:
        installed = {
            d.name.lower().replace("_", "-"): d.version
            for d in metadata.distributions(path=[str(site.resolve(strict=True))])
        }
        for name in pins:
            version = installed[name]
            if not re.fullmatch(r"[a-zA-Z0-9.+!-]+", version):
                raise ValueError("Invalid alternate version")
            pins[name] = version
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copyfile(HERE / "Dockerfile", Path(tmp, "Dockerfile"))
        Path(tmp, "review.txt").write_text("".join(f"{k}=={v}\n" for k, v in pins.items()))
        image = docker("build", "--quiet", tmp, timeout=480)
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", image):
        raise ValueError("Expected an immutable image ID")
    return image, pins


def runtime(image):
    """BuildKit attestations can change image IDs without changing executable layers."""
    layers = json.loads(docker("image", "inspect", "--format", "{{json .RootFS.Layers}}", image))
    if not layers or not isinstance(layers, list) or not all(re.fullmatch("sha256:[0-9a-f]{64}", k) for k in layers):
        raise ValueError("Missing worker filesystem identity")
    return layers


def remaining(deadline):
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise TimeoutError("Revision deadline exceeded")
    return seconds


def capture(argv, request, timeout, stdout=None):
    """Never stream child output to a runner command channel or an unbounded buffer."""
    deadline = time.monotonic() + timeout
    with tempfile.TemporaryFile() as source, selectors.DefaultSelector() as selector:
        source.write(request)
        source.seek(0)
        with subprocess.Popen(
            argv, stdin=source, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True
        ) as process:
            try:
                stdout, stderr = bytearray() if stdout is None else stdout, bytearray()
                selector.register(process.stdout, selectors.EVENT_READ, stdout)
                selector.register(process.stderr, selectors.EVENT_READ, stderr)
                while selector.get_map():
                    events = selector.select(max(0, deadline - time.monotonic()))
                    if not events or time.monotonic() >= deadline:
                        raise subprocess.TimeoutExpired(argv[0], timeout)
                    for key, _ in events:
                        chunk = os.read(key.fd, 65536)
                        if not chunk:
                            selector.unregister(key.fd)
                        key.data.extend(chunk)
                        if len(stdout) > MAX_OUTPUT or len(stderr) > 1024 * 1024:
                            raise ValueError("Worker output limit exceeded")
                if process.wait(remaining(deadline)):
                    lines = stderr.decode(errors="replace").strip().splitlines()
                    raise RuntimeError(f"Worker failed: {lines[-1][:400] if lines else 'no diagnostic'}")
                return stdout
            finally:
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)


def unique(pairs):
    obj = dict(pairs)
    if len(pairs) != len(obj):
        raise ValueError("Duplicate worker field")
    return obj


def decode(output):
    value = json.loads(output.decode("utf-8"), object_pairs_hook=unique)
    # Reject non-finite floats and invalid Unicode before writing any evidence.
    json.dumps(value, allow_nan=False, ensure_ascii=False).encode()
    return value


@contextmanager
def owned(name):
    try:
        yield
    finally:
        ids = docker("ps", "-aq", "--no-trunc", "--filter", f"label=filter-diff.owner={name}")
        for container in ids.splitlines():
            docker("rm", "--force", "--volumes", container, timeout=30)


def container(image, network, deadline, command, *, tree=None, request=b"", progress=None):
    name = "filter-diff-worker-" + uuid.uuid4().hex
    args = [
        "docker",
        "run",
        "--name",
        name,
        "--label",
        f"filter-diff.owner={name}",
        "--network",
        network,
        "--interactive",
        *LIMITS,
    ]
    if tree:
        args.extend(["--mount", f"type=bind,source={tree},target=/input,readonly"])
    args.extend([image, "python", "-I", "-B", *command])
    with owned(name):
        if progress is None:
            return capture(args, request, remaining(deadline))
        return capture(args, request, remaining(deadline), progress)


PROBE = """
import json, sys, time, urllib.request
port, health, version = sys.argv[1:]
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
while True:
    try:
        url = 'http://127.0.0.1:' + port
        with opener.open(url + health, timeout=2):
            pass
        with opener.open(url + version, timeout=2) as response:
            value = json.load(response)['version']
            print(value if isinstance(value, str) else value['number'])
            break
    except (OSError, ValueError, KeyError):
        time.sleep(.5)
"""


@contextmanager
def database(backend, image, deadline):
    """Share only an offline database's loopback namespace. Never publish a port."""
    if backend is None:
        yield "none", None
        return
    server = Sandbox(backend)
    spec = server.service
    with owned(server.name):
        args = [
            "run",
            "--detach",
            "--name",
            server.name,
            "--label",
            f"filter-diff.owner={server.name}",
            "--network",
            "none",
        ]
        if backend in {"elasticsearch", "opensearch"}:
            args.extend(["--hostname", "localhost", "--env", "network.host=127.0.0.1"])
        if backend == "weaviate":
            args.extend(["--env", "CLUSTER_ADVERTISE_ADDR=127.0.0.1"])
        for var in spec.environment:
            args.extend(["--env", var])
        cid = docker(
            *args,
            spec.image,
            timeout=min(180, remaining(deadline)),
            env=dict(os.environ, POSTGRES_PASSWORD=server.password),
        )
        network = "container:" + cid
        ready = min(deadline, time.monotonic() + 120)
        if spec.health_path:
            path = "/v1/meta" if backend == "weaviate" else "/"
            probe = ["-c", PROBE, str(spec.ports[0]), spec.health_path, path]
            server.version = container(image, network, ready, probe).decode().strip()
        else:
            while True:
                try:
                    server.version = docker(
                        "exec",
                        "-e",
                        "PGPASSWORD",
                        cid,
                        "psql",
                        "-h",
                        "127.0.0.1",
                        "-U",
                        "postgres",
                        "-Atc",
                        "SELECT version(), default_version FROM pg_available_extensions WHERE name='vector'",
                        timeout=min(5, remaining(ready)),
                        env=dict(os.environ, PGPASSWORD=server.password),
                    )
                    break
                except RuntimeError:
                    time.sleep(0.5)
        if not server.version:
            raise ValueError("Missing database version")
        yield network, server
