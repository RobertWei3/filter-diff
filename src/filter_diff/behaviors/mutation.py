"""Exercise filter faults against the same assertions and a real unmodified control."""

from collections import Counter
from copy import deepcopy

from filter_diff.behaviors.plan import BOTH, DOCS, NONE, TEAM, Probe, request
from filter_diff.cases import CaseFileError, validate_filter

TESTS = {
    "positive": (TEAM, "abd"),
    "negative": (NONE, ""),
    "conjunction": (BOTH, "ad"),
    "negation": ({"op": "NOT", "conditions": [TEAM]}, "ce"),
}
MUTANTS = (
    "ignore-filter",
    "always-empty",
    "drop-not",
    "and-to-or",
    "reverse-and",
    "invalid-op",
)


def mutate(spec, fault):
    request = deepcopy(spec.request)
    expr = request["filter"]
    if fault == "ignore-filter":
        # Filtered mutations require a selector. Use a tautology over the fixed fixture.
        request["filter"] = dict(NONE, op="!=") if spec.suite == "consistency" else None
        request["initial"] = None
    elif fault == "coerce":
        request["docs"]["a"]["flag"] = 1
    elif fault == "order-sensitive" and spec.case == "reordered":
        request["filter"] = expr["conditions"][0]
    return request


def install(adapter, fault):
    """Install a fault on one private adapter, retaining its real SDK boundary."""
    if fault == "always-empty":
        name = "vector" if adapter.scan_unavailable else "scan"
        query = getattr(adapter, name)

        def empty(condition):
            query(condition)
            return []

        setattr(adapter, name, empty)
    else:
        translate = adapter.translate

        def broken(expr):
            if fault == "ignore-filter":
                return None
            altered = deepcopy(expr)
            if fault == "drop-not" and expr["op"] == "NOT":
                altered = expr["conditions"][0]
            elif fault == "and-to-or" and expr["op"] == "AND":
                altered["op"] = "OR"
            elif fault == "reverse-and" and expr["op"] == "AND":
                altered["conditions"].reverse()
            return translate(altered)

        adapter.translate = broken


def run(target, observe, weak=False):
    action = "vector" if target.startswith("langchain/") else "scan"
    tests = [
        Probe("mutation", name, request(action, DOCS, expr), ids)
        for name, (expr, ids) in TESTS.items()
        if not weak or name == "positive"
    ]
    controls = {test.case: observe(test, test.request) for test in tests}
    results = []
    for mutant in MUTANTS:
        evidence = {"mutant": mutant, "killed_by": [], "tests": {}}
        results.append(evidence)
        try:
            for test in tests:
                if mutant == "invalid-op":
                    validate_filter(dict(test.request["filter"], op="INVALID"), mutant)
                record = evidence["tests"][test.case] = observe(
                    test, dict(test.request, mutant=mutant)
                )
                if record["status"] == "failure":
                    evidence["killed_by"].append(test.case)
        except CaseFileError as exc:
            evidence.update(category="invalid", reason=str(exc))
            continue
        if any(r["status"] != "pass" for r in controls.values()) or any(
            r["status"] == "error"
            or "exception" in r["violations"]
            or any(p.endswith("_storage") for p in r["violations"])
            for r in evidence["tests"].values()
        ):
            evidence.update(
                category="incomplete", reason="Failed control or unusable experiment"
            )
        elif mutant == "reverse-and":
            if evidence["killed_by"]:
                evidence.update(
                    category="incomplete",
                    reason="Equivalent transformation changed a result",
                )
            else:
                evidence.update(
                    category="equivalent",
                    reason="AND is commutative on these present scalar fields",
                )
        else:
            evidence["category"] = "killed" if evidence["killed_by"] else "surviving"
    counts = Counter(r["category"] for r in results)
    denominator = counts["killed"] + counts["surviving"]
    status = (
        "error"
        if counts["incomplete"] or not denominator
        else "failure"
        if counts["surviving"]
        else "pass"
    )
    return {
        "status": status,
        "controls": controls,
        "mutants": results,
        "counts": {
            key: counts[key]
            for key in ("killed", "surviving", "invalid", "equivalent", "incomplete")
        },
        "denominator": denominator,
        "score": None if status == "error" else counts["killed"] / denominator,
    }
