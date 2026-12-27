# Phase 2 verification

Two complete runs produced the same 528 cells on disjoint collections. All six paths passed their positive and negative controls. **212 of 230 applicable contract checks passed.** Twelve failures were explicit Haystack refusals. Six silently returned documents for empty OR. Both CLI processes exited 1. No setup or coverage error occurred.

## Six measured paths

Pass/fail counts include only explicit YAML checks. Each available operation ran 23 checks and 21 exploratory cases. A path has 44 unavailable cells when it lacks an entire operation.

| Framework | Mode | Scan pass/fail | Vector pass/fail | Observed | N/A | Positive / negative vector IDs |
|---|---|---:|---:|---:|---:|---|
| Haystack | Local | 20/3 | 20/3 | 42 | 0 | [a] / [] |
| Haystack | Docker | 20/3 | 20/3 | 42 | 0 | [a] / [] |
| LangChain | Local | N/A | 22/1 | 21 | 44 | [a] / [] |
| LangChain | Docker | N/A | 22/1 | 21 | 44 | [a] / [] |
| Native SDK | Local | 22/1 | 22/1 | 42 | 0 | [a] / [] |
| Native SDK | Docker | 22/1 | 22/1 | 42 | 0 | [a] / [] |
| Total | Both | 84/8 | 128/10 | 210 | 88 | |

The controls were `eq-string` and `in-empty-list`. Every available scan returned the same control IDs. LangChain has no equivalent exhaustive scan. All 440 applicable operations per run were attempted. The 210 exploratory outcomes include explicit refusals. JUnit recorded 298 skips to keep observations and N/A cells out of the pass count. The matrix and JSON distinguish the two.

## Findings

- **Empty groups.** Haystack rejected `draft-and-empty`, `draft-or-empty` and `draft-not-empty` before calling Qdrant. Native and LangChain submitted `should=[]` for OR. Native scans returned all 18 documents. Both vector paths returned `[ones2, zeros2]`. The contract requires no hits. The [one-document reproduction](repro/empty-or.yaml) also returned its only point.
- **Typed comparisons.** Haystack's closed range matched the stored float 2.0 for integer 2. MatchValue on the other paths did not match it. Explicit null matched only `c` via IsNull. Haystack rejected the null operand. Both Boolean/integer probes and literal timezone equality returned no IDs on every applicable path. The ISO date range selected `e`.
- **Mode comparison.** Across 220 applicable local/server pairs, the IDs, ranking and exception types agreed. Raw stored points matched across modes. There were no detected metadata or vector changes. No returned ID differed from the SDK trace within a successful query. This fixture cannot establish equivalence for other settings, versions or approximate search.
- **Version check.** In a separate run with qdrant-haystack 14.0.0, both empty membership checks returned unwanted documents on both operations in both modes. The [investigation notes](PHASE2_FINDINGS.md) show the exact expressions and reproduction commands. No new upstream defect is established by the main run.

## Configuration and evidence

- Started 2026-12-27 at 05:30:22 and 05:30:25 UTC on macOS 26.7.4 arm64, Python 3.14.8 and Docker Engine 29.10.2.
- Working tree based on `6abf5cd5641a39321e07b0989736e5213650a1b2`. The base revision predates the changes under test. Harness Python source SHA-256 was `2d51d8809bc537b53f2ec89ca7a1c978e00f81482d9d5b03502c861b1b7e06fc`. Both JSON files record the four YAML checksums.
- haystack-ai 3.6.0, qdrant-haystack 15.0.1, langchain-core 1.9.7, langchain-qdrant 1.1.0, qdrant-client 1.20.0. Embedded mode used the Python client's in-memory implementation. The HTTP server reported 1.20.0.
- Image `qdrant/qdrant:v1.20.0@sha256:9bfc89f9914fc14876a88c05270685921a55b8877b254a98bcc1cc2f0a424cd2`. Synthetic four-dimensional vectors, dot product, K of two, page size two, no embedding API. See the [procedure](PHASE2.md) for the exact commands.
- The two report directories are `report/accepted/full` and `report/accepted/repeat` in the verification checkout. Runtime reports are Git-ignored. The table below is the saved output of [verify_portability.py](../scripts/verify_portability.py). It cross-checks the catalog, all three report formats, the controlled IDs, exact ranks, SDK results, pagination and identical logical results on 24 fresh collections per run. The CLI exit statuses matched JSON. Replaying the generated numeric equality scan fixture reproduced all six cells.
- All 79 unit tests passed in both the original and comparison environments, including the 33 original tests. Ruff 0.17.8 passed on the entire repository. Two historical demo scripts had style-only edits. Their before/after console output matched byte for byte.
- All six opt-in Qdrant tests passed. The test-only LangChain field `metadata.wrong` returned no hit instead of `a`. Just its vector cell reported `field_mapping`. Four other applicable local cells passed and one scan was N/A. Concurrent real workers used different containers, ports and collections. SIGTERM left the peer running. SIGINT and an injected startup failure also released owned resources. No labeled test containers remained.
- A clean installation of the wheel ran from outside the checkout. The base install loaded all four fixtures and returned 2 for an unavailable client. The native, langchain and compare extras installed in sequence. Dependency checks passed. All 264 local cells matched the editable run and the six-path nested control had ten passes and two N/A cells.

