"""Load and validate case files written in the neutral filter syntax."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from filter_diff.model import Case, CaseFile, DocSpec

COMPARISON_OPS = {"==", "!=", ">", ">=", "<", "<=", "in", "not in"}
LOGIC_OPS = {"AND", "OR", "NOT"}


class CaseFileError(ValueError):
    pass


def validate_filter(f: Any, where: str) -> None:
    if not isinstance(f, dict) or "op" not in f:
        raise CaseFileError(f"{where}: a filter must be a mapping with an 'op' key")
    op = f["op"]
    if op in LOGIC_OPS:
        conditions = f.get("conditions")
        if not isinstance(conditions, list):
            raise CaseFileError(f"{where}: '{op}' needs a 'conditions' list")
        for i, sub in enumerate(conditions):
            validate_filter(sub, f"{where}.conditions[{i}]")
    elif op in COMPARISON_OPS:
        if "field" not in f or "value" not in f:
            raise CaseFileError(f"{where}: '{op}' needs 'field' and 'value'")
    else:
        raise CaseFileError(f"{where}: unknown op {op!r}")


def load_case_file(path: str | Path) -> CaseFile:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    docs = [DocSpec(id=str(d["id"]), meta=d.get("meta") or {}) for d in raw["documents"]]
    if len({d.id for d in docs}) != len(docs):
        raise CaseFileError("document ids must be unique")

    cases = []
    for c in raw["cases"]:
        validate_filter(c["filter"], c["id"])
        cases.append(Case(id=c["id"], group=c.get("group", ""), filter=c["filter"], why=c.get("why", "")))
    if len({c.id for c in cases}) != len(cases):
        raise CaseFileError("case ids must be unique")
    return CaseFile(documents=docs, cases=cases)
