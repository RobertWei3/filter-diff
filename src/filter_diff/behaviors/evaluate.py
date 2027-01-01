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
from filter_diff.compat.evidence import digest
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


def expected_point_id(target, doc):
    """Derive physical IDs from the trusted target name, independently of the adapter."""
    namespace = (
        HAYSTACK_NAMESPACE if target.startswith("haystack/") else uuid.NAMESPACE_URL
    )
    return str(uuid.uuid5(namespace, doc))


def snapshot(target, spec, points, after=False):
    framework = target.split("/")[0]
    expected, names = {}, {}
    for doc, meta in spec.request["docs"].items():
        names[expected_point_id(target, doc)] = doc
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


SDK_FIELDS = {"sdk_ids", "sdk_filters", "sdk_completed", "parameters"}
QUERY_FIELDS = SDK_FIELDS | {"ids"}
VECTOR_FIELDS = QUERY_FIELDS | {"scores"}


def evidence_stages(action, public, approximate):
    """In execution order, the fields produced by each completed stage."""
    stages = {"setup": (), "write": ()}
    if approximate:
        stages["index"] = ("indexed",)
    stages["read"] = ("before",)
    if public:
        stages["public_before"] = ("public_before",)
    stages["translation"] = ("condition",)
    if action == "vector":
        stages[action] = VECTOR_FIELDS
        if approximate:
            stages["exact_control"] = ("exact_control",)
    elif action != "read":
        stages[action] = QUERY_FIELDS if action == "scan" else ("result",)
        stages["after"] = ("after",)
        if public:
            stages["public_after"] = ("public_after",)
    return stages


def validate_fields(raw, stages, size):
    required = {"collection"}
    failed = None
    if "error_type" in raw:
        required.update(("error_type", "error_message", "stage"))
        failed = raw.get("stage")
        if (
            failed not in stages
            or not isinstance(raw.get("error_message"), str)
            or not isinstance(raw["error_type"], str)
            or not raw["error_type"].strip()
        ):
            raise ValueError("Malformed error")
        # The driver opens the request trace before entering the SDK call.
        if failed in ("scan", "vector", "exact_control"):
            partial = raw.get("exact_control") if failed == "exact_control" else raw
            if not isinstance(partial, dict) or not isinstance(
                partial.get("parameters"), list
            ):
                raise ValueError("Missing partial request trace")
            fields = SDK_FIELDS if partial["parameters"] else {"parameters"}
            if failed == "exact_control":
                required.add("exact_control")
                if partial.keys() != fields:
                    raise ValueError("Invalid partial exact control")
            else:
                required.update(fields)
    for stage, fields in stages.items():
        if stage == failed:
            break
        required.update(fields)
    if raw.keys() != required:
        raise ValueError(f"Invalid observation fields: {raw.keys() ^ required}")
    if "indexed" in required and not _strict_equal(raw["indexed"], size):
        raise ValueError("Missing index evidence")
    return failed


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
    public = action in ("read", "duplicate") and not target.startswith("native/")
    approximate = spec.request.get("policy") == "approximate"
    stages = evidence_stages(action, public, approximate)
    failed = validate_fields(raw, stages, len(spec.request["docs"]))
    for stage in ("before", "after"):
        if stage in raw:
            diff = list(snapshot(target, spec, raw[stage], stage == "after"))
            if diff:
                problems.append(stage + "_storage")
                outcome[stage] = diff
            if public and "public_" + stage in raw:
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
    if "ids" in raw:
        outcome.update(query_result(target, spec, raw, problems, approximate))
        if approximate and failed != "exact_control":
            control = raw["exact_control"]
            if not isinstance(control, dict) or control.keys() != VECTOR_FIELDS:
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
    elif "result" in raw:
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
    if failed:
        from filter_diff.review.decisions import unavailable

        if (
            "condition" in raw
            and "ids" not in raw
            and not trace.translated(target, spec.request, raw["condition"])
        ):
            problems.append("filter_translation")
            outcome["condition"] = raw["condition"]
        if failed in ("scan", "vector", "exact_control"):
            check_interrupted_query(target, spec, raw, outcome)
        # Unacknowledged writes can have taken effect without a verified postimage.
        incomplete = failed not in (
            "translation",
            "scan",
            "vector",
            "count",
        ) or unavailable(raw)
        outcome.update(
            status="error" if incomplete else "failure",
            stage=failed,
            error_type=raw["error_type"],
            error_message=raw["error_message"].replace(
                raw["collection"], "<collection>"
            ),
        )
        problems.append("exception")
    elif problems:
        outcome["status"] = "failure"
    return outcome


def request_parameters(target, spec, collection, approximate):
    wanted = {"collection": collection}
    if spec.request["action"] == "vector":
        explicit = (
            target == "native/qdrant/docker"
            or (
                target == "langchain/qdrant/docker"
                and spec.case not in ("init", "replace")
            )
            or spec.request.get("policy") == "approximate"
        )
        wanted.update(
            query=QUERY, limit=TOP_K, exact=not approximate if explicit else None
        )
    return wanted


