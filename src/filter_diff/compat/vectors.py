"""Shared scalar retrieval probes for trusted local integrations."""

from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from math import exp, isclose
from uuid import uuid4

from filter_diff.adapters.haystack import to_haystack
from filter_diff.adapters.qdrant import QUERY, TOP_K, QdrantAdapter, scroll
from filter_diff.behaviors.operations import parameters
from filter_diff.model import DocSpec
from filter_diff.portability import REGISTRY
from filter_diff.review.decisions import unavailable
from filter_diff.review.worker import query

from .evidence import encode, require

DOCS = {
    name: {"team": team, "level": i}
    for i, (name, team) in enumerate(zip("abcx", ["red", "red", "red", "blue"]))
}
VECTORS = {
    name: [score, 0.0, 0.0, 0.0] for name, score in zip("abcx", [0.75, 0.5, 0.25, 1.0])
}
FILTERS = {"positive": "red", "distractor": "blue", "no-match": "absent"}


def llama_filter(expr):
    from llama_index.core.vector_stores.types import MetadataFilter, MetadataFilters

    return MetadataFilters(
        filters=[MetadataFilter(key=expr["field"], value=expr["value"])]
    )


def nodes(docs, ids):
    from llama_index.core.schema import TextNode

    return [
        TextNode(
            id_=ids[d.id], text=d.id, metadata=deepcopy(d.meta), embedding=VECTORS[d.id]
        )
        for d in docs
    ]


def llama_query(store, condition, **options):
    from llama_index.core.vector_stores.types import VectorStoreQuery

    return store.query(
        VectorStoreQuery(
            query_embedding=QUERY, similarity_top_k=TOP_K, filters=condition
        ),
        **options,
    )


class LlamaQdrant(QdrantAdapter):
    framework = "llamaindex"
    packages = ("llama-index-core", "llama-index-vector-stores-qdrant", "qdrant-client")
    scan_unavailable = (
        "get_nodes issues one bounded scroll and exposes no continuation cursor."
    )
    translate = staticmethod(llama_filter)

    def setup(self):
        from llama_index.vector_stores.qdrant import QdrantVectorStore

        super().setup()
        self.store = QdrantVectorStore(
            client=self.client, collection_name=self.collection, max_retries=1
        )

    def write(self, docs):
        require(
            self.store.add(nodes(docs, self.ids)) == list(self.ids.values()),
            "Unconfirmed IDs",
        )

    def vector(self, condition):
        result = llama_query(
            self.store,
            condition,
            search_params=None if self.location == ":memory:" else {"exact": True},
        )
        self.returned = {self.logical_id(n.node_id): n.metadata for n in result.nodes}
        return [
            (self.logical_id(i), s)
            for i, s in zip(result.ids, result.similarities, strict=True)
        ]


