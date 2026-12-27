"""
Real-user path: FAISSEmbeddingRetriever inside a Haystack Pipeline, filtering on nested metadata.

No "trap" documents here: metadata looks like what a normal app would store,
e.g. {"author": {"name": "ana", "team": "legal"}, "year": 2024}.

Three ways users pass filters to a retriever:
  1. at run time           pipeline.run({"retriever": {"filters": ...}})
  2. at init time          FAISSEmbeddingRetriever(..., filters=...)
  3. both, merged          filter_policy=FilterPolicy.MERGE: init filter AND run-time filter
                           (pass the enum: InMemory retrievers silently ignore the string "merge")

Run:  OMP_NUM_THREADS=1 python retriever_repro.py
"""

from haystack import Document, Pipeline
from haystack.components.retrievers.in_memory import InMemoryEmbeddingRetriever
from haystack.document_stores.in_memory import InMemoryDocumentStore
from haystack.document_stores.types import FilterPolicy
from haystack_integrations.components.retrievers.faiss import FAISSEmbeddingRetriever
from haystack_integrations.document_stores.faiss import FAISSDocumentStore

DIM = 4


def make_docs() -> list[Document]:
    rows = [
        ("contract-guide", "ana", "legal", 2024, [1.0, 0.2, 0.1, 0.1]),
        ("privacy-faq", "ana", "legal", 2023, [0.9, 0.3, 0.1, 0.1]),
        ("api-reference", "bo", "eng", 2024, [0.2, 1.0, 0.1, 0.1]),
        ("onboarding", "cy", "hr", 2022, [0.1, 0.2, 1.0, 0.1]),
    ]
    return [
        Document(id=i, content=i, meta={"author": {"name": n, "team": t}, "year": y}, embedding=e)
        for i, n, t, y, e in rows
    ]


QUERY = [0.6, 0.5, 0.4, 0.1]  # close-ish to everything, so the filter decides what comes back

TEAM_LEGAL = {"field": "meta.author.team", "operator": "==", "value": "legal"}
NOT_LEGAL = {"field": "meta.author.team", "operator": "!=", "value": "legal"}
YEAR_2024 = {"field": "meta.year", "operator": "==", "value": 2024}  # top-level control


def build(kind: str, init_filters=None, policy: FilterPolicy = FilterPolicy.REPLACE) -> Pipeline:
    if kind == "InMemory":
        store = InMemoryDocumentStore()
        retriever = InMemoryEmbeddingRetriever(document_store=store, filters=init_filters, filter_policy=policy)
    else:
        store = FAISSDocumentStore(embedding_dim=DIM)
        retriever = FAISSEmbeddingRetriever(document_store=store, filters=init_filters, filter_policy=policy)
    store.write_documents(make_docs())
    p = Pipeline()
    p.add_component("retriever", retriever)
    return p


def run(kind: str, init_filters=None, runtime_filters=None, policy: FilterPolicy = FilterPolicy.REPLACE) -> list[str]:
    p = build(kind, init_filters, policy)
    inputs = {"query_embedding": QUERY}
    if runtime_filters is not None:
        inputs["filters"] = runtime_filters
    docs = p.run({"retriever": inputs})["retriever"]["documents"]
    return [d.id for d in docs]  # keep retriever order (by score)


CASES = [
    ("control: run-time year == 2024 (top-level)", {"runtime_filters": YEAR_2024}),
    ("1. run-time   author.team == legal", {"runtime_filters": TEAM_LEGAL}),
    ("1. run-time   author.team != legal", {"runtime_filters": NOT_LEGAL}),
    ("2. init-time  author.team == legal", {"init_filters": TEAM_LEGAL}),
    ("3. merge: init year == 2024 + run-time team == legal",
     {"init_filters": YEAR_2024, "runtime_filters": TEAM_LEGAL, "policy": FilterPolicy.MERGE}),
]


def main() -> None:
    print("documents:")
    for d in make_docs():
        print(f"  {d.id:15} {d.meta}")
    print()
    mismatches = 0
    for name, kwargs in CASES:
        ref = run("InMemory", **kwargs)
        got = run("FAISS", **kwargs)
        same = sorted(ref) == sorted(got)
        mismatches += not same
        print(f"{'OK      ' if same else 'MISMATCH'} {name}")
        print(f"    InMemory: {ref}")
        print(f"    FAISS:    {got}")
    print(f"\n{mismatches} of {len(CASES)} cases differ.")


if __name__ == "__main__":
    main()
