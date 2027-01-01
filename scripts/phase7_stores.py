"""Intervene at write, schema and query boundaries in disposable Haystack stores."""

import argparse
from datetime import datetime
from itertools import product
from pathlib import Path
from unittest.mock import patch

from phase7_probes import bounded

from filter_diff.adapters.haystack import (
    TARGETS,
    ChromaTarget,
    WeaviateTarget,
    make_document,
)
from filter_diff.cases import load_suite
from filter_diff.compat.evidence import encode, require
from filter_diff.history.engine import append
from filter_diff.history.experiments import checked_lock
from filter_diff.model import DocSpec


def chroma(parent, leaf, value):
    target = ChromaTarget()
    docs = [
        DocSpec(
            name,
            {
                "tag": "ok",
                **({parent: {leaf: value}} if nested else {}),
                **({leaf: value} if flat else {}),
            },
        )
        for name, (nested, flat) in zip(
            ("neither", "flat", "nested", "both"), product((False, True), repeat=2)
        )
    ]
    try:
        require(not target.setup([]))
        store = target.store
        store._ensure_initialized()
        client = store._collection
        with patch.object(client, "add", wraps=client.add) as add:
            count = store.write_documents(
                [make_document(d, i) for i, d in enumerate(docs)]
            )
        writes = [call.kwargs["metadatas"] for call in add.call_args_list]
        raw = client.get(include=["metadatas"])
        stored = dict(zip(raw["ids"], raw["metadatas"], strict=True))
        public = target.read_back()
        rows = {}
        for field, operand in (
            ("tag", "ok"),
            (leaf, value),
            (parent + "." + leaf, value),
        ):
            path = field.split(".")
            expected = sorted(
                d.id
                for d in docs
                if (d.meta if len(path) == 1 else d.meta.get(parent, {})).get(path[-1])
                == operand
            )
            with patch.object(client, "get", wraps=client.get) as get:
                result = target.run({"field": field, "op": "==", "value": operand})
            require(result.ok and get.call_count == 1)
            rows[field] = {
                "expected": expected,
                "ids": sorted(result.ids),
                "where": get.call_args.kwargs["where"],
                "native": sorted(client.get(where={field: {"$eq": operand}})["ids"]),
            }
        return {
            "collection": client.name,
            "documents": {d.id: d.meta for d in docs},
            "count": count,
            "writes": writes,
            "stored": stored,
            "public": public,
            "rows": rows,
        }
    finally:
        target.teardown()


def check_chroma(data, parent, leaf):
    require(data["count"] == 4 and len(data["writes"]) == 4)
    for key, meta in data["documents"].items():
        require(
            parent not in data["stored"][key]
            and data["public"][key] == {k: v for k, v in meta.items() if k != parent}
        )
    require(all(parent not in meta for batch in data["writes"] for meta in batch))
    rows = data["rows"]
    require(rows["tag"]["ids"] == rows["tag"]["expected"] == sorted(data["documents"]))
    require(rows[leaf]["ids"] == rows[leaf]["expected"] == ["both", "flat"])
    nested = rows[parent + "." + leaf]
    require(
        nested["ids"] == ["both", "flat"]
        and nested["expected"] == ["both", "nested"]
        and nested["native"] == []
        and nested["where"] == rows[leaf]["where"]
    )


def weaviate(out):
    from probe_weaviate import DATE, FieldTarget, observe

    dataset = load_suite("all")["filterable"]
    meta = {d.id: d.meta for d in dataset.documents}
    threshold = datetime.fromisoformat(
        next(c.filter["value"] for c in dataset.cases if c.id == DATE)
    )
    pair = {
        i for i, m in meta.items() if m.get("number") == 2 and m["name"] == "name_0"
    }
    before = {
        i
        for i, m in meta.items()
        if "date" in m and datetime.fromisoformat(m["date"]) < threshold
    }
    for i, cls, utc in product(range(3), (WeaviateTarget, FieldTarget), (False, True)):
        target = cls()
        ack = []

        def setup(docs, target=target, ack=ack):
            target.store = target._make_store()
            for n, doc in enumerate(docs):
                count = target.store.write_documents([make_document(doc, n)])
                ack.append([doc.id, count])
                require(type(count) is int and count == 1)
            return {}

        with target.session(), patch.object(target, "setup", setup):
            try:
                result = observe(target, utc)
                field = cls is FieldTarget
                result.update(
                    ack=ack, owner=target.sandbox.name, stored=target.read_back()
                )
                append(out / f"{i}-{field}-{utc}.json", encode(result))
                check_weaviate(result, field, utc, pair, before, meta)
            finally:
                target.teardown()


