# Phase 3 verification

The exit tests ran on macOS arm64 with CPython 3.14.8 on the controller and Linux CPython 3.14.11 in isolated workers. The installed wheel ran from outside the source tree. A fresh environment passed dependency validation for 141 distributions including filter-diff. The stable [lock](../ci/review.txt) includes Haystack 3.6.0, qdrant-haystack 15.0.1, LangChain Core 1.9.7, langchain-qdrant 1.1.0 and qdrant-client 1.20.0. The Qdrant server was 1.20.0. The trusted all-suite digest was `3f228d23e656266106210883321b6e63d75e301106f5a401f11fa32fca1202dd`.

## Six test pull requests

Run [the verifier](../scripts/verify_review.py) with a new destination. It generates a private bare Git repository using synthetic snapshots of the current source. No external project, credentials or hosted PR is needed. Each pair uses the local Qdrant paths and the positive control `eq-string`. The deliberate fault drops ID `a` from the native scan result only. The known failure retains the same defect across a comment change.

| Scenario | Decision and evidence | Exit | First (s) | Replay (s) |
|---|---|---:|---:|---:|
| Clean | Five unchanged, one unavailable | 0 | 5.735 | 5.962 |
| Regression | One native scan regression, one single-case fixture | 1 | 4.863 | 4.387 |
| Known failure | One pre-existing failure | 0 | 4.512 | 4.424 |
| Fix | Native scan restored ID a | 0 | 4.402 | 4.400 |
| Missing dependency | Head import failed, baseline retained, JUnit error | 2 | 2.575 | 2.810 |
| Documentation | No targets selected, reason in summary | 0 | 0.053 | 0.048 |

All six replay commands ran with the resolved SHAs. Assertions checked Markdown, JSON, JUnit, process status, fixture contents, source paths, distinct environments and exact replay outcomes. The 12 post-review installed-wheel jobs had a median of 4.401 s and a maximum of 5.962 s while other Docker checks were running. The initial development sample before setting budgets measured 3.987 s and 4.442 s. A first full Docker comparison took 243.381 s (125.839 and 117.424 s per revision). The workflow allows 540 s per revision and 25 minutes including setup and artifact transfer. These local measurements exclude CI queueing and cold image pulls.

## Additional evidence

- Automatic selection on the broken adapter ran all six Qdrant paths. Both native scans regressed. Eight other cells were unchanged and two LangChain scans were unavailable. Exit 1.
- Real Qdrant integration `66d5c0db5` → `01d363fb8` fixed eight cells across two empty-list cases, both operations and both modes. Twelve failures predated the fix and 156 outcomes were unchanged. Repeating with qdrant-client 1.21.0 on the head reproduced the same counts. The worker metadata confirmed both SDK versions.
- Real FAISS integration `cdc92a454` → `2c67c4d9e` fixed ten nested-field cases. One failure predated the fix and 33 outcomes were unchanged. Both upstream diffs also touched tests, so each review requested coverage review with exit 3. Source was exported read-only.
- The Phase 2 verifier compared independent collections across two 528-cell runs. Each produced 212 passes, 18 known failures, 210 observations and 88 unavailable scans. All six live Qdrant tests passed.

## Full stable matrix

Running `filter-diff review --base 13c6738 --head 13c6738 --scope full` produced **792** cells, including 528 Qdrant cells and 264 scans across the six other stores. Of these, 637 were unchanged, 61 were pre-existing failures, 88 were unavailable LangChain scans, and six were incomplete. The run returned **2**. Elasticsearch, OpenSearch and Weaviate rejected the mixed-type document `string_author` for both odd-shape cases. No exception masked those failures. The first run exposed two false review flags caused by random Weaviate identifiers. The isolated comparison took 244.021 s. Every decision matched its pre-isolation counterpart by target, operation, dataset and case. No new changes appeared.

## Isolated evidence checks

The installed wheel includes the review Dockerfile and exact worker pins. No PR-supplied build steps or host-side subject imports are required. The unit tests reject a stale nonce, an extra decision or identity, missing datasets, invalid IDs, duplicate JSON keys, invalid encoding, non-finite numbers and oversized replies. A synthetic trace cannot override a missing required ID.

All three live tests in `tests/live_review_isolation.py` passed. Embedded and Qdrant server probes observed an unprivileged UID, only loopback active, no host sentinel, no Docker socket, no runner command environment and no writable source or evidence directory. A temporary marker was absent in the next worker. The timeout test verified removal by the worker's unique Docker ownership label. A synthetic proposal replaced the worker entry point, removed the case catalog and changed its evaluator to report a pass while dropping a required document. The trusted evaluator still blocked the missing ID and saved the single-case fixture.

The second independent review found two additional incomplete-evidence paths. The controller now marks missing read-back documents as incomplete for exploratory legacy queries, including reference failures. Successful Qdrant observations require the framework filter and metadata entries for every SDK ID and every framework result where applicable. The reviewer reran 53 focused tests and revalidated 1,462 saved successful observations after these fixes.

## Scope of verification

Both the existing development environment and the locked environment passed all 132 unit tests. Ruff and actionlint 1.7.12 passed. The workflow comparison and summary shell steps ran locally for documentation, regression and missing-dependency inputs. They published advisory results for the first two and failed the check on missing evidence.

After independent review, regression tests cover unavailable required operations on both sides, contradictory capability declarations, connection failures, invalid inputs on empty diffs and surviving child processes on timeout. A same-SHA dependency sweep with the alternate SDK and the local positive control ran eight cells, including seven unchanged outcomes and one unavailable scan. It requested manual review with exit 3.

## Hosted manual verification

