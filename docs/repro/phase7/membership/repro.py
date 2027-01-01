"""One synthetic point. Exit 1 requires the specific empty membership mismatch."""

import json
import os
import sys
from importlib.metadata import version

os.environ["HAYSTACK_TELEMETRY_ENABLED"] = "false"
os.environ["HF_HUB_OFFLINE"] = "1"


def observe():
    from haystack import Document
    from haystack_integrations.components.retrievers.qdrant import (
        QdrantEmbeddingRetriever,
    )
    from haystack_integrations.document_stores.qdrant import QdrantDocumentStore

    store = QdrantDocumentStore(
        location=":memory:", embedding_dim=2, progress_bar=False, timeout=10
    )
    try:
        doc = Document(
            id="a", content="example", meta={"tag": "x"}, embedding=[1.0, 0.0]
        )
        if store.write_documents([doc]) != 1:
            raise ValueError("Write failed")
        retriever = QdrantEmbeddingRetriever(document_store=store)
        rows = {}
        for label, op, value in (("positive", "==", "x"), ("empty", "in", [])):
            condition = {"field": "meta.tag", "operator": op, "value": value}
            rows[label] = [d.id for d in store.filter_documents(filters=condition)]
            rows[label + "-vector"] = [
                d.id
                for d in retriever.run(
                    query_embedding=[1.0, 0.0], filters=condition, top_k=1
                )["documents"]
            ]
        return rows
    finally:
        store.close()


def test_empty_membership():
    rows = observe()
    assert rows["positive"] == rows["positive-vector"] == ["a"]
    assert rows["empty"] == rows["empty-vector"] == []


def main():
    rows = observe()
    print(json.dumps({"integration": version("qdrant-haystack"), "rows": rows}))
    if rows["positive"] != ["a"] or rows["positive-vector"] != ["a"]:
        return 2
    if rows["empty"] == rows["empty-vector"] == ["a"]:
        return 1
    return 0 if rows["empty"] == rows["empty-vector"] == [] else 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001 - setup failure is incomplete
        print(type(exc).__name__, file=sys.stderr)
        sys.exit(2)
