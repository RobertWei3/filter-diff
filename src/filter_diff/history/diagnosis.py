"""Locate observable deviations without inferring an upstream cause."""

from filter_diff.compat.evidence import decode, encode, read, require
from filter_diff.review.decisions import identity

from .archive import HERE, SCHEMA
from .engine import manifest

RULES = {
    "oracle": ("harness", "Recompute expected IDs from the synthetic input."),
    "write": ("write_rejection", "Check acknowledgements for each fixture ID."),
    "readback": ("storage_change", "Read every point independently and compare types."),
    "public_before": (
        "result_conversion",
        "Compare the independent read-back with the public preimage.",
    ),
    "configuration": ("configuration", "Hold data fixed and vary one setting."),
    "translation": (
        "translation",
        "Compare the neutral field and translated selector.",
    ),
    "request": (
        "request_mismatch",
        "Capture the actual selector, vector and search mode.",
    ),
    "server": (
        "backend_semantics",
        "Repeat the identical request against the same collection.",
    ),
    "sdk": (
        "sdk_difference",
        "Compare raw response IDs with decoded IDs on the same call.",
    ),
    "framework": (
        "result_conversion",
        "Compare completed SDK IDs and framework IDs before scoring.",
    ),
    "after_readback": (
        "storage_change",
        "Read the postimage after the mutation and compare field types.",
    ),
    "public_after": (
        "result_conversion",
        "Check public postimage conversion against independent storage.",
    ),
    "score": ("harness", "Rescore the captured hits with an independent oracle."),
    "ann": (
        "ann_variation",
        "Repeat on the same graph, then rebuild with exact controls.",
    ),
    "unknown": (
        "unknown",
        "Capture write, independent read-back and both sides of the query boundary.",
    ),
}


def locate(pairs, *, required=(), interrupted=False):
    """Each pair is (independent expectation, observation) at one boundary."""
    require(pairs.keys() <= RULES.keys() and "unknown" not in pairs)
    missing = [k for k in required if k not in pairs]
    bad = [
        k for k in RULES if k in pairs and encode(pairs[k][0]) != encode(pairs[k][1])
    ]
    first = bad[0] if bad else "unknown"
    category, action = RULES[first]
    dependencies = {"sdk": "server", "framework": "sdk", "server": "request"}
    if first in dependencies and dependencies[first] not in pairs:
        category = "unknown"
    return {
        "rule": "first-divergence/1",
        "first": first,
        "category": category,
        "secondary": bad[1:],
        "incomplete": bool(missing or interrupted),
        "missing": missing,
        "visible": list(pairs),
        "supporting": {k: pairs[k] for k in bad},
        "counterevidence": [k for k in pairs if k not in bad],
        "confidence": "low"
        if category == "unknown"
        else "medium"
        if missing or first == "ann"
        else "high",
        "next_action": action,
    }


def explain(row, storage):
    t, op, ds, case = identity(row)
    result = row["head"]
    trace = row["trace"] or {}
    pairs = {}
    returned = trace.get("ids", result.get("ids"))
    exact = result.get("exact_control", {})
    violations = set(result.get("violations", [])) | set(exact.get("violations", []))
    mapping = sorted({"field_mapping", "filter_translation"}.intersection(violations))
    evidence = [
        r["request_evidence"] for r in (result, exact) if "request_evidence" in r
    ]
    if mapping and (not evidence or any(not e["translated"] for e in evidence)):
        pairs["translation"] = ("preserve selector", mapping)
    if any(e["translated"] and not e["selector_matches"] for e in evidence):
        pairs["request"] = ("planned selector", evidence)
    request = sorted(violations & {"request_count", "request_parameters"})
    if request:
        pairs["request"] = ("planned parameters and count", evidence or request)
    for stage, boundary in (
        ("before", "readback"),
        ("after", "after_readback"),
        ("public_before", "public_before"),
        ("public_after", "public_after"),
    ):
        if stage + "_storage" in violations and result.get(stage):
            pairs[boundary] = ([], result[stage])
    if op == "storage" and (t, ds) in storage:
        pairs["readback"] = ({}, storage[t, ds])
    if (
        result.get("stage") == "framework_translation"
        and result.get("error_type")
        and trace.get("sdk_filters") == []
    ):
        pairs["translation"] = ("accepted", result["error_type"])
    elif (
        trace.get("sdk_completed") is True
        and isinstance(trace.get("sdk_ids"), list)
        and isinstance(returned, list)
    ):
        normalize = sorted if result.get("operation", op) == "scan" else list
        pairs["framework"] = (normalize(trace["sdk_ids"]), normalize(returned))
    if (
        row["changed"]
        and case.startswith("approximate")
        and result.get("status") == row["base"].get("status") == "pass"
    ):
        pairs["ann"] = (row["base"]["ids"], result["ids"])
    diagnosis = locate(pairs, interrupted=row["decision"] == "incomplete")
    if diagnosis["first"] == "framework" and trace.get("sdk_completed") is True:
        diagnosis.update(category="result_conversion", confidence="high")
    if op != "storage" and storage.get((t, ds)):
        diagnosis.update(
            related_storage=storage[t, ds],
            causation="Fixture change observed. Query impact unresolved.",
        )
    diagnosis["boundary"] = (
        "SDK return"
        if trace.get("sdk_completed") is True
        else "framework or fixture only"
    )
    diagnosis["observation"] = {
        k: result[k]
        for k in (
            "status",
            "exact_control",
            "request_evidence",
            "violations",
            "error_type",
            "stage",
            "ids",
            "expected_top_k",
            "missing_ids",
            "extra_ids",
        )
        if k in result
    }
    diagnosis["limits"] = ["No raw server response. Native is a control only."]
    if diagnosis["category"] == "unknown":
        diagnosis["limits"].append("Observed outcome does not isolate a layer.")
    return diagnosis


