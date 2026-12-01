"""
Check: does FAISSDocumentStore handle dotted (nested) metadata fields in filters
the same way as Haystack's reference implementation (InMemoryDocumentStore)?

Haystack's reference filter logic (haystack/utils/filters.py, _comparison_condition)
walks dotted fields like "meta.person.name" into nested dicts.
FAISSDocumentStore._get_doc_value does doc.meta.get("person.name") instead,
i.e. it looks for a single key literally called "person.name".

Run:  python nested_repro.py
"""

from haystack import Document
from haystack.document_stores.in_memory import InMemoryDocumentStore
from haystack_integrations.document_stores.faiss import FAISSDocumentStore

DOCS = [
    Document(id="nested", content="nested dict", meta={"person": {"name": "ana", "age": 30}},
             embedding=[1.0, 0.1, 0.1, 0.1]),
    Document(id="other", content="other person", meta={"person": {"name": "bo", "age": 50}},
             embedding=[0.1, 1.0, 0.1, 0.1]),
    Document(id="deep", content="three levels", meta={"a": {"b": {"c": "x"}}},
             embedding=[0.1, 0.1, 1.0, 0.1]),
    # A flat key that literally contains a dot. The reference does NOT treat this as nested.
    Document(id="flat_dotted_key", content="flat key with a dot", meta={"person.name": "ana"},
             embedding=[0.1, 0.1, 0.1, 1.0]),
]

CASES = [
    ("person.name == 'ana'", {"field": "meta.person.name", "operator": "==", "value": "ana"}),
    ("person.name != 'ana'", {"field": "meta.person.name", "operator": "!=", "value": "ana"}),
    ("person.name in ['ana','bo']", {"field": "meta.person.name", "operator": "in", "value": ["ana", "bo"]}),
    ("person.age > 40", {"field": "meta.person.age", "operator": ">", "value": 40}),
    ("a.b.c == 'x'  (3 levels)", {"field": "meta.a.b.c", "operator": "==", "value": "x"}),
]


def run(store):
    store.write_documents(DOCS)
    out = {}
    for name, f in CASES:
        try:
            out[name] = sorted(d.id for d in store.filter_documents(filters=f))
        except Exception as exc:  # noqa: BLE001
            out[name] = f"ERROR {type(exc).__name__}: {exc}"
    return out


def main():
    reference = run(InMemoryDocumentStore())
    faiss_store = FAISSDocumentStore(embedding_dim=4)
    faiss = run(faiss_store)

    # 1) Storage check: FAISS keeps the nested dict, so this is a filter problem, not a storage problem.
    stored = {d.id: d.meta for d in faiss_store.filter_documents()}
    print("Stored by FAISS:")
    for doc_id in ("nested", "deep"):
        print(f"  {doc_id:16} {stored[doc_id]}")
    print()

    # 2) Filter comparison.
    print(f"{'case':30} {'InMemory (reference)':32} {'FAISS':32} result")
    print("-" * 104)
    mismatches = 0
    for name, _ in CASES:
        ref, got = reference[name], faiss[name]
        same = ref == got
        mismatches += not same
        print(f"{name:30} {str(ref):32} {str(got):32} {'OK' if same else 'MISMATCH'}")
    print()
    print(f"{mismatches} of {len(CASES)} cases differ from the reference.")


if __name__ == "__main__":
    main()