[GitHub Actions run 52183940687](https://github.com/RobertWei3/filter-diff/actions/runs/52183940687) ran on 2026-12-27 UTC via `workflow_dispatch` on `main`. It compared `13c6738` to `6d9d8ea` in full scope. The run took 8 min 59 s, including 343.95 s for the comparison. All 132 unit tests and three live isolation tests passed.

The [comparison](https://github.com/RobertWei3/filter-diff/actions/runs/52183940687/job/161367712380) failed with exit 2. All 792 decisions matched the local stable matrix by identity. There were 637 unchanged, 61 pre-existing, 88 inapplicable, six incomplete and zero new regressions. Both revisions rejected `string_author` on Elasticsearch, OpenSearch and Weaviate for `nested-eq-odd-shapes` and `nested-ne-odd-shapes`. That revision had no independent scalar scan. Its original evidence remains incomplete.

The [job summary](https://github.com/RobertWei3/filter-diff/actions/runs/52183940687#summary-161370824243) rendered the replay command and six write errors. The [artifact](https://github.com/RobertWei3/filter-diff/actions/runs/52183940687/artifacts/18006052191) has a 14-day retention period. Its ZIP SHA-256 was `01a7d0b11ebe4a55cc9dff845f26959801b62ae695e5a1f002533ae43313368e`. Rescoring `base.json` and `head.json` reproduced every row in `results.json`. Regenerating `report.md` reproduced the downloaded Markdown. The 793 entries in `junit.xml` included the gate, six errors, zero failures and 150 skips.

The original `Publish advisory` step returned 1 after writing the report because it also checked the comparison status. The follow-up workflow separates these steps, pins a Node 24 artifact downloader with strict digest checking and prints `--repo .` for replay from the subject checkout. For the archived report, replace `--repo subject` with `--repo .` when running from that root.

Local revalidation passed 136 unit tests in each of the locked and development environments. The revised publication step preserved the downloaded report and exited 0. The separate check exited 2. A fresh Docker run of the same revision pair took 245.011 s and reproduced all 792 hosted decisions, including the six incomplete cases.

The revised workflow has only been tested locally. Pull requests, scheduled runs and external workflow calls were outside this manual dispatch. Protect the trusted workflow definition separately from the proposed code. See [the guide](PHASE3.md) for setup and replay.

## Workflow split and mixed mapping checks

The first hosted artifact remains the baseline for the follow-up. The same pair of revisions ran locally with the updated controller and the unchanged 44-case catalog. Each revision still attempted the mixed write on the three mapped servers. The secondary query used an independent index containing the rejected document with its original scalar metadata. The controller verified both read-backs and scored both native replies against the original case. These results describe two disjoint indexes. They do not establish support for mixed mappings in one index.

| Target | `author.team == search` | `author.team != search` |
|---|---|---|
| Elasticsearch | `search` | `empty_author`, `string_author` |
| OpenSearch | `search` | `empty_author`, `string_author` |
| Weaviate | Object scan raised a query error. Scalar scan returned an extra `string_author`. | Object scan raised a query error. Scalar scan missed `string_author`. |

The first full rerun took 247.857 s. Exactly the six previously incomplete cells changed. Four scans passed on both revisions and two had matching failures. Weaviate reported that nested property filtering was disabled. Its scalar results disagree with the YAML contract on both revisions. Reproduce with `filter-diff review --base 13c6738 --head 6d9d8ea --scope full --case nested-ne-odd-shapes` and repeat with `nested-eq-odd-shapes`. Inspect `mapping_probes` before attributing the scalar behavior to the integration or server.

The complete comparison contained 641 unchanged, 63 pre-existing, 88 inapplicable, zero incomplete and zero new regressions. It returned 3 for changes to coverage and dependency inputs. The 786 unaffected decisions matched the downloaded artifact. The CLI retained the original case digest. Rescoring both sides reproduced all 792 decisions and the generated Markdown and JUnit reports.

After independent review, the installed wheel passed the three live isolation checks. Six synthetic PRs and their replays ran 12 jobs with a median of 4.701 s and a maximum of 5.329 s. The actual comparison and publication scripts ran locally on documentation, regression and absent-dependency inputs. The regression remained visible as an advisory block and the missing dependency failed the check with exit 2. These checks exercise scripts locally. The split workflows have not run on GitHub.

The full weekly sweep used `6d9d8ea` on both sides with qdrant-client 1.20.0 and 1.21.0. No other dependency pin changed. It ran for 248.085 s and requested dependency review with exit 3. The final evaluator rescored the saved observations after review. All 792 decisions matched the stable comparison.

The independent review reproduced a wrapped transport failure that could be mistaken for a pre-existing query error. The revised evaluator checks both indexes for wrapped connection failures and timeouts. Identical `DocumentStoreError` responses containing `Deadline Exceeded` now give exit 2. Additional tests verify full mixed-write acceptance, subsequent capability loss, a failed scalar control despite a correct primary scan, worsening partial results, stable comparison of random index names and preservation of invalid mapping diagnostics. The reviewer reran 92 focused tests. The development environment, locked environment and fresh wheel installation each passed 186 unit tests. Ruff, actionlint and the installed CLI smoke check passed.

The final wheel ran the manual comparison script locally in 251.575 s. It reproduced all 792 decisions above, with the installed harness digest matching both sides. The advisory script accepted the review request (CLI exit 3), published the full summary and returned 0. JUnit contained 793 entries including the gate, with zero errors, zero failures and 152 advisory skips (63 pre-existing failures, 88 inapplicable operations and one review request). All six mapped cases ran on both revisions. No owned test containers remained.
