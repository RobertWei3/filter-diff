"""Normalize only the equality and non-empty logic grammar used by these probes."""

from filter_diff.adapters.haystack import to_haystack
from filter_diff.compare import _strict_equal
from filter_diff.portability import REGISTRY, sdk_operands


def group(op, terms):
    if op != "NOT" and len(terms) == 1:
        return terms[0]
    return op, sorted(terms, key=repr)


def neutral(expr, prefix):
    if "conditions" in expr:
        return group(expr["op"], [neutral(c, prefix) for c in expr["conditions"]])
    return prefix + expr["field"], "eq", expr["value"]


def sdk(expr):
    if not isinstance(expr, dict):
        return None
    if "key" in expr:
        if set(expr) not in ({"key", "match"}, {"key", "range"}):
            return None
        if "match" in expr and set(expr["match"]) != {"value"}:
            return None
        if "range" in expr and (
            set(expr["range"]) != {"gte", "lte"}
            or not all(type(v) in (int,float) for v in expr["range"].values())
        ):
            return None
        terms = list(sdk_operands([expr], ""))
        if len(terms) != 1:
            return None
        key, op, value = terms[0]
        if type(value) is float and value.is_integer():
            value = int(value)
        return key, op, value
    if len(expr) != 1:
        return None
    key, values = next(iter(expr.items()))
    op = {"must": "AND", "should": "OR", "must_not": "NOT"}.get(key)
    if op is None or not isinstance(values, list) or not values:
        return None
    return group(op, [sdk(v) for v in values])


def haystack(expr):
    if isinstance(expr, dict) and "conditions" in expr:
        return group(expr["operator"], [haystack(v) for v in expr["conditions"]])
    return expr


def translated(target, request, condition):
    prefix = REGISTRY[tuple(target.split("/"))].prefix
    runtime = request["filter"]
    if runtime is None:
        if condition is not None:
            return False
    elif prefix == "meta.":
        if not _strict_equal(haystack(to_haystack(runtime)), haystack(condition)):
            return False
    elif not _strict_equal(neutral(runtime, prefix), sdk(condition)):
        return False
    return True


def matches(target, request, raw):
    return translated(target, request, raw["condition"]) and sdk_matches(
        target, request, raw["sdk_filters"]
    )


def sdk_matches(target, request, filters):
    prefix = REGISTRY[tuple(target.split("/"))].prefix
    runtime, initial = request["filter"], request.get("initial")
    effective = runtime or initial
    if request.get("policy") == "merge":
        effective = {"op": "AND", "conditions": [initial, runtime]}
    expected = neutral(effective, prefix)
    return all(_strict_equal(expected, sdk(page)) for page in filters)
