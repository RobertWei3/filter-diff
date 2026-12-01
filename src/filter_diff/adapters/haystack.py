"""Haystack 2.x adapters.

The reference is Haystack's InMemoryDocumentStore, whose filter logic lives in
haystack/utils/filters.py. Every other Haystack document store is compared with it.
Integration packages are imported lazily so that a missing package only disables
that one target.
"""

from __future__ import annotations

import uuid
from typing import Any

from filter_diff.adapters.base import Target
from filter_diff.model import DocSpec

EMBEDDING_DIM = 4


def to_haystack(f: dict[str, Any]) -> dict[str, Any]:
    """Neutral filter -> Haystack filter dict (fields live under 'meta.')."""
    if "conditions" in f:
        return {"operator": f["op"], "conditions": [to_haystack(c) for c in f["conditions"]]}
    return {"field": f"meta.{f['field']}", "operator": f["op"], "value": f["value"]}


def _embedding(i: int) -> list[float]:
    # Distinct, non-zero dummy vectors. Filters are metadata-only, so values do not matter.
    vec = [0.1] * EMBEDDING_DIM
    vec[i % EMBEDDING_DIM] = 1.0 + i
    return vec


class HaystackTarget(Target):
    packages = ("haystack-ai",)

    def _make_store(self) -> Any:
        raise NotImplementedError

    def setup(self, docs: list[DocSpec]) -> dict[str, str]:
        from haystack import Document

        self.store = self._make_store()
        rejected: dict[str, str] = {}
        for i, d in enumerate(docs):
            doc = Document(id=d.id, content=f"doc {d.id}", meta=dict(d.meta), embedding=_embedding(i))
            try:
                self.store.write_documents([doc])
            except Exception as exc:  # noqa: BLE001
                rejected[d.id] = f"{type(exc).__name__}: {exc}"
        return rejected

    def read_back(self) -> dict[str, dict[str, Any]]:
        return {d.id: dict(d.meta) for d in self.store.filter_documents()}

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

    def _make_store(self) -> Any:
        from haystack_integrations.document_stores.faiss import FAISSDocumentStore

        return FAISSDocumentStore(embedding_dim=EMBEDDING_DIM)


class ChromaTarget(HaystackTarget):
    key = "haystack/chroma"
    title = "Chroma"
    packages = ("haystack-ai", "chroma-haystack", "chromadb")

    def _make_store(self) -> Any:
        from haystack_integrations.document_stores.chroma import ChromaDocumentStore

        # In-memory client; a unique collection keeps runs independent.
        return ChromaDocumentStore(collection_name=f"filter-diff-{uuid.uuid4().hex[:12]}")


class QdrantTarget(HaystackTarget):
    key = "haystack/qdrant"
    title = "Qdrant"
    packages = ("haystack-ai", "qdrant-haystack", "qdrant-client")

    def _make_store(self) -> Any:
        from haystack_integrations.document_stores.qdrant import QdrantDocumentStore

        return QdrantDocumentStore(
            location=":memory:",
            index=f"filter_diff_{uuid.uuid4().hex[:12]}",
            embedding_dim=EMBEDDING_DIM,
            progress_bar=False,
        )


REFERENCE = InMemoryTarget
TARGETS: dict[str, type[HaystackTarget]] = {
    t.key: t for t in (FAISSTarget, ChromaTarget, QdrantTarget)
}
