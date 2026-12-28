"""Rebuild the Phase 4 ANN fixture and compare REST and two SDKs on identical indexes."""

import argparse
import json
import random
import re
import subprocess
import sys
import time
import uuid
from contextlib import ExitStack, closing
from dataclasses import replace
from http.client import HTTPConnection
from importlib.metadata import version
from pathlib import Path
from statistics import mean

PREVIOUS = "qdrant/qdrant:v1.17.0@sha256:f1c7272cdac52b38c1a0e89313922d940ba50afd90d593a1605dbbc214e66ffb"
QUERY = [1.0, 0.0, 0.0, 0.0]
PROFILES = ("original", "shuffled", "payload", "scan", "spread")
# The first coordinate is the dot product, even after changing the geometry.
IDS = {str(uuid.uuid5(uuid.NAMESPACE_URL, f"p{i}")): i for i in range(2048)}


def condition(field, value=True):
    if field not in ("active", "metadata.active"):
        raise ValueError("Unexpected ANN payload path")
    return {"must": [{"key": field, "match": {"value": value}}]}


def sdk_queries(port, collections):
    """Executed by each pinned interpreter against the same loopback server."""
    from langchain_qdrant import QdrantVectorStore
    from qdrant_client import QdrantClient, models

    if (
        not isinstance(collections, (list, dict))
        or not collections
        or not all(re.fullmatch(r"fd_[a-f0-9]{32}", name) for name in collections)
    ):
        raise ValueError("Invalid collection name")
    if isinstance(collections, list):
        if len(collections) != len(set(collections)):
            raise ValueError("Duplicate collection name")
        collections = dict.fromkeys(collections, "active")
    params = models.SearchParams(exact=False)
    results = {}
    with closing(
        QdrantClient(
            url=f"http://127.0.0.1:{port}",
            trust_env=False,
            check_compatibility=False,
            timeout=10,
        )
    ) as client:
        for name, field in collections.items():
            query_filter = models.Filter(**condition(field))
            hits = client.query_points(
                name,
                query=QUERY,
                query_filter=query_filter,
                limit=2,
                search_params=params,
            ).points
            store = QdrantVectorStore(
                client,
                name,
                distance=models.Distance.DOT,
                validate_embeddings=False,
                validate_collection_config=False,
            )
            docs = store.similarity_search_with_score_by_vector(
                QUERY, filter=query_filter, k=2, search_params=params
            )
            results[name] = {
                "native": [[IDS[p.id], p.score] for p in hits],
                "langchain": [[IDS[d.metadata["_id"]], s] for d, s in docs],
            }
    return {
        "sdk": version("qdrant-client"),
        "langchain": version("langchain-qdrant"),
        "results": results,
    }


def request(port, method, path, data=None):
    client = HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        client.request(
            method,
            path,
            json.dumps(data) if data is not None else None,
            {"Content-Type": "application/json"},
        )
        response = client.getresponse()
        body = json.load(response)
        if response.status != 200 or body["status"] != "ok":
            raise RuntimeError(f"{method} {path} failed: {str(body)[:300]}")
        return body["result"]
    finally:
        client.close()


def measure(hits, k, filtered):
    # Independent of both SDK responses and the exact request.
    truth = list(
        range(2047, -1, -1) if filtered is None else range(2047 - int(filtered), -1, -2)
    )[:k]
    ids = [i for i, score in hits]
    if (
        len(set(ids)) != len(ids)
        or len(ids) > k
        or ids != sorted(ids, reverse=True)
        or any(
            type(i) is not int
            or type(score) not in (int, float)
            or not 0 <= i < 2048
            or (filtered is not None and (i % 2 == 0) != filtered)
            or score != i + 1
            for i, score in hits
        )
    ):
        raise ValueError(f"Bad IDs, scores or ranking: {hits}")
    return {
        "hits": hits,
        "truth": truth,
        "recall": len(set(ids).intersection(truth)) / k,
        "shortfall": k - len(ids),
    }


def build(port, profile, vectors):
    name = "fd_" + uuid.uuid4().hex
    path = f"/collections/{name}"
    request(
        port,
        "PUT",
        path,
        {
            "vectors": {"size": 4, "distance": "Dot"},
            "optimizers_config": {"indexing_threshold": 0},
        },
    )
    if profile == "payload":
        request(
            port,
            "PUT",
            path + "/index?wait=true",
            {"field_name": "active", "field_schema": "bool"},
        )
    points = [
        {"id": key, "vector": vectors[f"p{i}"], "payload": {"active": i % 2 == 0}}
        for key, i in IDS.items()
    ]
    if profile == "shuffled":
        random.Random(42).shuffle(points)
    request(port, "PUT", path + "/points?wait=true", {"points": points})
    threshold = 64 if profile == "scan" else 10
    request(
        port,
        "PATCH",
        path,
        {
            "hnsw_config": {"full_scan_threshold": threshold},
            "optimizers_config": {"indexing_threshold": 1, "default_segment_number": 1},
        },
    )
    deadline = time.monotonic() + 30
    while True:
        info = request(port, "GET", path)
        if info["indexed_vectors_count"] == len(points) and info["status"] == "green":
            break
        if time.monotonic() >= deadline:
            raise TimeoutError(f"Index not ready: {info}")
        time.sleep(0.2)
    if info["config"]["hnsw_config"]["full_scan_threshold"] != threshold or (
        "active" in info["payload_schema"]
    ) != (profile == "payload"):
        raise RuntimeError("Unexpected index configuration")
    stored = request(
        port,
        "POST",
        path + "/points/scroll",
        {"limit": 2049, "with_vector": True, "with_payload": True},
    )
    expected = {p["id"]: p for p in points}
    if (
        stored["next_page_offset"] is not None
        or len(stored["points"]) != len(points)
        or {p["id"]: p for p in stored["points"]} != expected
    ):
        raise RuntimeError("Collection did not round-trip")
    return {"name": name, "profile": profile, "index": info, "queries": {}}


