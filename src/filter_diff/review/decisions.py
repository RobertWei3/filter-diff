"""Validate coverage and compare observable outcomes using the trusted catalog."""

from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from datetime import date

import yaml

from filter_diff.behaviors import evaluate
from filter_diff.behaviors import plan as behaviors
from filter_diff.compare import _strict_equal
from filter_diff.portability import OPERATIONS, PAGE, QUERY, REGISTRY, TOP_K, assess
from filter_diff.review import mapped
from filter_diff.review.plan import ALL, MATRIX
from filter_diff.services import QDRANT, SERVICES

BLOCK = {"regression", "worsened", "changed_failure", "capability_lost"}
KEY = ("target", "operation", "dataset", "case")
INFRASTRUCTURE = {
    "ModuleNotFoundError",
    "ImportError",
    "OSError",
    "ConnectionError",
    "ConnectError",
    "ConnectionRefusedError",
    "ConnectionResetError",
    "ResponseHandlingException",
    "Timeout",
    "TimeoutError",
    "ReadTimeout",
    "ConnectTimeout",
    "ConnectionTimeout",
    "NetworkError",
    "RemoteProtocolError",
}


def identity(row):
    return tuple(row[name] for name in KEY)


def required(datasets, targets):
    return {
        (target, op, name, case.id): case
        for target in targets
        for op in (OPERATIONS if target in MATRIX else ("scan",))
        for name, dataset in datasets.items()
        for case in dataset.cases
    }


def legacy_rows(key, runs, datasets=None):
    for name, run in runs.items():
        info = run["targets"][0]
        if info["key"] != key.rsplit("/", 1)[0]:
            raise ValueError("Wrong store")
        checks = {c["case"]: c for c in run["checks"]}
        mapping = mapped.required(key, name)
        if mapping:
            dataset = datasets[name]
            combined, parts = mapped.combine(key, dataset, run["mapping_probes"])
            by_case = dict(zip((c.id for c in dataset.cases), combined["queries"], strict=True))
        missing = sorted(
            doc
            for side in (info, run["reference"])
            for doc, changes in side["storage_changes"].items()
            if "*" in changes
        )
        for result in run["results"]:
            case = result["case"]
            row = dict(result["targets"].get(info["key"], {}))
            if mapping:
                if any(row[k] != v for k, v in by_case[case["id"]].items()):
                    raise ValueError("Inconsistent partitioned scan")
                row["partitions"] = parts[case["id"]]
                row["mixed_write"] = "conflict" if run["mapping_probes"]["mixed"]["rejected"] else "accepted"
                if any(p.get("missing_ids") or p.get("extra_ids") for p in row["partitions"].values()):
                    row["violations"] = ["partition_ids"]
            check = checks.get(case["id"])
            if check and check["status"] == "error":
                row.update(status="error", error_message=check["message"])
            elif missing:
                row.update(status="error", error_message=f"Missing documents after write: {missing}")
            elif (
                info["skipped_reason"]
                or info["rejected"]
                or run["reference"]["skipped_reason"]
                or run["reference"]["rejected"]
            ):
                row.update(status="error", error_message=info["skipped_reason"] or "Fixture unavailable")
            elif info["capabilities"]["metadata_filter"] is False:
                row["status"] = "inapplicable"
            elif check:
                row["status"] = check["status"]
            elif case["expected_ids"] is not None:
                raise ValueError("Missing required check")
            else:
                row["status"] = "observed"
            yield (
                dict(
                    row,
                    target=key,
                    operation="scan",
                    dataset=name,
                    case=case["id"],
                    filter=case["filter"],
                    expected_ids=case["expected_ids"],
                ),
                info,
            )


def matrix_rows(data, config):
    if not _strict_equal((data["top_k"], data["query"], data["page_size"], data["distance"]), (TOP_K, QUERY, PAGE, "dot")):
        raise ValueError("Incompatible vector configuration")
    for row in data["results"]:
        name, key = row["dataset"], row["target"]
        dataset = data["datasets"][name]
        if dataset["case_sha256"] != config["cases"][name]:
            raise ValueError("Incompatible case revision")
        info = data["targets"][key]
        fixture = dataset["fixtures"][key]
        enabled = info["capabilities"][row["operation"]]
        if type(enabled) is not bool or (
            row["status"] != "error" and enabled == (row["status"] == "inapplicable")
        ):
            raise ValueError("Inconsistent capability and operation status")
        if row["status"] not in ("error", "inapplicable") and fixture["exact"] is not True:
            raise ValueError("Exact retrieval configuration changed")
        yield row, info


