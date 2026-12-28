# Phase 5 verification

The public [evidence](../src/filter_diff/compat/data/) is the input to the [offline procedure](PHASE5.md). Local runs used CPython 3.14.8 on macOS arm64 and isolated Docker Desktop. The GitHub Actions controllers ran on Linux x86_64.

## Fresh full matrix and SDK sweep on the audited code

On 2026-12-28 UTC, both local comparisons reproduced all 69 historical failures with **zero regressions, changed failures, fixes, incomplete cells or decision changes**. Each comparison contains 1,316 decisions across 12 targets. Each side produced 795 passes, 336 exploratory observations, 69 failures and 116 inapplicable cells. The 1,317 JUnit entries include 186 skips from 69 existing failures, 116 exclusions and one advisory.

| Run | Base → head | qdrant-client | Seconds | Exit | Advisory |
|---|---|---|---:|---:|---|
| Full | 7bd7054 → 46adb9e8fbfd | 1.20.0 → 1.20.0 | 288.248 | 3 | Dependency inputs and coverage or review rules changed |
| SDK sweep | 46adb9e8fbfd on both sides | 1.20.0 → 1.21.0 | 284.078 | 3 | Explicit alternate dependency environment |

The installed controller matched the audited working sources. The ordinary CLI accepts committed subjects only. To include uncommitted files without making a commit, a local launcher allowed the single verified tree `46adb9e8fbfd98503753a2d9c42c169d53af1b4b` in a separate Git object store. This snapshot includes all 37 changes present before this report update. The review engine, source export, worker isolation and scoring were unchanged. Four new worker environments used 2,056 distinct Qdrant collections. Every side ran the full catalog, six Qdrant paths with 64 seeds each, and the pinned Qdrant 1.20.0 server for Qdrant Docker paths. Only the SDK pin changed among 140 packages in the sweep.

The [reconciliation JSON](repro/phase5-matrix-rerun.json) identifies the snapshot, execution times, artifact hashes, all failure keys, input and outcome digests, and observed differences. Join its failures to [the historical evidence](../src/filter_diff/compat/data/history.json) by target, operation, dataset and case. All 276 new failure observations matched their corresponding archived outcomes and fingerprints. The 69 keys share 50 distinct fingerprints. The failure breakdown below remains unchanged.

### Retrieval differences

The four new sides were checked against the corresponding sides of Full 52241948161 and SDK 52243248383. Of 5,264 comparisons, 14 had different normalized observations, including 6 legal cutoff ties and 8 stress ANN results. These are repeated measurements of the same contracts. The table shows every fresh Docker tie and stress result. Parentheses give Recall@2 and the number of missing slots.

| Docker observation | Full base | Full head | SDK base | SDK head |
|---|---|---|---|---|
| haystack tie | `d, b` | `d, a` | `d, b` | `d, b` |
| langchain tie | `d, b` | `d, a` | `d, a` | `d, a` |
| native tie | `d, a` | `d, a` | `d, a` | `d, b` |
| langchain stress | `p2038` (0, 1) | `p1720` (0, 1) | `p2046, p1850` (0.5, 0) | `p1576` (0, 1) |
| native stress | `p2046, p1982` (0.5, 0) | `p2046, p2044` (1, 0) | `p2012` (0, 1) | `p2046, p1982` (0.5, 0) |

Within the new Full pair, the two Docker tie changes and two stress changes affected four measurements. The SDK pair differed on the Native Docker tie and both stress measurements. Four of the eight stress queries returned only one hit.

The tied second slot allows either `a` or `b` at score 2 after `d` at score 3. All 16 same-index exact controls and all eight spread ANN queries returned `p2046, p2044`. Stress queries had no duplicate or out-of-filter hits. Rebuilt indexes can change rankings and shortfalls, so the observations do not isolate an SDK effect.

The historical Linux x86_64 controller used CPython 3.14.11. The local macOS arm64 controller used 3.14.8. The PostgreSQL 17.12 build string reflected the different CPU architecture. The Weaviate diagnostics differed in temporary index and shard names. The reviewed catalog, generator, lock and server pins matched. The earlier frozen-controller checks below are separate runs. The installed wheel passed 336 unit tests again. No owned containers or volumes remained after the sweep. No prior execution supplied a side of these new comparisons.

