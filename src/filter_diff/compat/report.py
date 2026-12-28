"""Deterministic offline export from the reviewed corpus. No SDK imports."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections import defaultdict
from copy import deepcopy
from pathlib import Path

from .evidence import (
    DATA,
    SCHEMA,
    STATES,
    decode,
    digest,
    encode,
    metrics,
    read,
    require,
    sha,
)
from .history import FULL, SDK
from .releases import series

ASSETS = Path(__file__).with_name("assets")
FIXES = {
    "faiss": "deepset-ai/haystack-core-integrations #4397 · 2c67c4d9e",
    "qdrant": "deepset-ai/haystack-core-integrations #4346 · 01d363fb8",
}
UNSAFE = re.compile(
    rb"(?i)(?:\.\.[/\\]|/users/|/home/|/private/|/tmp/|[a-z]:\\\\|://|javascript:|[\w.+-]+@[\w.-]+\.[a-z]+|error_message|bearer |api[_-]?key|password|secret|github_pat_|ghp_|sk-[a-z0-9]{12}|\x00)"
)


def load(root=DATA):
    # The controller owns this allowlist. A manifest supplied with an import has no authority.
    pinned = read(DATA / "manifest.json")
    manifest = decode(pinned)
    require(manifest and read(root / "manifest.json") == pinned, "Invalid manifest")
    result = []
    for name, pin in manifest.items():
        data = decode(read(root / name, pin))
        require(data["schema"] == SCHEMA)
        require(all(digest(v) == k for k, v in data["inputs"].items()), "Stale input")
        require(
            all(u["input"] in data["inputs"] for u in data["units"]), "Unknown input"
        )
        result.append(data)
    return result


def integration(target):
    framework, backend, mode = target.split("/")
    if framework == "haystack":
        return backend + "-haystack"
    if framework == "llamaindex":
        return "llama-index-vector-stores-" + backend
    if framework == "native":
        return "qdrant-client" if backend == "qdrant" else "chromadb"
    return {
        "langgraph": "langgraph-checkpoint-sqlite" if mode == "sqlite" else "langgraph",
        "adk": "google-adk",
        "google": "google-genai",
        "langchain": "langchain-qdrant",
    }[framework]


def describe(bundle, u):
    kind = bundle["kind"]
    target = u["target"]
    framework, backend, mode = target.split("/")
    package = integration(target)
    key = FULL + "/head" if kind == "history" else next(iter(u["executions"]))
    receipt = u["executions"][key]
    status = receipt["status"]
    require(status in STATES)
    versions = {}
    related = "No linked issue or fix"
    if (
        u["case"] == "nested-key"
        and backend == "faiss"
        or u["case"] == "in-empty-list"
        and framework == "haystack"
        and backend == "qdrant"
    ):
        related = FIXES[backend]
    if kind == "history":
        runs = bundle["runs"]
        for run in (FULL, SDK):
            for side in ("base", "head"):
                versions[run + "/" + side] = runs[run]["sides"][side]["targets"][target]
        replay = (
            "filter-diff review --base "
            + runs[FULL]["sides"]["base"]["source"]
            + " --head "
            + runs[FULL]["sides"]["head"]["source"]
            + " --scope full --behaviors 64 --out fresh-review"
        )
        head = runs[SDK]["sides"]["head"]["source"]
        replay = {
            FULL: replay,
            SDK: (
                "sed 's/^qdrant-client==1.20.0$/qdrant-client==1.21.0/' ci/review.txt > fresh-pins.txt\n"
                "python -m pip install --only-binary=:all: --target fresh-site -r fresh-pins.txt\n"
                f"filter-diff review --base {head} --head {head} --scope full --behaviors 64 --head-site fresh-site --out fresh-sdk"
            ),
        }
        require(all(e["status"] == status for e in u["executions"].values()))
    else:
        (meta,) = bundle["runs"].values()
        replay = f"filter-diff-compat capture {kind}"
        if kind == "release":
            replay += f" --axis {meta['axis']} --version {meta['version']}"
        replay += " --out fresh-capture"
        if kind == "file-search":
            replay = (
                "Separate trusted authorization required for file_search.trusted_run."
            )
        if status == "untested":
            replay = "No managed run. See the disabled File Search plan."
        else:
            selected = {
                k: v
                for k, v in meta.get("packages", {}).items()
                if k
                in (
                    package,
                    "langgraph-checkpoint" if framework == "langgraph" else None,
                    "langgraph" if framework == "langgraph" else None,
                    {
                        "haystack": "haystack-ai",
                        "llamaindex": "llama-index-core",
                        "langchain": "langchain-core",
                        "adk": "google-genai",
                    }.get(framework),
                    {"chroma": "chromadb", "qdrant": "qdrant-client"}.get(backend),
                )
            }
            server = meta["servers"].get(target, {})
            versions[key] = {
                "versions": selected,
                "server_version": server.get("version"),
                "image": server.get("image"),
            }
    labels = sorted(
        {p + " " + v for info in versions.values() for p, v in info["versions"].items()}
        | {
            "server " + info["server_version"]
            for info in versions.values()
            if info.get("server_version")
        }
    )
    primary = versions.get(key, {}).get("versions", {}).get(package, "unmeasured")
    return dict(
        u,
        framework=framework,
        integration=package,
        backend=backend,
        mode=mode,
        status=status,
        version=labels,
        primary=primary,
        replay=replay,
        related=related,
        environments=versions,
        kind=kind,
    )


def export(bundles):
    runs = {}
    inputs = {}
    rows = []
    groups = defaultdict(list)
    for b in bundles:
        require(not runs.keys() & b["runs"].keys(), "Repeated run")
        runs.update(b["runs"])
        inputs.update(b["inputs"])
        for u in b["units"]:
            row = describe(b, u)
            row["id"] = digest(
                [
                    row["target"],
                    row["suite"],
                    row["operation"],
                    row["dataset"],
                    row["case"],
                    sorted(b["runs"]),
                ]
            )[:20]
            rows.append(row)
            groups[
                row["target"],
                row["suite"],
                row["operation"],
                tuple(row["version"]),
                tuple(sorted(b["runs"])),
            ].append(row)
    require(len({r["id"] for r in rows}) == len(rows))
    summaries = []
    for (target, suite, op, versions, run_ids), units in sorted(groups.items()):
        stats = metrics([u["status"] for u in units], suite != "legacy-storage")
        summaries.append(
            dict(
                target=target,
                suite=suite,
                operation=op,
                versions=versions,
                runs=run_ids,
                **stats,
            )
        )
        for u in units:
            u["group"] = len(summaries) - 1
    rows.sort(
        key=lambda r: (
            r["kind"] == "history",
            r["kind"],
            r["target"],
            r["operation"],
            r["case"],
            r["primary"],
        )
    )
    return {
        "schema": SCHEMA,
        "units": rows,
        "runs": runs,
        "inputs": inputs,
        "summaries": summaries,
        "comparisons": series(bundles),
        "audits": [b["audit"] for b in bundles if "audit" in b],
    }


def html(data):
    template = read(ASSETS / "index.html")
    return template.replace(
        b"__EVIDENCE__",
        encode(data)
        .replace(b"<", b"\\u003c")
        .replace(b">", b"\\u003e")
        .replace(b"&", b"\\u0026"),
    )


def build(out, bundles, *, private_capture=False):
    # New local receipts can contain arbitrary SDK payloads. Limit data values
    # to the reviewed synthetic vocabulary before writing any attachment.
    from .capture import PUBLIC_ERRORS

    allowed = PUBLIC_ERRORS | {
        "adapter",
        "setup",
        "write",
        "read_back",
        "before_sdk",
        "result_conversion",
        "error",
        "failure",
        "invalid_sdk_value",
        "error_type",
        "stage",
        "translation",
        "query",
        "result",
        "framework_translation",
        "sdk",
        "refused",
        "infrastructure",
        "trace",
        "sdk_completed",
        "sdk_ids",
        "sdk_filters",
        "acknowledged",
        "points",
        "TimeoutError",
        "ValueError",
        "RuntimeError",
        "ConnectionError",
        "FilterError",
        "Unsupported",
        "TypeError",
        "OSError",
        "OtherError",
        "parameters",
        "calls",
        "framework_filter",
        "returned",
        "wrong",
        "count",
        "filter",
        "rank",
        "conversion",
        "duplicates",
        "score",
        "distance",
        "metadata",
        "sdk metadata",
        "request count",
    }

    def words(value):
        if isinstance(value, dict):
            for key, item in value.items():
                yield key
                yield from words(item)
        elif isinstance(value, list):
            for item in value:
                yield from words(item)
        elif isinstance(value, str):
            yield value
        elif type(value) in (int, float):
            yield encode(value)

    allowed.update(
        {
            "north",
            "south",
            "zircon731",
            "cobalt942",
            "store",
            "query",
            "title",
            "marker",
            "sources",
            "valid",
            "foreign",
            "unknown",
        }
    )
    for trusted in load():
        if trusted["kind"] != "history":
            for u in trusted["units"]:
                for receipt in u["executions"].values():
                    allowed.update(words(receipt["actual"]))
    # Only independently verified captures may yield a partial publication.
    # Keep failed contracts failed and withhold the whole affected observation.
    if private_capture:
        bundles = deepcopy(bundles)
    redacted = False
    for bundle in bundles:
        if bundle["kind"] == "history":
            continue
        for unit in bundle["units"]:
            for receipt in unit["executions"].values():
                if set(words(receipt["actual"])) <= allowed:
                    continue
                require(private_capture, "Unreviewed payload")
                redacted = True
                receipt.update(
                    actual=None, reason="Observation withheld for privacy review"
                )
                if receipt["status"] != "failed":
                    receipt["status"] = "incomplete"
    data = export(bundles)
    xml = ET.Element("testsuite", name="compatibility")
    lines = [
        "# Compatibility evidence",
        "",
        "[Browse locally](index.html) · [Inputs](inputs.json) · [Evidence](results.json)",
        "",
        "Historical rows count one decision per unit across four executions. Storage differences have no recoverable coverage denominator.",
        "",
        "| Target | Suite | Operation | Packages | Rows | "
        + " | ".join(STATES)
        + " | Pass rate | Coverage |",
        "|---|---|---|---|" + "---:|" * 9,
    ]
    for m in data["summaries"]:
        values = [
            m["target"],
            m["suite"],
            m["operation"],
            ", ".join(m["versions"]),
            str(m["total"]),
            *[str(m["counts"][k]) for k in STATES],
        ]
        for key in ("pass_rate", "coverage"):
            r = m[key]
            values.append(f"{r['n']}/{r['d']} ({r['percent']})" if r["d"] else "N/A")
        lines.append("| " + " | ".join(values) + " |")
    lines += ["", "## Individual results", ""]
    for u in data["units"]:
        status = u["status"]
        case = ET.SubElement(
            xml,
            "testcase",
            classname=u["target"] + "." + u["suite"] + "." + u["operation"],
            name=u["case"] + "." + u["id"],
        )
        if status != "passed":
            tag = {"failed": "failure", "incomplete": "error"}.get(status, "skipped")
            ET.SubElement(case, tag, message=status)
        lines.append(
            f"- [{u['target']} {u['operation']} {u['case']} {u['primary']}](index.html#{u['id']}) · {status}"
        )
    xml.set("tests", str(len(data["units"])))
    for tag, key in (
        ("failure", "failures"),
        ("error", "errors"),
        ("skipped", "skipped"),
    ):
        xml.set(key, str(len(xml.findall("*/" + tag))))
    files = {
        "index.html": html(data),
        "results.json": encode(data),
        "inputs.json": encode(data["inputs"]),
        "report.md": "\n".join(lines).encode(),
        "junit.xml": ET.tostring(xml, encoding="utf-8"),
    }
    for body in files.values():
        require(not UNSAFE.search(body), "Unsafe export")
    out.mkdir(parents=True, exist_ok=False)
    for name, body in files.items():
        (out / name).write_bytes(body)
    (out / "manifest.json").write_bytes(encode({k: sha(v) for k, v in files.items()}))
    return (
        2
        if redacted
        or any(r["status"] == "incomplete" for r in data["units"])
        or any(r.get("errors") for r in data["runs"].values())
        else 0
    )
