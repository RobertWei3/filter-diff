"""The adapter interface. One Target = one (framework, document store) pair."""

from __future__ import annotations

from abc import ABC, abstractmethod
from contextlib import nullcontext
from typing import Any, ClassVar

from filter_diff.model import DocSpec, Outcome


class Target(ABC):
    #: short key used on the command line, e.g. "haystack/qdrant"
    key: str
    #: human-readable column name, e.g. "Qdrant"
    title: str
    #: Python distributions whose versions should be printed in the report
    packages: tuple[str, ...] = ()

    mode = "embedded"
    limitations: ClassVar[dict[str, str]] = {}

    def session(self):
        """Share expensive resources across independent document sets."""
        return nullcontext()

    @abstractmethod
    def setup(self, docs: list[DocSpec]) -> dict[str, str]:
        """Create a fresh store and write the documents one by one.

        Returns {doc_id: error message} for documents the store rejected.
        """

    @abstractmethod
    def read_back(self) -> dict[str, dict[str, Any]]:
        """Return {doc_id: meta} exactly as the store gives it back."""

    @abstractmethod
    def translate(self, neutral_filter: dict[str, Any]) -> Any:
        """Turn a neutral filter into this framework's filter syntax."""

    @abstractmethod
    def query(self, native_filter: Any) -> list[str]:
        """Run a metadata-only filter and return matching document ids."""

    @abstractmethod
    def is_explicit_error(self, exc: BaseException) -> bool:
        """True if the exception is the framework's deliberate 'unsupported filter' error."""

    def teardown(self) -> None:
        pass

    def run(self, neutral_filter: dict[str, Any]) -> Outcome:
        stage = "translation"
        try:
            native = self.translate(neutral_filter)
            stage = "query"
            ids = list(self.query(native))
            if len(set(ids)) != len(ids):
                raise ValueError(f"Duplicate scan IDs: {ids}")
        except Exception as exc:  # noqa: BLE001 - we want to record every failure
            return Outcome(
                stage=stage,
                error_type=type(exc).__name__,
                error_message=str(exc).strip().splitlines()[0][:300] if str(exc).strip() else "",
                explicit_error=self.is_explicit_error(exc),
            )
        return Outcome(ids=frozenset(ids))
