"""Qdrant operations. Framework queries always go through the selected integration."""

from __future__ import annotations

import time
import uuid
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime
from typing import ClassVar

from filter_diff.adapters.haystack import QdrantTarget, to_haystack
from filter_diff.model import DocSpec

PAGE = 2
QUERY = [1.0, 0.0, 0.0, 0.0]
TOP_K = 2


class Unsupported(ValueError):
    """No equivalent expression in the adapter's declared filter dialect."""


def sdk_filter(expr, prefix):
    """LangChain accepts a Qdrant Filter directly. Use the same dialect for Native."""
    from qdrant_client import models as m

    op = expr["op"]
    if "conditions" in expr:
        terms = [sdk_filter(child, prefix) for child in expr["conditions"]]
        if op == "OR":
            return m.Filter(should=terms)
        conjunction = m.Filter(must=terms)
        return m.Filter(must_not=[conjunction]) if op == "NOT" else conjunction

    key, value = prefix + expr["field"], expr["value"]
    if op in ("in", "not in"):
        if not isinstance(value, list) or not (
            all(type(i) is int for i in value) or all(isinstance(i, str) for i in value)
        ):
            raise Unsupported("MatchAny requires a list of strings or a list of integers")
        term = m.FieldCondition(key=key, match=m.MatchAny(any=value))
    elif op in ("==", "!="):
        if value is None:
            term = m.IsNullCondition(is_null=m.PayloadField(key=key))
        elif isinstance(value, float):
            term = m.FieldCondition(key=key, range=m.Range(gte=value, lte=value))
        elif isinstance(value, (str, bool, int)):
            term = m.FieldCondition(key=key, match=m.MatchValue(value=value))
        else:
            raise Unsupported("Only scalar equality is mapped")
    else:
        bound = {">": "gt", ">=": "gte", "<": "lt", "<=": "lte"}[op]
        if type(value) in (int, float):
            interval = m.Range(**{bound: value})
        elif isinstance(value, str):
            try:
                instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError as exc:
                raise Unsupported("String ranges require ISO dates") from exc
            interval = m.DatetimeRange(**{bound: instant})
        else:
            raise Unsupported("Range operands must be numbers or ISO dates")
        term = m.FieldCondition(key=key, range=interval)
    return m.Filter(must_not=[term]) if op in ("!=", "not in") else m.Filter(must=[term])


def scroll(client, collection, condition=None, *, vectors=False):
    offset = None
    seen = set()
    while True:
        points, offset = client.scroll(
            collection_name=collection,
            scroll_filter=condition,
            limit=PAGE,
            offset=offset,
            with_payload=True,
            with_vectors=vectors,
        )
        yield from points
        if offset is None:
            return
        if offset in seen:
            raise RuntimeError("Repeated Qdrant page cursor")
        seen.add(offset)


def encode(value):
    return value.model_dump(mode="json", exclude_none=True) if hasattr(value, "model_dump") else value


class QdrantAdapter:
    backend = "qdrant"
    prefix = ""
    scan_unavailable = None
    exact = True
    generated_fields = ()
    limitations: ClassVar[dict[str, str]] = {
        "empty_or": "Empty should has no filtering effect on the tested Qdrant versions.",
        "membership": "MatchAny takes homogeneous string or integer lists.",
        "range": "Only numeric and ISO date ranges are mapped.",
    }
    client = None
    store = None

    def __init__(self, server, vectors):
        self.location = ":memory:" if server is None else f"http://127.0.0.1:{server.ports[6333]}"
        self.collection = f"fd_{uuid.uuid4().hex}"
        self.vectors = vectors
        self.returned = {}
        self.ids = {doc: str(uuid.uuid5(uuid.NAMESPACE_URL, doc)) for doc in vectors}
        self.logical = {physical: doc for doc, physical in self.ids.items()}

    def setup(self):
        from qdrant_client import QdrantClient, models

        self.client = QdrantClient(location=self.location, timeout=10, trust_env=False)
        self.client.create_collection(
            self.collection,
            vectors_config=models.VectorParams(size=len(QUERY), distance=models.Distance.DOT),
            optimizers_config=models.OptimizersConfigDiff(indexing_threshold=0),
        )

    def close(self):
        if self.client is not None:
            self.client.close()

    def logical_id(self, physical):
        return self.logical[str(uuid.UUID(str(physical)))]

    def metadata(self, payload):
        return payload.get(self.prefix[:-1]) if self.prefix else payload

    def read_back(self, evidence, timeout=10):
        """Independent raw diagnostics only. Never supplies framework scan results."""
        deadline = time.monotonic() + timeout
        while True:
            points = list(scroll(self.client, self.collection, vectors=True))
            if len({str(p.id) for p in points}) != len(points):
                raise ValueError("Duplicate stored point ID")
            evidence["points"] = {
                self.logical_id(p.id): {
                    "point_id": str(p.id),
                    "payload": p.payload,
                    "vector": p.vector,
                }
                for p in points
            }
            if len(points) == len(self.vectors) == len(evidence["points"]):
                return
            if time.monotonic() >= deadline:
                missing = sorted(self.vectors.keys() - evidence["points"].keys())
                raise TimeoutError(f"Unexpected point count {len(points)}, missing {missing}")
            time.sleep(0.1)

    @contextmanager
    def observe(self, operation, row):
        """Record actual SDK inputs and outputs on this private client, without altering either."""
        name, key = ("scroll", "scroll_filter") if operation == "scan" else ("query_points", "query_filter")
        original = getattr(self.client, name)
        row["sdk_filters"] = []
        row["sdk_ids"] = []
        row["sdk_metadata"] = {}
        if self.prefix:
            self.returned = row["framework_metadata"] = {}
        row["calls"] = 0

        def traced(*args, **kwargs):
            translated = encode(kwargs.get(key, args[1] if operation == "scan" and len(args) > 1 else None))
            row["sdk_filters"].append(translated)
            row.setdefault("sdk_filter", translated)
            row["calls"] += 1
            row["sdk_completed"] = False
            result = original(*args, **kwargs)
            row["sdk_completed"] = True
            points = result[0] if operation == "scan" else result.points
            for point in points:
                doc_id = self.logical_id(point.id)
                row["sdk_ids"].append(doc_id)
                # LangChain mutates the payload while constructing its Document.
                row["sdk_metadata"][doc_id] = deepcopy(self.metadata(point.payload or {}))
            return result

        setattr(self.client, name, traced)
        try:
            yield
            for doc_id, meta in self.returned.items():
                # Retain overwritten user fields, even when their names are reserved.
                for field in self.generated_fields:
                    if field not in (row["sdk_metadata"].get(doc_id) or {}):
                        meta.pop(field, None)
        finally:
            setattr(self.client, name, original)

    def translate(self, expr):
        return sdk_filter(expr, self.prefix)

    def refused(self, exc):
        return isinstance(exc, Unsupported)