def check_weaviate(result, field, utc, pair, before, meta):
    from probe_weaviate import DATE, NEGATED, PAIR

    require(result["utc"] is utc and set(result["stored"]) == set(meta))
    require(encode(result["ack"]) == encode([[i, 1] for i in meta]))
    require(
        set(result["checks"])
        == {DATE, NEGATED, PAIR, "native-date", "expanded-not", "native-not"}
    )
    require(result["server"] == "1.41.3")
    schema = result["schema"]
    require(
        schema["name"] == ["text", "field" if field else "word"]
        and schema["date"][0] == ("date" if utc else "text")
    )
    for label, row in result["checks"].items():
        expected = (
            pair
            if label == PAIR
            else before
            if label in (DATE, "native-date")
            else meta.keys() - pair
        )
        require(row["expected"] == sorted(expected))
        passed = (
            utc
            if label in (DATE, "native-date")
            else field
            if label in (NEGATED, "expanded-not")
            else True
        )
        require(
            (row["actual"] == sorted(expected)) is passed and row["passed"] is passed
        )
    require(
        result["checks"][NEGATED]["passed"] is field
        and result["checks"][DATE]["passed"] is utc
    )


def remaining(out):
    data = load_suite("all")["filterable"]
    names = (
        "strong-comparison-equal",
        "draft-and-empty",
        "draft-or-empty",
        "draft-not-empty",
        "strong-not-operator",
        "not-with-nested-or",
        "or-with-nested-and",
    )
    for backend in ("faiss", "pgvector", "elasticsearch", "opensearch"):
        target = TARGETS["haystack/" + backend]()
        record = {"limitations": target.limitations, "queries": {}, "stage": "setup"}
        with target.session():
            try:
                rejected = target.setup(data.documents)
                record["rejected"] = sorted(rejected)
                require(
                    not rejected
                    and set(target.read_back()) == {d.id for d in data.documents}
                )
                record["server"] = (
                    target.sandbox.version if target.mode == "docker" else None
                )
                record["stage"] = "query"
                for case in data.cases:
                    if case.id not in names:
                        continue
                    result = target.run(case.filter)
                    status = (
                        ("pass" if result.ids == case.expected_ids else "wrong_ids")
                        if result.ok
                        else (
                            "explicit_rejection" if result.explicit_error else "error"
                        )
                    )
                    record["queries"][case.id] = {
                        "expected": sorted(case.expected_ids),
                        "status": status,
                        "ids": sorted(result.ids) if result.ok else None,
                        "error_type": result.error_type,
                        "stage": result.stage,
                    }
                require(record["queries"][names[0]]["status"] == "pass")
                require(all(r["status"] != "error" for r in record["queries"].values()))
                record["stage"] = "complete"
            finally:
                target.teardown()
                append(out / (backend + ".json"), encode(record))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("chroma", "weaviate", "remaining"))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    checked_lock()
    args.out.mkdir(parents=True)
    if args.step == "chroma":
        for i in range(3):
            for parent, leaf, value in (
                ("nested", "k", 1),
                ("author", "team", "search"),
            ):
                result = chroma(parent, leaf, value)
                append(args.out / f"{i}-{parent}.json", encode(result))
                check_chroma(result, parent, leaf)
    elif args.step == "weaviate":
        weaviate(args.out)
    else:
        remaining(args.out)


if __name__ == "__main__":
    raise SystemExit(bounded(main, 1200))
