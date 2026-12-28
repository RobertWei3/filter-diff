"""Trusted behavior decisions over unmodified observations and independent inputs."""

import math
import re
import uuid
from collections import Counter
from copy import deepcopy
from itertools import pairwise

from filter_diff.behaviors import trace
from filter_diff.behaviors.plan import PATCH, REPLACEMENT
from filter_diff.compare import _strict_equal
from filter_diff.portability import QUERY, TOP_K, assess

HAYSTACK_NAMESPACE = uuid.UUID("3896d314-1e95-4a3a-b45a-945f9f0b541d")
MISSING = object()


def changes(before, after, path=()):
    if _strict_equal(before, after):
        return
    if isinstance(before, dict) and isinstance(after, dict):
        for key in sorted(before.keys() | after.keys()):
            yield from changes(
                before.get(key, MISSING), after.get(key, MISSING), (*path, key)
            )
    elif isinstance(before, list) and isinstance(after, list):
        for i in range(max(len(before), len(after))):
            yield from changes(
                before[i] if i < len(before) else MISSING,
                after[i] if i < len(after) else MISSING,
                (*path, i),
            )
    else:

        def typed(value):
            return (
                {"type": "missing"}
                if value is MISSING
                else {"type": type(value).__name__, "value": value}
            )

        yield {"path": list(path), "original": typed(before), "stored": typed(after)}


def snapshot(target, spec, points, after=False):
    framework = target.split("/")[0]
    namespace = HAYSTACK_NAMESPACE if framework == "haystack" else uuid.NAMESPACE_URL
    expected, names = {}, {}
    for doc, meta in spec.request["docs"].items():
        names[str(uuid.uuid5(namespace, doc))] = doc
        if after:
            action = spec.request["action"]
            if action == "delete" and doc in spec.matches:
                continue
            if action == "update" and doc in spec.matches:
                meta = {**meta, **PATCH}
            if action == "duplicate" and doc == "a" and framework != "haystack":
                meta = REPLACEMENT
        payload = meta
        if framework == "haystack":
            payload = {
                "id": doc,
                "content": doc,
                "meta": meta,
                "blob": None,
                "score": None,
            }
        elif framework == "langchain":
            payload = {"page_content": doc, "metadata": meta}
        expected[doc] = {"payload": payload, "vector": spec.request["vectors"][doc]}
    actual = {}
    if not isinstance(points, list):
        raise TypeError("Missing snapshot")
    for point in points:
        if point.keys() != {"id", "payload", "vector"} or not isinstance(
            point["id"], str
        ):
            raise ValueError("Invalid point")
        key = names.get(point["id"], "unknown:" + point["id"])
        if key in actual:
            yield {"path": [key], "duplicate": point}
        else:
            actual[key] = {"payload": point["payload"], "vector": point["vector"]}
    yield from changes(expected, actual)