## Review regressions

- A vector probe with no expected set returned three hits including a duplicate. The CLI returned 1 in check mode and JUnit recorded a failure. A second test returned a correct empty set through a misrouted LangChain query. The field mismatch also failed the check. Additional probes caught swapped field bindings in compound expressions and a misrouted first SDK call followed by a correct scan.
- A failed native setup left the Haystack and LangChain comparison visible while the overall run remained incomplete. Removing a field from a real LangChain result preserved the original SDK value and identified the field loss during conversion.
- Reusing a replay as input preserved its original bytes. A report path aliased to the input was rejected. Control characters in case IDs and error messages produced parseable JUnit.
- Nine separate changes to temporary copies of the recorded evidence were rejected. These covered the harness digest, server version, dependency version, payload type, vector value, framework metadata, null package version, invalid point ID and a modified page filter. Generated replay commands reproduced the numeric equality scan and empty OR vector cases.

## Phase 1 regression

The [Phase 1 matrix](PHASE1_RESULTS.md) reproduced all 161 required decisions across the seven integrations. CLI JSON, CLI JUnit and pytest JUnit agreed on 109 passes, 46 failures and six incomplete checks. The 147 exploratory classifications also matched the published table. The full case matrix used integration source `3b5a24ae3e3cde9d294afc23305b254f77c2deb8` read-only. The server regressions used Python 3.14.8 instead of 3.15.2, with psycopg 3.3.11 and the same database images. Installed integration package metadata differed from the loaded source. The independent pgvector interruption test passed.

The historical replay returned no IDs for FAISS before `2c67c4d9e` and exactly `e` after the fix. Qdrant returned all five IDs before `01d363fb8` and none after it. Both before runs exited 1 and both fixed runs exited 0. Separate installed-package CLI and pytest checks agreed on 18/23 passes for qdrant-haystack 14.0.0 and 20/23 for 15.0.1.

## Verified case matrix

`observed` denotes a successful query without a YAML expectation. Error names identify refusals. Only rows with explicit expectations in the [inventory](CASE_INVENTORY.md) contribute to failure counts. The same case can be evaluated on both operations.

