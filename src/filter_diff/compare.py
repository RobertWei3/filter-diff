"""Compare a target's outcome with the reference outcome, and check storage fidelity."""

from __future__ import annotations

from typing import Any

from filter_diff.model import Outcome, Verdict

_MISSING = object()


def classify(reference: Outcome, target: Outcome) -> Verdict:
    if reference.ok and target.ok:
        return Verdict.SAME if reference.ids == target.ids else Verdict.DIFFERENT
    if reference.ok and not target.ok:
        return Verdict.EXPLICIT_ERROR if target.explicit_error else Verdict.UNEXPECTED_ERROR
    if not reference.ok and not target.ok:
        # Both refuse. Fine, as long as the target refuses on purpose.
        return Verdict.SAME if target.explicit_error else Verdict.UNEXPECTED_ERROR
    return Verdict.ANSWERS_WHEN_REF_REFUSES


def _strict_equal(a: Any, b: Any) -> bool:
    """Equality that also checks types, so 2 vs 2.0 and True vs 1 count as changes."""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_strict_equal(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(_strict_equal(x, y) for x, y in zip(a, b))
    return a == b


def _ordered(value):
    """Make diagnostics deterministic when a store reorders object keys."""
    if isinstance(value, dict):
        return {key: _ordered(value[key]) for key in sorted(value)}
    if isinstance(value, list):
        return [_ordered(item) for item in value]
    return value


def meta_changes(written: dict[str, Any], stored: dict[str, Any]) -> dict[str, str]:
    """Describe how a store changed a document's metadata on the way in: {key: description}."""
    changes = {}
    for key in sorted(set(written) | set(stored)):
        before = _ordered(written.get(key, _MISSING))
        after = _ordered(stored.get(key, _MISSING))
        if after is _MISSING:
            changes[key] = f"dropped `{key}` (was {before!r})"
        elif before is _MISSING:
            changes[key] = f"added `{key}` = {after!r}"
        elif not _strict_equal(before, after):
            changes[key] = f"`{key}`: {before!r} -> {after!r}"
    return changes
