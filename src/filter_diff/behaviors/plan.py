"""Controller-owned fixtures, operation contracts and capability selection."""

from dataclasses import dataclass
from math import sqrt
from random import Random

from filter_diff.behaviors.generate import expected, generate
from filter_diff.cases import CATALOG, load_case_file

SUITES = ("storage", "consistency", "retrieval", "generated", "metamorphic", "mutation")
DOCS = {
    "a": {"team": "red", "active": True, "details": {"id": 1}},
    "b": {"team": "red", "active": False, "details": {"id": 2}},
    "c": {"team": "blue", "active": True, "details": {"id": 3}},
    "d": {"team": "red", "active": True, "details": {"id": 4}},
    "e": {"team": "blue", "active": False, "details": {"id": 5}},
}
RICH = {
    "a": {
        "null": None,
        "flag": True,
        "integer": 1,
        "float": 1.0,
        "list": [1, False, None, 1.5],
        "nested": {"more": [{"name": "東京 café 🧪 e\u0301"}]},
    },
    "b": {"flag": False, "integer": 0, "empty": [], "nested": {"name": "中文"}},
}
TEAM = {"field": "team", "op": "==", "value": "red"}
ACTIVE = {"field": "active", "op": "==", "value": True}
BOTH = {"op": "AND", "conditions": [TEAM, ACTIVE]}
NONE = dict(TEAM, value="absent")
PATCH = {"reviewed": True}
REPLACEMENT = {"new": "replacement"}


@dataclass(frozen=True)
class Probe:
    suite: str
    case: str
    request: dict
    matches: str | list[str] = ""
    reason: str = ""

    @property
    def key(self):
        return f"{self.suite}/{self.case}"


def request(action, docs, expr=None, *, scores=None, **kwargs):
    return {
        "action": action,
        "docs": docs,
        "filter": expr,
        "vectors": {
            k: [float(scores[i] if scores else i + 1), 1.0, 0.0, 0.0]
            for i, k in enumerate(docs)
        },
        **kwargs,
    }


def spread_vectors(vectors):
    """Keep every query score but spread directions at nearly constant norm."""
    rng = Random(42)
    for vector in vectors.values():
        direction = [rng.uniform(-1, 1) for _ in range(3)]
        scale = sqrt(
            (len(vectors) ** 2 - vector[0] ** 2) / sum(x * x for x in direction)
        )
        # Integer coordinates round-trip exactly in float32.
        vector[1:] = [float(round(x * scale)) for x in direction]


def generated(seed, docs, expr, action):
    return Probe(
        "generated",
        f"seed-{seed}",
        request(action, docs, expr),
        sorted(expected(docs, expr)),
    )


def probes(target, suites, seed, count):
    framework, _, mode = target.split("/")
    lang = framework == "langchain"
    op = "vector" if lang else "scan"
    if "storage" in suites:
        yield Probe("storage", "round-trip", request("read", RICH))
        yield Probe(
            "storage", "duplicate", request("duplicate", RICH, replacement=REPLACEMENT)
        )
    if "consistency" in suites:
        for action in ("scan", "count", "update", "delete"):
            reason = "QdrantVectorStore has no filtered " + action if lang else ""
            for label, expr, ids in (("partial", BOTH, "ad"), ("none", NONE, "")):
                yield Probe(
                    "consistency",
                    f"{action}-{label}",
                    request(action, DOCS, expr, patch=PATCH),
                    ids,
                    reason,
                )
    if "retrieval" in suites:
        for label, initial, runtime, ids in [
            ("init", TEAM, None, "abd"),
            ("runtime", None, ACTIVE, "acd"),
            ("replace", TEAM, ACTIVE, "acd"),
            ("merge", TEAM, ACTIVE, "ad"),
            ("negative", None, NONE, ""),
            ("tie", None, TEAM, "abd"),
            ("approximate", None, ACTIVE, "acd"),
        ]:
            reason = ""
            if initial and framework == "native":
                reason = "SDK query_points has no retriever initialization policy"
            elif label == "merge" and lang:
                reason = "VectorStoreRetriever replaces the filter parameter"
            elif label == "approximate" and (
                framework == "haystack" or mode == "local"
            ):
                reason = "No server SearchParams on this path"
            scores = [2, 2, 4, 3, 5] if label == "tie" else None
            docs = DOCS
            if label == "approximate" and not reason:
                docs = {f"p{i}": {"active": i % 2 == 0} for i in range(2048)}
                ids = [f"p{i}" for i in range(0, 2048, 2)]
                control = request(
                    "vector", docs, runtime, initial=initial, policy=label
                )
                spread_vectors(control["vectors"])
                yield Probe("retrieval", "approximate-spread", control, ids)
            yield Probe(
                "retrieval",
                label,
                request(
                    "vector",
                    docs,
                    runtime,
                    initial=initial,
                    policy=label,
                    scores=scores,
                ),
                ids,
                reason,
            )
    if "generated" in suites:
        catalog = load_case_file(CATALOG / "generated.yaml")
        for case in catalog.cases:
            docs = {d.id: d.meta for d in catalog.documents}
            if case.expected_ids != expected(docs, case.filter):
                raise ValueError("Inconsistent promoted regression")
            yield Probe(
                "generated",
                case.id,
                request(op, docs, case.filter),
                sorted(case.expected_ids),
            )
        for value in range(seed, seed + count):
            yield generated(value, *generate(value), op)
    if "metamorphic" in suites:
        for label, docs, expr in [
            ("original", DOCS, BOTH),
            ("reordered", DOCS, dict(BOTH, conditions=[ACTIVE, TEAM])),
            ("repeated", DOCS, dict(BOTH, conditions=[TEAM, ACTIVE, TEAM])),
            ("irrelevant", dict(DOCS, extra={"team": "blue", "active": True}), BOTH),
        ]:
            yield Probe("metamorphic", label, request(op, docs, expr), "ad")
