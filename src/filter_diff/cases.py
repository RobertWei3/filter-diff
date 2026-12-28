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
    if not isinstance(op, str):
        raise CaseFileError(f"{where}: op must be a string")
    if op in LOGIC_OPS:
        conditions = f.get("conditions")
        if not isinstance(conditions, list):
            raise CaseFileError(f"{where}: '{op}' needs a 'conditions' list")
        for i, sub in enumerate(conditions):
            validate_filter(sub, f"{where}.conditions[{i}]")
    elif op in COMPARISON_OPS:
        if "conditions" in f or not isinstance(f.get("field"), str) or not f["field"] or "value" not in f:
            raise CaseFileError(f"{where}: '{op}' needs 'field' and 'value'")
    else:
        raise CaseFileError(f"{where}: unknown op {op!r}")


def load_case_file(path: str | Path) -> CaseFile:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or any(not isinstance(raw.get(k), list) for k in ("documents", "cases")):
        raise CaseFileError("documents and cases must be lists")
    docs = []
    for d in raw["documents"]:
        if not isinstance(d, dict) or not isinstance(d.get("id"), (str, int)) or not str(d["id"]):
            raise CaseFileError("each document needs an ID")
        if d.get("meta") is not None and not isinstance(d["meta"], dict):
            raise CaseFileError(f"{d['id']}: meta must be a mapping")
        docs.append(DocSpec(id=str(d["id"]), meta=d.get("meta") or {}))
    doc_ids = {d.id for d in docs}
    if len(doc_ids) != len(docs):
        raise CaseFileError("document ids must be unique")

    cases = []
    for c in raw["cases"]:
        if not isinstance(c, dict) or not isinstance(c.get("id"), str) or not c["id"]:
            raise CaseFileError("each case needs a nonempty string ID")
        validate_filter(c.get("filter"), c["id"])
        expected = None
        if "expected_ids" in c:
            ids = c["expected_ids"]
            if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
                raise CaseFileError(f"{c['id']}: expected_ids must be a list of strings")
            expected = frozenset(ids)
            if len(expected) != len(ids) or not expected <= doc_ids:
                raise CaseFileError(f"{c['id']}: expected_ids must be unique and refer to known documents")
        cases.append(
            Case(
                id=c["id"],
                group=c.get("group", Path(path).stem),
                filter=c["filter"],
                why=c.get("why", ""),
                expected_ids=expected,
            )
        )
    if len({c.id for c in cases}) != len(cases):
        raise CaseFileError("case ids must be unique")
    return CaseFile(documents=docs, cases=cases)


CATALOG = Path(__file__).with_name("catalog")
if not CATALOG.is_dir():
    CATALOG = Path(__file__).resolve().parents[2] / "cases"

KIT = ("nested", "odd", "filterable")
SUITES = {"core": ("core",), "kit": KIT, "all": ("core", *KIT), "generated": ("generated",)}


def load_suite(suite: str, custom: Path | None = None, case_id: str | None = None) -> dict[str, CaseFile]:
    paths = [custom] if custom else [CATALOG / f"{name}.yaml" for name in SUITES[suite]]
    datasets = {}
    seen = set()
    for path in paths:
        data = load_case_file(path)
        for case in data.cases:
            if case.id in seen:
                raise CaseFileError(f"duplicate case ID across datasets: {case.id}")
            seen.add(case.id)
        selected = [c for c in data.cases if case_id is None or case_id == c.id]
        if selected:
            datasets[path.stem] = CaseFile(data.documents, selected)
    if not datasets:
        raise CaseFileError(f"no cases selected (case={case_id!r})")
    return datasets