Raw worker logs and local reports are excluded from distribution. To repeat both comparisons with the Phase 5 commit checked out at HEAD, use the Phase 5 controller, the locked environments described below and an isolated Docker engine. The commit includes this updated report and the reconciliation JSON, so its tree ID differs from the measured snapshot. These commands start new runs with their own identities.

```bash
filter-diff review --base 7bd7054 --head HEAD --scope full --behaviors 64 --out report/phase5-full
filter-diff review --base HEAD --head HEAD --scope full --behaviors 64 --head-site report/env-1.21.0/lib/python3.14/site-packages --out report/phase5-sdk
```

## Hosted acceptance and LangChain Docker ANN investigation

**Direct REST queries reproduced zero recall on local Qdrant indexes.** Rebuilding the index and restoring its original configuration reproduced the change from 0.5 to 0 with the same stored points, collection, filter, search parameters and client. No adapter conversion, SDK response or scoring discrepancy was found. The original pressure case, exact control and acceptance criteria remain unchanged.

### Hosted symptom

On commit `9297250`, [Full 52264875763](https://github.com/RobertWei3/filter-diff/actions/runs/52264875763) compared the parent to Phase 5. [Sweep 52266425938](https://github.com/RobertWei3/filter-diff/actions/runs/52266425938) compared qdrant-client 1.20.0 and 1.21.0 at the same revision. Each finished with advisory exit 3 and reproduced 69 pre-existing failures, 1,131 unchanged decisions and 116 exclusions. Across 5,264 comparisons to the archived sides, three tie outcomes and eight stress rankings changed. No contract decision changed.

The four historical LangChain Docker stress responses each included p2046 and another eligible point. Full base and head now returned only p1650 and p960 respectively. Sweep base and head returned only p2010 and p1532. All eight raw point snapshots have the same digest. Exact search on each index returned p2046 and p2044. The SDK trace, adapter output, independent set intersection and framework score agree on each side. The four new measurements include two revisions and two client versions. Historical graph files and build seeds are unavailable, so the precise sequence of four hosted misses cannot be reconstructed.

### Rebuild experiment

The [writer-path diagnostic](../scripts/verify_ann_paths.py) invokes the real behavior probe, records ordered upserts, verifies all 2,048 stored points and checks the exact result before comparing clients. Each fresh server ran eight shuffled blocks of five profiles. Seeds 41 and 43 wrote with SDK 1.20.0, seeds 42 and 44 with 1.21.0. The seed controls profile order only. Each cell below counts independent builds. Repeated reads of one index never increase the sample size.

| Writer and fixture | Upserts | Recall 0 | Recall 0.5 | Recall 1 | Mean Recall@2 | Short responses |
|---|---|---:|---:|---:|---:|---:|
| LangChain stress | 32 × 64 | 7 | 23 | 2 | 0.422 | 8/32 |
| LangChain stress | 1 × 2,048 | 12 | 20 | 0 | 0.313 | 14/32 |
| Native stress | 1 × 2,048 | 15 | 15 | 2 | 0.297 | 15/32 |
| Native stress | 32 × 64 | 11 | 19 | 2 | 0.359 | 13/32 |
| LangChain spread | 32 × 64 | 0 | 0 | 32 | 1.000 | 0/32 |

On the default LangChain path, zero recall occurred on 3/16 builds written with 1.20.0 and 4/16 with 1.21.0. Both batch sizes and both payload shapes reproduced misses. These small, independently rebuilt groups do not estimate a causal difference between writers. A single hit can still have recall 0.5, as happened when only p2044 was returned.

- **Fixed index.** All 640 reads through native and LangChain APIs on the two SDKs matched the ordered REST IDs and scores. The three identical REST requests per index agreed. Wider search with `hnsw_ef=2048` returned identical hits on all 160 indexes.
- **Search controls.** Filtered exact search and unfiltered ANN each returned their expected top two on 160/160 indexes. Enabling ACORN recovered both filtered hits on 159/160. The other query returned p2046 and p2042. ACORN is not an exactness guarantee.
- **In-place rebuild.** Four LangChain collections per round were each written once. Six cycles per collection temporarily changed HNSW M to 32 and restored 16. Each transition required at least 2,048 additional optimized points in server telemetry, green status, complete indexing and an unchanged point digest. The counts below use only the restored settings. Zero recall occurred on 7/24 pilot and 10/24 confirmation rebuilds. Every collection produced both 0 and 0.5. All exact controls succeeded and every repeated ANN response matched. The confirmation used 20 additional fresh indexes and 80 additional matched client reads, excluded from the table.
- **Independent HTTP controls.** A separate [REST experiment](../scripts/verify_ann.py) built 40 indexes across Qdrant 1.20.0 and 1.17.0. With four builds per profile per version, mean stress recall was 0.50 and 0.25 respectively. A boolean payload index, a 64 KiB scan threshold and spread geometry each achieved 8/8 exact rankings across the two versions. Spread remains approximate. One of six earlier exploratory LangChain spread builds returned a single hit.

The stress vectors rank every other point by the same coordinate. The filter excludes the highest-scoring point and every other ID. This makes the results sensitive to which neighbors are reachable during filtered graph search. The in-place experiment isolates build variability. It cannot distinguish graph initialization from parallel build scheduling or prove a specific Qdrant implementation defect. See the [geometry analysis](PHASE4_ANN.md). Use exact search when a caller requires guaranteed top two. The diagnostic keeps the original ANN results, including short responses, without retries or exact backfill.

### Reproduction and evidence

The earlier HTTP diagnostic exercised flat payloads. Its replay now supports the actual LangChain field `metadata.active` as well as native `active`. The original matrix already used the correct field. A six-build repeat through the uninstrumented LangChain path again produced a zero-recall response.

The [per-build evidence](repro/phase5-ann.json) records numeric ID suffixes in build order within each profile. Recall@2 is the number of returned IDs in {2046, 2044} divided by two. Shortfall is two minus the returned count. The file includes both revision SHAs for each hosted run, archive digests, per-run control counts, HTTP rankings, restored rankings and the ACORN exception. The [offline tests](../tests/test_ann.py) recompute the published recall and shortfall statistics from those rankings. Verifying individual client reads requires the private captures. The original worker files and temporary collection names are excluded.

Before commit, all four downloaded ZIPs matched their recorded digests and extracted files. The HTTP summaries were recomputed from individual requests and responses across all 40 control indexes. Each rebuild digest was checked against the original scored point set. Negative controls rejected a changed ZIP member copy, a changed initial point, altered exact and ACORN parameters and an incorrect HTTP summary. The source suite passed 348 tests. A separate check of the hardened scripts used 30 fresh indexes and 12 in-place restoration cycles. Those runs are excluded from the original sample.

Use the two environments from the [Phase 4 setup](PHASE4_ANN.md#reproduction) and a local Docker engine. Use new output directories for each run. The confirmation command includes the in-place control. Expect distributional variation on rebuild.

```bash
export PYTHONPATH="$PWD/src"
base=report/ann/base/bin/python
alt=report/ann/alternate/bin/python
for seed in 41 42 43 44; do
  writer="$base"
  other="$alt"
  if (( seed % 2 == 0 )); then
    writer="$alt"
    other="$base"
  fi
  "$writer" scripts/verify_ann_paths.py --seed "$seed" --rebuilds 8 --alternate-python "$other" --out "report/ann/path-$seed"
done
"$base" scripts/verify_ann_paths.py --seed 45 --rebuilds 4 --reindex-cycles 6 --alternate-python "$alt" --out report/ann/confirmation
"$base" scripts/verify_ann.py --rebuilds 4 --alternate-python "$alt" --out report/ann/http-controls
```

## Exit evidence

| Exit test | Procedure and evidence | Control and measured result |
|---|---|---|
| Offline reconstruction | Run the two builds and audit in the guide. Compare manifests. | Fresh base-only wheel, identical outputs, rejection of changed evidence and unsafe members |
| Shared vectors | Run the ecosystem capture. Inspect ecosystem.json and the SDK traces. | Eleven real paths, 44 passes, four unsupported complete scans. Red excludes the higher scoring blue point. Empty query returns nothing. |
| Memory isolation | Run the memory capture. Inspect memory.json. | Ten passes including SQLite reopen, ADK 4/4 own hits and 12/12 foreign misses. Empty and leaky doubles fail. Two untested File Search plans. |
| Version transition | Run the seven environments in the release table. Inspect each version JSON. | 48 passes and eight violations in 56 checks. All equality controls passed. Both modes and operations agree. |
| Traceability and counts | Open index.html and expand the selected run, input and comparison. Run tests/test_compat.py. | One archived decision per unit, 69 existing failures retained, 336 exploratory, 116 excluded. Statistical control gives 66.67% pass rate and 50% coverage. |
| Privacy and navigation | Run tests/test_compat*.py and python scripts/verify_compat_browser.py report/compat with Playwright and Chrome installed. | Offline links, refresh, bad fragments, empty states, release navigation, narrow layout and injection controls. |

## Historical reconciliation

The final artifacts came from CI 52241935722, Full 52241948161 and SDK 52243248383, attempt one. CI logs show 280 unit and three Docker checks. Rescoring the four-seed artifact gives 66 passed, 15 excluded and 12/12 viable mutants killed. Local Phase 4 XML contains 280 unit and 14 live passes. The local six suites give 496 passes including six mutation scores, 28 exclusions and 24/24 viable mutants killed. Each hosted comparison includes 490 behavior passes and 28 exclusions without those six scores.

Full compared 5bf8d7b to 7bd7054. SDK kept 7bd7054 fixed and changed only qdrant-client 1.20.0 to 1.21.0 among 140 pins. Both had internal exit 3, respectively for coverage or review changes and an alternate dependency environment. Each used 12 targets with 64 seeds on each Qdrant path. Both yielded 795 passed, 336 observed, 69 failed and 116 inapplicable. The 1,317-row review JUnit has 186 skips including 69 failures, 116 exclusions and an advisory. The four sides match by full normalized failure evidence and identity. Failure fingerprints are not unique keys.

| Backend | Exceptions and wrong ID sets combined | Separate storage changes |
|---|---:|---:|
| Chroma | 19 | 3 |
| Weaviate | 18 | 3 |
| Qdrant | 18 | 0 |
| pgvector | 5 | 0 |
| Elasticsearch, OpenSearch and FAISS | 1 each | 0 |

There were 43 exceptions and 20 wrong sets. See [existing findings](PHASE4_RESULTS.md#upstream-reproductions). A separate replay of [chroma-path](repro/chroma-path.yaml) on chroma-haystack 6.0.2 returned top-only for both fields with intact storage. The integration selects the last field component. This strongly implicates translation on that version. The historical nested/null drops are separate losses. The Weaviate 1.41.3 four-way probe reproduced eight discrepancies in 24 checks. UTC restored date matching. Field tokenization restored the expanded NOT. Native NOT passed under all settings. [Empty OR](repro/empty-or.yaml) reproduced ten violations and two excluded scans across the six paths. Empty logical groups are application contracts. These controls do not establish a general database defect.

The [diagnostic sample](repro/phase5-diagnostics.json) includes fixture digests, commands, SDK observations where available and the four Weaviate configurations. The [query script](../scripts/probe_weaviate.py) loads the [18 input documents](../cases/filterable.yaml). Run the following in the locked review environment with Docker. Each diagnostic should exit 1 under these versions. Inspect the individual results before attributing failures. These runs add no historical decisions.

```bash
filter-diff run --targets haystack/chroma --cases docs/repro/chroma-path.yaml --check --out report/flat-team
filter-diff compare --cases docs/repro/empty-or.yaml --mode all --check --out report/empty-logical-group
python scripts/probe_weaviate.py > report/weaviate.jsonl
```

The Chroma reproduction constrains the defect to the metadata path handling in this release and configuration. See the last-component selection in the installed integration's `filters.py` at line 153. Weaviate type inference and tokenization remain configuration-sensitive. The original Phase 1 six incomplete cells reflect single-index mixed mappings. The [split review procedure](PHASE3.md#mixed-author-mappings) verifies both partitions. The two populations cannot be substituted for one another.

## Version and regression evidence

At 14.0.0 and 14.0.1 the SDK received an empty should list, scans returned a through e and vector queries returned e then d. At 14.0.2, 15.0.0 and 15.0.1 the selector carried empty membership and no IDs were returned. The last observed failing release was 14.0.1 and the first observed recovery was 14.0.2. Confidence is high for the sampled configuration. The original introduction remains unknown. The [source replay](../ROADMAP.md#14-replay-real-regressions) independently verifies 01d363fb8. Both SDK controls and the intervening 1.20.1 release were stable.

Local reruns used the commands in the Phase 1–4 guides. The seven-store CLI and pytest paths agreed on 109 passes, 46 failures and six incomplete mixed-shape checks. Both historical parents and fixes reproduced. Two independent 528-cell comparisons each yielded 212 passes, 18 failures, 210 observations and 88 exclusions. Six synthetic PRs and their replays took a median 4.845 s and maximum 5.337 s. All 14 live tests passed. The six behavior controls, shrinking, faults, mutation classification and replays passed. Two rebuilds per ANN profile on both pinned servers retained the exact controls. Original-profile shortfalls occurred on one of two 1.20.0 builds and both 1.17.0 builds. Both spread profiles were complete. Separate index builds cannot establish SDK causation.

The earlier frozen 7bd7054 matrix and SDK comparison took 304.489 s and 294.738 s and exited 0 and 3. Both reproduced the complete 1,316 decisions and identical 69 failures. Existing CI and review timeouts cover these observations. PRs retain four seeds, scheduled comparisons 64. The wheel smoke check builds a local report with no service or credentials. No remote workflow was dispatched and no managed provider was tested.

## First independent review and repeat verification

The spec review raised five P1 issues and two P2 issues. The engineering review raised five P1 issues and two P2 issues. Some overlap. Changes include separate controller receipts, independent import rescoring, unknown storage denominators, a scoped File Search test gateway, new-path signal and timeout checks, complete user metadata comparison, server-version filtering, page completion tracking, independent cleanup and invalid-value evidence, release checkpoints, dependency consistency and direct export injection tests. The nine new samples were recaptured after the driver changes.

After the first fixes, the locked test environment passed 321 unit tests and 14 live tests. Five real adapter mapping faults produced an empty positive result with a visible wrong selector. Two simultaneous LlamaIndex Docker probes survived independent SIGTERM and SIGINT cleanup checks. An assertion and a simulated timeout after actual writes both reclaimed resources. Re-importing the nine detached captures twice retained nine independent runs. The historical matrix regression uses the immutable 7bd7054 subjects and is separate from these opt-in profiles.

## Second independent review and final verification

The second spec reviewer reported two P1 and three P2 findings. The second engineering reviewer reported three P1 and two P2 findings. The counts include overlapping reports. Neither round found P0 or P3 issues. All confirmed issues received changes and follow-up checks.

- Partial runs now retain separate controller receipts and completed rows. A missing installation yielded ten incomplete memory checks and two disabled checks. Rebuilding the report returned 2. A simulated interrupt kept completed exact reads and the first page.
- Translation and SDK contract exceptions now count as failures. Transport failures remain incomplete. The SDK replay has separate pins and a head-site command. Historical behavior inputs expose seed, rank and operation expectations.
- Numeric identifiers outside reviewed data fail closed. Setup failure after an actual Chroma collection was created exercised both collection removal and client close. File Search cleanup errors no longer override exceptions. An offline gateway test verifies source-level receipts with DNS and socket connections blocked. No simulated result enters the distributed corpus.
- The executable changes were followed by nine fresh isolated captures, duplicate imports, archive audit, new path fault controls, legacy live tests, six behavior controls and six review scenarios with their replays. The diagnostic sample now references the exact Weaviate fixture and script.

### Reproduction and limits

Use the [capture and fault commands](PHASE5.md) and the [prior verification procedures](PHASE4.md). From a trusted checkout with the review lock installed, the following commands exercise regression gates. The alternate interpreter uses the same lock with only qdrant-client changed to 1.21.0.

```bash
python -m pytest -q
python -m pytest -q tests/live_behaviors.py tests/live_isolation.py tests/live_review_isolation.py tests/live_qdrant.py
python scripts/verify_behaviors.py --out report/check-behaviors
python scripts/verify_review.py --out report/check-review
python scripts/verify_ann.py --rebuilds 2 --alternate-python report/env-1.21.0/bin/python --out report/check-ann
```

For the frozen matrix regression, use the 7bd7054 controller and both committed subjects at 7bd7054. Use the distinct base listed in each archived result for historical reproduction. A controller with different source bytes cannot reuse the old replay identity.

```bash
filter-diff review --base 7bd7054 --head 7bd7054 --scope full --behaviors 64 --out report/check-full
filter-diff review --base 7bd7054 --head 7bd7054 --scope full --behaviors 64 --head-site report/env-1.21.0/lib/python3.14/site-packages --out report/check-sdk
```

The local full and SDK outputs were each below 7 MB. The existing workflow allows 540 seconds per revision, 45 minutes for the comparison and 55 minutes for the job including environment setup and evidence upload. Retain sequential execution, bounded cleanup and 14-day review artifact retention. Hosted timing was not measured again. Expanded profiles remain explicit local commands.

## Local exit decision

All local roadmap exit tests in the table above were demonstrated. The pre-audit installed wheel passed 327 unit tests. The final live run passed 14 tests. A separate 7bd7054 controller passed three isolation tests and all six simulated reviews with replays against a fixture containing the new Python sources. No owned container or volume was listed after verification.

The base-only install found 24 default cases, 44 full cases and 23 explicit contracts. Missing FAISS and missing memory dependencies each exited 2. With the review lock installed, a generated ignore-filter fault and its identity-bound replay both exited 1. The private collection names changed as expected. Every recorded call referenced its own collection, and all other observations and reductions matched. The corresponding positive control passed.

The offline report contains 1,432 rows, including 1,316 historical units, 48 shared vector plan entries, 12 memory and managed plan entries and 56 release observations. Its 77 failures comprise the 69 historical failures and eight release checks. Counting across these populations describes report size only. The report publishes no pooled pass rate. Both offline builds and an independent build outside the checkout matched byte for byte. A fresh archive copy passed. Altering the ZIP, metadata, failures or ANN record, or removing head evidence, independently returned 2. The original archive pins still matched. The public corpus, dependency locks, diagnostic sample and all six files of each export passed the privacy scan.

Opening the static site locally requires no deployment. The two managed checks remain untested. A future authorized test needs an independent issuer enforcing the spending ceiling. This verification establishes neither hosted service behavior nor provider billing enforcement.

## Independent acceptance audit

The follow-up audit used a separately exported 7bd7054 controller, checked its Python files against Git and read the two original ZIPs. All 5,264 normalized outcome digests across the four sides matched the distributed projection. The 69 distinct failures yielded 50 distinct fingerprints. The audit compared complete normalized outcomes, including each storage change, before checking the projected fields. Independent validation of the full and SDK comparisons retained both original exit codes of 3. That audit rescored the saved local regression files. The [subsequent fresh comparisons](#fresh-full-matrix-and-sdk-sweep-on-the-audited-code) executed all four sides again.

The audit reproduced false passes using contradictory synthetic receipts. It also found that previously observed leaks could be hidden by a subsequent interruption. The following checks cover the remaining gaps from the second review.

| Area | Counterexample and verified outcome |
|---|---|
| Release adjudication | Empty snapshots, invalid completion flags and missing pages cannot pass. A wrong field, score, collection or contradictory driver verdict fails. Backend cleanup is tracked independently. |
| Local memory | An observed cross-scope hit, incorrect exact lookup or invalid page fails even if the next request aborts. A valid partial prefix stays incomplete. |
| Managed attribution | Repeated positives cannot cover the reverse challenge. A foreign source fails even with a positive validity flag. Missing attribution is incomplete. A later interruption preserves a completed store. These are offline controls only. |
| Incomplete evidence and privacy | Bundled and private report commands propagate exit 2. Unreviewed private payloads are withheld without dropping unrelated rows. Missing or replaced manifests are rejected. |
| Second review follow-up | Rechecked SDK-specific replay instructions for all historical cells, the diagnostic script and fixture hashes, source receipts, translation versus transport errors, numeric privacy controls, interrupted reports and real Chroma partial initialization cleanup. |

All nine environments were recaptured with the revised executor. The 116 nonhistorical plan entries retained their inputs and verdicts. Double import reproduced the nine distributed samples exactly. Omitting a failure, changing the installed version or server, altering raw observations, replacing a controller receipt or changing the plan each returned 2. The first three tests also recomputed the temporary receipt digest to exercise the independent checks. No source archive was modified.

Before the ANN investigation, both the source tree and the installed wheel passed the same 336 unit tests. The source run also passed 14 live tests. All six simulated reviews and their replays completed with the expected outcomes, with a median of 5.162 s and a maximum of 6.047 s. The external generated control passed and the injected failure reproduced with the same reduced evidence across independently owned collections. Six behavior controls and replays verified 490 independent snapshots. All 110 statistical groups were checked against their own denominators. The base-only wheel built identical reports outside the checkout, repeated the historical audit and passed offline Chrome navigation and download checks. Detailed local logs are indexed in the private Phase 5 acceptance directory.
