"""Compare date inference and negation on disposable local Weaviate servers."""

import json
import sys
from importlib.metadata import version
from itertools import product

from weaviate.classes.config import DataType, Property, Tokenization
from weaviate.classes.query import Filter

from filter_diff.adapters.haystack import WeaviateTarget
from filter_diff.cases import load_suite
from filter_diff.model import DocSpec
from filter_diff.services import handle_termination

PAIR = "strong-and-operator"
NEGATED = "strong-not-operator"
DATE = "strong-comparison-less-than-with-iso-date"


class FieldTarget(WeaviateTarget):
    def _make_store(self):
        store = super()._make_store()
        store.collection.config.add_property(
            Property(
                name="name", data_type=DataType.TEXT, tokenization=Tokenization.FIELD
            )
        )
        return store


def observe(target, utc):
    dataset = load_suite("all")["filterable"]
    cases = {case.id: case for case in dataset.cases}
    docs = [
        DocSpec(doc.id, {**doc.meta, "date": doc.meta["date"] + "Z"})
        if utc and "date" in doc.meta
        else doc
        for doc in dataset.documents
    ]
    rejected = target.setup(docs)
    if rejected or set(target.read_back()) != {doc.id for doc in docs}:
        raise ValueError(f"Incomplete write: {rejected}")

    collection = target.store.collection
    schema = {
        prop.name: [
            prop.data_type.value,
            prop.tokenization.value if prop.tokenization else None,
        ]
        for prop in collection.config.get().properties
        if prop.name in ("date", "name")
    }
    rows = {}

    def record(label, case, ids):
        expected = sorted(cases[case].expected_ids)
        actual = sorted(ids)
        rows[label] = {
            "expected": expected,
            "actual": actual,
            "passed": expected == actual,
        }

    for case in (PAIR, NEGATED, DATE):
        result = target.run(cases[case].filter)
        if not result.ok:
            raise RuntimeError(result.error_message)
        record(case, case, result.ids)

    number, name = Filter.by_property("number"), Filter.by_property("name")
    for label, condition in {
        "native-not": Filter.not_(number.equal(2) & name.equal("name_0")),
        "expanded-not": number.not_equal(2)
        | number.is_none(True)
        | name.not_equal("name_0")
        | name.is_none(True),
        "native-date": Filter.by_property("date").less_than(
            cases[DATE].filter["value"] + ".000000Z"
        ),
    }.items():
        response = collection.query.fetch_objects(
            filters=condition, limit=len(docs) + 1
        )
        record(
            label,
            DATE if label == "native-date" else NEGATED,
            [obj.properties["_original_id"] for obj in response.objects],
        )

    return {
        "server": target.sandbox.version,
        "utc": utc,
        "schema": schema,
        "checks": rows,
    }


def main():
    versions = {pkg: version(pkg) for pkg in WeaviateTarget.packages}
    failed = False
    with handle_termination():
        for cls, utc in product((WeaviateTarget, FieldTarget), (False, True)):
            target = cls()
            with target.session():
                try:
                    result = observe(target, utc)
                finally:
                    target.teardown()
            print(json.dumps(dict(result, versions=versions)), flush=True)
            failed |= any(not row["passed"] for row in result["checks"].values())
    return int(failed)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001 - distinguish incomplete probes from mismatches
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(2)
