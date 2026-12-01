"""
Extended checks for nested (dotted) metadata fields: FAISSDocumentStore vs InMemoryDocumentStore.

Sections
  A. Retriever path       FAISSEmbeddingRetriever with a filter (how most users hit filters)
  B. Write paths          count / update / delete by filter  (can FAISS modify the wrong documents?)
  C. Metadata helpers     min_max, unique_values, count_unique
  D. Edge cases           missing or non-dict intermediate values, AND/OR, top-level dict field

Every check builds fresh stores, so write operations never leak between checks.
Run:  OMP_NUM_THREADS=1 python nested_more_tests.py
"""

from __future__ import annotations

from importlib import metadata

from haystack import Document
from haystack.document_stores.in_memory import InMemoryDocumentStore
from haystack_integrations.components.retrievers.faiss import FAISSEmbeddingRetriever
from haystack_integrations.document_stores.faiss import FAISSDocumentStore

DIM = 4


def make_docs() -> list[Document]:
    def emb(i: int) -> list[float]:
        v = [0.1] * DIM
        v[i % DIM] = 1.0
        return v

    return [
        Document(id="ana", content="ana", meta={"person": {"name": "ana", "age": 30}}, embedding=emb(0)),
        Document(id="bo", content="bo", meta={"person": {"name": "bo", "age": 50}}, embedding=emb(1)),
        Document(id="flat", content="flat", meta={"person.name": "ana", "person.age": 99}, embedding=emb(2)),
        Document(id="no_person", content="np", meta={"other": 1}, embedding=emb(3)),
        Document(id="str_person", content="sp", meta={"person": "just a string"}, embedding=emb(0)),
    ]


def fresh():
    stores = {"InMemory": InMemoryDocumentStore(), "FAISS": FAISSDocumentStore(embedding_dim=DIM)}
    for s in stores.values():
        s.write_documents(make_docs())
    return stores


def attempt(fn):
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001
        return f"ERROR {type(exc).__name__}: {str(exc)[:60]}"


ROWS: list[tuple[str, str, object, object]] = []


def check(section: str, name: str, fn) -> None:
    """fn(store_name, store) -> comparable value; run on fresh stores."""
    stores = fresh()
    ref = attempt(lambda: fn("InMemory", stores["InMemory"]))
    got = attempt(lambda: fn("FAISS", stores["FAISS"]))
    ROWS.append((section, name, ref, got))


def ids(docs) -> list[str]:
    return sorted(d.id for d in docs)


def remaining(store) -> list[str]:
    return ids(store.filter_documents())


EQ_ANA = {"field": "meta.person.name", "operator": "==", "value": "ana"}
NE_ANA = {"field": "meta.person.name", "operator": "!=", "value": "ana"}

# ---------------- A. retriever path ----------------
def retrieve(name, store, filters):
    if name == "InMemory":
        from haystack.components.retrievers.in_memory import InMemoryEmbeddingRetriever

        r = InMemoryEmbeddingRetriever(document_store=store, top_k=10)
    else:
        r = FAISSEmbeddingRetriever(document_store=store, top_k=10)
    return ids(r.run(query_embedding=[0.5] * DIM, filters=filters)["documents"])


check("A retriever", "retriever, person.name == ana", lambda n, s: retrieve(n, s, EQ_ANA))
check("A retriever", "retriever, person.age >= 40",
      lambda n, s: retrieve(n, s, {"field": "meta.person.age", "operator": ">=", "value": 40}))

# ---------------- B. write paths ----------------
check("B write", "count_documents_by_filter(name != ana)", lambda n, s: s.count_documents_by_filter(NE_ANA))


def delete_then_list(n, s, f):
    deleted = s.delete_by_filter(f)
    return f"deleted {deleted}, left {remaining(s)}"


check("B write", "delete_by_filter(name == ana)", lambda n, s: delete_then_list(n, s, EQ_ANA))
check("B write", "delete_by_filter(name != ana)", lambda n, s: delete_then_list(n, s, NE_ANA))


def update_then_list(n, s, f):
    s.update_by_filter(f, meta={"flagged": True})
    return "flagged: " + str(ids(s.filter_documents({"field": "meta.flagged", "operator": "==", "value": True})))


check("B write", "update_by_filter(name == ana)", lambda n, s: update_then_list(n, s, EQ_ANA))

# ---------------- C. metadata helpers ----------------
check("C helpers", "min_max('meta.person.age')", lambda n, s: s.get_metadata_field_min_max("meta.person.age"))
check("C helpers", "unique_values('meta.person.name')",
      lambda n, s: sorted(map(str, s.get_metadata_field_unique_values("meta.person.name", size=50)[0])))
check("C helpers", "count_unique(['meta.person.name'])",
      lambda n, s: s.count_unique_metadata_by_filter(filters={}, metadata_fields=["meta.person.name"]))

# ---------------- D. edge cases ----------------
def flt(f):
    return lambda n, s: ids(s.filter_documents(filters=f))


check("D edge", "missing level: person.x.y == 1", flt({"field": "meta.person.x.y", "operator": "==", "value": 1}))
check("D edge", "non-dict level: person.name == None",
      flt({"field": "meta.person.name", "operator": "==", "value": None}))
check("D edge", "AND(name == ana, age < 40)", flt({"operator": "AND", "conditions": [
    EQ_ANA, {"field": "meta.person.age", "operator": "<", "value": 40}]}))
check("D edge", "OR(name == bo, other == 1)", flt({"operator": "OR", "conditions": [
    {"field": "meta.person.name", "operator": "==", "value": "bo"},
    {"field": "meta.other", "operator": "==", "value": 1}]}))
check("D edge", "control: top-level other == 1", flt({"field": "meta.other", "operator": "==", "value": 1}))


def main() -> None:
    v = {p: metadata.version(p) for p in ("haystack-ai", "faiss-haystack", "faiss-cpu")}
    print("versions:", ", ".join(f"{k} {x}" for k, x in v.items()))
    print("docs: ana{person:{name:ana,age:30}}  bo{person:{name:bo,age:50}}  "
          "flat{'person.name':ana,'person.age':99}  no_person{other:1}  str_person{person:'just a string'}\n")
    section = None
    bad = 0
    for sec, name, ref, got in ROWS:
        if sec != section:
            section = sec
            print(f"== {sec}")
        same = ref == got
        bad += not same
        print(f"  {'OK      ' if same else 'MISMATCH'} {name}")
        print(f"      InMemory: {ref}")
        print(f"      FAISS:    {got}")
    print(f"\n{bad} of {len(ROWS)} checks differ from InMemory.")


if __name__ == "__main__":
    main()