class Chroma:
    backend = "chroma"
    client = store = handle = None

    def __init__(self, framework):
        self.framework = framework
        self.collection = "fd_" + uuid4().hex
        self.returned = {}

    def setup(self):
        import chromadb

        if self.framework == "haystack":
            from haystack_integrations.components.retrievers.chroma import (
                ChromaEmbeddingRetriever,
            )
            from haystack_integrations.document_stores.chroma import ChromaDocumentStore

            self.store = ChromaDocumentStore(
                collection_name=self.collection, distance_function="l2"
            )
            try:
                self.retriever = ChromaEmbeddingRetriever(document_store=self.store)
                self.store.count_documents()
            finally:
                self.client = getattr(self.store, "_client", None)
                self.handle = getattr(self.store, "_collection", None)
        else:
            self.client = chromadb.EphemeralClient()
            self.handle = self.client.create_collection(
                self.collection, metadata={"hnsw:space": "l2"}, embedding_function=None
            )
            if self.framework == "llamaindex":
                from llama_index.vector_stores.chroma import ChromaVectorStore

                self.store = ChromaVectorStore(chroma_collection=self.handle)

    def write(self, docs):
        if self.framework == "haystack":
            from haystack import Document

            written = self.store.write_documents(
                [
                    Document(
                        id=d.id, meta=d.meta, content=d.id, embedding=VECTORS[d.id]
                    )
                    for d in docs
                ]
            )
            require(written == len(docs), "Unconfirmed count")
        elif self.framework == "llamaindex":
            require(
                self.store.add(nodes(docs, {i: i for i in DOCS})) == list(DOCS),
                "Unconfirmed IDs",
            )
        else:
            self.handle.add(
                ids=list(DOCS),
                embeddings=list(VECTORS.values()),
                metadatas=list(DOCS.values()),
                documents=list(DOCS),
            )

    def translate(self, expr):
        if self.framework == "haystack":
            return to_haystack(expr)
        if self.framework == "llamaindex":
            return llama_filter(expr)
        return {expr["field"]: {"$eq": expr["value"]}}

    def refused(self, exc):
        return False

    @contextmanager
    def observe(self, operation, row):
        original = self.handle.query

        def traced(*args, **kwargs):
            row.update(
                calls=row.get("calls", 0) + 1,
                sdk_filters=[deepcopy(kwargs.get("where"))],
                sdk_completed=False,
                limit=kwargs.get("n_results"),
                query=kwargs.get("query_embeddings"),
            )
            response = original(*args, **kwargs)
            row.update(
                sdk_completed=True,
                sdk_ids=list(response["ids"][0]),
                sdk_metadata={
                    i: project(m, self.framework)
                    for i, m in zip(
                        response["ids"][0], response["metadatas"][0], strict=True
                    )
                },
                distances=list(response["distances"][0]),
            )
            return response

        self.handle.query = traced
        try:
            yield
        finally:
            self.handle.query = original

    def vector(self, condition):
        if self.framework == "haystack":
            docs = self.retriever.run(
                query_embedding=QUERY, filters=condition, top_k=TOP_K
            )["documents"]
            self.returned = {d.id: d.meta for d in docs}
            return [(d.id, d.score) for d in docs]
        if self.framework == "llamaindex":
            result = llama_query(self.store, condition)
            self.returned = {n.node_id: n.metadata for n in result.nodes}
            return list(zip(result.ids, result.similarities, strict=True))
        response = self.handle.query(
            query_embeddings=[QUERY], where=condition, n_results=TOP_K
        )
        return list(zip(response["ids"][0], response["distances"][0], strict=True))

    def close(self):
        if self.client is not None:
            try:
                if self.collection in [c.name for c in self.client.list_collections()]:
                    self.client.delete_collection(self.collection)
                require(
                    self.collection
                    not in [c.name for c in self.client.list_collections()]
                )
            finally:
                if self.framework == "haystack":
                    self.store.close()
                elif hasattr(self.client, "close"):
                    self.client.close()
                self.client = None
                self.store = None
        elif self.store is not None and self.framework == "haystack":
            self.store.close()
            self.store = None


PATHS = {
    **REGISTRY,
    **{("llamaindex", "qdrant", mode): LlamaQdrant for mode in ("local", "docker")},
    **{(f, "chroma", "local"): Chroma for f in ("haystack", "llamaindex", "native")},
}


def project(meta, framework):
    generated = (
        {"_node_content", "_node_type", "document_id", "doc_id", "ref_doc_id"}
        if framework == "llamaindex"
        else set()
    )
    return {k: v for k, v in meta.items() if k not in generated}


def snapshot(adapter, points):
    if adapter.backend == "chroma":
        raw = adapter.handle.get(include=["metadatas", "embeddings", "documents"])
        for i, m, v, content in zip(
            raw["ids"],
            raw["metadatas"],
            raw["embeddings"],
            raw["documents"],
            strict=True,
        ):
            points.append(
                {
                    "id": i,
                    "metadata": project(m, adapter.framework),
                    "vector": v.tolist(),
                    "content": content,
                }
            )
    else:
        for point in scroll(adapter.client, adapter.collection, vectors=True):
            points.append(
                {
                    "id": adapter.logical.get(str(point.id), "unknown"),
                    "metadata": project(
                        adapter.metadata(point.payload), adapter.framework
                    ),
                    "vector": point.vector,
                }
            )


def oracle(backend, team):
    def value(i):
        return (
            VECTORS[i][0]
            if backend == "qdrant"
            else sum((v - q) ** 2 for v, q in zip(VECTORS[i], QUERY))
        )

    eligible = {i: value(i) for i, m in DOCS.items() if m["team"] == team}
    return sorted(eligible, key=eligible.get, reverse=backend == "qdrant")[
        :TOP_K
    ], eligible


