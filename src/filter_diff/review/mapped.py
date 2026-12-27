"""Verify the odd fixture across the native stores' incompatible author mappings."""

from __future__ import annotations

import re

from filter_diff.adapters.haystack import TARGETS
from filter_diff.compare import meta_changes

SCALAR = "string_author"
CONTROL = "odd-string-control"


class InvalidMapping(ValueError):
    """Preserve the bounded observations for diagnosis, never as a valid baseline."""

    def __init__(self, key, probes, reason):
        super().__init__(f"{key}: {reason}")
        self.evidence = {"target": key, "mapping_probes": probes}


def required(key, name):
    target = TARGETS.get(key.rsplit("/", 1)[0])
    return name == "odd" and target is not None and "mixed_types" in target.limitations


def conflict(key, message):
    """Match the pinned servers' specific write diagnostics, never a generic 400."""
    if not isinstance(message, str):
        return False
    if key == "haystack/weaviate/docker":
        return bool(
            re.fullmatch(
                r"DocumentStoreError: Failed to write object with id 'string_author'\. Error: "
                r"""'WeaviateInsertManyAllFailedError\("Every object failed during insertion\. """
                r"Here is the set of all errors: invalid object property 'author' on class "
                r"""'Fd[0-9a-f]{32}': object must be a map, but got: string"\)'""",
                message,
            )
        )
    server, kind = {
        "haystack/elasticsearch/docker": (
            "Elasticsearch",
            "document_parsing_exception",
        ),
        "haystack/opensearch/docker": ("OpenSearch", "mapper_parsing_exception"),
    }[key]
    return bool(
        re.fullmatch(
            rf"DocumentStoreError: Failed to write documents to {server}\. Errors:\n"
            r"\[\{'create': \{'_index': 'fd_[0-9a-f]{32}', '_id': 'string_author', "
            r"'status': 400, 'error': \{'type': '"
            + kind
            + r"', 'reason': '(?:\[\d+:\d+\] )?"
            r"object mapping for \[author\] tried to parse field \[author\] as object, "
            r"but found a concrete value'\}\}\}\]",
            message,
        )
    )


def validate_partition(record, expected, size):
    if record.keys() != {"rejected", "stored", "queries"} or not isinstance(
        record["rejected"], dict
    ):
        raise ValueError("Invalid mapping evidence")
    stored = record["stored"]
    if not isinstance(stored, dict) or meta_changes(expected, stored):
        raise ValueError("Missing, unexpected or altered mapping read-back")
    queries = record["queries"]
    if not isinstance(queries, list) or len(queries) != size:
        raise ValueError("Missing mapping queries")
    for row in queries:
        if (
            row.keys()
            != {"ids", "error_type", "error_message", "stage", "explicit_error"}
            or type(row["explicit_error"]) is not bool
        ):
            raise ValueError("Invalid mapping query")
        if row["error_type"] is not None:
            if (
                row["ids"] is not None
                or not isinstance(row["error_type"], str)
                or not row["error_type"]
                or not isinstance(row["error_message"], str)
                or row["stage"] not in ("translation", "query")
            ):
                raise ValueError("Invalid mapping query error")
        else:
            ids = row["ids"]
            if (
                not isinstance(ids, list)
                or not all(isinstance(i, str) and i in stored for i in ids)
                or len(ids) != len(set(ids))
                or row["error_message"] is not None
                or row["stage"] != "query"
                or row["explicit_error"]
            ):
                raise ValueError("Invalid or cross-partition scan IDs")


def combine(key, dataset, probes):
    """Use the complete native scan when possible. Require the scalar control in both modes."""
    if probes.keys() != {"mixed", "scalar"}:
        raise ValueError("Missing mapping probes")
    mixed, scalar = probes["mixed"], probes["scalar"]
    objects = {doc.id: doc.meta for doc in dataset.documents}
    text = {SCALAR: objects[SCALAR]}
    if mixed["rejected"]:
        del objects[SCALAR]
    validate_partition(mixed, objects, len(dataset.cases))
    validate_partition(scalar, text, len(dataset.cases))
    rejected = mixed["rejected"]
    if scalar["rejected"] or (
        rejected
        and (rejected.keys() != {SCALAR} or not conflict(key, rejected[SCALAR]))
    ):
        raise ValueError("Unexpected mixed or scalar write result")

    queries, evidence = [], {}
    for case, left, right in zip(
        dataset.cases, mixed["queries"], scalar["queries"], strict=True
    ):
        parts = {}
        for label, row, docs in (("mixed", left, objects), ("scalar", right, text)):
            part = parts[label] = dict(row)
            if row["ids"] is not None and case.expected_ids is not None:
                expected = case.expected_ids & docs.keys()
                part["missing_ids"] = sorted(expected - set(row["ids"]))
                part["extra_ids"] = sorted(set(row["ids"]) - expected)
        evidence[case.id] = parts
        # Never infer a match, remove a hit or treat an exception as an empty scan.
        if left["error_type"] or right["error_type"]:
            queries.append(left if left["error_type"] else right)
        elif rejected:
            queries.append(dict(left, ids=sorted(left["ids"] + right["ids"])))
        else:
            queries.append(dict(left, ids=sorted(left["ids"])))
    return {
        "stored": {**mixed["stored"], **scalar["stored"]},
        "rejected": {},
        "queries": queries,
    }, evidence
