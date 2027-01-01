"""Replay the real writer paths and compare clients on each physical Qdrant index."""

import argparse
import hashlib
import json
import random
import sys
import time
from contextlib import ExitStack
from importlib.metadata import version
from pathlib import Path
from unittest.mock import patch

from verify_ann import IDS, ContractViolation, query, request, verify_clients

from filter_diff.adapters.qdrant import Native
from filter_diff.behaviors import evaluate, operations, plan
from filter_diff.history.partial import confirmed
from filter_diff.services import QDRANT, Sandbox, handle_termination

PROFILES = (
    "langchain/default",
    "langchain/single",
    "native/default",
    "native/batched",
    "langchain/spread",
)


def check_outcome(result):
    if finding := confirmed(result):
        raise ContractViolation("Behavior contract failed", finding)
    if result["status"] != "pass":
        raise ValueError("Incomplete behavior evidence")


def capture(server, profile, checkpoint=None):
    """Change only the batch size for the two alternate ingestion controls."""
    from langchain_qdrant import QdrantVectorStore
    from qdrant_client import QdrantClient

    framework, mode = profile.split("/")
    target = framework + "/qdrant/docker"
    case = "approximate-spread" if mode == "spread" else "approximate"
    probe = next(p for p in plan.probes(target, ["retrieval"], 1, 1) if p.case == case)
    upsert = QdrantClient.upsert
    batches = []

    def record(client, collection_name, points, **kwargs):
        batches.append([IDS[p.id] for p in points])
        return upsert(client, collection_name, points=points, **kwargs)

    with ExitStack() as stack:
        stack.enter_context(patch.object(QdrantClient, "upsert", record))
        if mode == "single":
            add = QdrantVectorStore.add_texts

            def single(store, **kwargs):
                return add(store, **kwargs, batch_size=2048)

            stack.enter_context(patch.object(QdrantVectorStore, "add_texts", single))
        if mode == "batched":
            write = Native.write

            def batched(adapter, docs):
                for i in range(0, len(docs), 64):
                    write(adapter, docs[i : i + 64])

            stack.enter_context(patch.object(Native, "write", batched))
        raw = operations.observe(target, server, probe.request)
    if checkpoint is not None:
        checkpoint.write_text(
            json.dumps({"profile": profile, "raw": raw}, allow_nan=False)
        )
    result = evaluate.score(target, probe, raw)
    check_outcome(result)
    size = 2048 if profile in ("native/default", "langchain/single") else 64
    if batches != [list(range(i, i + size)) for i in range(0, 2048, size)]:
        raise ValueError("Unexpected batch sizes or point order")
    return raw, result, size


def trial(server, profile, checkpoint=None):
    raw, result, size = capture(server, profile, checkpoint)
    port = server.ports[6333]
    name = raw["collection"]
    info = request(port, "GET", f"/collections/{name}")
    graph = info["config"]["hnsw_config"]
    optimizer = info["config"]["optimizer_config"]
    if (
        info["status"] != "green"
        or info["indexed_vectors_count"] != 2048
        or info["points_count"] != 2048
        or graph["full_scan_threshold"] != 10
        or graph["m"] != 16
        or graph["ef_construct"] != 100
        or optimizer["default_segment_number"] != 1
        or optimizer["indexing_threshold"] != 1
        or info["payload_schema"]
    ):
        raise ValueError("Unexpected index state")
    row = {
        "name": name,
        "profile": profile,
        "batch_size": size,
        "field": "metadata.active" if profile.startswith("langchain/") else "active",
        "index": info,
        "points": snapshot_digest(raw["before"]),
        "queries": {},
    }
    query(port, row, "ann")
    query(port, row, "repeat")
    query(port, row, "exact", exact=True)
    query(port, row, "ef2048", ef=2048)
    query(port, row, "acorn", acorn=True)
    query(port, row, "unfiltered", filtered=None)
    for key, response in (("ann", raw), ("exact", raw["exact_control"])):
        rest = row["queries"][key]
        if (
            response["sdk_filters"] != [rest["request"]["filter"]]
            or response["ids"] != [f"p{i}" for i, _ in rest["hits"]]
            or response["scores"] != [score for _, score in rest["hits"]]
        ):
            raise ContractViolation("Writer and REST disagree", row)
    ann = row["queries"]["ann"]
    if (
        result["recall_at_k"] != ann["recall"]
        or result["shortfall"] != ann["shortfall"]
    ):
        raise ValueError("Behavior metrics disagree with independent oracle")
    return row, raw


def optimized(port, name):
    """Count optimized points on this disposable single-shard server."""
    stats = request(port, "GET", "/telemetry?details_level=3")
    (collection,) = (c for c in stats["collections"]["collections"] if c["id"] == name)
    (shard,) = collection["shards"]
    return shard["local"]["total_optimized_points"]


