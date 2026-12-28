# Compatibility evidence

## Offline use

Install the project in a clean environment. PyYAML is the only runtime dependency of the offline reader. All destinations must be new. The installed controller contains the reviewed manifests, synthetic inputs, receipts, HTML and dependency locks.

```bash
python -m pip install .
filter-diff-compat build --out report/compat
filter-diff-compat build --from src/filter_diff/compat/data --out report/copy
diff -qr report/compat report/copy
filter-diff-compat audit report/phase4 --out report/rechecked
```

Open `index.html` directly. Each URL fragment selects one unit. The local links expose inputs, result JSON, Markdown, JUnit and file digests. Build and audit exit 0 on successful reconstruction, 2 on invalid or unavailable evidence. Contract failures are represented as failures in the generated JUnit. A build is not a deployment or an approval gate.

The optional audit needs the read-only local Phase 4 archive layout including the final hardening checks and all three hosted directories. It rechecks run and artifact metadata, upload and download hashes, member sets and extracted copies. It reconstructs the legacy, portability, mutation and behavior outcomes, checks Markdown and JUnit, compares failure records and ANN controls and verifies the sanitized projection against the bundled history. The public corpus excludes raw logs, error prose, environment dumps and temporary resource names. No archive code or replay command is run. The controller's reviewed manifest is the trust anchor. A hash supplied by the same party as an unknown file cannot authenticate it. Only reviewed captures are distributed. New private captures require separate provenance and privacy review before admission.

## Local captures

Use CPython 3.14.8, a separate environment per lock, local Docker for vector and release runs, and a trusted checkout. Never inject a candidate into this process. Review workers retain the existing isolated protocol and 140 pins. The expanded registry is opt-in. No PR or schedule calls File Search. Example commands from the checkout follow.

```bash
export HAYSTACK_TELEMETRY_ENABLED=false ANONYMIZED_TELEMETRY=False LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false OMP_NUM_THREADS=1
for profile in ecosystem memory; do
  v="report/env-$profile"
  python3.14 -m venv "$v"
  "$v/bin/python" -m pip install --only-binary=:all: -r "src/filter_diff/compat/locks/$profile.txt"
  "$v/bin/python" -m pip install --no-deps .
  "$v/bin/python" -m pip check
  "$v/bin/filter-diff-compat" capture "$profile" --out "report/test-$profile"
done
```

For releases, start with `ci/review.txt`, replace exactly the selected package pin and run the same isolated install and dependency check. The following reproduces one historical observation. Repeat with the other values in the release table and a fresh destination. Known failing captures exit 1. Incomplete startup, missing packages or interrupted evidence cannot yield a successful capture.

```bash
axis=qdrant-haystack
version=14.0.0
v="report/env-$version"
python3.14 -m venv "$v"
sed "s/^${axis}==.*/${axis}==${version}/" ci/review.txt > "$v/pins.txt"
"$v/bin/python" -m pip install --only-binary=:all: -r "$v/pins.txt"
"$v/bin/python" -m pip install --no-deps .
"$v/bin/python" -m pip check
"$v/bin/filter-diff-compat" capture release --axis "$axis" --version "$version" --out "report/test-$version"
```

| Axis selected on 2026-12-28 from PyPI | Values in ascending order | Fixed counterpart |
|---|---|---|
| qdrant-haystack | 14.0.0, 14.0.1, 14.0.2, 15.0.0, 15.0.1 | qdrant-client 1.20.0 |
| qdrant-client | 1.20.0, 1.20.1, 1.21.0 | qdrant-haystack 15.0.1 |

The latest and previous available releases on each selected axis plus the intervening historical controls installed successfully. The shared endpoint runs once. Haystack stays at 3.6.0. The server is the digest-pinned Qdrant 1.20.0 in [services.py](../src/filter_diff/services.py). The release controller independently compares each read-back against all five documents and vectors. It checks the framework translation, every SDK filter page, collection ownership, IDs, vector request, limit and ordered dot-product scores. A driver pass flag alone cannot establish success. A comparison requires the same plan, executor, runtime, server, expectations, input and all remaining pins. Boundaries summarize observations in this sample. Unknown boundaries remain null. A source fix and its first observed distribution are distinct facts.