def score(target, spec, raw):
    """The worker has no authority over status, capability, fixture, or coverage."""
    action = spec.request["action"]
    outcome = {"status": "pass", "violations": []}
    problems = outcome["violations"]
    if spec.reason:
        if raw is not None:
            raise ValueError("Unexpected unsupported observation")
        return {"status": "inapplicable", "reason": spec.reason}
    if not re.fullmatch("fd_[0-9a-f]{32}", raw["collection"]):
        raise ValueError("Invalid collection identity")
    required = {"collection", "before", "condition"}
    public = action in ("read", "duplicate") and not target.startswith("native/")
    if public:
        required.add("public_before")
        if action == "duplicate":
            required.add("public_after")
    if action in ("vector", "scan"):
        required.update(
            ("ids", "sdk_ids", "sdk_filters", "sdk_completed", "parameters")
        )
    elif action != "read":
        required.add("result")
    if action == "vector":
        required.add("scores")
    elif action != "read":
        required.add("after")
    if spec.request.get("policy") == "approximate":
        required.update(("indexed", "exact_control"))
        if "error_type" not in raw and raw.get("indexed") != len(spec.request["docs"]):
            raise ValueError("Missing index evidence")
    if "error_type" in raw:
        if (
            raw.keys() - required != {"error_type", "error_message", "stage"}
            or raw["stage"] not in ("setup", "write", "read", "translation", action)
            or not all(isinstance(raw[k], str) for k in ("error_type", "error_message"))
            or not raw["error_type"]
        ):
            raise ValueError("Malformed error")
        from filter_diff.review.decisions import unavailable

        incomplete = raw["stage"] in ("setup", "write", "read") or unavailable(raw)
        outcome.update(
            status="error" if incomplete else "failure",
            stage=raw["stage"],
            error_type=raw["error_type"],
            error_message=raw["error_message"].replace(
                raw["collection"], "<collection>"
            ),
        )
        problems.append("exception")
        return outcome
    if raw.keys() != required:
        raise ValueError(f"Invalid observation fields: {raw.keys() ^ required}")
    for stage in ("before", "after"):
        if stage in raw:
            diff = list(snapshot(target, spec, raw[stage], stage == "after"))
            if diff:
                problems.append(stage + "_storage")
                outcome[stage] = diff
            if public:
                docs = dict(spec.request["docs"])
                if stage == "after" and target.startswith("langchain/"):
                    docs["a"] = REPLACEMENT
                wanted = [
                    {"id": k, "meta": v, "content": k} for k, v in sorted(docs.items())
                ]
                records = raw["public_" + stage]
                if not isinstance(records, list):
                    raise TypeError("Invalid public read-back")
                diff = list(changes(wanted, sorted(records, key=lambda d: d["id"])))
                if diff:
                    problems.append("public_" + stage + "_storage")
                    outcome["public_" + stage] = diff
    if action in ("scan", "vector"):
        approximate = spec.request.get("policy") == "approximate"
        outcome.update(query_result(target, spec, raw, problems, approximate))
        if approximate:
            control = raw["exact_control"]
            if not isinstance(control, dict) or control.keys() != {
                "ids",
                "scores",
                "sdk_filters",
                "sdk_ids",
                "parameters",
                "sdk_completed",
            }:
                raise ValueError("Invalid exact control")
            errors = []
            exact = query_result(
                target,
                spec,
                dict(control, collection=raw["collection"], condition=raw["condition"]),
                errors,
                False,
            )
            if errors:
                problems.append("exact_control")
                outcome["exact_control"] = dict(exact, violations=errors)
    elif action != "read":
        wanted = len(spec.matches)
        if action == "duplicate":
            wanted = "reject" if target.startswith("haystack/") else "overwrite"
        elif target.startswith("native/") and action != "count":
            wanted = "completed"
        outcome.update(expected=wanted, actual=raw["result"])
        if not _strict_equal(wanted, raw["result"]):
            problems.append(
                "duplicate_policy" if action == "duplicate" else "count_or_ack"
            )
    if problems:
        outcome["status"] = "failure"
    return outcome