def controls():
    """Summarize independent configuration interventions, never historical traces."""
    name = "phase5-diagnostics.json"
    pin = manifest()[name]
    path = HERE / name
    if not path.exists():
        path = HERE.parents[2] / "docs/repro" / name
    probes = decode(read(path, pin))
    evidence = []
    for item in probes["weaviate"]:
        outcomes = {}
        for key, v in item["checks"].items():
            passed = encode(v["actual"]) == encode(v["expected"])
            require(v["passed"] is passed)
            outcomes[key] = passed
        evidence.append(
            {"utc": item["utc"], "schema": item["schema"], "outcomes": outcomes}
        )
    return {
        "kind": "independent archived probes",
        "sha256": pin,
        "weaviate": evidence,
        "chroma": probes["chroma"]["cases"],
        "empty_or": probes["empty_or"]["rows"],
    }


def related(row):
    backend = row["target"].split("/")[1]
    case = row["case"]
    if backend == "weaviate" and case in (
        "strong-comparison-less-than-with-iso-date",
        "strong-not-operator",
    ):
        return {
            "path": "#/controls/weaviate",
            "hypothesis": "configuration",
            "test": "Vary UTC date typing and word versus field tokenization separately.",
        }
    if backend == "chroma" and case.startswith("nested"):
        return {
            "path": "#/controls/chroma",
            "hypothesis": "translation",
            "test": "Contrast flat team and absent author.team with intact metadata.",
        }
    if backend == "qdrant" and case == "draft-or-empty":
        return {
            "path": "#/controls/empty_or",
            "hypothesis": "empty OR semantics",
            "test": "Compare an empty should clause with explicit empty membership.",
        }
    return None


def diagnose(data):
    storage = {
        (r["target"], r["dataset"]): r["head"]["changes"]
        for r in data["results"]
        if r["operation"] == "storage" and "changes" in r["head"]
    }
    rows = []
    for i, r in enumerate(data["results"]):
        if r["decision"] in ("unchanged", "inapplicable") and not (
            r["changed"] and r["case"].startswith("approximate")
        ):
            continue
        rows.append(
            dict(
                key=list(identity(r)),
                decision=r["decision"],
                evidence=f"#/results/{i}",
                related_probe=related(r),
                outputs=r["outputs"],
                confounders=data["confounders"],
                **explain(r, storage),
            )
        )
    return {
        "schema": SCHEMA,
        "baseline": data["baseline"],
        "candidate": data["candidate"],
        "exit_code": data["exit_code"],
        "diagnoses": rows,
        "controls": controls(),
    }


def describe_changes(data):
    """Attach reviewed source pointers and the validated controller replay."""
    from .archive import catalog

    units = catalog()
    storage = {
        (r["target"], r["dataset"]): r["head"]["changes"]
        for r in data["results"]
        if r["operation"] == "storage" and "changes" in r["head"]
    }
    for index, row in enumerate(data["results"]):
        if row["decision"] in ("unchanged", "inapplicable") and not row["changed"]:
            continue
        key = identity(row)
        diagnosis = explain(row, storage)
        row["detail"] = {
            "expected": units[key]["expected"] if key in units else "strict read-back",
            "pointer": f"#/results/{index}",
            "sources": [
                {
                    "archive": m["archive"],
                    "member": m["side"] + ".json",
                    "sha256": m["frame"],
                }
                for m in data["meta"]
            ],
            "replay": data["meta"][1]["replay_command"],
            **{
                k: diagnosis[k]
                for k in ("first", "category", "confidence", "limits", "next_action")
            },
        }