def validate_sdk_trace(raw):
    calls = raw["parameters"]
    filters = raw["sdk_filters"]
    if not isinstance(filters, list) or not filters:
        raise ValueError("Missing SDK call")
    if not isinstance(calls, list) or len(calls) != len(filters):
        raise ValueError("Missing SDK parameters")
    if not isinstance(raw["sdk_ids"], list) or not all(
        isinstance(i, str) for i in raw["sdk_ids"]
    ):
        raise ValueError("Invalid SDK IDs")
    if type(raw["sdk_completed"]) is not bool:
        raise ValueError("Invalid SDK completion flag")


def check_interrupted_query(target, spec, raw, outcome):
    """Check returned pages without treating an interrupted scan as exhaustive."""
    exact_control = raw["stage"] == "exact_control"
    partial = raw["exact_control"] if exact_control else raw
    calls = partial["parameters"]
    problems = outcome["violations"]
    if not calls:
        return
    validate_sdk_trace(partial)
    approximate = spec.request.get("policy") == "approximate" and not exact_control
    wanted = request_parameters(target, spec, raw["collection"], approximate)
    if any(not _strict_equal(call, wanted) for call in calls):
        raise ValueError("Invalid partial request parameters")
    if not partial["sdk_completed"] and len(calls) == 1 and partial["sdk_ids"]:
        raise ValueError("Hits without a completed SDK call")
    details = outcome["partial_query"] = {
        "calls": len(calls),
        "sdk_completed": partial["sdk_completed"],
    }
    if spec.request.get("policy") == "approximate" and len(calls) != 1:
        problems.append("request_count")
    if not trace.sdk_matches(target, spec.request, partial["sdk_filters"]):
        if "filter_translation" not in problems:
            problems.append("filter_translation")
        details["sdk_filters"] = partial["sdk_filters"]
    ids = partial["sdk_ids"]
    if spec.request["action"] == "scan":
        details["sdk_ids"] = sorted(ids)
    extra = sorted(set(ids) - set(spec.matches))
    if extra:
        details["extra_ids"] = extra
        problems.append("wrong_ids")
    if len(ids) != len(set(ids)):
        details["duplicates"] = {k: v for k, v in Counter(ids).items() if v > 1}
        problems.append("duplicate_ids")
    if spec.request["action"] == "vector" and partial["sdk_completed"]:
        row = {"ids": ids, "expected_ids": sorted(spec.matches), "operation": "vector"}
        assess(row, spec.request["vectors"], not approximate)
        if row["violations"]:
            details["invalid_vector"] = row
            problems.append("sdk_result")


def query_result(target, spec, raw, problems, approximate):
    """Check the traced request and response independently for each search mode."""
    action = spec.request["action"]
    validate_sdk_trace(raw)
    if not isinstance(raw["ids"], list) or not all(
        isinstance(i, str) for i in raw["ids"]
    ):
        raise ValueError("Invalid IDs")
    if raw["sdk_completed"] is not True:
        raise ValueError("Incomplete SDK trace")
    translated = trace.translated(target, spec.request, raw["condition"])
    selector_matches = trace.sdk_matches(target, spec.request, raw["sdk_filters"])
    if not translated or not selector_matches:
        problems.append("filter_translation")
    vector = action == "vector"
    calls = raw["parameters"]
    wanted = request_parameters(target, spec, raw["collection"], approximate)
    if spec.request.get("policy") == "approximate" and len(calls) != 1:
        problems.append("request_count")
    if any(not _strict_equal(call, wanted) for call in calls):
        problems.append("request_parameters")
    ids = raw["ids"]
    exact = not approximate
    vectors = spec.request["vectors"]
    row = {"ids": ids, "expected_ids": sorted(spec.matches), "operation": action}
    if {"request_count", "request_parameters", "filter_translation"}.intersection(
        problems
    ):
        # Bind typed evidence without disclosing random resource names or raw requests.
        normalized = [
            {
                k: (v == raw["collection"] if k == "collection" else v)
                for k, v in call.items()
            }
            for call in calls
        ]
        row["request_evidence"] = {
            "translated": translated,
            "selector_matches": selector_matches,
            "condition": digest(raw["condition"]),
            "selectors": digest(raw["sdk_filters"]),
            "calls": len(calls),
            "parameters": digest(normalized),
            "mismatches": sorted(
                {
                    k
                    for call in calls
                    for k in wanted
                    if k not in call or not _strict_equal(call[k], wanted[k])
                }
            ),
        }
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
            if base["status"] == "error" or "ids" not in base:
                result["status"] = "error"
                result["violations"].append("missing_original")
            elif "ids" in result and Counter(base["ids"]) != Counter(result["ids"]):
                result["original_ids"] = base["ids"]
                result["violations"].append("relation")
                if result["status"] != "error":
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
