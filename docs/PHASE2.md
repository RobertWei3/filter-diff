# Comparing Qdrant paths

Use the [catalog](CASE_INVENTORY.md) to ask two separate questions. Does a path meet a specific ID contract? Where do paths start to differ? A native query is useful evidence even when it violates the same expectation as a framework.

## Run

Use a fresh Python environment. The measured stack used Python 3.14.8. Use Python 3.11 or newer for the tested Haystack integration. The base package and individual client extras have separate dependency requirements.

```bash
python -m pip install -e '.[compare,dev]'
export HAYSTACK_TELEMETRY_ENABLED=false OMP_NUM_THREADS=1
filter-diff targets
filter-diff compare --backend qdrant --mode local --out report/local-comparison
filter-diff compare --backend qdrant --mode docker --out report/server-comparison
filter-diff compare --backend qdrant --case nested-key --check --out report/nested
filter-diff compare --framework haystack,native --operation scan --out report/scans
filter-diff run --targets langchain/qdrant --out report/langchain
```

Use `.[native]` for the SDK alone, `.[langchain]` for LangChain with its SDK dependency or `.[qdrant]` for Haystack. An existing `run --targets haystack/qdrant` continues to run the Phase 1 checks against InMemory. Use `compare`, a new comparison option such as `--mode local`, or a new client target to request Phase 2. Only comparison targets can be mixed in one comparison.

Defaults are the core catalog, local mode, both operations and all registered comparison frameworks. The options `--framework` and `--targets` take comma-separated lists. Use `--suite kit`, `--suite all` or `--cases file.yaml` to change the input. A case selection retains all documents and their original order. Use JSON-compatible YAML and quote dates. Only use synthetic data. Reports and replay files include full payloads.

## Reproduce the exit tests

Run both CLI invocations even when the first reports a violation. The measured versions return 1 for both. The verifier checks the evidence independently of the number of violations. It checks the current harness digest, the pinned server, package versions, deterministic point IDs, typed payloads and vectors against the catalog, and the SDK and framework results. The two runs must use the same environment and configuration. Only timestamps, collection names and replay paths may differ. Use the matching source checkout when verifying archived runs.

```bash
filter-diff compare --backend qdrant --mode all --suite all --check --out report/phase2/full
filter-diff compare --backend qdrant --mode all --suite all --check --out report/phase2/repeat
python scripts/verify_portability.py report/phase2/full report/phase2/repeat
python -m pytest -q
python -m pytest -q tests/live_qdrant.py
ruff check src tests scripts
```

Docker mode requires a local daemon. Each command starts one owned server from `qdrant/qdrant:v1.20.0@sha256:9bfc89f9914fc14876a88c05270685921a55b8877b254a98bcc1cc2f0a424cd2`. Docker chooses a random loopback port. The harness checks the binding, polls `/readyz` and reads the version from `/`. The container invocation has a 180-second timeout and readiness has a separate 120-second deadline. The client request timeout is 10 seconds. Each framework, dataset and mode gets a fresh collection. Embedded paths use private in-memory clients. No external connection string is accepted.

Clients close on scope exit. The command removes its container and anonymous volumes by a unique owner label, including on setup failure, SIGTERM or SIGINT. A daemon failure, host crash or SIGKILL can prevent cleanup. Inspect the owner label before any manual action. Give concurrent commands different output directories.

## Operations and semantics

| Path | Scan | Filtered vector retrieval | SDK field for `author.team` |
|---|---|---|---|
| Haystack | `filter_documents` | `QdrantEmbeddingRetriever.run` | `meta.author.team` |
| LangChain | Inapplicable | `QdrantVectorStore.similarity_search_with_score_by_vector` | `metadata.author.team` |
| Native | `scroll` | `query_points` | `author.team` |

All adapters take the same ordered metadata and logical IDs. Haystack uses its own deterministic point converter. The other paths use UUIDv5 and a reverse lookup. LangChain writes through `add_texts` with a local table of vectors. After acknowledged writes an independent SDK scroll reads every point, payload and vector with a 10-second visibility budget between attempts. Metadata comparisons preserve types. The diagnostic scroll supplies no scan answers. The LangChain API accepts a Qdrant filter and has no equivalent exhaustive scan.