## Capabilities and observations

| Profile | Paths | Contract |
|---|---|---|
| ecosystem | Qdrant Local and Docker via Haystack, LangChain, Native and LlamaIndex | Strict read-back and filtered top two by dot product. LangChain lacks a complete scan. LlamaIndex 0.11.0 get_nodes takes one bounded scroll. |
| ecosystem | Chroma Local via Haystack, Native and LlamaIndex | Strict scalar read-back and filtered top two on the tiny L2 fixture. No general exact-index guarantee. |
| memory | LangGraph InMemoryStore and SqliteStore | Exact get and prefix search, adjacent namespaces, paging, SQLite reopen only |
| memory | ADK InMemoryMemoryService | Keyword recall after importing four scoped sessions and all reverse isolation queries |
| file-search | Google managed retrieval | Disabled, two planned stores, no hosted observations |
| release | Qdrant Local and Docker via Haystack | Empty membership and equality through scan and vector |

The vector oracle computes eligibility from the original synthetic metadata. The red query must return a then b while excluding x, the unfiltered winner. Blue must return x. Absent must return nothing. Chroma SDK distances are squared L2. The measured Haystack adapter returns 1/(1+d) and LlamaIndex returns exp(-d). The command records returned order, metadata, SDK filters, read-back and scores separately. The scalar fixture has distinct ranks. The Phase 4 tie case independently tests legal boundary alternatives. Raw network bytes and internal server planning are outside the observation boundary. SDK acknowledgements are bounded by the synchronous public API and independent inspection. A missing trace cannot establish a pass. Phase 4 retains its independent [ANN controls](PHASE4_ANN.md) including tied cutoffs, stress, spread and exact retrieval on each physical index.