def unavailable(query):
    """Integrations can wrap transport failures in store-level exceptions."""
    if query["error_type"] in INFRASTRUCTURE:
        return True
    message = query.get("error_message") or ""
    return bool(
        re.search(
            r"deadline[_ ]exceeded|timed? ?out|connection (?:refused|reset|aborted|closed)|"
            r"failed to connect|unable to connect|statuscode\.unavailable|transport is closing|"
            r"network is unreachable|no route to host|connectionerror|connecterror|"
            r"connectiontimeout|socket closed|connectionfailure|temporarily unavailable",
            message,
            re.IGNORECASE,
        )
    )


def normalize(row, info, case, dataset):
    status = row["status"]
    if status not in {"pass", "failure", "observed", "error", "inapplicable"}:
        raise ValueError("Unknown outcome")
    expected = None if case.expected_ids is None else sorted(case.expected_ids)
    if row["expected_ids"] != expected or json.dumps(row["filter"], sort_keys=True) != json.dumps(
        case.filter, sort_keys=True
    ):
        raise ValueError("Incompatible expectations or filter")
    fields = (
        "status",
        "ids",
        "error_type",
        "error_message",
        "kind",
        "stage",
        "violations",
        "metadata_changes",
        "partitions",
        "mixed_write",
        "reason",
        "scores",
    )
    outcome = {k: row[k] for k in fields if row.get(k) is not None}
    outcome["expected_ids"] = expected
    if row["target"] == "haystack/weaviate/docker" and outcome.get("error_message"):
        # Preserve the raw probes while comparing stable query errors on both indexes.
        outcome = deepcopy(outcome)
        for part in (outcome, *outcome.get("partitions", {}).values()):
            if part.get("error_message"):
                part["error_message"] = re.sub(
                    r"\bfd[0-9a-f]{32}(?:_[A-Za-z0-9]+)?\b", "<index>", part["error_message"], flags=re.IGNORECASE
                )
    if status in ("error", "inapplicable"):
        return outcome
    if row["target"].endswith("/docker"):
        backend = row["target"].split("/")[1]
        service = QDRANT if backend == "qdrant" else SERVICES[backend]
        if info["image"] != service.image or not info["server_version"]:
            raise ValueError("Unverified server")
    if row.get("error_type"):
        outcome["status"] = "observed" if expected is None else "failure"
        if unavailable(row) or any(
            part["error_type"] and unavailable(part) for part in row.get("partitions", {}).values()
        ):
            outcome["status"] = "error"
        return outcome
    if not isinstance(row.get("ids"), list) or not all(isinstance(i, str) for i in row["ids"]):
        raise ValueError("Missing actual IDs")
    # Re-evaluate even a reported pass. A changed checker cannot waive a missing ID.
    checked = {"ids": row["ids"], "expected_ids": expected, "operation": row["operation"]}
    assess(checked, {doc.id: [i + 1] for i, doc in enumerate(dataset.documents)})
    for field in ("missing_ids", "extra_ids", "expected_top_k"):
        if field in checked:
            outcome[field] = checked[field]
    if checked["violations"] or outcome.get("violations") or status == "failure":
        outcome["status"] = "failure"
        outcome["violations"] = sorted(set(checked["violations"] + outcome.get("violations", [])))
    elif status != checked["status"]:
        raise ValueError("Inconsistent outcome")
    return outcome


