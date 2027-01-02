# Phase 8 — Verify review artifacts and surface persistent regressions

**Local exit checks passed.** See the [implementation and verification record](PHASE8_RESULTS.md).
The original assessment covers the repository at
[`860cb19`](https://github.com/RobertWei3/filter-diff/commit/860cb19f8f3fddf8f1d1fa1bc8c908ae06735f50).
The GitHub Actions evidence below tested `cb741ca`. The later commit
recorded the results. The implementation started at the same planning revision.

**Goal.** Given a Full or SDK review ZIP and independent evidence of its
origin, a maintainer can verify it offline, identify a regression that
survived several commits and reproduce the affected case. A reviewer can
tell whether the job ran, what the CLI decided and why a check blocked.

## Current position

| Capability | Demonstrated | Remaining limit |
|---|---|---|
| [Catalog](PHASE1_RESULTS.md) and [portability](PHASE2_RESULTS.md) | CLI and pytest agreed on 161 required decisions across seven stores. Three Qdrant paths run in two modes. | The original single-index exercise had six incomplete mixed-type cases. The [split-index controls](PHASE3.md#mixed-author-mappings) test each type separately. LangChain lacks the comparable full scan. |
| [Review](PHASE3.md#actions) | Isolated workers, trusted cases, replay commands and separate outcomes for regression, incomplete evidence and review. | Advisory Actions jobs can succeed on CLI exits 1 and 3. A parent comparison alone can label yesterday's regression pre-existing today. |
| [Behavior and compatibility](PHASE4_RESULTS.md) | Six behavior suites, mutation controls and a [1,432-row offline report](PHASE5_RESULTS.md). | Counts span different populations. The site remains unpublished. Managed File Search remains untested. |
| [History and diagnosis](PHASE6_RESULTS.md) | Four hosted pairs, 5,264 paired observations and private receipt-based verification. The 69 failure keys share 50 fingerprints. | The historical ZIP importer recognizes four specific archives. Local receipts and bundled history have different trust rules. |
| [Investigation](PHASE7_RESULTS.md) | 433 unit and 14 live tests passed. Probes isolated Qdrant empty OR, Chroma write loss and leaf-only queries, and Weaviate schema effects. Two 512-scan searches agreed. | Both search paths used embedded Qdrant and a narrow grammar. No new failure in 64 seeds gives no guarantee for other operations, engines or inputs. |

**Open findings.** The 69 pre-existing failures comprise 43 exceptions,
20 wrong ID sets and six storage changes. By diagnostic category, 51 are
unknown, 12 involve translation and six involve storage. These are two
views of the same keys. Chroma and Weaviate account for 37 of the 51
unknowns. The [flat-only Chroma witness](repro/phase7/chroma/README.md)
remains a compatibility question. The [empty membership control](repro/phase7/membership/README.md)
recovered between qdrant-haystack 14.0.1 and 14.0.2. The native empty OR
mismatch persisted across all three tested SDK versions. Fresh observations
cannot supply missing historical calls. Neither unknowns nor known
failures are a count of upstream bugs.

**Why this comes next.** Phase 7 needed a private script to check the
two [hosted reviews](PHASE7_RESULTS.md#github-actions-reviews). Repeating
that check produced a different order of otherwise identical changes.
The current [archive verifier](../src/filter_diff/history/archive.py)
has a fixed corpus, a fixed release comparison and five expected members.
The [report writer](../src/filter_diff/review/report.py) can also emit
failure fixtures. A routine verifier must cover the first real regression
as carefully as the two advisory examples. Adding more cases first would
increase the amount of evidence requiring manual review.

## Order and scope

| Priority | Milestone | Dependency | Deliverable |
|---|---|---|---|
| P0 | 8A. Reproduce two known reviews | Existing Phase 7 archives | Offline wheel command and deterministic report |
| P0 | 8B. Verify a new run | 8A scoring and input checks | Explicit trust inputs, complete failure artifacts and safe retries |
| P1 | 8C. Track a persistent regression | Two verified sides from 8B | Directional baseline comparison and per-case evidence |
| P1 | 8D. Apply the verdict | 8B verdict contract, 8C scenarios | Read-only workflow summary and opt-in regression check |

P0 blocks use on new evidence. P1 completes the maintainer workflow.
All four milestones and the final checks are required. Start with this
repository's Full and SDK matrices. Keep partial PR selections on the
existing review path. The commands below require the Phase 8 implementation.

## 8A — Reproduce the Phase 7 hosted reviews

1. Begin with Full #14. Record the existing importer's rejection of this
   unpinned ZIP in a disposable directory. Preserve that behavior. Add an
   explicit offline verification path to the [history CLI](../src/filter_diff/history/command.py),
   for example `filter-diff history verify --from full.zip --run 53121203173 --out check`.
   Ship reviewed reference metadata with the wheel, including full commit
   IDs, harness and catalog hashes, lock digest and evaluation policy.
   Keep ZIPs private.
2. Validate the selected run, archive size and SHA-256 before opening
   members. Reuse [bounded decoding](../src/filter_diff/compat/evidence.py),
   [controller scoring](../src/filter_diff/history/archive.py) and the
   existing report renderers. Preserve original bytes and distinguish
   the recorded harness from the installed verifier. Do not execute
   archive content, extract paths, fetch dependencies or launch Docker.
3. Rebuild both sides and every decision. Check original JSON, JUnit and
   Markdown against the recorded format. Write a separate verification
   summary with source IDs, axis, environment, coverage, original exit,
   independently derived verdict and per-key changes. Sort change rows
   by target, operation, dataset and case. Preserve hit order, page order,
   operand types and duplicate observations inside each row.

| Reviewed input | Artifact | ZIP bytes | SHA-256 |
|---|---:|---:|---|
| [Full #14](https://github.com/RobertWei3/filter-diff/actions/runs/53121203173) | 18395200575 | 755525 | `fe8700eb8d7c748625906795675cca9bd13b350cab531746a2a6d54db944ab66` |
| [SDK #16](https://github.com/RobertWei3/filter-diff/actions/runs/53143177936) | 18403712195 | 755663 | `95f336d1f86aa2fb596ac7300099d3b884082d5cd54f3a0c77ea7529d3576cfc` |

Use the retained copies under `report/phase7/hosted.PNlrKUPN/` if available.
An unavailable original leaves this check incomplete. A newly dispatched
run has a different identity. Never substitute it for a missing archive.

**Exit tests**

- From outside the checkout, use a clean base wheel without credentials,
  integration packages, network or running services. Full compares
  `eee605d` to `cb741ca`. SDK holds `cb741ca` fixed and changes only
  qdrant-client 1.20.0 to 1.21.0 among 140 pins. Verify full SHAs,
  Qdrant server 1.20.0, 12 targets and seeds 1–64 on both runs.
- Each command returns 3. Reproduce 1,131 unchanged, 69 pre-existing,
  116 inapplicable and zero blocking or incomplete decisions. Each side
  has 795 passes, 336 observations, 69 failures and 116 exclusions.
  Match the 69 historical keys and fingerprints. Report two ties and two
  approximate changes for Full, three ties and two approximate changes
  for SDK. Verify exact controls and preserve every changed ID and score.
- Run twice with different Python hash seeds and output paths. Canonical
  summaries must match byte for byte. Keep timestamps and local paths
  outside that comparison. A changed score, type, page or hit order must
  remain detectable. The four original pairs still reconcile to 5,264
  observations. Neither verification writes to the historical store.

## 8B — Verify new evidence and handle failure paths

1. Support a trusted, separately supplied run record for new ZIPs. Bind
   repository, workflow and trusted revision, run ID, attempt, artifact ID,
   size, digest, axis, base and head, controller, catalog, lock, server,
   seed plan and expected coverage. Document how to collect the record
   from trusted run metadata and reviewed configuration. Never derive
   authority from an adjacent file or values asserted inside the ZIP.
   Describe which facts still depend on the trusted runner. Preserve the
   [separate receipt protocol](PHASE6.md#offline-reproduction) for local
   runs. Feed both formats through the same scoring checks and keep their
   source types visible.
2. Validate the actual plan and both raw frames independently. Check
   requested and observed versions, imports, SDK parameters, selectors,
   pages, IDs, scores and read-backs. Recompute advisories from trusted
   inputs. Use the base exception policy and evaluation date applicable
   to that run. Reject unsupported policy or schema versions explicitly.
   A verified wrong result is a finding. Missing proof is incomplete.
3. Derive allowed failure fixture names and contents from rescored rows
   and trusted inputs. Preserve archive size, member and expansion bounds.
   Report completed violations from partial evidence separately. Only
   publish a complete verification record after all checks pass.
4. Give each run attempt its own immutable identity. Reuse the existing
   [atomic write checks](../src/filter_diff/history/engine.py). Identical
   retries converge. A conflicting retry cannot overwrite prior evidence.

**Exit tests**

| Input or fault | Required result |
|---|---|
| Clean pair, unchanged known failure or verified repair without an advisory | Exit 0. Preserve the individual decisions and remaining failures. |
| Unexcepted new violation, worsening, changed failure or lost required capability | Exit 1. Verify the exact affected key, fixture and replay. A simultaneous advisory cannot hide it. |
| [Base exception](PHASE3.md#approved-exceptions) with no other changes | Matching new regression on the last valid UTC date is excepted, exit 0. The next day it blocks, exit 1. An expired match on a pre-existing failure requires review, exit 3. |
| Missing side, job timeout, incomplete page, mismatched identity or unsupported plan | Exit 2. Retain independently confirmed violations. No complete record or baseline eligibility. |
| Valid coverage, dependency or exploratory change requiring review | Exit 3. Name the reason and changed inputs. Keep legal ties and ANN measurements separate from violations. |
| Wrong attempt, swapped pair, duplicate key or member, unsafe path, extra or missing fixture, changed report or invalid numeric type | Exit 2, including when adjacent metadata was regenerated. Exercise inner validation with independently authorized test inputs. |
| SIGTERM after the first side, duplicate concurrent writers, then two retries | No partial success. The final canonical result matches a clean run. A conflicting writer fails without changing it. |

Exercise all four exits on new controlled inputs without editing a pin
table. Verify precedence **2, 1, 3, 0**. Test at least one real comparison
with a deliberately broken test adapter and one with a successful repair.
Keep injected evidence separate from observations of real integrations.

## 8C — Detect regressions that persist across revisions

1. Extend the existing local `history compare --baseline ... --candidate ...`
   path to accept verified sides from 8B. Recheck the original evidence
   against its trust inputs before use. Reject a detached summary alone.
   Reuse [directional comparison](../src/filter_diff/history/engine.py)
   and [diagnosis](../src/filter_diff/history/diagnosis.py). Keep the
   original pair verdict and the reference comparison separate. Never
   auto-promote the latest successful workflow or change a bundled pin.
2. Check input, contract, capability, runtime and seed compatibility first.
   Compare by the full four-part key. Show changed dependencies, legal
   ranking variation, lost coverage and missing proof separately. Require
   positive read-back evidence before calling storage loss fixed.
3. For each change, show the baseline, candidate, expected and observed
   values, first evidenced divergence, uncertainty, source pointers and
   a locally reproducible command built from validated inputs. Never
   execute an artifact's replay string. Demonstrate lookup of the Chroma
   dotted-path question and the Qdrant membership control without changing
   any historical classification.

**Exit tests.** Use one controlled sequence with a fixed contract and
environment. With no other changes or advisories, show both views.

| Revision | Adjacent comparison | Against explicit reference A |
|---|---|---|
| A passes | Reference | Reference |
| B loses a required ID | A → B regression, 1 | Regression, 1 |
| C still loses the same ID | B → C pre-existing, 0 | Still regressed, 1 |
| D restores it | C → D fixed, 0 | Unchanged pass, 0 |

Reverse the repair and require a regression. Replace one failing key with
another while keeping the failure count constant and detect both changes.
Keep two distinct keys with a shared fingerprint. Refuse a missing selected
reference, stale input or incompatible plan with exit 2. A legal tied hit
may move. An out-of-filter hit, invalid score or failed exact control must
still block. Verify JSON, Markdown, JUnit and process status agree for
each view. Document the command that selects each view.

## 8D — Make the review decision visible in Actions

1. Keep the [existing triggers](../.github/workflows/matrix.yml),
   read-only permissions, isolation and advisory defaults. Add a compact
   summary showing execution status, comparison exit, decision counts,
   reviewed SHAs, SDK versions and the evidence link. Label the comparison
   reference explicitly. Scope the Actions check to the pair the controller
   actually tested. State that comparison against a separate long-term
   baseline is available through the offline command in 8C.
2. Offer an opt-in `fail-on-regression` input for manual matrices and
   trusted reusable callers. Check the trusted controller result against
   the downloaded report and its digest. Evaluate the gate after artifact
   upload and summary publication. Keep the job name stable. A proposal
   cannot opt itself out of enforcement or approve its own exceptions.
3. Scope concurrency so Full and SDK runs on the same ref can both finish.
   Preserve cancellation for superseded runs on the same axis and PR.

**Exit tests.** Run the actual workflow step logic against controlled
results in [workflow tests](../tests/test_review_workflow.py). Verify the
summary and artifact for every outcome. No secrets, write tokens, external
messages or branch protection changes are needed.

| Controller result | Default advisory | Opt-in check |
|---|---|---|
| 0 | Success | Success |
| 1 | Success with blocking verdict visible | Failure with fixture and replay |
| 2, missing job, failed download, bad digest or inconsistent result | Failure | Failure |
| 3 | Success with review required | Success with review required |

Exit 3 never records human approval. Preserve existing documentation-only
PR behavior. Test both concurrency axes and the unchanged PR cancellation
rule. A failed summary or missing evidence cannot produce a passing gate.

## Execution and closure

- At implementation start, inspect HEAD, working tree, the applicable
  instructions and `report/phase8/STATUS.md`. Record the actual starting
  revision separately from the planning snapshot. Begin with 8A Full #14.
  After each milestone save commands, exit codes, source and dirty-tree
  identity, lock, fixture and artifact hashes, paths, open questions and
  the next unchecked step. Resume only after verifying those identities.
- Run focused tests first, then `ruff check .` and `python -m pytest -q`
  under [the review lock](../ci/review.txt). Account for the 433 Phase 7
  tests and investigate new skips. Repeat the clean-wheel verification,
  the [Phase 7 offline baseline](PHASE7.md#baseline-check), the six
  [synthetic review scenarios](../scripts/verify_review.py) and the 14
  [live isolation and integration tests](PHASE7_RESULTS.md#final-checks).
  Use bounded deadlines, disabled telemetry and owned disposable resources.
  Check cleanup on success, assertion failure, timeout and interruption.
- Run fresh Full and SDK reviews on the actual candidate with 64 seeds.
  Record both source identities and verify every delta, including fixes.
  Use committed subjects or a separately verified snapshot of all changes.
  Exercise the new verifier on both outputs. Require 12 targets per run,
  zero incomplete decisions, zero blocking regressions and a documented
  disposition for each advisory. Reconcile all 1,316 original keys per
  pair, including evidence of any repaired storage loss. Review the
  implementation and trust boundaries, fix findings and repeat affected
  checks on the final tree. Keep hosted runs distinct
  from local equivalents. Obtain authorization before pushing, dispatching
  hosted workflows, filing upstream reports, deploying or publishing.
- Write `docs/PHASE8_RESULTS.md` with a verdict and evidence for every
  required check, known limits and exact reproduction steps. Scan reports
  for secrets and private paths. Keep raw archives, logs and receipts in
  ignored directories. A missing required check leaves Phase 8 open.

**Deferred (P2).** Expand discovery to a genuinely independent backend
after the same expression grammar and controls are available. Investigate
remaining Chroma and Weaviate rejections with independent boundary traces.
Use the [predeclared ANN design](PHASE6.md#ann-design-predeclared) for any
recall study. Dashboard work, public hosting, managed File Search, baseline
promotion and enforcing repository rules require separate decisions.