def query(port, row, label, *, filtered=True, exact=False, k=2, ef=None, acorn=False):
    params = {"exact": exact}
    if acorn:
        params["acorn"] = {"enable": True, "max_selectivity": 1.0}
    if ef:
        params["hnsw_ef"] = ef
    body = {"query": QUERY, "limit": k, "params": params, "with_payload": True}
    if filtered is not None:
        body["filter"] = condition(row.get("field", "active"), filtered)
    answer = request(port, "POST", f"/collections/{row['name']}/points/query", body)
    hits = [[IDS[p["id"]], p["score"]] for p in answer["points"]]
    result = row["queries"][label] = measure(hits, k, filtered)
    result["request"] = body
    if exact and result["recall"] != 1:
        raise ValueError(f"Exact control missed the oracle: {result}")


def suite(port, rows, rebuilds, interpreters):
    from filter_diff.behaviors.plan import probes

    vectors = {
        s.case: s.request["vectors"]
        for s in probes("native/qdrant/docker", ["retrieval"], 1, 1)
    }
    for trial in range(rebuilds):
        for profile in PROFILES:
            key = "approximate-spread" if profile == "spread" else "approximate"
            row = build(port, profile, vectors[key])
            rows.append(row)
            query(port, row, "exact", exact=True)
            query(port, row, "ann")
            query(port, row, "repeat")
            query(port, row, "ef512", ef=512)
            query(port, row, "ef2048", ef=2048)
            query(port, row, "acorn", acorn=True)
            query(port, row, "odd", filtered=False)
            query(port, row, "odd_exact", filtered=False, exact=True)
            query(port, row, "k10", k=10)
            query(port, row, "k10_exact", k=10, exact=True)
            query(port, row, "unfiltered", filtered=None)
            query(port, row, "exact_unfiltered", filtered=None, exact=True)
        print("Completed rebuild", trial + 1, flush=True)
    verify_clients(port, rows, interpreters)


def verify_clients(port, rows, interpreters):
    from filter_diff.compat.evidence import decode

    names = {row["name"]: row.get("field", "active") for row in rows}
    if not names or len(names) != len(rows):
        raise ValueError("Missing or reused collection")
    for python, sdk in zip(interpreters, ["1.20.0", "1.21.0"], strict=True):
        run = subprocess.run(
            [python, "-I", str(Path(__file__).resolve()), "--sdk", str(port)],
            input=json.dumps(names),
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if run.returncode:
            raise RuntimeError(run.stderr[-1500:])
        result = decode(run.stdout)
        if (
            result["sdk"] != sdk
            or result["langchain"] != "1.1.0"
            or set(result["results"]) != set(names)
        ):
            raise ValueError("Wrong client versions or incomplete evidence")
        for row in rows:
            readings = result["results"][row["name"]]
            for client in ("native", "langchain"):
                measure(readings[client], 2, True)
            row[sdk] = readings
    for row in rows:
        query(port, row, "after")
        reference = row["queries"]["ann"]["hits"]
        if any(row["queries"][key]["hits"] != reference for key in ("repeat", "after")):
            raise ValueError(f"Unstable index: {row['name']}")
        for sdk in ("1.20.0", "1.21.0"):
            if row[sdk] != {"native": reference, "langchain": reference}:
                raise ValueError(f"SDK disagreement: {sdk} {row['name']}")


def main():
    from filter_diff.services import QDRANT, Sandbox, handle_termination

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--alternate-python", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--rebuilds", type=int, default=6, choices=range(1, 11))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    data = {}
    summary = {}
    for image in (QDRANT.image, PREVIOUS):
        with handle_termination(), ExitStack() as stack:
            server = Sandbox("qdrant")
            server.service = replace(QDRANT, image=image)
            stack.callback(server.close)
            server.start()
            if f":v{server.version}@" not in image:
                raise RuntimeError("Unexpected server version")
            rows = data[image] = []
            print("Server", server.version, flush=True)
            try:
                suite(
                    server.ports[6333],
                    rows,
                    args.rebuilds,
                    [sys.executable, args.alternate_python],
                )
            finally:
                (args.out / "observations.json").write_text(
                    json.dumps(data, indent=2, allow_nan=False)
                )
            summary[server.version] = {}
            for profile in PROFILES:
                results = [row["queries"] for row in rows if row["profile"] == profile]
                metrics = {}
                for key in results[0]:
                    metrics[key] = {
                        "mean_recall": mean(q[key]["recall"] for q in results),
                        "underfilled": sum(q[key]["shortfall"] > 0 for q in results),
                        "distinct_rankings": len(
                            {tuple(i for i, _ in q[key]["hits"]) for q in results}
                        ),
                        "builds": len(results),
                    }
                summary[server.version][profile] = metrics
                print(profile, metrics["ann"], flush=True)
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2))


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--sdk":
        print(json.dumps(sdk_queries(int(sys.argv[2]), json.load(sys.stdin))))
    else:
        main()