def assess(target, team, row):
    framework, backend, _ = target.split("/")
    expected, values = oracle(backend, team)
    ids = row["ids"]
    trace = row["trace"]
    problems = []
    if len(set(ids)) != len(ids):
        problems.append("duplicates")
    if set(ids) - values.keys():
        problems.append("filter")
    if len(ids) != len(expected):
        problems.append("count")
    if ids != expected:
        problems.append("rank")
    if trace["sdk_ids"] != ids:
        problems.append("conversion")
    if (
        type(trace.get("calls")) is not int
        or trace["calls"] != 1
        or len(trace["sdk_filters"]) != 1
    ):
        problems.append("request count")
    if encode(trace.get("sdk_metadata")) != encode(
        {i: DOCS[i] for i in ids if i in DOCS}
    ):
        problems.append("sdk metadata")
    if framework != "native" and encode(row["returned"]) != encode(
        {i: DOCS[i] for i in ids if i in DOCS}
    ):
        problems.append("metadata")
    if backend == "qdrant":
        from filter_diff.behaviors.trace import neutral, sdk

        prefix = PATHS[tuple(target.split("/"))].prefix
        if (
            len(trace["parameters"]) != 1
            or trace["parameters"][0]["limit"] != TOP_K
            or encode(trace["parameters"][0]["query"]) != encode(QUERY)
            or trace["parameters"][0]["owned"] is not True
            or (
                target.endswith("/docker")
                and framework != "haystack"
                and trace["parameters"][0]["exact"] is not True
            )
        ):
            problems.append("parameters")
        correct = sdk(trace["sdk_filters"][0]) == neutral(
            {"field": "team", "op": "==", "value": team}, prefix
        )
    else:
        where = trace["sdk_filters"][0]
        correct = where in ({"team": team}, {"team": {"$eq": team}})
        if trace["limit"] != TOP_K or encode(trace["query"]) not in (
            encode(QUERY),
            encode([QUERY]),
        ):
            problems.append("parameters")
        if len(trace["distances"]) != len(ids):
            problems.append("distance")
    condition = trace.get("framework_filter")
    if framework == "llamaindex":
        translated = condition == {
            "condition": "and",
            "filters": [{"key": "team", "operator": "==", "value": team}],
        }
    elif framework == "haystack":
        translated = condition == {
            "field": "meta.team",
            "operator": "==",
            "value": team,
        }
    else:
        translated = condition == trace["sdk_filters"][0]
    if not correct or not translated:
        problems.append("translation")
    for index, (i, score) in enumerate(zip(ids, trace["scores"], strict=True)):
        if i not in values:
            continue
        value = values[i]
        if backend == "chroma":
            if not isclose(value, trace["distances"][index], abs_tol=1e-6):
                problems.append("distance")
            value = {
                "llamaindex": exp(-value),
                "haystack": 1 / (1 + value),
                "native": value,
            }[framework]
        if type(score) not in (float, int) or not isclose(value, score, abs_tol=1e-6):
            problems.append("score")
    return problems


def check_storage(backend, points):
    expected = [
        dict(
            id=i,
            metadata=m,
            vector=VECTORS[i],
            **({"content": i} if backend == "chroma" else {}),
        )
        for i, m in DOCS.items()
    ]
    return encode(sorted(points, key=lambda p: p["id"])) == encode(expected)


def probe(target, server, output):
    key = tuple(target.split("/"))
    framework, backend, _ = key
    cls = PATHS[key]
    adapter = cls(framework) if backend == "chroma" else cls(server, deepcopy(VECTORS))
    output.update(
        stage="setup", acknowledged=False, points=[], queries={}, cleaned=False
    )
    try:
        adapter.setup()
        output["stage"] = "write"
        adapter.write([DocSpec(i, deepcopy(m)) for i, m in DOCS.items()])
        output.update(acknowledged=True, stage="read-back")
        snapshot(adapter, output["points"])
        output["stage"] = "query"
        for case, team in FILTERS.items():
            adapter.returned = {}
            expr = {"field": "team", "op": "==", "value": team}
            if backend == "qdrant":
                evidence = {}
                with parameters(adapter, "vector", evidence):
                    row = query(adapter, "vector", expr)
                for param in evidence["parameters"]:
                    param["owned"] = param.pop("collection") == adapter.collection
                row["trace"].update(evidence)
                for field in ("sdk_metadata", "framework_metadata"):
                    if field in row["trace"]:
                        row["trace"][field] = {
                            k: project(m, adapter.framework)
                            for k, m in row["trace"][field].items()
                        }
            else:
                row = query(adapter, "vector", expr)
            output["queries"][case] = row
            if "error_type" in row:
                row["infrastructure"] = unavailable(row)
            row.pop("error_message", None)
            row["returned"] = deepcopy(adapter.returned)
        output["stage"] = "complete"
    finally:
        try:
            if (
                backend == "qdrant"
                and adapter.client is not None
                and adapter.client.collection_exists(adapter.collection)
            ):
                adapter.client.delete_collection(adapter.collection)
                require(not adapter.client.collection_exists(adapter.collection))
        except Exception as error:  # noqa: BLE001 - record independent teardown failure
            output["delete_error"] = type(error).__name__
        finally:
            try:
                adapter.close()
            except Exception as error:  # noqa: BLE001 - preserve the original exception
                output["close_error"] = type(error).__name__
        output["cleaned"] = not ("delete_error" in output or "close_error" in output)
