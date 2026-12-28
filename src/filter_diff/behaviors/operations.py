"""Observation-only Qdrant driver shared by trusted local runs and isolated workers."""

import time
from contextlib import contextmanager
from copy import deepcopy

from filter_diff.adapters.qdrant import QUERY, TOP_K, encode, scroll
from filter_diff.model import DocSpec
from filter_diff.portability import REGISTRY


def index(adapter):
    from qdrant_client.models import HnswConfigDiff, OptimizersConfigDiff

    client, name = adapter.client, adapter.collection
    client.update_collection(
        name,
        hnsw_config=HnswConfigDiff(full_scan_threshold=10),
        optimizers_config=OptimizersConfigDiff(
            indexing_threshold=1, default_segment_number=1
        ),
    )
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        info = client.get_collection(name)
        if info.status == "green" and info.indexed_vectors_count == len(
            adapter.vectors
        ):
            return info.indexed_vectors_count
        time.sleep(0.2)
    raise TimeoutError(f"Index not ready: {info.indexed_vectors_count}")


def snapshot(adapter):
    if len(adapter.vectors) > 100:
        points, cursor = adapter.client.scroll(
            adapter.collection,
            limit=len(adapter.vectors) + 1,
            with_payload=True,
            with_vectors=True,
        )
        if cursor is not None:
            raise ValueError("Unexpected additional points")
    else:
        points = scroll(adapter.client, adapter.collection, vectors=True)
    return [
        {"id": str(p.id), "payload": deepcopy(p.payload), "vector": p.vector}
        for p in points
    ]


def framework_read(adapter, ids):
    if adapter.framework == "haystack":
        return [
            {"id": d.id, "meta": d.meta, "content": d.content}
            for d in adapter.store.get_documents_by_id(ids)
        ]
    docs = adapter.store.get_by_ids([adapter.ids[key] for key in ids])
    records = []
    for doc in docs:
        meta = deepcopy(doc.metadata)
        logical = adapter.logical_id(meta.pop("_id"))
        if meta.pop("_collection_name") != adapter.collection:
            raise ValueError("Foreign collection in read-back")
        records.append({"id": logical, "meta": meta, "content": doc.page_content})
    return records


@contextmanager
def parameters(adapter, action, row):
    """Capture SDK parameters even when the reviewed adapter predates this driver."""
    method = "query_points" if action == "vector" else "scroll"
    client = adapter.client
    original = getattr(client, method)
    calls = row["parameters"] = []

    def traced(*args, **kwargs):
        item = {"collection": kwargs.get("collection_name", args[0] if args else None)}
        if action == "vector":
            params = kwargs.get("search_params")
            item.update(
                query=deepcopy(kwargs.get("query", args[1] if len(args) > 1 else None)),
                limit=kwargs.get("limit"),
                exact=getattr(params, "exact", None),
            )
        calls.append(item)
        return original(*args, **kwargs)

    setattr(client, method, traced)
    try:
        yield
    finally:
        setattr(client, method, original)


def vector(adapter, spec, condition):
    from qdrant_client.models import SearchParams

    policy = spec.get("policy")
    if not policy or policy in ("runtime", "negative", "tie"):
        return adapter.vector(condition)
    if policy == "approximate":
        params = SearchParams(exact=False)
        if adapter.framework == "native":
            hits = adapter.client.query_points(
                adapter.collection,
                query=QUERY,
                query_filter=condition,
                limit=TOP_K,
                search_params=params,
            ).points
            return [(adapter.logical_id(p.id), p.score) for p in hits]
        hits = adapter.store.similarity_search_with_score_by_vector(
            embedding=QUERY, filter=condition, k=TOP_K, search_params=params
        )
        return [(adapter.logical_id(doc.metadata["_id"]), score) for doc, score in hits]

    initial = adapter.translate(spec["initial"]) if spec["initial"] else None
    if adapter.framework == "langchain":
        retriever = adapter.store.as_retriever(
            search_kwargs={"filter": initial, "k": TOP_K}
        )
        docs = retriever.invoke(
            "fixed", **({"filter": condition} if condition is not None else {})
        )
        return [(adapter.logical_id(doc.metadata["_id"]), None) for doc in docs]

    from haystack.document_stores.types import FilterPolicy
    from haystack_integrations.components.retrievers.qdrant import (
        QdrantEmbeddingRetriever,
    )

    retriever = QdrantEmbeddingRetriever(
        document_store=adapter.store,
        filters=initial,
        top_k=TOP_K,
        filter_policy=FilterPolicy.MERGE if policy == "merge" else FilterPolicy.REPLACE,
    )
    docs = retriever.run(query_embedding=QUERY, filters=condition)["documents"]
    return [(d.id, d.score) for d in docs]


