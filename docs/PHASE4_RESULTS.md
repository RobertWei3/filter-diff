# Local Phase 4 verification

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
