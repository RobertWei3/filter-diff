# Local Phase 4 verification

See [evidence hardening](#evidence-hardening) for the latest acceptance run and the [upstream reproductions](#upstream-reproductions) for separate integration probes.

## Original environment

The controller used CPython 3.14.8 on macOS arm64, the [locked packages](../ci/review.txt) and Qdrant server 1.20.0. The installed wheel ran outside the checkout with 141 distributions checked. These are local results on the uncommitted implementation based on 68dd020. No hosted workflow was dispatched.

See the [subsequent filtered retrieval investigation](PHASE4_ANN.md) for the 200-index control experiment, changes to approximate retrieval checks and follow-up verification. The counts below describe the original run.

## Behavior verifier

The [verifier](../scripts/verify_behaviors.py) exercised Haystack 3.6.0 with qdrant-haystack 15.0.1, langchain-qdrant 1.1.0 and qdrant-client 1.20.0, both embedded and server modes. The positive run used 488 distinct non-mutation collections. It recorded 494 passes and 28 inapplicable cells. The verifier checked all three report formats, failure fixtures and six separate replay commands.

| Suite | Passed | Inapplicable | Native local negative control |
|---|---:|---:|---|
| Storage | 12 | 0 | Both cases detected a coerced boolean in the initial write |
| Consistency | 32 | 16 | Eight violations including actual non-target updates and deletions |
| Retrieval | 30 | 12 | Three exact queries leaked outside IDs |
| Generated | 390 | 0 | Seed 1 and its promoted fixture both failed |
| Metamorphic | 24 | 0 | Reordering lost a constraint |
| Mutation | 6 | 0 | Two survivors with equality alone |

Each path ran seeds 1–64 and the promoted regression. Seed 1 started with four documents and an OR containing AND. The expected scan was d2. Ignoring the filter returned all four IDs. After nine candidates, [one document with level 0 and one comparison with level 2](../cases/generated.yaml) still returned d0 instead of the empty set. This demonstrates a seeded test fault. No unmodified client failed that case.

## Mutation score

Each path killed four of four viable variants. Across six paths the score was 24/24. The equality-only control scored 2/4. The six invalid and six equivalent instances are excluded.

| Mutant | Classification on each path | Evidence |
|---|---|---|
| Ignore filter | Killed | positive, negative, conjunction, negation |
| Always empty | Killed | positive, conjunction, negation |
| Drop NOT | Killed | negation |
| Replace AND with OR | Killed | conjunction |
| Reverse AND | Equivalent | Commutativity on present scalar operands, verified by execution |
| Unknown operator | Invalid | Rejected by the grammar before execution |

## Findings and regressions

Haystack rejected duplicate IDs and preserved the old value. LangChain and Native overwrote the point. Indexed search respected filter membership. The final installed wheel observed Recall@2 of 0 on both Native and LangChain. Each path returned one valid point from the 2,048-point fixture. The expected exact IDs were p2046 and p2044. Earlier index builds measured 0.5 on both paths.

A separate same-index control compared exact retrieval to two approximate requests on each of four fresh collections. Exact retrieval returned p2046 and p2044 in that order on all four. Both approximate calls returned the same hits within each collection. Across collections the results varied.

| Client | First collection | Second collection |
|---|---|---|
| LangChain | p1930 | p2046, p2034 |
| Native | p2046, p2032 | p2046, p2024 |

The approximate search used an intentionally small full-scan threshold and synthetic dot-product vectors with a common direction. These observations establish neither a production recall rate nor an upstream filter defect.

The first full trusted comparison used 68dd020 on both sides with 64 seeds. It completed 1,314 decisions in 277.919 seconds, including 1,129 unchanged, 69 pre-existing failures and 116 unavailable cells. The original 792 query decisions retain 641 unchanged, 63 pre-existing failures and 88 unavailable cells. Six additional storage decisions expose Chroma dropping null or nested fields and Weaviate adding nulls or converting integers to floats. These are baseline observations. Attribution requires checking the integration's schema and conversion rules.

Phase 1 reproduced the two historical fixes. All 161 CLI and pytest checks agreed across seven stores with 109 passes, 46 violations and six write-related incomplete checks. The Phase 2 verifier confirmed two independent 528-cell runs with 212 passes, 18 known failures, 210 observations and 88 unavailable scans each. The Phase 3 verifier checked six synthetic comparisons and their replays. Live tests covered forced assertion teardown after a write, concurrent interruption, worker confinement, timeout cleanup and a broken proposal attempting to replace the evaluator.

## Review regressions

The two independent reviewers in each round counted some of the same issues. Counts below are per reviewer and include no P0 or P3 findings.

| Round | Review | P1 | P2 | Scope |
|---|---|---:|---:|---|
| 1 | Spec | 6 | 1 | Bootstrap, partial replies, non-finite mutation data, replay selection, SDK trace, public reads and mutation injection |
| 1 | Engineering | 3 | 2 | Bootstrap, worker and mutation evidence, SDK traces, workload identity and physical IDs |
| 2 | Spec | 1 | 1 | Legal vector variation during a failure and reproduction after shrink budget exhaustion |
| 2 | Engineering | 1 | 2 | Complete frames before normalization, installed dependencies and observed search parameters |

The first pair of reviews found overlapping evidence and compatibility gaps. Regression tests now exercise bootstrap with the old trusted CLI, malformed and interrupted worker frames, a failing third mutation control, non-finite observations, stale workload or environment digests, missing SDK conditions, public read-back conversion loss and duplicate physical IDs. Mutants run on private adapter instances with the original inputs. The generated negative control was also reproduced inside a synthetic untrusted revision. Its isolated shrink returned the same document, expression and expectation as the promoted fixture.

The old and new installed CLIs both completed a documentation-only comparison through the workflow shell step. The older harness printed a Phase 3-only warning. The new CLI selected four behavior seeds. The installed harness independently ran both the reduced YAML file and the promoted suite across all three local clients. Every applicable operation passed.

### Additional controls

A repeat on identical revisions exposed a diagnostic ordering bug. Weaviate returned the same nested object with a different key order. The original string comparison reported a changed failure. The corrected diagnostic orders object keys recursively while preserving arrays and strict numeric types. A dedicated test covers that distinction.

A larger local run with `filter-diff behaviors --suite generated --count 256` passed 771 checks across three paths, including the three promoted-case executions. A local dependency comparison on `eq-string` with four behavior seeds and qdrant-client 1.20.0 versus 1.21.0 returned advisory exit 3. Its 87 decisions comprised 70 unchanged, one existing Chroma storage failure and 16 inapplicable operations.

## Final verification

The second independent reviews identified five further issues. The controller now saves complete replies before normalization, binds the installed versions of all 140 locked packages, and checks SDK collection and search arguments. The reducer retries the original input when no candidate reproduces the failure. Review compares vector violations separately from legal tie or recall variation, including when another assertion already failed. The reviewers confirmed the fixes with targeted regressions.

The final wheel passed 255 unit tests and 14 live tests. The six synthetic PR scenarios and six replays took a median 4.919 seconds and a maximum 6.860 seconds. The behavior verifier again recorded 494 passes, 28 unavailable cells and six reproducible negative controls. Ruff and actionlint passed. The Python harness SHA-256 was `19a9c3dea930b42972ab40f77cc79cf12ae90dc8b35507cab0eea6fb1e6f4e53`.

The final full comparison took 307.899 seconds and returned 0. Both subject revisions were the immutable 68dd020 baseline. The controller and the behavior driver came from the new wheel. Rescoring both raw sides reproduced the 1,314 decisions and the Markdown and JUnit outputs. The 516 behavior decisions comprised 488 unchanged and 28 inapplicable. The 792 query decisions and six existing storage failures matched the breakdown above. No test-owned containers or labeled volumes remained. The synthetic PR experiments separately exercised the modified source and adversarial changes.

## Evidence hardening

The new local controller and driver were built from the working tree at `5bf8d7b` with uncommitted changes. The isolated review workers used the immutable subject `5bf8d7b`. The wheel matched the source files and all 140 locked dependencies. The wheel and its dependencies passed the environment check.

- The unit suite passed 280 tests. Another 14 live tests passed, including assertion cleanup, concurrent interruption, isolated worker timeouts, a deliberately defective subject and generated failure replay.
- The verifier recorded 496 passes across six Qdrant paths. Storage contributed 12, consistency 32, retrieval 32, generation 390, metamorphic testing 24 and mutation testing 6. The 28 capability exclusions comprise 16 consistency and 12 retrieval cells. All six negative controls and their replays exited 1. The strong mutation suite killed 24 of 24 viable mutants, excluding six equivalent and six invalid instances.
- The four-seed local check recorded 66 passes and 15 capability exclusions. The 256-seed local search recorded 771 passes including the three promoted cases.
- The Phase 1 CLI and pytest paths agreed across seven stores, with 109 passes, 46 failures and six incomplete mixed-shape checks. These totals match the [original matrix](PHASE1_RESULTS.md). The exploratory boolean/integer equality cases changed relative to the original embedded reference. InMemory returned `a` on Haystack 3.5.0 and no IDs on 3.6.0. In both captures FAISS returned `a`, while Chroma and Qdrant returned no IDs. The historical FAISS and Qdrant regressions each failed on the parent and passed on the fixed revision.
- Both Phase 2 comparisons reproduced 212 passes, 18 failures, 210 observations and 88 inapplicable cells each. All six Phase 3 synthetic scenarios and their replays had the expected decisions, exit codes and evidence.

Before independent review, the local full matrix exited 0 in 312.727 seconds. A second matrix changed only qdrant-client from 1.20.0 to 1.21.0 and exited 3 in 295.379 seconds for the explicit alternate environment. Each ran 12 targets and 64 seeds per Qdrant path. Both reproduced 795 unchanged passes, 336 unchanged exploratory observations, the same 69 existing failure records and 116 inapplicable cells. Recomputed decisions and regenerated Markdown and JUnit agreed with both runs. All 16 same-index exact controls returned the two expected hits. See the [ANN rerun](PHASE4_ANN.md#hardening-rerun) for the short spread response. No labeled test containers or volumes remained.

### Same exception with a missing point

The Qdrant Local regression injects the same scan error after a five-point write and after a write that drops the last point. The earlier evaluator returned only the exception. The new evaluator retains the missing point in `before_storage`. Repeating the five-point run still gives `pre_existing`. Dropping the point gives `changed_failure` and blocks the comparison.

The [full](https://github.com/RobertWei3/filter-diff/actions/runs/52229754931) and [SDK](https://github.com/RobertWei3/filter-diff/actions/runs/52231025663) hosted archives predate this patch. Offline re-evaluation reproduced all 1,316 decisions per run, all 69 failure records and byte-identical Markdown and JUnit. Replacing just the two scan observations in memory and clearing advisory reasons for the experiment reproduced exit 0 for identical failures and exit 1 for the dropped point. An ANN vector error with no index, snapshot, condition or request trace was rejected.

The installed review CLI was also exercised with the captured local worker replies and a single injected scan error per side. Equal errors exited 0. Dropping a point exited 1, created a YAML fixture and reported one JUnit failure. Removing the translated condition exited 2, retained the partial head file and reported one JUnit error. On real Docker indexes a separate fault in the exact request preserved the preceding ANN IDs and recall, while the failed control kept the outcome incomplete.

### Independent review follow-up

Both reviewers reproduced a filter change hidden by a framework exception after the SDK returned results. The driver now saves traces on exceptional exit. With Qdrant Local, changing a filtered scroll to an unfiltered scroll and raising the same exception retained all five IDs and blocked the change. A failed second page retained the first page and the second selector. An interrupted vector conversion with misranked SDK results was also detected.

The engineering review also reproduced an exception immediately after deleting every point. Unacknowledged writes now withhold approval because their effects cannot be verified. A rejected serializable mutation observation remains available even when the mutation score is invalid. These three regressions were reproduced before the follow-up fix.

Both reviewers independently verified the fixes using the final installed wheel. Each reran eight targeted tests. The final stable and SDK matrices took 326.859 and 326.809 seconds and exited 0 and 3 respectively. Both reproduced the full 1,316-decision breakdown and all 69 historical failures above. Rebuilding Markdown and JUnit from JSON reproduced both files byte for byte. The final run recovered the correct hits in 16 of 16 same-index exact controls and eight of eight spread searches. Four of eight original stress searches returned only one hit.

Five isolated comparisons using the final captured worker frames confirmed exit 0 for the same valid exception, exit 1 for a lost point or removed SDK filter, and exit 2 for a missing condition or an unacknowledged delete. The harness SHA-256 was `266d6a770afee91cfba8184eabadc55a0c57f9ef73b4df9a7bae00d7984ff1df`. Ruff, actionlint and dependency checks passed. No project-labeled test containers or volumes remained.

## Upstream reproductions

These diagnostic runs use the locked packages and preserve the original 44-case baseline. Both commands return 1 on the measured versions because they check the original expected ID sets. The Weaviate probe requires local Docker and emits one JSON record per completed configuration. Exit 2 indicates incomplete execution.

```bash
filter-diff run --targets haystack/chroma --cases docs/repro/chroma-path.yaml --check --out report/chroma-path
python scripts/probe_weaviate.py > report/weaviate.jsonl
```

### Chroma path collision

The [two-document fixture](repro/chroma-path.yaml) contains only flat metadata. InMemory and Chroma both read back the exact metadata and returned `top-only` for `team == search`. InMemory returned no hits for `author.team == search`. Chroma returned `top-only` again. With Haystack 3.6.0, chroma-haystack 6.0.2 and chromadb 1.5.9, the integration selects the last path component when stripping the metadata prefix. This can widen matches even without storage loss.

### Weaviate schema and negation

The [probe](../scripts/probe_weaviate.py) used four independent Weaviate 1.41.3 servers, weaviate-client 4.25.1 and weaviate-haystack 8.2.2. It varied the UTC suffix on stored dates and the tokenization of `name` independently. Every run used the 18 filterable documents. The positive AND matched only `foo0`. Native NOT returned the expected 17 IDs in all four configurations.

| Stored dates | Inferred type | Name tokenization | Haystack NOT | Expanded native NOT | Date hits on both paths |
|---|---|---|---:|---:|---|
| No offset | text | word | 15 | 15 | foobar0, foobar1, foobar2 |
| UTC | date | word | 15 | 15 | foo0, foo1, foo2 |
| No offset | text | field | 17 | 17 | foobar0, foobar1, foobar2 |
| UTC | date | field | 17 | 17 | foo0, foo1, foo2 |

With word tokenization, the expanded negation lost `foo1` and `foo2`. Field tokenization restored both. UTC dates independently restored the three expected 1969 matches. These results identify behavior sensitive to integration translation and schema inference. They do not establish a general server defect.