API references include [Qdrant](https://developers.llamaindex.ai/python/framework-api-reference/storage/vector_store/qdrant/), [Chroma](https://developers.llamaindex.ai/python/framework-api-reference/storage/vector_store/chroma/), [Haystack](https://docs.haystack.deepset.ai/docs/next/chromaembeddingretriever), [LangGraph](https://reference.langchain.com/python/langgraph.store), [ADK](https://google.github.io/adk-docs/sessions/memory/) and [File Search](https://ai.google.dev/gemini-api/docs/file-search). Installed source and live probes determine the measured capabilities.

## Reading the evidence

The [reviewed manifest](../src/filter_diff/compat/data/manifest.json) pins each portable JSON file. The [archive pins](../src/filter_diff/compat/data/sources.json) refer to private source files. The full generated result has the following fields.

| Field | Meaning |
|---|---|
| units | The case identity, suite, input digest, independent expectation, versions, reproduction steps, issue association, executions and comparison decisions |
| inputs | Synthetic requests indexed by SHA-256 of canonical JSON |
| runs | Attempt, runtime and provenance. Historical measurements are nested by side. Local captures also bind plan, executing code, dependencies, servers and lifecycle errors. |
| summaries | Groups with all six counts, plan size where knowable, raw fractions and percentage display |
| comparisons | Ordered release observations, gaps, comparability and transition markers |
| audits | Rescored Phase 4 test, behavior and failure breakdowns |

For a local run, `source_base` identifies the checkout when available. The executor digest binds the installed Python sources involved in execution, including working-tree changes. A historical output digest covers the normalized private decision before field projection. A current output digest covers the scored observation. Different cases may have the same failure fingerprint. Use the full unit identity for joins. Historical input reconstruction uses the reviewed catalog and generator. Legacy framework calls with no SDK trace have a null trace. They establish a framework outcome only.

## Data and safety

`filter-diff/compat-1` separates plan units, input hashes, runs, observations and comparisons. Each capture retains a private plan, partial output and capture JSON. A target, operation, dataset and case identify the logical contract within a suite. A run and side bind source or executor, runtime, lock, configuration, input and output. A repeat gets a new ID. Historical execution keys are run/side. Historical comparison decisions count once. The six historical storage changes were emitted only on drift, so coverage there is N/A. Historical review statuses preserve the old verdict and its independent contract mapping. Known capability exclusions become unsupported. Disabled managed checks are untested. Missing required records are incomplete. Exploratory observations have no pass credit. Pass rate divides passes by passes plus failures. Coverage divides evaluated contracts by evaluated plus incomplete and untested. A zero denominator yields N/A. No combined pass rate is defined.

The [File Search protocol](../src/filter_diff/compat/file_search.py) is separate from all normal commands. It never reads ambient credentials. A future trusted caller must provide explicit authorization, a scoped test credential and a prepaid test grant. The gateway enforces request limits and validates the grant before constructing a client. No issuer or credential is configured. Offline doubles exercise upload, visibility cutoff, source checks, cross-store challenges, bounded deletion and residual checks. They cannot establish managed behavior or a billing guarantee.

## Importing a new run

The optional ledger belongs to the trusted controller. Keep it private and independent of any report supplier. Never use a ledger or a manifest delivered by an untrusted party. A pin authenticates nothing on its own. The following example uses the memory environment above. The same procedure works for release and ecosystem captures. The last command can run in the basic wheel environment.

```bash
report/env-memory/bin/filter-diff-compat capture memory --ledger report/controller --out report/memory-a
report/env-memory/bin/filter-diff-compat capture memory --ledger report/controller --out report/memory-b
filter-diff-compat build --ledger report/controller --capture report/memory-a --capture report/memory-b --out report/memory-check
```

With a ledger configured, each run that reaches finalization writes a separate controller receipt. A receipt records provenance even for failed and interrupted runs. The capture directory retains the request plan, partial SDK data and scored results. On import the current executor reconstructs the plan and decisions from the private partial observations, verifies both against the controller receipt, checks the pinned packages and compares like-for-like runs in argument order. Repeated imports are idempotent. A verified partial import retains completed observations, marks missing required work incomplete and writes a report with exit 2. Unverified or incompatible inputs exit 2 without a report. An unhandled process kill can leave only checkpoints. Capture exits 1 for completed contract failures, 2 for missing evidence and nonzero for interruption. Do not publish partial files or the ledger. The renderer rejects unreviewed response strings, keys and numbers. During a verified private import it withholds the affected observation, retains its original digest and returns 2. Decisive failures remain failed. Other withheld results are incomplete. The rest of the report remains readable. A reviewed corpus requires a matching manifest and file digests. Bundled historical evidence has a separate frozen importer and does not require access to private files.

## Fault and cleanup controls

Run these from the checkout after building the environments above.

```bash
report/env-ecosystem/bin/python scripts/verify_compat_live.py
python -m pytest -q tests/test_compat.py tests/test_compat_probes.py
python scripts/verify_compat_browser.py report/compat
docker ps -aq --filter label=filter-diff.owner
docker volume ls -q --filter label=filter-diff.owner
```

The browser check uses Playwright 1.61.0 with an installed Chrome in an offline context. The live verifier injects an incorrect field on all five new paths, then exercises exception, timeout and process interruption with owned collections. Browser tests use the full bundled corpus. They do not assume a private subset has the same number of rows.

The future `trusted_run` Python entry point requires both explicit authorization and a credential issuer binding a one-use test grant to a lease and the fixed endpoint. It verifies the issuer's prepaid hard cap before constructing an SDK client, limits queries, stores and upload bytes, and sets HTTP timeouts and retry settings. No issuer is provided. Supply fresh out and ledger directories for authorized capture. The result uses a separate file-search plan with synthetic source labels, marker checks and an execution ID. An ambiguous create without an acknowledged resource identifier is reported as unresolved. The cleanup loop never deletes by display name. Local unit tests use a fake issuer and transport. The pinned google-genai 3.12.0 type documentation marks GroundingChunkRetrievedContext.file_search_store as unsupported on the Gemini platform. Missing attribution leaves a source check incomplete. An explicit foreign source or a marker belonging to the other store fails it. The requested store alone cannot prove the origin of a hit. No live quota, pricing, model response or cleanup behavior has been verified.