Haystack receives its normal dictionary syntax. LangChain and Native share the explicit Qdrant mapping in [qdrant.py](../src/filter_diff/adapters/qdrant.py). Scalar equality uses MatchValue, float equality uses a closed range and null uses IsNull. Membership uses MatchAny. Negation wraps the positive condition in must_not. Numeric bounds use Range and ISO bounds use DatetimeRange. String equality remains literal. AND maps to must, OR to should and NOT negates the conjunction. Empty groups are submitted unchanged. Unsupported operand types in this mapping are recorded before submission. A mapping limit says nothing about other possible SDK expressions.

- **Scan** compares complete sorted IDs and flags duplicates. Both clients use pages of two. Haystack owns its pagination. Native follows every offset until null and detects repeated cursors.
- **Vector** uses dot product, query `[1, 0, 0, 0]` and document vector `[i + 1, 1, 0, 0]` for zero-based position `i`. K is two. Every hit must be in the full expected set when supplied. The exact checks compare the ordered top scores implied by the IDs, including the expected count. Tied documents are interchangeable. Local search is exhaustive. Server collections disable vector indexing with `indexing_threshold=0`. Native and LangChain additionally request exact search on the server. A future approximate adapter must declare `exact = False` to check membership and the upper bound without asserting recall or order.
- **Contracts** come from the 23 YAML expectations. They describe project requirements. An API may deliberately reject one of them. The remaining 21 filters have no independent expected ID set. Every successful query still checks for duplicates, unknown IDs, filter field drift and SDK-to-framework ID changes. Vector results must also respect K. Violations count as failures even on exploratory rows. A check run still requires at least one explicit YAML expectation. No path votes on another path's correctness. Neither a missing assertion nor an inapplicable operation counts as a pass.

## Read the evidence

Each comparison writes `report.md`, `results.json` and `junit.xml`. Use a new output directory per run. The report groups decisions by target, framework, mode, operation and case group. JUnit records observations and unavailable operations as skipped, with distinct messages. JSON retains their actual statuses and outcomes. Contract failures stay visible in all formats even in exploratory CLI mode.

1. Inspect `datasets[name].documents`, `vectors` and `fixtures[target].points`. Raw payloads, point IDs and stored vectors precede the query. Inspect `storage_changes` and any setup, write or read-back errors.
2. Find a result by target, case and operation. Compare `filter`, `framework_filter`, `sdk_filter` and `normalized_filter`. The last removes only the metadata prefix. `sdk_filters` retains every request, including earlier pages. `sdk_filter` shows the first one. `divergent_call` is the one-based index of a field binding or page filter mismatch. `calls` counts SDK requests. Filters are captured at the Python SDK boundary, before transport serialization.
3. Inspect `sdk_metadata`, `framework_metadata` and `metadata_changes` for type changes and dropped or added fields during conversion. Metadata differences are diagnostic and do not change an ID expectation. Compare `sdk_ids` with returned `ids`, `expected_ids`, `expected_top_k`, `missing_ids`, `extra_ids` and `outside_filter`. An empty list means zero matches. Null IDs mean there was no answer. Inspect `kind`, `stage`, `error_type` and `error_message` for failures.
4. Inspect `differences` against Native in the same mode and Docker against the same client's local run. If Native is absent or returns no answer, Haystack and LangChain results remain directly comparable on shared operations. `first_divergence` is an investigation hint. A local/server split may involve serialization, SDK or server behavior. It does not isolate those layers conclusively.
5. Use `replay` for an anomalous cell. Replay files use exclusive creation. A report destination that aliases the input is rejected. XML 1.0 forbidden characters are escaped in JUnit while JSON preserves the original data. The generated file in `repro/` contains one case with the original fixture so positions and ranks are preserved. Replay commands assume the same working directory and installed versions.

With `--check`, exit 0 means all applicable assertions passed, 1 means at least one failed and 2 means invalid input or incomplete execution. No applicable operation, missing dependencies and missing fixtures cannot produce a successful check. Incomplete takes precedence. Without `--check` a completed run returns 0 even when it records a failed contract.

See [measured results](PHASE2_RESULTS.md), [investigations](PHASE2_FINDINGS.md) and the [adapter guide](ADAPTER_GUIDE.md).
