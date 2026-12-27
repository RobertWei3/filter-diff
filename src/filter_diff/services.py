"""Disposable Docker services for integration tests."""

from __future__ import annotations

import json
import os
import secrets
import signal
import subprocess
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from threading import current_thread, main_thread
from urllib.request import ProxyHandler, build_opener


@dataclass(frozen=True)
class Service:
    image: str
    ports: tuple[int, ...]
    environment: tuple[str, ...]
    health_path: str = ""


QDRANT = Service(
    "qdrant/qdrant:v1.20.0@sha256:9bfc89f9914fc14876a88c05270685921a55b8877b254a98bcc1cc2f0a424cd2",
    (6333,),
    ("QDRANT__TELEMETRY_DISABLED=true",),
    "/readyz",
)

# Default services of the Phase 1 Docker-only targets.
SERVICES = {
    "pgvector": Service(
        "pgvector/pgvector:pg17@sha256:5b07d56d9dff59b4dcfa6bb385f1870c9c4a2f30389bab4444e8d361e0739061",
        (5432,),
        ("POSTGRES_PASSWORD",),
    ),
    "elasticsearch": Service(
        "docker.elastic.co/elasticsearch/elasticsearch:8.19.7@sha256:"
        "655d2801fa29bdb75c7d7862f32897f74b51ce5c7e0c1fa9ef3f5f40b07a8c88",
        (9200,),
        ("discovery.type=single-node", "xpack.security.enabled=false", "ES_JAVA_OPTS=-Xms512m -Xmx512m"),
        "/_cluster/health",
    ),
    "opensearch": Service(
        "opensearchproject/opensearch:3.5.0@sha256:dbb01641baadae5104e18acd888bf05e8fdd9af3567fd30624a76ba3e5a31dec",
        (9200,),
        (
            "discovery.type=single-node",
            "DISABLE_SECURITY_PLUGIN=true",
            "DISABLE_INSTALL_DEMO_CONFIG=true",
            "OPENSEARCH_JAVA_OPTS=-Xms512m -Xmx512m",
        ),
        "/_cluster/health",
    ),
    "weaviate": Service(
        "cr.weaviate.io/semitechnologies/weaviate:1.41.3@sha256:"
        "e300d41faf1cff599b567b3120c658a5bb7edc7eef8334951316cafb2ae814c2",
        (8080, 50051),
        (
            "AUTHENTICATION_ANONYMOUS_ACCESS_ENABLED=true",
            "CLUSTER_HOSTNAME=node1",
            "DEFAULT_VECTORIZER_MODULE=none",
            "DISABLE_TELEMETRY=true",
        ),
        "/v1/.well-known/ready",
    ),
}


def docker(*args: str, timeout: int = 15, **kwargs) -> str:
    result = subprocess.run(["docker", *args], capture_output=True, text=True, check=False, timeout=timeout, **kwargs)
    if result.returncode:
        raise RuntimeError(f"docker {args[0]}: {result.stderr.strip()[:400]}")
    return result.stdout.strip()


@contextmanager
def handle_termination():
    """Allow normal context manager cleanup when a CLI job receives SIGTERM."""

    def stop(*_):
        raise SystemExit(143)

    if current_thread() is not main_thread():
        yield
        return
    old = signal.signal(signal.SIGTERM, stop)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, old)


class Sandbox:
    def __init__(self, backend: str):
        self.service = QDRANT if backend == "qdrant" else SERVICES[backend]
        self.name = f"filter-diff-{backend}-{uuid.uuid4().hex}"
        self.password = secrets.token_urlsafe(24)
        self.ports: dict[int, int] = {}
        self.version = ""

    def start(self, wait_seconds: float = 120) -> None:
        args = ["run", "--detach", "--name", self.name, "--label", f"filter-diff.owner={self.name}"]
        for port in self.service.ports:
            args.extend(["--publish", f"127.0.0.1::{port}"])
        for var in self.service.environment:
            args.extend(["--env", var])
        container = docker(
            *args, self.service.image, timeout=180, env=dict(os.environ, POSTGRES_PASSWORD=self.password)
        )
        mappings = json.loads(docker("inspect", "--format", "{{json .NetworkSettings.Ports}}", container))
        for port in self.service.ports:
            (mapping,) = mappings[f"{port}/tcp"]
            if mapping["HostIp"] != "127.0.0.1":
                raise RuntimeError("Unexpected non-local Docker binding")
            self.ports[port] = int(mapping["HostPort"])

        opener = build_opener(ProxyHandler({}))
        deadline = time.monotonic() + wait_seconds
        last_error = ""
        while time.monotonic() < deadline:
            try:
                if not self.service.health_path:
                    # Use TCP so that the temporary initdb server cannot report ready.
                    self.version = docker(
                        "exec",
                        "-e",
                        "PGPASSWORD",
                        container,
                        "psql",
                        "-h",
                        "127.0.0.1",
                        "-U",
                        "postgres",
                        "-Atc",
                        "SELECT version(), default_version FROM pg_available_extensions WHERE name='vector'",
                        timeout=4,
                        env=dict(os.environ, PGPASSWORD=self.password),
                    )
                else:
                    url = f"http://127.0.0.1:{self.ports[self.service.ports[0]]}"
                    with opener.open(url + self.service.health_path, timeout=2):
                        pass
                    path = "/v1/meta" if 8080 in self.ports else "/"
                    with opener.open(url + path, timeout=2) as response:
                        version = json.load(response)["version"]
                        self.version = version if isinstance(version, str) else version["number"]
                if self.version:
                    return
            except (OSError, RuntimeError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
                last_error = str(exc)
            time.sleep(0.5)
        raise TimeoutError(f"{self.name} readiness timed out: {last_error}")

    def close(self) -> None:
        # Recover the exact ID even if the CLI was interrupted before docker run returned.
        ids = docker("ps", "-aq", "--no-trunc", "--filter", f"label=filter-diff.owner={self.name}")
        for container in ids.splitlines():
            docker("rm", "--force", "--volumes", container, timeout=30)
