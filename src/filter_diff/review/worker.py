"""Container entry point. Emit observations only. No policy, catalog or filesystem output."""

from __future__ import annotations

import importlib
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace


def query(adapter, operation, expr):
    from filter_diff.adapters.qdrant import encode

    trace = {}
    stage = "translation"
    try:
        condition = adapter.translate(expr)
        trace["framework_filter"] = encode(condition)
        stage = "query"
        with adapter.observe(operation, trace):
            if operation == "scan":
                ids = sorted(adapter.scan(condition))
            else:
                hits = adapter.vector(condition)
                ids = [doc for doc, _ in hits]
                trace["scores"] = [score for _, score in hits]
        return {"ids": ids, "trace": trace}
    except Exception as exc:  # noqa: BLE001 - cross the boundary as data
        return {
            "error_type": type(exc).__name__,
            "error_message": str(exc)[:1200],
            "stage": stage,
            "refused": adapter.refused(exc),
            "trace": trace,
        }


def observe(target, dataset, remote):
    from filter_diff.adapters.haystack import TARGETS
    from filter_diff.model import DocSpec

    framework, backend, mode = target.split("/")
    documents = [DocSpec(**doc) for doc in dataset["documents"]]
    filters = dataset["filters"]
    if backend != "qdrant":
        store = TARGETS[f"{framework}/{backend}"]()
        with store.session():
            if remote:
                store._server = lambda: remote
            try:
                rejected = store.setup(documents)
                stored = store.read_back()
                observations = []
                for expr in filters:
                    row = asdict(store.run(expr))
                    if row["ids"] is not None:
                        row["ids"] = sorted(row["ids"])
                    observations.append(row)
                return {"stored": stored, "rejected": rejected, "queries": observations}
            finally:
                store.teardown()

    from filter_diff.portability import REGISTRY

    cls = REGISTRY[framework, backend, mode]
    adapter = cls(remote, dataset["vectors"])
    try:
        adapter.setup()
        adapter.write(documents)
        fixture = {}
        adapter.read_back(fixture)
        operations = ["vector"] if cls.scan_unavailable else ["scan", "vector"]
        return {
            "points": fixture["points"],
            "collection": adapter.collection,
            "queries": {op: [query(adapter, op, expr) for expr in filters] for op in operations},
        }
    finally:
        adapter.close()


def main():
    # Keep accidental library output off the observation channel.
    output = os.fdopen(os.dup(1), "w")
    os.dup2(2, 1)
    config = json.load(sys.stdin)
    source = Path("/input/tree")
    roots = config["roots"]
    sys.path[:0] = [str(source / root) for root, _ in roots.values()] + ["/input/harness"]
    imports = {}
    for path, (_, modules) in roots.items():
        for name in modules:
            origin = Path(importlib.import_module(name).__file__).resolve()
            if not origin.is_relative_to(source / path):
                raise ImportError(f"Unexpected source for {name}: {origin}")
            imports[name] = str(origin.relative_to(source))
    remote = None
    if config["ports"]:
        remote = SimpleNamespace(ports={p: p for p in config["ports"]}, password=config["password"])
    observations = {
        name: observe(config["target"], dataset, remote) for name, dataset in config["datasets"].items()
    }
    json.dump(
        {"nonce": config["nonce"], "imports": imports, "observations": observations}, output, allow_nan=False
    )
    output.close()


if __name__ == "__main__":
    main()
