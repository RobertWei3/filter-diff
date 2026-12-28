"""Select operations from a Git diff without checking out either tree."""

from __future__ import annotations

import io
import re
import subprocess
import zipfile
from pathlib import Path

from filter_diff.adapters.haystack import TARGETS
from filter_diff.portability import REGISTRY

MATRIX = {"/".join(k) for k in REGISTRY}
LEGACY = {
    f"{key}/{'local' if cls.mode == 'embedded' else cls.mode}"
    for key, cls in TARGETS.items()
    if key != "haystack/qdrant"
}
ALL = MATRIX | LEGACY
STORES = {k.split("/")[1] for k in ALL}
SMOKE = "native/qdrant/local"
POLICY = ".filter-diff/exceptions.yaml"


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], stderr=subprocess.PIPE, timeout=60)


def resolve(repo, ref):
    return git(repo, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip()


def changed(repo, base, head):
    raw = git(repo, "diff", "--no-ext-diff", "--no-renames", "--name-only", "-z", base, head, "--")
    return [p.decode() for p in raw.split(b"\0") if p]


def plan(paths, scope):
    targets, reasons, review = set(), set(), set()
    for path in paths:
        name = Path(path).name
        if (
            (path.startswith("docs/") or "/" not in path)
            and path.endswith((".md", ".rst"))
            and not name.startswith("requirements")
        ):
            continue
        if (
            path.startswith(
                ("cases/", "tests/", ".github/", ".filter-diff/", "scripts/", "src/filter_diff/review/", "src/filter_diff/behaviors/")
            )
            or "/tests/" in path
            or name
            in {"cases.py", "checks.py", "compare.py", "portability.py", "runner.py", "model.py", "pytest.py"}
        ):
            review.add("Expectations, coverage or review rules changed")
        if (
            name in {"pyproject.toml", "setup.py", "setup.cfg", "Pipfile"}
            or name.endswith(".lock")
            or name.startswith("requirements")
            or path.startswith("ci/")
        ):
            review.add("Dependency inputs changed; verify the proposed pins separately")
        match = re.match(r"integrations/([^/]+)/", path)
        if match and match[1] in STORES:
            targets.update(k for k in ALL if k.startswith(f"haystack/{match[1]}/"))
            reasons.add("Haystack integration: " + match[1])
        elif path.startswith("libs/partners/qdrant/"):
            targets.update(k for k in MATRIX if k.startswith("langchain/"))
            reasons.add("LangChain Qdrant integration")
        elif path.startswith("qdrant_client/") or path == "src/filter_diff/adapters/qdrant.py":
            targets.update(MATRIX)
            reasons.add("Shared Qdrant path")
        else:
            targets.update(ALL)
            reasons.add("Shared or unknown impact; selected the full matrix")
    if scope == "full":
        targets.update(ALL)
        reasons.add("Explicit full sweep")
    if targets and not any(k.endswith("/local") for k in targets):
        targets.add(SMOKE)
        reasons.add("Added local smoke coverage")
    if scope == "local" and targets:
        targets = {k for k in targets if k.endswith("/local")}
        reasons.add("Local preview only")
    if not targets:
        reasons.add("Documentation only" if paths else "No changed files")
    return {"targets": sorted(targets), "reasons": sorted(reasons), "review": sorted(review)}


def sources(repo, base, head, targets):
    """Use the union of both trees. Removing a package must never load a wheel instead."""
    roots = {
        "src/filter_diff": (
            "src",
            [
                "filter_diff",
                "filter_diff.adapters.haystack",
                "filter_diff.adapters.qdrant",
                "filter_diff.portability",
            ],
        )
    }
    for target in targets:
        framework, store, _ = target.split("/")
        if store == "qdrant":
            roots["qdrant_client"] = (".", ["qdrant_client"])
        if framework == "haystack":
            root = f"integrations/{store}/src"
            modules = [f"haystack_integrations.document_stores.{store}"]
            if store == "qdrant":
                modules.append("haystack_integrations.components.retrievers.qdrant")
            roots[root] = (root, modules)
        if framework == "langchain":
            roots["libs/partners/qdrant/langchain_qdrant"] = ("libs/partners/qdrant", ["langchain_qdrant"])
    found = set()
    for sha in (base, head):
        found.update(git(repo, "ls-tree", "-d", "--name-only", sha, "--", *roots).decode().splitlines())
    if not found:
        raise ValueError("No supported source tree for the selected targets")
    return {name: roots[name] for name in sorted(found)}


def export(repo, sha, roots, destination):
    archive = git(repo, "archive", "--format=zip", sha, "--", *roots)
    with zipfile.ZipFile(io.BytesIO(archive)) as files:
        for item in files.infolist():
            if item.is_dir():
                continue
            path = destination / item.filename
            if not path.resolve().is_relative_to(destination.resolve()) or item.external_attr >> 28 == 10:
                raise ValueError("Unsafe source entry")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(files.read(item))
