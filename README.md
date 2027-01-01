# filter-diff

Compare metadata filters across Haystack stores with `filter-diff run`. Add `--check` to enforce explicit expected IDs and write JUnit results alongside Markdown and JSON. See the [roadmap and historical replay instructions](ROADMAP.md).

Run `filter-diff run --suite all --check --targets haystack/faiss` for the original catalog and all 20 migrated kit tests. The default target selection stays local. See the [setup and pytest guide](docs/PHASE1.md), [case inventory](docs/CASE_INVENTORY.md) and [seven-store results](docs/PHASE1_RESULTS.md).

## Explore compatibility offline

Install the wheel or run `python -m pip install .`. Run `filter-diff-compat build --out report/compat` in a fresh directory and open `index.html`. The bundled, reviewed corpus includes the final Phase 4 matrices, LlamaIndex and Chroma controls, local memory experiments and release comparisons. A successful build validates the evidence. Individual contracts can still fail. See the [Phase 5 guide](docs/PHASE5.md) and [measured results](docs/PHASE5_RESULTS.md). No integration SDK, external store or credential is needed to browse it.

## Check storage, mutations and retrieval

Run the [six behavior suites](docs/PHASE4.md) against trusted installed Qdrant clients. The local command uses private in-memory stores. Add `--mode all` for disposable servers and indexed retrieval.

```bash
python -m pip install -e ".[compare,dev]"
export HAYSTACK_TELEMETRY_ENABLED=false LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false
filter-diff behaviors --seed 1 --count 4
filter-diff behaviors --suite generated --framework native --seed 1 --count 1 --fault ignore-filter
```

The second command deliberately fails with exit 1 and writes a reduced YAML example. Use `filter-diff review --base HEAD^ --head HEAD --behaviors 4` for trusted comparisons of committed code. See the [measured controls, mutation score and limitations](docs/PHASE4_RESULTS.md).

## Review a pull request

Install from a trusted checkout in a disposable Python 3.14 environment. Reviews require a local Linux Docker engine even for embedded targets. The trusted CLI builds the pinned worker image on first use. Run untrusted reviews on disposable runners.

```bash
python -m pip install -r ci/review.txt
python -m pip install --no-deps .
filter-diff review --base HEAD^ --head HEAD --scope local
python scripts/verify_review.py --out report/review-proof
```

Omit `--scope local` to include affected Docker targets. The CLI distinguishes unchanged failures and fixes (0), regressions (1), incomplete evidence (2) and manual review (3). The [review guide](docs/PHASE3.md) covers source verification, approved exceptions, reruns and the three Actions workflows. CI tests the installed wheel on pushes and PRs. Regression Review compares affected targets on PRs. Run Full Compatibility Matrix manually or on its schedule to check all targets. See [measured results](docs/PHASE3_RESULTS.md) for the six test PRs.

## Compare Qdrant clients

Run one catalog through Haystack, LangChain and the native Python SDK. The comparison measures a complete metadata scan separately from filtered top-2 vector retrieval. LangChain has no matching scan API. Every path uses synthetic data, fixed vectors and its own collections.

```bash
python -m pip install -e ".[compare,dev]"
export HAYSTACK_TELEMETRY_ENABLED=false
filter-diff targets
filter-diff compare --backend qdrant --mode local --case nested-key --check
filter-diff run --targets langchain/qdrant --out report/langchain
filter-diff compare --backend qdrant --mode all --suite all --check --out report/phase2/full
```

The last command requires local Docker. On the [measured versions](docs/PHASE2_RESULTS.md) it exits 1 with 212 passes and 18 contract failures. The reports distinguish refusals from silently incorrect IDs. No external embedding service or database credentials are needed.

See the [comparison guide](docs/PHASE2.md), [adapter guide](docs/ADAPTER_GUIDE.md) and [investigation notes](docs/PHASE2_FINDINGS.md). Existing Haystack-only `run` commands keep the Phase 1 reference and report format.

## Historical investigation — FAISSDocumentStore ignores nested metadata in filters

