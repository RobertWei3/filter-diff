# Running the Haystack suites

The [case inventory](CASE_INVENTORY.md) maps the original catalog and every kit test to its current fixture. The [verification matrix](PHASE1_RESULTS.md) records the observed results, source revisions, packages and server images. The two original examples that motivated the project have separate [historical replays](../ROADMAP.md#14-replay-real-regressions).

## Select the scope

From the repository root, install the integration and pytest in a dedicated environment. For example, use `python -m pip install -e ".[dev,haystack,faiss]"`. The extra for each other store has the same name as the store. Use a separate environment for incompatible clients.

```bash
export OMP_NUM_THREADS=1 HAYSTACK_TELEMETRY_ENABLED=false ANONYMIZED_TELEMETRY=False
filter-diff targets
filter-diff run --targets haystack/faiss
filter-diff run --suite all --case nested-eq --targets haystack/faiss --check
filter-diff run --suite kit --targets haystack/qdrant --check --out report/kit
```

| Selection | Comparisons | Explicit checks |
| --- | ---: | ---: |
| Default or `--suite core` | 24 | 3 |
| `--suite kit` | 20 | 20 |
| `--suite all` | 44 | 23 |

Use `--cases path/to/file.yaml` instead of `--suite` for a custom dataset. Only cases with an `expected_ids` list are required. An empty list checks for zero matches. Each selected case uses all documents in its dataset. Case IDs must be unique. Each dataset gets a fresh store, including the mixed-type fixture.

Without `--targets`, the CLI chooses only FAISS, Chroma and Qdrant. InMemory is always the live reference. The four server targets require a running local Docker engine. Each service uses a digest-pinned image, random loopback ports and a unique ownership label. A service is shared only across the datasets of one target in one command. OpenSearch and Elasticsearch run with security disabled for these isolated synthetic tests. Use a trusted local machine. SIGINT and SIGTERM trigger cleanup. A host crash, forced SIGKILL or unavailable daemon may still require manual inspection.

## Interpret results

- `report.md` shows the required check decisions, differential matrix and storage changes.
- `results.json` contains the case, filter, reference and observed IDs, error stage, versions and dataset checksums. For multiple fixtures, read `datasets[dataset].targets` for each fixture's write and read-back evidence. The top-level target metadata describes the first dataset for compatibility.
- `--check` also writes `junit.xml`. A query refusal on a required case is a failure. A rejected document, unavailable target or incomplete reference makes the check incomplete. Capability notes explain known limitations without removing assertions. Exploratory differences have no impact on the check exit code.
- Exit 0 means all required checks passed, 1 means a completed violation and 2 means invalid selection or incomplete execution. Incomplete takes precedence. Setup or input errors can occur before reports exist. Use a fresh output directory for each invocation.

## Run both paths

The following commands run one target through two independent paths. A nonzero test exit is expected for several integrations. Run both commands, retain their exit statuses and read the reports. Repeat for `faiss`, `chroma`, `qdrant`, `pgvector`, `elasticsearch`, `opensearch` and `weaviate` in their respective environments.

```bash
store=pgvector
out="report/phase1/$store"
python -m filter_diff run --suite all --check --targets "haystack/$store" --out "$out"
FILTER_DIFF_TEST_TARGET="haystack/$store" python -m pytest -q tests/live_stores.py --junitxml="$out/pytest.xml"
```

To test a source checkout, prepend the chosen integration's `integrations/$store/src` directory to `PYTHONPATH` for both runs. The installed distribution metadata can predate the source. Check the recorded source revision before attributing a result to a release.

After collecting the seven pairs, run `python scripts/verify_matrix.py report/phase1`. It checks the case catalog, CLI exit decision and the per-case status in the JSON and both JUnit files. A successful comparison confirms that the evidence agrees, even if some contracts failed. Use `python -m pytest -q tests/live_isolation.py` in the pgvector environment to repeat the concurrent interruption test.

## Reuse a store fixture

Install this package in the integration's test environment. In a separate test module, inherit the mixin before the existing fixture provider. For the FAISS integration with its tests directory importable as a package, use the following example.

```python
from filter_diff.pytest import FilterConformanceTests
from tests.test_document_store import TestFAISSDocumentStore as _Base


class TestFilters(FilterConformanceTests, _Base):
    pass
```

Run `python -m pytest -k test_filter_diff` on the new module. The mixin uses a fresh `document_store` fixture per case, verifies the fixture and exact IDs, then invokes the inherited `assert_documents_are_equal` when available. It honors fixture and class skips. Skips on unrelated upstream test methods do not exempt a required catalog case. Set `filter_diff_dimension` to match the fixture's vector dimension (default 768). The built-in live tests use dimension 4. No files are injected into the integration checkout.

## Interpreting the recorded run

All seven integrations used source revision `3b5a24ae3`. Embedded environments used Haystack 3.5.0 and server environments used 3.6.0. Both reference environments agreed on every explicit expectation. These are configuration-specific observations, not a ranking of databases.

- FAISS rejected empty NOT. Qdrant rejected all three empty logical groups. pgvector rejected empty logic and NOT.
- Chroma dropped nested objects on write. Ten nested checks then returned different IDs. Nine additional checks raised exceptions, including two IndexErrors on empty logic.
- Elasticsearch and OpenSearch returned all 18 documents for an empty OR. Both also rejected the mixed object/string fixture, as did Weaviate. These three rejections explain all six incomplete assertions.
- Weaviate rejected nested-property filters under its default configuration. Its multi-condition NOT omitted two documents. Automatic schema inference on the shared ISO date strings produced a different set for the date range. This observation does not establish the behavior of an explicitly typed date field. The original kit used an upstream date fixture with different timezone handling.

The three core contracts and twenty migrated contracts are intentionally strict. A failed contract can reflect unsupported behavior, a conversion problem or a backend defect. Investigate the recorded write and query evidence before reporting a bug.