class Native(QdrantAdapter):
    framework = "native"
    packages = ("qdrant-client",)

    def write(self, docs):
        from qdrant_client.models import PointStruct

        points = [
            PointStruct(id=self.ids[d.id], vector=self.vectors[d.id], payload=deepcopy(d.meta)) for d in docs
        ]
        self.client.upsert(self.collection, points=points, wait=True)

    def scan(self, condition):
        return [self.logical_id(p.id) for p in scroll(self.client, self.collection, condition)]

    def vector(self, condition):
        from qdrant_client.models import SearchParams

        points = self.client.query_points(
            collection_name=self.collection,
            query=QUERY,
            query_filter=condition,
            limit=TOP_K,
            search_params=None if self.location == ":memory:" else SearchParams(exact=True),
        ).points
        return [(self.logical_id(p.id), p.score) for p in points]


class LangChain(QdrantAdapter):
    framework = "langchain"
    packages = ("langchain-core", "langchain-qdrant", "qdrant-client")
    prefix = "metadata."
    generated_fields = ("_id", "_collection_name")
    scan_unavailable = "QdrantVectorStore has no complete metadata-only filtered scan."

    def setup(self):
        from langchain_core.embeddings import Embeddings
        from langchain_qdrant import QdrantVectorStore
        from qdrant_client.models import Distance

        vectors = self.vectors

        class Fixed(Embeddings):
            def embed_documents(self, texts):
                return [vectors[text] for text in texts]

            def embed_query(self, text):
                return QUERY

        super().setup()
        self.store = QdrantVectorStore(
            client=self.client,
            collection_name=self.collection,
            embedding=Fixed(),
            distance=Distance.DOT,
            validate_collection_config=False,
        )

    def write(self, docs):
        self.store.add_texts(
            texts=[d.id for d in docs],
            metadatas=[deepcopy(d.meta) for d in docs],
            ids=[self.ids[d.id] for d in docs],
            wait=True,
        )

    def vector(self, condition):
        from qdrant_client.models import SearchParams

        hits = self.store.similarity_search_with_score_by_vector(
            embedding=QUERY,
            filter=condition,
            k=TOP_K,
            search_params=None if self.location == ":memory:" else SearchParams(exact=True),
        )
        result = []
        for doc, score in hits:
            doc_id = self.logical_id(doc.metadata["_id"])
            self.returned[doc_id] = deepcopy(doc.metadata)
            result.append((doc_id, score))
        return result


class Haystack(QdrantAdapter):
    framework = "haystack"
    packages = QdrantTarget.packages
    prefix = "meta."
    limitations: ClassVar[dict[str, str]] = {
        **QdrantTarget.limitations,
        "empty_logic": "Haystack rejects empty logical groups.",
    }

    def setup(self):
        from haystack_integrations.components.retrievers.qdrant import (
            QdrantEmbeddingRetriever,
        )
        from haystack_integrations.document_stores.qdrant import QdrantDocumentStore
        from haystack_integrations.document_stores.qdrant.converters import convert_id

        self.logical = {str(uuid.UUID(convert_id(doc))): doc for doc in self.vectors}
        self.store = QdrantDocumentStore(
            location=self.location,
            index=self.collection,
            embedding_dim=len(QUERY),
            progress_bar=False,
            scroll_size=PAGE,
            similarity="dot_product",
            optimizers_config={"indexing_threshold": 0},
            timeout=10,
            client_kwargs={"trust_env": False},
        )
        self.retriever = QdrantEmbeddingRetriever(document_store=self.store)

    def write(self, docs: list[DocSpec]):
        from haystack import Document

        self.store.write_documents(
            [
                Document(
                    id=d.id,
                    content=d.id,
                    meta=deepcopy(d.meta),
                    embedding=self.vectors[d.id],
                )
                for d in docs
            ]
        )
        # This is the only handle to the integration's in-memory database.
        self.client = self.store._client

    def close(self):
        if self.store is not None:
            self.store.close()

    def translate(self, expr):
        return to_haystack(expr)

    def scan(self, condition):
        docs = self.store.filter_documents(filters=condition)
        self.returned.update({d.id: deepcopy(d.meta) for d in docs})
        return [d.id for d in docs]

    def vector(self, condition):
        docs = self.retriever.run(query_embedding=QUERY, filters=condition, top_k=TOP_K, scale_score=False)
        self.returned.update({d.id: deepcopy(d.meta) for d in docs["documents"]})
        return [(d.id, d.score) for d in docs["documents"]]

    def refused(self, exc):
        from haystack.errors import FilterError

        return isinstance(exc, FilterError)