def check_calls(operation, raw):
    """Only completed calls can certify coverage. Interrupted traces are scored separately."""
    if raw.get("sdk_completed") is True:
        count=1 if operation=="vector" else max(1,(len(raw["sdk_ids"])+PAGE-1)//PAGE)
        if len(raw["parameters"])!=count or len(raw["sdk_filters"])!=count:
            raise ValueError("Incomplete or repeated behavior calls")


def validate(data, config, datasets, sha):
    if data["identity"] != dict(config, sha=sha):
        raise ValueError("Stale baseline or incompatible configuration")
    cases = required(datasets, config["targets"])
    results = {}
    rows = []
    if "matrix" in data:
        rows.extend(matrix_rows(data["matrix"], config))
    for key, runs in data["legacy"].items():
        rows.extend(legacy_rows(key, runs, datasets))
    for row, info in rows:
        key = identity(row)
        if key in results or key not in cases:
            raise ValueError(f"Unexpected or duplicate cell: {key}")
        results[key] = normalize(row, info, cases[key], datasets[row["dataset"]])
    if results.keys() != cases.keys():
        raise ValueError(f"Missing cells: {len(cases.keys() - results.keys())}")
    # One independent storage decision per fixture. Keep successful read-backs
    # in the raw evidence without inflating historical query counts.
    for target in config["targets"]:
        for name in datasets:
            if target in MATRIX:
                fixture = data["matrix"]["datasets"][name]["fixtures"][target]
            else:
                fixture = data["legacy"][target][name]["targets"][0]
            changes = fixture["storage_changes"]
            if changes:
                results[target, "storage", name, "read-back"] = {"status": "failure", "changes": changes}
    if config.get("behaviors"):
        for target in MATRIX.intersection(config["targets"]):
            plans = list(behaviors.probes(target, behaviors.SUITES, 1, config["behaviors"]))
            outcomes = evaluate.evaluate(target, plans, data["behaviors"][target])
            for spec in plans:
                if not spec.reason and spec.request["action"] in ("scan","vector"):
                    raw=data["behaviors"][target][spec.key]
                    check_calls(spec.request["action"],raw)
                    if "exact_control" in raw:
                        check_calls("vector",raw["exact_control"])
                results[target, spec.suite, "behaviors", spec.case] = outcomes[spec.key]
    return results


def classify(before, after):
    old, new = before["status"], after["status"]
    if "error" in (old, new):
        return "incomplete"
    if before.get("mixed_write") == "accepted" and after.get("mixed_write") == "conflict":
        return "capability_lost"
    if before.get("mixed_write") == "conflict" and after.get("mixed_write") == "accepted" and new == "pass":
        return "review"
    if old != "inapplicable" and new == "inapplicable":
        return "capability_lost"
    if old == "inapplicable":
        return "inapplicable" if new == old else "review"
    if new == "failure":
        if old != new:
            return "regression"
        if before == after:
            return "pre_existing"

        def wrong_ids(outcome):
            # A failed scan can still have independently verified hits on its sibling index.
            parts = outcome["partitions"].values() if "partitions" in outcome else (outcome,)
            return sum(len(part.get(k) or []) for part in parts for k in ("missing_ids", "extra_ids"))

        if wrong_ids(after) > wrong_ids(before):
            return "worsened"
        return "changed_failure"
    if old == "failure":
        return "fixed" if new == "pass" else "review"
    return "unchanged" if before == after else "review"


def fingerprint(outcome):
    return hashlib.sha256(json.dumps(outcome, sort_keys=True).encode()).hexdigest()


def exceptions(raw):
    rules = {}
    entries = yaml.safe_load(raw)
    if not isinstance(entries, list):
        raise TypeError("Exceptions must be a list")
    for item in entries:
        key = identity(item)
        if (
            key in rules
            or key[0] not in ALL
            or key[1] not in OPERATIONS
            or not all(isinstance(item[k], str) and item[k].strip() for k in (*KEY, "owner", "reason"))
            or not re.fullmatch("[0-9a-f]{64}", item["fingerprint"])
        ):
            raise ValueError("Invalid or duplicate exception")
        item["review_by"] = date.fromisoformat(str(item["review_by"])).isoformat()
        rules[key] = item
    return rules


def compare(base, head, rules, today):
    for key in sorted(base.keys() | head.keys()):
        if key[1] == "storage":
            intact = {"status": "pass", "changes": {}}
            before, after = base.get(key, intact), head.get(key, intact)
        else:
            before, after = base[key], head[key]
        ann = {}
        if key[2] == "behaviors":
            for side, outcome in (("base", before), ("head", after)):
                if "recall_at_k" in outcome:
                    ann[side] = {k: outcome[k] for k in ("ids", "expected_top_k", "recall_at_k", "shortfall")}
            before, after = evaluate.comparable(before), evaluate.comparable(after)
        decision = classify(before, after)
        target, operation, _, _ = key
        optional = (
            target in MATRIX and operation == "scan" and REGISTRY[tuple(target.split("/"))].scan_unavailable
        )
        if key[2] == "behaviors":
            optional = before["status"] == "inapplicable" and after == before
        if before["status"] == "inapplicable" and not optional:
            decision = "incomplete"
        row = dict(zip(KEY, key), base=before, head=after, decision=decision)
        if ann:
            row["ann"] = ann
        if decision in BLOCK or decision == "pre_existing":
            row["fingerprint"] = fingerprint(after)
            rule = rules.get(key)
            if rule and rule["fingerprint"] == row["fingerprint"]:
                row["exception"] = rule
                if rule["review_by"] < today:
                    if decision == "pre_existing":
                        row["decision"] = "review"
                elif decision == "regression":
                    row["decision"] = "excepted"
        yield row