def filtered(adapter, action, condition, patch):
    if adapter.framework == "haystack":
        if action == "count":
            return adapter.store.count_documents_by_filter(filters=condition)
        if action == "update":
            return adapter.store.update_by_filter(filters=condition, meta=patch)
        return adapter.store.delete_by_filter(filters=condition)

    client, name = adapter.client, adapter.collection
    if action == "count":
        return client.count(name, count_filter=condition, exact=True).count
    if action == "update":
        return client.set_payload(
            name, payload=patch, points=condition, wait=True
        ).status.value
    return client.delete(name, points_selector=condition, wait=True).status.value


def query(adapter, spec, condition, row):
    action = spec["action"]
    trace = {}
    try:
        with parameters(adapter, action, row), adapter.observe(action, trace):
            if action == "vector":
                hits = vector(adapter, spec, condition)
                row["ids"] = [doc for doc, _ in hits]
                row["scores"] = [score for _, score in hits]
            else:
                row["ids"] = list(adapter.scan(condition))
    finally:
        # A later page or framework conversion can fail after the SDK returned hits.
        if row.get("parameters") or trace.get("sdk_filters"):
            row["sdk_filters"] = trace.get("sdk_filters")
            row["sdk_ids"] = trace.get("sdk_ids")
            row["sdk_completed"] = trace.get("sdk_completed", False)


def observe(target, server, spec):
    """One disposable snapshot per operation. No expected sets enter this function."""
    spec = deepcopy(spec)
    cls = REGISTRY[tuple(target.split("/"))]
    adapter = cls(server, spec["vectors"])
    action = spec["action"]
    row = {"collection": adapter.collection}
    stage = "setup"
    try:
        adapter.setup()
        if spec.get("mutant"):
            from filter_diff.behaviors.mutation import install

            install(adapter, spec["mutant"])
        stage = "write"
        adapter.write([DocSpec(k, v) for k, v in spec["docs"].items()])
        if spec.get("policy") == "approximate":
            stage = "index"
            row["indexed"] = index(adapter)
        stage = "read"
        row["before"] = snapshot(adapter)
        public = action in ("read", "duplicate") and adapter.framework != "native"
        if public:
            stage = "public_before"
            row["public_before"] = framework_read(adapter, list(spec["docs"]))
        stage = "translation"
        condition = adapter.translate(spec["filter"]) if spec["filter"] else None
        row["condition"] = encode(condition)
        stage = action
        if action in ("vector", "scan"):
            query(adapter, spec, condition, row)
            if spec.get("policy") == "approximate":
                # Same index, same filter. Never use the exact hits to fill an ANN response.
                stage = "exact_control"
                control = row["exact_control"] = {}
                query(adapter, dict(spec, policy="runtime"), condition, control)
        elif action == "duplicate":
            try:
                adapter.write([DocSpec("a", spec["replacement"])])
                row["result"] = "overwrite"
            except Exception as exc:
                if type(exc).__name__ != "DuplicateDocumentError":
                    raise
                row["result"] = "reject"
        elif action != "read":
            row["result"] = filtered(adapter, action, condition, spec["patch"])
        if action in ("duplicate", "update", "delete", "count", "scan"):
            stage = "after"
            row["after"] = snapshot(adapter)
            if public:
                stage = "public_after"
                row["public_after"] = framework_read(adapter, list(spec["docs"]))
    except Exception as exc:  # noqa: BLE001 - transport backend errors as observations
        row.update(
            stage=stage, error_type=type(exc).__name__, error_message=str(exc)[:800]
        )
    finally:
        adapter.close()
    return row
