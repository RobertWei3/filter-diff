"""Does a dotted path select an unrelated flat key? Only scalar data is written."""

import json
import os
import sys
from importlib.metadata import version
from uuid import uuid4

os.environ["HAYSTACK_TELEMETRY_ENABLED"] = "false"
os.environ["ANONYMIZED_TELEMETRY"] = "False"
os.environ["HF_HUB_OFFLINE"] = "1"


def observe():
    from haystack import Document
    from haystack_integrations.document_stores.chroma import ChromaDocumentStore

    store = ChromaDocumentStore(collection_name="probe-" + uuid4().hex)
    doc = Document(
        id="a", content="example", meta={"team": "search"}, embedding=[1.0, 0.0]
    )
    if store.write_documents([doc]) != 1:
        raise ValueError("Write failed")
    (found,) = store.filter_documents()
    if found.id != "a" or found.meta != {"team": "search"}:
        raise ValueError("Unexpected metadata")
    rows = {}
    for name in ("team", "author.team"):
        condition = {"field": "meta." + name, "operator": "==", "value": "search"}
        rows[name] = [item.id for item in store.filter_documents(filters=condition)]
    return rows


def test_dotted_path():
    rows = observe()
    assert rows["team"] == ["a"]
    assert rows["author.team"] == []


def main():
    rows = observe()
    print(json.dumps({"integration": version("chroma-haystack"), "rows": rows}))
    if rows["team"] != ["a"]:
        return 2
    if rows["author.team"] == ["a"]:
        return 1
    return 0 if rows["author.team"] == [] else 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001 - setup failure is incomplete
        print(type(exc).__name__, file=sys.stderr)
        sys.exit(2)
