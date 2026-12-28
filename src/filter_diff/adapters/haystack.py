"""Haystack 2.x adapters.

The reference is Haystack's InMemoryDocumentStore, whose filter logic lives in
haystack/utils/filters.py. Every other Haystack document store is compared with it.
Integration packages are imported lazily so that a missing package only disables
that one target.
"""

from __future__ import annotations

import uuid
from contextlib import contextmanager
from copy import deepcopy
from typing import Any, ClassVar

from filter_diff.adapters.base import Target
from filter_diff.model import DocSpec
from filter_diff.services import Sandbox

EMBEDDING_DIM = 4


def to_haystack(f: dict[str, Any]) -> dict[str, Any]:
    """Neutral filter -> Haystack filter dict (fields live under 'meta.')."""
    if "conditions" in f:
        return {"operator": f["op"], "conditions": [to_haystack(c) for c in f["conditions"]]}
    return {"field": f"meta.{f['field']}", "operator": f["op"], "value": f["value"]}


def _embedding(i: int, dimension: int = EMBEDDING_DIM) -> list[float]:
    # Distinct, non-zero dummy vectors. Filters are metadata-only, so values do not matter.
    vec = [0.1] * dimension
    vec[i % dimension] = 1.0 + i
    return vec


def make_document(d: DocSpec, i: int, dimension: int = EMBEDDING_DIM):
    from haystack import Document

    embedding = _embedding(i, dimension) if dimension else None
    return Document(id=d.id, content=f"doc {d.id}", meta=deepcopy(d.meta), embedding=embedding)


class HaystackTarget(Target):
    packages = ("haystack-ai",)

    def _make_store(self) -> Any:
        raise NotImplementedError

    def setup(self, docs: list[DocSpec]) -> dict[str, str]:
        self.store = self._make_store()
        rejected: dict[str, str] = {}
        for i, d in enumerate(docs):
            doc = make_document(d, i)
            try:
                self.store.write_documents([doc])
            except Exception as exc:  # noqa: BLE001
                rejected[d.id] = f"{type(exc).__name__}: {exc}"
        return rejected

    def teardown(self) -> None:
        store = getattr(self, "store", None)
        self.store = None
        if store is not None and hasattr(store, "close"):
            store.close()

    def read_back(self) -> dict[str, dict[str, Any]]:
        stored = {}
        for doc in self.store.filter_documents():
            if doc.id in stored:
                raise ValueError(f"Duplicate stored ID: {doc.id}")
            stored[doc.id] = dict(doc.meta)
        return stored

    def translate(self, neutral_filter: dict[str, Any]) -> Any:
        return to_haystack(neutral_filter)

    def query(self, native_filter: Any) -> list[str]:
        return [d.id for d in self.store.filter_documents(filters=native_filter)]

    def is_explicit_error(self, exc: BaseException) -> bool:
        from haystack.errors import FilterError

        return isinstance(exc, FilterError)


class InMemoryTarget(HaystackTarget):
    key = "haystack/inmemory"
    title = "InMemory (reference)"

    def _make_store(self) -> Any:
        from haystack.document_stores.in_memory import InMemoryDocumentStore

        return InMemoryDocumentStore()


class FAISSTarget(HaystackTarget):
    key = "haystack/faiss"
    title = "FAISS"
    packages = ("haystack-ai", "faiss-haystack", "faiss-cpu")
    limitations: ClassVar[dict[str, str]] = {"empty_not": "FAISS requires at least one NOT condition."}

    def _make_store(self) -> Any:
        from haystack_integrations.document_stores.faiss import FAISSDocumentStore

        return FAISSDocumentStore(embedding_dim=EMBEDDING_DIM)


class ChromaTarget(HaystackTarget):
    key = "haystack/chroma"
    title = "Chroma"
    limitations: ClassVar[dict[str, str]] = {
        "nested": "Chroma may drop nested metadata on write.",
        "empty_list": "Membership requires a nonempty list.",
        "null": "Null comparisons are unsupported.",
        "date": "Ordered date comparisons are unsupported.",
        "not": "The integration does not support logical NOT.",
    }
    packages = ("haystack-ai", "chroma-haystack", "chromadb")

    def _make_store(self) -> Any:
        from haystack_integrations.document_stores.chroma import ChromaDocumentStore

        # In-memory client; a unique collection keeps runs independent.
        return ChromaDocumentStore(collection_name=f"filter-diff-{uuid.uuid4().hex[:12]}")


class QdrantTarget(HaystackTarget):
    key = "haystack/qdrant"
    title = "Qdrant"
    limitations: ClassVar[dict[str, str]] = {
        "null": "The integration rejects null comparison operands.",
        "empty_logic": "Qdrant requires nonempty logical groups.",
    }
    packages = ("haystack-ai", "qdrant-haystack", "qdrant-client")

    def _make_store(self) -> Any:
        from haystack_integrations.document_stores.qdrant import QdrantDocumentStore

        return QdrantDocumentStore(
            location=":memory:",
            index=f"filter_diff_{uuid.uuid4().hex[:12]}",
            embedding_dim=EMBEDDING_DIM,
            progress_bar=False,
        )