| | |
|---|---|
| **Status** | Fix verified at [2c67c4d9e](https://github.com/deepset-ai/haystack-core-integrations/pull/4397) |
| **Upstream issue** | [deepset-ai/haystack-core-integrations#4378](https://github.com/deepset-ai/haystack-core-integrations/issues/4378) |
| **Component** | `faiss-haystack` (`FAISSDocumentStore`, `FAISSEmbeddingRetriever`) |
| **Affected versions** | `faiss-haystack` 3.1.1 and `main` as of [`52ed2a7`](https://github.com/deepset-ai/haystack-core-integrations/commit/52ed2a7ec9af706f09cbcd0fd0d07aeb5c686724) (2026-12-01) |
| **Severity** | High: wrong results with no error; `delete_by_filter` can delete every document |
| **Found by** | filter-diff case `nested-key` (`cases/core.yaml`) |

## TL;DR

`FAISSDocumentStore` reads a filter field such as `meta.author.team` as one flat key,
`meta["author.team"]`, instead of walking into `meta["author"]["team"]`. Every nested
value is therefore treated as missing (`None`). Haystack's reference implementation
walks the path, so the two stores return different documents for the same filter.

## Impact

| Filter on a nested field | Reference (`InMemoryDocumentStore`) | `FAISSDocumentStore` |
|---|---|---|
| `==`, `in`, `>`, `>=`, `<`, `<=` | matching documents | **no documents** |
| `!=`, `not in` | non-matching documents | **every document** (filter ignored) |
| `delete_by_filter` with `!=` | deletes the non-matching documents | **deletes every document** |
| `delete_by_filter` / `update_by_filter` with `==` | acts on the matching documents | **acts on nothing** |

Neither store raises an error or a warning, and return values look normal
(for example `delete_by_filter` returns `3`), so a caller has no signal that anything went wrong.

The bug reaches every code path that evaluates a filter:
`filter_documents`, `FAISSEmbeddingRetriever` (run-time, init-time and merged filters),
`count_documents_by_filter`, `delete_by_filter`, `update_by_filter`, and the `filters`
argument of `get_metadata_field_unique_values` and `count_unique_metadata_by_filter`.
Nested conditions inside `AND` / `OR` / `NOT` propagate the error.

**Not affected:** top-level fields, and documents whose nested path is genuinely missing
or interrupted by a `None`, string, list or empty-dict value. Both stores treat those as `None`.

## Reproduction

Minimal example (also posted in the issue):

```bash
OMP_NUM_THREADS=1 python invertigation/issue_repro.py
```

```
InMemoryDocumentStore  team == legal -> ['contract-guide', 'privacy-faq']
InMemoryDocumentStore  team != legal -> ['api-reference']
FAISSDocumentStore     team == legal -> []
FAISSDocumentStore     team != legal -> ['api-reference', 'contract-guide', 'privacy-faq']
```

`OMP_NUM_THREADS=1` avoids an OpenMP conflict between FAISS and PyTorch on macOS.

## Root cause

[`FAISSDocumentStore._get_doc_value`](https://github.com/deepset-ai/haystack-core-integrations/blob/52ed2a7ec9af706f09cbcd0fd0d07aeb5c686724/integrations/faiss/src/haystack_integrations/document_stores/faiss/document_store.py#L112-L124)
strips the `meta.` prefix and calls `doc.meta.get("author.team")`. The nested dict is stored
correctly, but no flat key with that name exists, so the lookup returns `None`.

The chain that turns this into data loss:

1. [Line 337](https://github.com/deepset-ai/haystack-core-integrations/blob/52ed2a7ec9af706f09cbcd0fd0d07aeb5c686724/integrations/faiss/src/haystack_integrations/document_stores/faiss/document_store.py#L337):
   the filter evaluation gets `None` for every document.
2. `None != "legal"` is true, so every document matches a `!=` filter.
3. [Line 404](https://github.com/deepset-ai/haystack-core-integrations/blob/52ed2a7ec9af706f09cbcd0fd0d07aeb5c686724/integrations/faiss/src/haystack_integrations/document_stores/faiss/document_store.py#L404):
   `delete_by_filter` deletes whatever `filter_documents` returns.

For comparison, Haystack's reference logic
([`haystack/utils/filters.py`, v3.5.0](https://github.com/deepset-ai/haystack/blob/v3.5.0/haystack/utils/filters.py#L306-L319))
splits the field on `.` and walks level by level, returning `None` when a level is missing
or is not a dict.

**Why CI did not catch it:** the shared `FilterDocumentsTest` suite has no nested-field case,
and FAISS passes every test in it.

## Evidence

All scripts compare `FAISSDocumentStore` with `InMemoryDocumentStore` on the same documents.
Results are identical on `faiss-haystack` 3.1.1 and on `main` at `52ed2a7`.

| Script | Question | Result |
|---|---|---|
| `issue_repro.py` | Minimal example from the issue | FAISS returns `[]` for `==` and every document for `!=` |
| `retriever_repro.py` | Does a real pipeline hit it? (`FAISSEmbeddingRetriever`, realistic metadata) | 4 of 5 cases differ; the top-level control matches |
| `nested_repro.py` | Which key does FAISS actually read? (adds a flat `"person.name"` key) | 5 of 5 differ; FAISS matches the flat key |
| `nested_more_tests.py` | Retriever, count / delete / update, helpers, edge cases | 9 of 14 differ; `delete_by_filter` removes the wrong document |
| `helpers_repro.py` | Are the metadata helper methods affected? | Only through their `filters` argument (see Notes) |
| `edge_repro.py` | Missing and non-dict levels, `AND` / `OR` / `NOT` | 13 of 18 differ, all explained by "nested value is always `None`"; FAISS never crashes |

## Proposed fix

Resolve dotted `meta.` paths in the filter evaluation only, the same way the reference does
(missing or non-dict level becomes `None`, no exception), through a new helper used by
`_check_condition`. `_get_doc_value` stays unchanged, so the metadata helper methods keep their
current behavior.

Verified locally against `52ed2a7`:

- 9 new regression tests fail before the change and pass after it
- Existing tests: unit 26 passed, integration 90 passed (2 skipped); `ruff` and `mypy` clean
- `retriever_repro.py` 0 of 5 and `edge_repro.py` 0 of 18 cases differ after the fix

## Open questions (asked in the issue)

1. **Flat keys that contain a dot.** FAISS currently matches `{"author.team": "legal"}` for
   `meta.author.team == "legal"`; after the fix it will not (the reference does not either).
   Follow the reference strictly (`fix(faiss)!:`), or fall back to the flat key for backward compatibility?
2. **Reuse the reference implementation?** Replacing FAISS's own filter evaluation with
   `haystack.utils.filters.document_matches_filter` would also align other differences,
   at the cost of a larger behavior change.

## Notes and related findings

These came up during the investigation but have different root causes, so they are not part of #4378:

- The **field-name** argument of `get_metadata_field_min_max`, `get_metadata_field_unique_values` and
  `count_unique_metadata_by_filter` does not resolve nested keys in either store. Consistent, so not a FAISS bug.
- `count_unique_metadata_by_filter` returns keys without the `meta.` prefix in InMemory (`{"team": 2}`)
  and with it in FAISS (`{"meta.team": 2}`).
- `InMemoryEmbeddingRetriever` silently ignores `filter_policy="merge"` when it is passed as a string
  instead of `FilterPolicy.MERGE`.

## Timeline

| Date | Event |
|---|---|
| 2026-11-30 | filter-diff v0.1 flags `nested-key` as ❌ for FAISS |
| 2026-12-01 | Root cause confirmed; impact, retriever path, helpers and edge cases tested |
| 2026-12-01 | Fix and regression tests prepared locally |
| 2026-12-01 | Reported as [#4378](https://github.com/deepset-ai/haystack-core-integrations/issues/4378) |

## Environment

macOS, Python 3.14.8, `haystack-ai` 3.5.0, `faiss-haystack` 3.1.1, `faiss-cpu` 1.16.0.

```bash
# from the filter-diff repo root
source .venv/bin/activate
pip install -e ".[all]"
OMP_NUM_THREADS=1 python invertigation/<script>.py
```

## Trace regressions offline

The [Phase 6 guide](docs/PHASE6.md) distinguishes an observation, a
contract violation, a change and a supported diagnosis. Run the public
ledger with only the base wheel. The hosted archive retains known failures.

```bash
filter-diff history import --from bundled --store report/history
filter-diff history reconcile --store report/history --out report/reconciled
```

See [Phase 6 acceptance and known limitations](docs/PHASE6_RESULTS.md#final-acceptance).
