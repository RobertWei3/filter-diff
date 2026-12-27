"""Render a RunResult as a Markdown compatibility report."""

from __future__ import annotations

import json
from collections import Counter

from filter_diff.model import Outcome, Verdict
from filter_diff.runner import RunResult


def filter_fields(f: dict) -> set[str]:
    """Top-level metadata keys a filter touches ("nested.k" -> "nested")."""
    if "conditions" in f:
        return set().union(*(filter_fields(c) for c in f["conditions"])) if f["conditions"] else set()
    return {f["field"].split(".")[0]}


def _ids(ids) -> str:
    return ", ".join(sorted(ids)) if ids else "(none)"


def _ref_cell(o: Outcome) -> str:
    return f"`{_ids(o.ids)}`" if o.ok else f"error `{o.error_type}`"


def _target_cell(ref: Outcome, o: Outcome, v: Verdict) -> str:
    if ref.stage == "setup":
        return "reference unavailable"
    if v is Verdict.SAME:
        return v.symbol
    if v is Verdict.DIFFERENT:
        extra = sorted(o.ids - ref.ids)
        missing = sorted(ref.ids - o.ids)
        parts = [f"+{','.join(extra)}" if extra else "", f"−{','.join(missing)}" if missing else ""]
        return f"{v.symbol} `{' '.join(p for p in parts if p)}`"
    if v is Verdict.ANSWERS_WHEN_REF_REFUSES:
        return f"{v.symbol} `{_ids(o.ids)}`"
    return f"{v.symbol} `{o.error_type}`"


def _outcome_line(o: Outcome) -> str:
    if o.ok:
        return f"returns `{_ids(o.ids)}`"
    kind = "explicit" if o.explicit_error else "unexpected"
    return f"raises `{o.error_type}` ({kind}): {o.error_message}"


def render_markdown(rr: RunResult) -> str:
    active = [t for t in rr.targets if not t.skipped_reason]
    out: list[str] = []
    out.append("# filter-diff report\n")
    out.append(
        f"Run at {rr.started_at}, Python {rr.python}. "
        f"Reference: **{rr.reference.title}** (`{rr.reference.key}`).\n"
    )

    out.append("## Versions\n")
    out.append("| target | packages |\n|---|---|")
    for t in [rr.reference, *rr.targets]:
        pkgs = ", ".join(f"{k} {v}" for k, v in t.versions.items())
        if t.source_revision:
            pkgs += f", source `{t.source_revision}`"
        if t.server_version:
            pkgs += f", server {t.server_version.replace('|', ' / ')}"
        out.append(f"| {t.title} ({t.mode}) | {pkgs} |")
    out.append("")

    skipped = [t for t in [rr.reference, *rr.targets] if t.skipped_reason]
    for t in rr.targets:
        if t.limitations:
            out.append(f"**{t.title} limitations** (all selected cases still run)\n")
            for feature, reason in t.limitations.items():
                out.append(f"- `{feature}` — {reason}")
            out.append("")
    if skipped:
        out.append("**Skipped targets:** " + "; ".join(f"{t.title} ({t.skipped_reason})" for t in skipped) + "\n")

    out.append("## Legend\n")
    for v in Verdict:
        out.append(f"- {v.symbol} {v.label}")
    out.append(
        "\nIn ❌ cells, `+x` means the target also returned document x, "
        "`−x` means it missed document x.\n"
    )

    out.append("## Summary\n")
    out.append("| target | " + " | ".join(v.symbol for v in Verdict) + " |")
    out.append("|---|" + "---|" * len(Verdict))
    for t in active:
        counts = Counter(r.verdicts[t.key] for r in rr.results)
        out.append(f"| {t.title} | " + " | ".join(str(counts.get(v, 0)) for v in Verdict) + " |")
    out.append("")

    out.append("## Matrix\n")
    out.append("| case | reference | " + " | ".join(t.title for t in active) + " |")
    out.append("|---|---|" + "---|" * len(active))
    for r in rr.results:
        cells = [_target_cell(r.reference, r.targets[t.key], r.verdicts[t.key]) for t in active]
        out.append(f"| `{r.case.id}` | {_ref_cell(r.reference)} | " + " | ".join(cells) + " |")
    out.append("")

    out.append("## Storage fidelity\n")
    out.append("Documents are written one by one and read back before any filter runs. "
               "A filter cannot match a value the store never kept.\n")
    any_change = False
    for t in active:
        if not (t.rejected or t.storage_changes):
            continue
        any_change = True
        out.append(f"**{t.title}**\n")
        for doc_id, err in t.rejected.items():
            out.append(f"- `{doc_id}`: rejected on write: {err}")
        for doc_id, changes in t.storage_changes.items():
            out.append(f"- `{doc_id}`: " + "; ".join(changes.values()))
        out.append("")
    if not any_change and not skipped:
        out.append("Every target stored every document unchanged.\n")

    out.append("## Details\n")
    for r in rr.results:
        bad = [t for t in active if r.verdicts[t.key] is not Verdict.SAME]
        if not bad:
            continue
        out.append(f"### `{r.case.id}` ({r.case.group})\n")
        if r.case.why:
            out.append(f"{r.case.why}\n")
        out.append(f"```json\n{json.dumps(r.case.filter, ensure_ascii=False)}\n```\n")
        out.append(f"- **Reference** {_outcome_line(r.reference)}")
        for t in bad:
            o = r.targets[t.key]
            line = f"- {r.verdicts[t.key].symbol} **{t.title}** {_outcome_line(o)}"
            if r.verdicts[t.key] is Verdict.DIFFERENT:
                fields = filter_fields(r.case.filter)
                touched = sorted(
                    d
                    for d in (o.ids ^ r.reference.ids)
                    if (fields | {"*"}) & set(t.storage_changes.get(d, {}))
                )
                if touched:
                    line += " — likely cause: the store changed the filtered field on write for " + ", ".join(
                        f"`{d}`" for d in touched
                    )
            out.append(line)
        out.append("")
    return "\n".join(out)