def snapshot_digest(points):
    """Use one canonical scroll envelope for the scored SDK and REST snapshots."""
    if len(points) != len(IDS) or {p["id"] for p in points} != IDS.keys():
        raise ValueError("Incomplete or duplicate point snapshot")
    page = {"points": sorted(points, key=lambda p: p["id"]), "next_page_offset": None}
    return hashlib.sha256(
        json.dumps(page, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def point_digest(port, path):
    page = request(
        port,
        "POST",
        path + "/points/scroll",
        {"limit": 2049, "with_payload": True, "with_vector": True},
    )
    if page["next_page_offset"] is not None:
        raise ValueError("Incomplete point snapshot")
    return snapshot_digest(page["points"])


def reindex(port, row, cycles):
    """Rebuild without a new write. Only score the restored original configuration."""
    name = row["name"]
    path = "/collections/" + name
    config = row["index"]["config"]
    if config["hnsw_config"]["m"] != 16:
        raise ValueError("Expected the original HNSW configuration")
    initial = row["points"]

    def check_points(stage):
        actual = point_digest(port, path)
        if actual != initial:
            raise ContractViolation(
                "Stored points changed " + stage,
                {"name": name, "before": initial, "after": actual},
            )

    check_points("before reindexing")
    states = []
    for _ in range(cycles):
        for m in (32, 16):
            before = optimized(port, name)
            if request(port, "PATCH", path, {"hnsw_config": {"m": m}}) is not True:
                raise RuntimeError("HNSW change was not acknowledged")
            deadline = time.monotonic() + 20
            while True:
                info = request(port, "GET", path)
                after = optimized(port, name)
                if (
                    info["status"] == "green"
                    and info["indexed_vectors_count"] == 2048
                    and info["config"]["hnsw_config"]["m"] == m
                    and after >= before + 2048
                ):
                    break
                if time.monotonic() >= deadline:
                    raise TimeoutError("Could not verify a complete index rebuild")
                time.sleep(0.1)
            check_points("during reindexing")
            expected = dict(config, hnsw_config=dict(config["hnsw_config"], m=m))
            if info["config"] != expected or info["payload_schema"]:
                raise ValueError("Unexpected index configuration during rebuild")
            state = {
                "name": name,
                "field": row["field"],
                "index": info,
                "optimized_before": before,
                "optimized_after": after,
                "points": initial,
                "queries": {},
            }
            if m == 16:
                query(port, state, "ann")
                query(port, state, "repeat")
                query(port, state, "exact", exact=True)
                query(port, state, "acorn", acorn=True)
                if state["queries"]["ann"] != state["queries"]["repeat"]:
                    raise ValueError("Unstable response on the restored index")
            states.append(state)
    return states


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--alternate-python", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--rebuilds", type=int, default=6, choices=range(1, 11))
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--reindex-cycles", type=int, default=0, choices=range(11))
    args = parser.parse_args()
    sdk = version("qdrant-client")
    if sdk not in ("1.20.0", "1.21.0"):
        raise ValueError("Expected a pinned writer SDK")
    interpreters = [sys.executable, args.alternate_python]
    if sdk == "1.21.0":
        interpreters.reverse()
    args.out.mkdir(parents=True, exist_ok=False)
    rows = []
    rng = random.Random(args.seed)
    with handle_termination(), ExitStack() as stack:
        server = Sandbox("qdrant")
        stack.callback(server.close)
        with (args.out / "owner.txt").open("x") as owner:
            owner.write(server.name)
        server.start()
        if f":v{server.version}@" not in QDRANT.image:
            raise RuntimeError("Unexpected Qdrant version")
        try:
            for i in range(args.rebuilds):
                profiles = list(PROFILES)
                rng.shuffle(profiles)
                for profile in profiles:
                    checkpoint = args.out / "pending.json"
                    row, raw = trial(server, profile, checkpoint)
                    (args.out / (row["name"] + ".json")).write_text(
                        json.dumps(raw, allow_nan=False)
                    )
                    rows.append(row)
                    checkpoint.unlink()
                print("Completed rebuild", i + 1, flush=True)
            verify_clients(server.ports[6333], rows, interpreters)
            if args.reindex_cycles:
                for row in rows:
                    if row["profile"] == "langchain/default":
                        row["states"] = reindex(
                            server.ports[6333], row, args.reindex_cycles
                        )
        except ContractViolation as exc:
            (args.out / "violation.json").write_text(
                json.dumps(
                    {
                        "status": "failure",
                        "violations": [str(exc)],
                        "observation": exc.observation,
                        "writer_sdk": sdk,
                        "seed": args.seed,
                        "completed": len(rows),
                    },
                    allow_nan=False,
                )
            )
            return (
                2
                if isinstance(exc.observation, dict)
                and exc.observation.get("interrupted")
                else 1
            )
    evidence = {
        "image": QDRANT.image,
        "writer_sdk": sdk,
        "seed": args.seed,
        "reindex_cycles": args.reindex_cycles,
        "rebuilds": args.rebuilds,
        "rows": rows,
    }
    (args.out / "observations.json").write_text(json.dumps(evidence, allow_nan=False))


if __name__ == "__main__":
    raise SystemExit(main())