| Case | Operation | Haystack Local | Haystack Docker | LangChain Local | LangChain Docker | Native Local | Native Docker |
|---|---|---|---|---|---|---|---|
| eq-string | scan | pass | pass | N/A | N/A | pass | pass |
| eq-string | vector | pass | pass | pass | pass | pass | pass |
| ne-missing-field | scan | observed | observed | N/A | N/A | observed | observed |
| ne-missing-field | vector | observed | observed | observed | observed | observed | observed |
| eq-none | scan | FilterError | FilterError | N/A | N/A | observed | observed |
| eq-none | vector | FilterError | FilterError | observed | observed | observed | observed |
| eq-int-vs-float | scan | observed | observed | N/A | N/A | observed | observed |
| eq-int-vs-float | vector | observed | observed | observed | observed | observed | observed |
| eq-bool-vs-int | scan | observed | observed | N/A | N/A | observed | observed |
| eq-bool-vs-int | vector | observed | observed | observed | observed | observed | observed |
| eq-int-vs-bool | scan | observed | observed | N/A | N/A | observed | observed |
| eq-int-vs-bool | vector | observed | observed | observed | observed | observed | observed |
| in-list | scan | observed | observed | N/A | N/A | observed | observed |
| in-list | vector | observed | observed | observed | observed | observed | observed |
| not-in-missing-field | scan | observed | observed | N/A | N/A | observed | observed |
| not-in-missing-field | vector | observed | observed | observed | observed | observed | observed |
| in-empty-list | scan | pass | pass | N/A | N/A | pass | pass |
| in-empty-list | vector | pass | pass | pass | pass | pass | pass |
| not-in-empty-list | scan | observed | observed | N/A | N/A | observed | observed |
| not-in-empty-list | vector | observed | observed | observed | observed | observed | observed |
| in-non-list | scan | FilterError | FilterError | N/A | N/A | Unsupported | Unsupported |
| in-non-list | vector | FilterError | FilterError | Unsupported | Unsupported | Unsupported | Unsupported |
| gt-number | scan | observed | observed | N/A | N/A | observed | observed |
| gt-number | vector | observed | observed | observed | observed | observed | observed |
| gte-number | scan | observed | observed | N/A | N/A | observed | observed |
| gte-number | vector | observed | observed | observed | observed | observed | observed |
| gt-none | scan | FilterError | FilterError | N/A | N/A | Unsupported | Unsupported |
| gt-none | vector | FilterError | FilterError | Unsupported | Unsupported | Unsupported | Unsupported |
| gt-plain-string | scan | FilterError | FilterError | N/A | N/A | Unsupported | Unsupported |
| gt-plain-string | vector | FilterError | FilterError | Unsupported | Unsupported | Unsupported | Unsupported |
| gt-date | scan | observed | observed | N/A | N/A | observed | observed |
| gt-date | vector | observed | observed | observed | observed | observed | observed |
| eq-date-timezone | scan | observed | observed | N/A | N/A | observed | observed |
| eq-date-timezone | vector | observed | observed | observed | observed | observed | observed |
| and-basic | scan | observed | observed | N/A | N/A | observed | observed |
| and-basic | vector | observed | observed | observed | observed | observed | observed |
| or-basic | scan | observed | observed | N/A | N/A | observed | observed |
| or-basic | vector | observed | observed | observed | observed | observed | observed |
| not-semantics | scan | observed | observed | N/A | N/A | observed | observed |
| not-semantics | vector | observed | observed | observed | observed | observed | observed |
| and-empty | scan | FilterError | FilterError | N/A | N/A | observed | observed |
| and-empty | vector | FilterError | FilterError | observed | observed | observed | observed |
| or-empty | scan | FilterError | FilterError | N/A | N/A | observed | observed |
| or-empty | vector | FilterError | FilterError | observed | observed | observed | observed |
| nested-logic | scan | observed | observed | N/A | N/A | observed | observed |
| nested-logic | vector | observed | observed | observed | observed | observed | observed |
| nested-key | scan | pass | pass | N/A | N/A | pass | pass |
| nested-key | vector | pass | pass | pass | pass | pass | pass |
| nested-eq | scan | pass | pass | N/A | N/A | pass | pass |
| nested-eq | vector | pass | pass | pass | pass | pass | pass |
| nested-ne | scan | pass | pass | N/A | N/A | pass | pass |
| nested-ne | vector | pass | pass | pass | pass | pass | pass |
| nested-in | scan | pass | pass | N/A | N/A | pass | pass |
| nested-in | vector | pass | pass | pass | pass | pass | pass |
| nested-not-in | scan | pass | pass | N/A | N/A | pass | pass |
| nested-not-in | vector | pass | pass | pass | pass | pass | pass |
| nested-gt | scan | pass | pass | N/A | N/A | pass | pass |
| nested-gt | vector | pass | pass | pass | pass | pass | pass |
| nested-eq-3-levels | scan | pass | pass | N/A | N/A | pass | pass |
| nested-eq-3-levels | vector | pass | pass | pass | pass | pass | pass |
| nested-and | scan | pass | pass | N/A | N/A | pass | pass |
| nested-and | vector | pass | pass | pass | pass | pass | pass |
| nested-eq-odd-shapes | scan | pass | pass | N/A | N/A | pass | pass |
| nested-eq-odd-shapes | vector | pass | pass | pass | pass | pass | pass |
| nested-ne-odd-shapes | scan | pass | pass | N/A | N/A | pass | pass |
| nested-ne-odd-shapes | vector | pass | pass | pass | pass | pass | pass |
| draft-in-empty-list | scan | pass | pass | N/A | N/A | pass | pass |
| draft-in-empty-list | vector | pass | pass | pass | pass | pass | pass |
| draft-not-in-empty-list | scan | pass | pass | N/A | N/A | pass | pass |
| draft-not-in-empty-list | vector | pass | pass | pass | pass | pass | pass |
| draft-and-empty | scan | FilterError | FilterError | N/A | N/A | pass | pass |
| draft-and-empty | vector | FilterError | FilterError | pass | pass | pass | pass |
| draft-or-empty | scan | FilterError | FilterError | N/A | N/A | wrong IDs | wrong IDs |
| draft-or-empty | vector | FilterError | FilterError | wrong IDs | wrong IDs | wrong IDs | wrong IDs |
| draft-not-empty | scan | FilterError | FilterError | N/A | N/A | pass | pass |
| draft-not-empty | vector | FilterError | FilterError | pass | pass | pass | pass |
| or-with-nested-and | scan | pass | pass | N/A | N/A | pass | pass |
| or-with-nested-and | vector | pass | pass | pass | pass | pass | pass |
| not-with-nested-or | scan | pass | pass | N/A | N/A | pass | pass |
| not-with-nested-or | vector | pass | pass | pass | pass | pass | pass |
| strong-comparison-equal | scan | pass | pass | N/A | N/A | pass | pass |
| strong-comparison-equal | vector | pass | pass | pass | pass | pass | pass |
| strong-and-operator | scan | pass | pass | N/A | N/A | pass | pass |
| strong-and-operator | vector | pass | pass | pass | pass | pass | pass |
| strong-not-operator | scan | pass | pass | N/A | N/A | pass | pass |
| strong-not-operator | vector | pass | pass | pass | pass | pass | pass |
| strong-comparison-less-than-with-iso-date | scan | pass | pass | N/A | N/A | pass | pass |
| strong-comparison-less-than-with-iso-date | vector | pass | pass | pass | pass | pass | pass |
