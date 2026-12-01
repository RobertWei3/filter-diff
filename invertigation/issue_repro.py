from haystack import Document
from haystack.components.retrievers.in_memory import InMemoryEmbeddingRetriever
from haystack.document_stores.in_memory import InMemoryDocumentStore
from haystack_integrations.components.retrievers.faiss import FAISSEmbeddingRetriever
from haystack_integrations.document_stores.faiss import FAISSDocumentStore


def make_docs():
    return [
        Document(id="contract-guide", content="a", meta={"author": {"team": "legal"}}, embedding=[1.0, 0.2, 0.1, 0.1]),
        Document(id="privacy-faq", content="b", meta={"author": {"team": "legal"}}, embedding=[0.9, 0.3, 0.1, 0.1]),
        Document(id="api-reference", content="c", meta={"author": {"team": "eng"}}, embedding=[0.2, 1.0, 0.1, 0.1]),
    ]


is_legal = {"field": "meta.author.team", "operator": "==", "value": "legal"}
not_legal = {"field": "meta.author.team", "operator": "!=", "value": "legal"}

for store, retriever_cls in (
    (InMemoryDocumentStore(), InMemoryEmbeddingRetriever),
    (FAISSDocumentStore(embedding_dim=4), FAISSEmbeddingRetriever),
):
    store.write_documents(make_docs())
    retriever = retriever_cls(document_store=store)
    for name, f in (("==", is_legal), ("!=", not_legal)):
        docs = retriever.run(query_embedding=[0.5, 0.5, 0.1, 0.1], filters=f)["documents"]
        print(f"{type(store).__name__:22} team {name} legal -> {sorted(d.id for d in docs)}")