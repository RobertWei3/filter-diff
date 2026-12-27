"""Core data types shared by loaders, adapters, the comparer and the reporters."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


@dataclass(frozen=True)
class DocSpec:
    """A test document: an id and its metadata, independent of any framework."""

    id: str
    meta: dict[str, Any]


@dataclass(frozen=True)
class Case:
    """One filter to run against every target."""

    id: str
    group: str
    filter: dict[str, Any]
    why: str = ""
    expected_ids: frozenset[str] | None = None


@dataclass(frozen=True)
class CaseFile:
    documents: list[DocSpec]
    cases: list[Case]


@dataclass
class Outcome:
    """What a single target did with a single case: returned ids, or raised."""

    ids: frozenset[str] | None = None
    error_type: str | None = None
    error_message: str | None = None
    explicit_error: bool = False  # the framework's own "I can't do that" error

    stage: str = "query"

    @property
    def ok(self) -> bool:
        return self.error_type is None


class Verdict(str, Enum):
    """How a target's outcome compares with the reference outcome.

    Ordered from harmless to most dangerous for the user.
    """

    SAME = "same"
    EXPLICIT_ERROR = "explicit_error"  # target refuses clearly; reference answered
    UNEXPECTED_ERROR = "unexpected_error"  # crash-like error (IndexError, TypeError...)
    ANSWERS_WHEN_REF_REFUSES = "answers_when_ref_refuses"  # reference refused, target returned results
    DIFFERENT = "different"  # both answered, but with different documents

    @property
    def symbol(self) -> str:
        return {
            Verdict.SAME: "✅",
            Verdict.EXPLICIT_ERROR: "⚠️",
            Verdict.UNEXPECTED_ERROR: "❓",
            Verdict.ANSWERS_WHEN_REF_REFUSES: "🔸",
            Verdict.DIFFERENT: "❌",
        }[self]

    @property
    def label(self) -> str:
        return {
            Verdict.SAME: "same as reference",
            Verdict.EXPLICIT_ERROR: "clear 'not supported' error",
            Verdict.UNEXPECTED_ERROR: "unexpected error",
            Verdict.ANSWERS_WHEN_REF_REFUSES: "reference refuses, target returns results",
            Verdict.DIFFERENT: "silently returns different documents",
        }[self]


@dataclass
class CaseResult:
    case: Case
    reference: Outcome
    targets: dict[str, Outcome] = field(default_factory=dict)
    verdicts: dict[str, Verdict] = field(default_factory=dict)