class DockerTarget(HaystackTarget):
    mode = "docker"
    sandbox: Sandbox | None = None
    _shared = False
    _start_error: Exception | None = None

    @contextmanager
    def session(self):
        self._shared = True
        try:
            yield
        finally:
            self._shared = False
            self._stop()

    def _stop(self):
        if self.sandbox is not None:
            self.sandbox.close()
            self.sandbox = None
        self._start_error = None

    def teardown(self):
        try:
            super().teardown()
        finally:
            if not self._shared:
                self._stop()

    def _server(self) -> Sandbox:
        if self._start_error is not None:
            raise self._start_error
        if self.sandbox is None:
            self.sandbox = Sandbox(self.key.split("/")[1])
            try:
                self.sandbox.start()
            except Exception as exc:
                self._start_error = exc
                raise
        return self.sandbox


class PgvectorTarget(DockerTarget):
    key = "haystack/pgvector"
    title = "pgvector"
    packages = ("haystack-ai", "pgvector-haystack", "psycopg", "pgvector")
    limitations: ClassVar[dict[str, str]] = {
        "not": "The integration does not implement logical NOT.",
        "empty_logic": "Logical groups must have conditions.",
    }

    def _make_store(self):
        from haystack.utils import Secret
        from haystack_integrations.document_stores.pgvector import PgvectorDocumentStore

        server = self._server()
        url = f"postgresql://postgres:{server.password}@127.0.0.1:{server.ports[5432]}/postgres"
        name = f"fd_{uuid.uuid4().hex}"
        return PgvectorDocumentStore(
            connection_string=Secret.from_token(url),
            table_name=name,
            keyword_index_name=f"{name}_keyword",
            embedding_dimension=EMBEDDING_DIM,
        )


MIXED_TYPES = "A single mapped field cannot be both an object and a string."


class ElasticsearchTarget(DockerTarget):
    key = "haystack/elasticsearch"
    title = "Elasticsearch"
    packages = ("haystack-ai", "elasticsearch-haystack", "elasticsearch")
    limitations: ClassVar[dict[str, str]] = {"mixed_types": MIXED_TYPES}

    def _make_store(self):
        from haystack_integrations.document_stores.elasticsearch import (
            ElasticsearchDocumentStore,
        )

        return ElasticsearchDocumentStore(
            hosts=[f"http://127.0.0.1:{self._server().ports[9200]}"],
            api_key=None,
            api_key_id=None,
            index=f"fd_{uuid.uuid4().hex}",
        )


class OpenSearchTarget(DockerTarget):
    key = "haystack/opensearch"
    title = "OpenSearch"
    packages = ("haystack-ai", "opensearch-haystack", "opensearch-py")
    limitations: ClassVar[dict[str, str]] = {"mixed_types": MIXED_TYPES}

    def _make_store(self):
        from haystack_integrations.document_stores.opensearch import (
            OpenSearchDocumentStore,
        )

        return OpenSearchDocumentStore(
            hosts=[{"host": "127.0.0.1", "port": self._server().ports[9200]}],
            http_auth=None,
            use_ssl=False,
            index=f"fd_{uuid.uuid4().hex}",
            embedding_dim=EMBEDDING_DIM,
        )


class WeaviateTarget(DockerTarget):
    key = "haystack/weaviate"
    title = "Weaviate"
    packages = ("haystack-ai", "weaviate-haystack", "weaviate-client")
    limitations: ClassVar[dict[str, str]] = {
        "mixed_types": MIXED_TYPES,
        "nested": "Nested property filtering is disabled in the default server configuration.",
        "empty_logic": "Logical groups require at least one operand.",
        "empty_list": "The client requires nonempty membership operands.",
    }

    def _make_store(self):
        from haystack_integrations.document_stores.weaviate.document_store import (
            DOCUMENT_COLLECTION_PROPERTIES,
            WeaviateDocumentStore,
        )

        ports = self._server().ports
        return WeaviateDocumentStore(
            url=f"http://127.0.0.1:{ports[8080]}",
            grpc_port=ports[50051],
            collection_settings={
                "class": f"Fd{uuid.uuid4().hex}",
                "invertedIndexConfig": {"indexNullState": True},
                "properties": deepcopy(DOCUMENT_COLLECTION_PROPERTIES),
            },
        )


REFERENCE = InMemoryTarget
EMBEDDED = (FAISSTarget, ChromaTarget, QdrantTarget)
DOCKER = (PgvectorTarget, ElasticsearchTarget, OpenSearchTarget, WeaviateTarget)
TARGETS = {t.key: t for t in (*EMBEDDED, *DOCKER)}