def query_result(target, spec, raw, problems, approximate):
    """Check the traced request and response independently for each search mode."""
    action = spec.request["action"]
    for key in ("ids", "sdk_ids"):
        if not isinstance(raw[key], list) or not all(
            isinstance(i, str) for i in raw[key]
        ):
            raise ValueError("Invalid IDs")
    if not isinstance(raw["sdk_filters"], list) or not raw["sdk_filters"]:
        raise ValueError("Missing SDK call")
    if raw["sdk_completed"] is not True:
        raise ValueError("Incomplete SDK trace")
    if not trace.matches(target, spec.request, raw):
        problems.append("filter_translation")
    vector = action == "vector"
    calls = raw["parameters"]
    if not isinstance(calls, list) or len(calls) != len(raw["sdk_filters"]):
        raise ValueError("Missing SDK parameters")
    wanted = {"collection": raw["collection"]}
    if vector:
        explicit = target == "native/qdrant/docker" or (
            target == "langchain/qdrant/docker" and spec.case not in ("init", "replace")
        )
        if spec.request.get("policy") == "approximate":
            explicit = True
            if len(calls) != 1:
                problems.append("request_count")
        wanted.update(
            query=QUERY, limit=TOP_K, exact=not approximate if explicit else None
        )
    if any(not _strict_equal(call, wanted) for call in calls):
        problems.append("request_parameters")
    ids = raw["ids"]
    exact = not approximate
    vectors = spec.request["vectors"]
    row = {"ids": ids, "expected_ids": sorted(spec.matches), "operation": action}
    assess(row, vectors, exact)
    problems.extend(row.pop("violations"))
    row.pop("status")
    if Counter(ids) != Counter(raw["sdk_ids"]) or (vector and ids != raw["sdk_ids"]):
        problems.append("conversion")
        row["lost_in_conversion"] = dict(Counter(raw["sdk_ids"]) - Counter(ids))
        row["added_in_conversion"] = dict(Counter(ids) - Counter(raw["sdk_ids"]))
    if "ranking_or_count" in problems:
        row["actual_ranks"] = [vectors[i][0] if i in vectors else None for i in ids]
    if "top_k" in problems:
        row["returned_count"] = len(ids)
    if "duplicate_ids" in problems:
        row["duplicates"] = {k: count for k, count in Counter(ids).items() if count > 1}
    if not vector:
        row["ids"] = sorted(ids)
    else:
        values = raw["scores"]
        unscored = (
            exact
            and target.startswith("langchain/")
            and spec.case in ("init", "replace")
        )
        if not isinstance(values, list) or len(values) != len(ids):
            raise ValueError("Invalid score count")
        for doc, value in zip(ids, values):
            if unscored and value is None:
                continue
            if type(value) not in (float, int) or not math.isfinite(value):
                raise ValueError("Invalid score")
            if doc in vectors and not math.isclose(
                value, vectors[doc][0], abs_tol=1e-6
            ):
                problems.append("score")
                row.setdefault("incorrect_scores", []).append(
                    {"expected": vectors[doc][0], "actual": value}
                )
        if not exact:
            # Candidate selection is approximate. Scores still use the original
            # unquantized vectors, and the returned ranking must be descending.
            if any(a < b for a, b in pairwise(values)):
                problems.append("score_order")
                row["actual_scores"] = values
            top = sorted(spec.matches, key=lambda i: -vectors[i][0])[:TOP_K]
            row["expected_top_k"] = top
            row["recall_at_k"] = len(set(ids).intersection(top)) / len(top)
            row["shortfall"] = max(0, len(top) - len(ids))
    return row


class Evaluation:
    """Validate each reply immediately so later failures cannot erase completed work."""

    def __init__(self, target):
        self.target = target
        self.collections = set()
        self.results = {}

    def add(self, spec, raw):
        if spec.key in self.results:
            raise ValueError("Duplicate probe")
        if raw is not None:
            if raw["collection"] in self.collections:
                raise ValueError("Reused behavior collection")
            self.collections.add(raw["collection"])
        result = score(self.target, spec, raw)
        if spec.suite == "metamorphic" and spec.case != "original":
            base = self.results["metamorphic/original"]
            if "ids" not in base:
                result["status"] = "error"
                result["violations"].append("missing_original")
            elif "ids" in result and Counter(base["ids"]) != Counter(result["ids"]):
                result["original_ids"] = base["ids"]
                result["violations"].append("relation")
                result["status"] = "failure"
        self.results[spec.key] = result
        return result


def evaluate(target, plans, observations):
    if observations.keys() != {s.key for s in plans if not s.reason}:
        raise ValueError("Incomplete behavior observations")
    evaluation = Evaluation(target)
    for spec in plans:
        evaluation.add(spec, observations.get(spec.key))
    return evaluation.results


def comparable(outcome):
    """Do not turn arbitrary tie ordering or approximate recall into regressions."""
    result = deepcopy(outcome)
    if result.get("operation") == "vector":
        result.pop("recall_at_k", None)
        result.pop("shortfall", None)
        # Raw frames retain every hit. Compare the independently verified violations,
        # including outside IDs, incorrect scores and actual ranks, without incidental hits.
        result.pop("ids", None)
    return result
