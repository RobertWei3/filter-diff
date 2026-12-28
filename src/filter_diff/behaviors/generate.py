"""A deliberately small total grammar over homogeneous, present scalar fields."""

from itertools import combinations
from random import Random

FIELDS = {"team": ("red", "blue", "绿"), "level": (0, 1, 2), "active": (True, False)}


def generate(seed):
    rng = Random(seed)
    docs = {
        f"d{i}": {key: rng.choice(values) for key, values in FIELDS.items()}
        for i in range(rng.randint(3, 6))
    }

    def tree(depth):
        if depth and rng.random() < 0.7:
            op = rng.choice(("AND", "OR", "NOT"))
            return {
                "op": op,
                "conditions": [tree(depth - 1) for _ in range(1 if op == "NOT" else 2)],
            }
        field = rng.choice(list(FIELDS))
        return {"field": field, "op": "==", "value": rng.choice(FIELDS[field])}

    return docs, tree(2)


def expected(docs, expr):
    """Compute the oracle solely from inputs. Never consume store results."""
    if "conditions" not in expr:
        return {
            key for key, meta in docs.items() if meta[expr["field"]] == expr["value"]
        }
    parts = [expected(docs, sub) for sub in expr["conditions"]]
    if expr["op"] == "NOT":
        return docs.keys() - parts[0]
    if expr["op"] == "AND":
        return set.intersection(*parts)
    return set.union(*parts)


def subtrees(expr):
    """All smaller trees reachable by replacing internal nodes with their children."""
    yield expr
    if "conditions" in expr:
        from itertools import product

        branches = [list(subtrees(child)) for child in expr["conditions"]]
        for branch in branches:
            yield from branch
        for group in product(*branches):
            if list(group) != expr["conditions"]:
                yield dict(expr, conditions=list(group))


def size(expr):
    return 1 + sum(map(size, expr.get("conditions", [])))


def fields(expr):
    if "field" in expr:
        return {expr["field"]}
    return set().union(*map(fields, expr["conditions"]))


def candidates(docs, expr):
    """Order by expression size, document count and retained fields."""
    from itertools import groupby

    for _, trees in groupby(sorted(subtrees(expr), key=size), key=size):
        unique = {repr(tree): tree for tree in trees}
        for count in range(1, len(docs) + 1):
            for tree in unique.values():
                required = fields(tree)
                for keys in combinations(docs, count):
                    whole = {k: docs[k] for k in keys}
                    trimmed = {
                        i: {k: v for k, v in docs[i].items() if k in required}
                        for i in keys
                    }
                    yield trimmed, tree
                    if whole != trimmed:
                        yield whole, tree


def same_failure(first, second):
    return all(
        first.get(k) == second.get(k)
        for k in ("status", "violations", "stage", "error_type")
    )


def reduce_case(docs, expr, reproduce, budget=96):
    """Bound work and explicitly mark any result without a minimality proof."""
    for index, (sample, tree) in enumerate(candidates(docs, expr)):
        if index == budget:
            return docs, expr, budget, False
        if reproduce(sample, tree):
            return sample, tree, index + 1, True
    raise ValueError("Failure did not reproduce on its original input")
