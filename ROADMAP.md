# filter-diff development roadmap

Build a tool that can reproduce a storage bug locally, explain which operation changed, and check the same behavior on a pull request. Start with Haystack metadata filters. Expand to other frameworks only where the operation and its expected result can be defined precisely.

**Status** — Phases 1–8 are complete within their documented scope.
The [Phase 8 hosted reviews](docs/PHASE8_RESULTS.md#github-actions-reviews)
and offline verification agreed on all 1,316 decisions per matrix.
Both retained 69 known failures with no blocking regressions or
incomplete cases. A phase closes only when its exit tests have saved evidence.
Interface examples describe the intended behavior of the released tool.

| Phase | User-visible outcome | Evidence required to close |
| --- | --- | --- |
| 1. [Unify the two tools](docs/PHASE1.md) | Run shared Haystack cases locally or in an integration test | [Case inventory, seven integrations, two historical failures and fixes](docs/PHASE1_RESULTS.md) |
| 2. [Compare frameworks](docs/PHASE2.md) | Trace one Qdrant query through multiple clients | [Reproducible local and server results on three paths](docs/PHASE2_RESULTS.md) |
| 3. [Review PRs](docs/PHASE3.md) | Identify regressions in a proposed change | [Clean, broken and incomplete comparisons](docs/PHASE3_RESULTS.md) with separate CLI and workflow outcomes |
| 4. [Test more behaviors](docs/PHASE4.md) | Detect inconsistent operations and weak tests | [Independent invariants, minimized examples and a mutation report](docs/PHASE4_RESULTS.md) |
| 5. [Extend coverage](docs/PHASE5.md) | Find the tested capabilities of a particular stack | [Versioned, reproducible compatibility matrix with links to evidence](docs/PHASE5_RESULTS.md) |
| 6. [Diagnose failures](docs/PHASE6.md) | Compare verified runs and replay reduced failures | [Four historical pairs, two live matrices, controlled ANN and release experiments, isolation and cleanup](docs/PHASE6_RESULTS.md#final-acceptance) |
| 7. [Investigate filter failures](docs/PHASE7.md) | Isolate causes, search new inputs and replay findings independently | [51-key inventory, controlled probes, repeated discovery, release checks and standalone reproductions](docs/PHASE7_RESULTS.md) |
| 8. [Verify review artifacts](docs/PHASE8.md) | Check a downloaded matrix, trace persistent regressions and act on the verdict | [Two historical replays, explicit baseline comparisons, tested enforcement options and verified Full and SDK runs](docs/PHASE8_RESULTS.md) |

## Design decisions shared by all phases

- Keep one repository and one case catalog. The CLI and pytest integration consume the same fixtures and expectations where semantics match. Keep framework-specific setup and assertions in Python.
- Identify a run by framework, integration, backend, operating mode, source revision, dependency versions, case revision and configuration. Distinguish a local client from a database server. Keep credentials and real customer data out of fixtures and reports.
- Record three separate facts. What did the implementation do? Did that satisfy a documented expectation? Did the behavior change since the baseline? Two implementations can agree and both be wrong.
- A difference is evidence for investigation. Require an explicit rule and a declared capability before treating a difference as a contract violation. Record unsupported, untested, failed setup and successful execution separately.
- Use synthetic documents and deterministic vectors. Any destructive test must own its isolated resources and verify cleanup. No ordinary PR job needs a paid model or a production connection.

## Phase 1 — Unify the Haystack test tools

**Goal** — A developer can run one case against a selected store, see exactly which IDs were missing or unexpected, and use the result as a reliable process exit status.

### Current implementation and reproduction

The default catalog runs 24 comparisons. Three cases enforce exact IDs in check mode. They cover a positive control (`eq-string`), empty membership (`in-empty-list`) and nested lookup (`nested-key`). The other 21 comparisons remain exploratory. The [20 kit scenarios](docs/CASE_INVENTORY.md) are available via `--suite kit`. Use `--suite all` for all 44 comparisons and 23 explicit checks. Per-store limitations remain visible while every check runs.

**Acceptance evidence** — The CLI and pytest paths agreed on all 161 required decisions across seven integrations. Of those, 109 passed, 46 violated an expectation and six could not load a mixed-type fixture. The 46 include 14 incorrect ID sets and 32 exceptions. The remaining 147 exploratory results are recorded separately. An installed wheel loaded all four fixtures outside the checkout. A missing integration returned 2. Concurrent pgvector runs survived independent SIGTERM and SIGINT cleanup checks, including owned volumes. Both historical comparisons below reproduced the specific failures and fixes.

Run from an editable checkout with the Haystack, FAISS and Qdrant dependencies installed. Use a trusted local integration repository containing both fixes and their parents.

```bash
python -m pytest -q
OMP_NUM_THREADS=1 filter-diff run --check --targets haystack/faiss,haystack/qdrant --out report/local
python scripts/replay_regressions.py /path/to/haystack-core-integrations
```

The second command tests installed integrations and can fail on affected versions. The replay checks four separate runs and succeeds only when the historical failures and fixes match the table in section 1.4. Find each run under `report/replay/<store>/<commit>/`. The directory names identify the actual integration source. The versions table reports installed distributions, which can differ from the exported source in a replay.

### 1.1 Consolidate without losing coverage

1. Preserve the existing [24 YAML cases](cases/core.yaml), stable case IDs, target keys, CLI commands, Markdown report and JSON fields. Keep the original kit available during migration. Inventory its 20 drafts by test name, data, expected result and destination. The inventory must account for nine nested-field tests, two empty-list tests, three empty logical groups, two nested logical groups and four strengthened tests.
2. Merge cases only when the data, operation and assertion are equivalent. For example, a flat-key lookup and an interrupted nested path need different fixtures. Give each retained scenario a stable ID. Map each original test to a shared case or an explicit pytest-only test with a reason.
3. Start with the two known regressions. Give `nested-key` and `in-empty-list` explicit expected document IDs and keep the live InMemory outcome alongside them. Add a positive match as a control. Preserve an empty expected set as a real assertion. Reject duplicate IDs and references to unknown documents.
4. Provide a small pytest integration that accepts the upstream store fixture and respects its document comparison and skip rules. Run it in a disposable checkout or from an installed package. Remove the kit's dependence on copying files into a developer's checkout and parsing pytest console output.

### 1.2 Make incomplete runs visible

- Keep `filter-diff run` suitable for exploration. Add an opt-in check mode for explicit expectations. An exploratory difference stays visible in the report. A target that silently returns incorrect IDs, raises an unexpected exception or refuses a required operation fails that check.
- Use exit **0** for all required checks passing, **1** for a completed run with a violation and **2** for invalid input or incomplete coverage. Incomplete takes precedence. An empty selection, no applicable checks, a missing required package, a failed reference or a rejected required fixture must never produce a green check.
- Separate write rejection, read-back loss, translation errors and query results. Include expected IDs, actual IDs, exception class, affected field and source revision when available. A changed field on write is evidence that the query may have received different data.
- Emit `report.md`, `results.json` and `junit.xml` for CI runs. Use a stable target and case ID per assertion. Test that the same decision and counts appear in each report and the exit code. Verify packaged default cases from outside the source tree.

### 1.3 Run the supported stores safely

| Execution group | Targets | Required behavior |
| --- | --- | --- |
| Reference | Haystack InMemory | Validate fixture integrity and compare against explicit expectations |
| Embedded | FAISS, Chroma, Qdrant | Fresh store or collection per run, deterministic inputs, no external account |
| Docker | pgvector, Elasticsearch, OpenSearch, Weaviate | Pinned images, readiness checks with deadlines, unique resource names and cleanup on failure |

Declare capabilities per target and mode. An unsupported optional case needs a reason. A previously required case cannot disappear through an adapter skip. Install conflicting dependencies in separate environments. Record exact package and server versions. Keep database ports local and never delete a pre-existing container or volume. Run two copies concurrently to check isolation.

### 1.4 Replay real regressions

Use a local clone of `haystack-core-integrations`. Export each integration's source at the parent and fix revision into separate temporary directories. Load the exported module in a fresh interpreter and verify its file path. Hold the case file, harness and dependencies constant. Record the tested Git SHA separately from installed package metadata.

| Upstream fix | Before the fix | After the fix |
| --- | --- | --- |
| [FAISS #4397](https://github.com/deepset-ai/haystack-core-integrations/pull/4397), `2c67c4d9e` | `nested-key` misses document `e` | Returns exactly `e` |
| [Qdrant #4346](https://github.com/deepset-ai/haystack-core-integrations/pull/4346), `01d363fb8` | `in-empty-list` returns all five documents | Returns no documents |

**Exit tests** — All 44 input entries have a documented destination. The CLI and pytest paths agree on shared cases. All seven integrations have a recorded run against the reference, with unsupported features explained. The two replays fail for the expected IDs before each fix and pass afterward. A missing target returns 2. A clean wheel install finds the default suite. Interrupted Docker runs leave no owned resources. Keep cross-version PR selection for Phase 3.

## Phase 2 — Prove portability on Qdrant

**Goal** — Given an unexpected match, a developer can determine whether it also occurs through a second framework and the native client.

1. **Define comparable operations.** Start with exact metadata equality, membership, missing fields and a nested key. Define a separate operation for filtered vector search. A complete metadata scan can compare exact ID sets. A top-k search checks membership, limits and ordering only when the query makes them deterministic.
2. **Implement three paths.** Reuse Haystack, add LangChain's Qdrant integration and the native Qdrant client. Feed every path the same logical documents, stable ID mapping and fixed vectors. Normalize payload prefixes explicitly. Preserve the translated filter in evidence. An adapter must never silently fall back to filtering returned results in Python.
3. **Run both modes.** Test embedded Qdrant and a pinned Qdrant server. Give each path an isolated collection. Record payloads after writing, exhaust pagination for scans and wait for writes to become visible within a deadline.
4. **Explain differences.** Report the operation, normalized inputs, actual ID sets, missing and additional IDs, relevant capability and first observed divergence. A native result helps narrow the investigation. It does not establish a universal standard.
5. **Publish an adapter guide.** Document the smallest implementation needed, how to declare unsupported operations, and how to run contract tests against a fake and a real store. Add a second backend only after this path works end to end.

**Exit tests** — Produce a six-row report covering three clients in two modes. Every row runs a positive and a negative control through at least one comparable operation. Mark an unavailable scan as inapplicable. Inject a broken field mapping into one test adapter and show that only that path diverges. Repeat a run with different collection names and obtain the same logical results. No external embedding call is required.

**Acceptance evidence** — Two complete CLI runs used 48 distinct collections. Each run covered 230 applicable assertions, 210 exploratory observations and 88 unavailable LangChain scan cells. All six paths passed the positive and negative controls. The 18 failed assertions remain visible in [the results](docs/PHASE2_RESULTS.md). A test-only LangChain mapping fault changed exactly one vector result. Three report formats agreed, including incomplete coverage tests. Concurrent and interrupted services were checked separately. See [adapter contracts](docs/ADAPTER_GUIDE.md) and [reproduction steps](docs/PHASE2.md).

## Phase 3 — Review pull requests

**Goal** — A maintainer sees which behavior the PR changed, its impact and a command that reproduces it locally.

**Local evidence** — The first manual GitHub Actions run flagged six
incomplete cases. Local validation of the split workflows covered all
792 cells with zero incomplete cases. The CLI blocks regressions. The
[workflow](docs/PHASE3.md#actions) reports them in advisory mode.

1. **Select work.** Map changed integration files to target keys. Changes to shared evaluation logic or fixtures select all affected targets. Unknown dependencies trigger a conservative fallback. Keep a stable summary check even for documentation-only changes and explain why no relevant work was selected.
2. **Build a fair comparison.** Run base and proposed revisions in separate environments using the same trusted case revision and pinned dependencies unless the dependency change is itself under review. Verify imported source paths. Record both SHAs, the test configuration and image versions. Reject stale baselines or incompatible case revisions.
3. **Classify changes.** Compare target, operation, case and actual outcome. A failure that changes from one missing ID to every document is a worsening even if both versions fail. Track approved exceptions by case, owner, reason and review date. Require review for changes to expectations or coverage.
4. **Report and integrate.** Start with a reusable workflow and read-only GitHub Actions job summary. Upload JSON, JUnit, Markdown and a minimal fixture for each new failure. Include a local replay command. Start in advisory mode. Repository maintainers can make the stable summary check required once its behavior is reliable.
5. **Control cost and permissions.** Run fast local tests on every relevant PR, affected Docker targets on integration changes, the full stable matrix nightly and version sweeps on a schedule. Cancel superseded runs. Run untrusted code on disposable runners without secrets. Keep credentialed cloud checks in a separate trusted workflow.

| Base → proposed result | Review decision |
| --- | --- |
| Passing → violates a required expectation, or a required capability disappears | Block and show evidence |
| Existing failure → same failure | Report as pre-existing |
| Existing failure → passes | Mark fixed |
| Undefined semantics → different observable result | Flag for review |
| Missing job, timeout, failed setup or missing baseline | Mark incomplete and withhold approval |

**Exit tests** — Exercise a clean PR, a deliberate regression, a known failure, a fix, a missing dependency and a documentation-only change in a test repository. Verify the summary, artifact contents, exit code and rerun command for each. Measure median and slowest job duration before setting time budgets. Do not require an external repository to install the tool to validate this phase.

## Phase 4 — Expand the behaviors under test

**Goal** — Detect errors even when no independent reference implementation exists, and measure whether existing tests catch them.

| Suite | Concrete experiment | Failure evidence |
| --- | --- | --- |
| Storage fidelity | Write and read nulls, booleans, integers, floats, lists, nested objects, Unicode and duplicate IDs | Field path, original value and type, stored value and type, duplicate policy |
| Cross-operation consistency | On fresh identical snapshots compute matching IDs, count, update and delete | Count mismatch, changed non-matches, wrong remaining IDs or altered unrelated fields |
| Retrieval | Supply fixed vectors and filters at initialization and call time, then exercise replacement and merge policies | Returned IDs outside the filter, lost constraints, excessive result count or invalid exact ranking |
| Generated cases | Generate bounded filter trees and small document sets with a reproducible seed | Seed, reduced documents, smallest failing expression and replay command |
| Metamorphic checks | Reorder AND operands, repeat an identical condition and add an irrelevant document under defined semantics | Original and transformed inputs with the violated relation |
| Mutation testing | Run a selected suite against test doubles that ignore filters, return nothing, drop NOT or replace AND with OR | Killed, surviving, invalid and equivalent mutants with the responsible test names |

Start with count versus matched IDs. Add updates and deletions only on resources created for that test. Verify the expected matched set independently when possible. A consistently wrong filter can otherwise make every operation appear correct. For approximate retrieval, separate filter correctness from recall and avoid exact ordering requirements for ties.

**Exit tests** — Demonstrate a failing example for each suite and a passing control. Reproduce a generated failure from its seed and promote the reduced case into the catalog. Show that the strengthened tests detect an implementation that ignores filters. Exclude invalid and equivalent mutants from the score with recorded reasons. Verify teardown after a forced assertion failure. Keep generated runs bounded for PRs and run larger searches on a schedule.

**Local evidence** — The six Qdrant paths completed [496 positive checks](docs/PHASE4_RESULTS.md#evidence-hardening), including two spread-vector controls, with 28 explicitly unavailable operations. Each suite has a negative control and replay. Seed 1 reduced to [one document and one comparison](cases/generated.yaml). All four viable mutants were killed on each path. A deliberately weak selection killed only two. The [verifier](scripts/verify_behaviors.py) checks the controls, artifacts, classifications and replays. The original 44-case suite remains unchanged.

## Phase 5 — Expand the ecosystem and publish compatibility evidence

**Goal** — A developer can look up a specific framework, integration, backend, version and mode and see which behaviors have actually been tested.

**Local evidence** — The [offline export](docs/PHASE5_RESULTS.md) covers
1,432 rows. The site remains unpublished and managed File Search remains
untested.

1. **Expand one axis at a time.** Reuse the Qdrant comparison for LlamaIndex, then add a second shared backend such as Chroma or pgvector. Add a native SDK path when it helps isolate translation or storage behavior. Require a capability declaration, reproducible environment, controls and cleanup tests for each path.
2. **Model memory separately.** For LangGraph, test namespace scoping, pagination and persistence where supported. For Google ADK, seed two synthetic users and applications with distinct records and assert scope on retrieval. Verify positive recall before treating an empty response as evidence of isolation. Keep Google File Search in a separate retrieval suite.
3. **Bound the version matrix.** Start with current and previous supported releases, a pinned server and one Python version. Record first observed failure and last observed pass. Narrow the version interval before claiming the exact release that introduced the change.
4. **Separate cloud validation.** Use explicit opt-in, scoped test credentials, disposable datasets, quotas, timeouts and cleanup. Show unavailable credentials as untested. Never infer managed-service support from a local emulator alone.
5. **Build a static compatibility report.** Generate a browsable matrix from versioned JSON. Each cell links to the case definition, result, package versions, reproduction steps and related issue or fix. Show passed, failed, unsupported, incomplete and untested counts separately. Display coverage alongside pass rate and compare only equivalent suites.

**Exit tests** — Generate the report locally from archived results without contacting a live store. Demonstrate a shared vector-store case, an isolated memory case, an unsupported operation and a version transition. Trace each displayed result back to its input and run. Ensure skipped checks cannot inflate the pass rate. Verify that reports contain no secrets or personal data. Publishing the site and enabling paid providers are separate deployment decisions.

## Phase 6 — Automated failure diagnosis and continuous regression analysis

**Complete locally.** Identify the first evidenced divergence, compare directional
runs without merging cases by fingerprint and provide independent replay.

### Exit tests

- 6A. Rebuild the trusted plan and audit both hosted pairs per generation.
  Match 69 keys across 5,264 paired observations, retaining ranking changes.
  Reject identity conflicts, damaged archives, missing coverage and drift.
- 6B. Explain each failure or explicitly bound the unknown. Verify ordered
  fault injections and independent Chroma, Weaviate and Qdrant probes.
- 6C. Shrink and twice replay a semantic and a storage failure with controls.
- 6D. Recompute the frozen ANN groups. Run at least 30 fresh default
  LangChain builds with paired clients and independent exact controls.
  Separate statistical warnings from hard violations.
- 6E. Verify five integration releases, two SDK controls and nonmonotone
  samples. Report only observed boundaries.
- 6F. Check offline wheel, privacy, compatibility, isolation and cleanup.
  Re-run full and SDK matrices on the actual candidate with 64 seeds.
  Complete two rounds of independent correctness and engineering reviews
  with regression evidence after changes.

Deferred (P2) — standalone dashboard and further ecosystem expansion.

**Acceptance evidence** — The [final review](docs/PHASE6_RESULTS.md#final-acceptance)
covers the Full and SDK comparisons on candidate tree `cadc515f`. Both retained
69 known failures across 1,316 decisions and introduced no blocking regression.
The dependency and scoring advisories were reviewed. The lower ANN recall
remains a recorded observation. The live isolation, timeout, interruption
and resource checks are complete. No release or baseline was promoted.

## Phase 7 — Root cause analysis and automated bug discovery

**Complete.** All [Phase 7 exit checks](docs/PHASE7.md) passed. The
[local experiments](docs/PHASE7_RESULTS.md#local-verification) accounted
for all 51 unknown historical keys and isolated fresh discrepancies.
The repeated 64-seed search found no new failures. The standalone
reproductions passed their clean-environment checks.

[Full #14](https://github.com/RobertWei3/filter-diff/actions/runs/53121203173)
and [SDK #16](https://github.com/RobertWei3/filter-diff/actions/runs/53143177936)
succeeded on `cb741ca`. Each covered 1,316 decisions and retained the
same 69 known failures, with no blocking regressions or incomplete cases.
Both comparisons returned CLI exit 3. The [review](docs/PHASE7_RESULTS.md#github-actions-reviews)
accepted the coverage and dependency changes without changing the baselines.

## Phase 8 — Verify review artifacts and surface persistent regressions

**Complete.** Phase 8 closed on 2027-01-02 UTC. All four
[milestones](docs/PHASE8.md) passed their exit checks. Maintainers can
verify a downloaded matrix offline, compare it with an explicit baseline
and opt into regression enforcement in Actions.

| Priority | Work | Exit evidence |
|---|---|---|
| P0 · 8A | Verify Phase 7 Full #14 and SDK #16 from an installed wheel | The wheel reproduced both reviews and all nine ranking changes. The four-pair ledger stayed identical. |
| P0 · 8B | Verify new comparisons against independently trusted run metadata | All four exits matched. Conflicting identities were rejected and interrupted retries converged. |
| P1 · 8C | Compare verified runs against an explicit baseline | A → C still flagged the regression after B → C classified it as pre-existing. A → D confirmed recovery. |
| P1 · 8D | Expose the verdict in Actions and offer opt-in regression enforcement | Local tests covered both modes. Incomplete evidence failed in both. The hosted runs preserved the advisory default. |

[CI #13](https://github.com/RobertWei3/filter-diff/actions/runs/53270380559),
[Full #17](https://github.com/RobertWei3/filter-diff/actions/runs/53270394876)
and [SDK #18](https://github.com/RobertWei3/filter-diff/actions/runs/53270397167)
succeeded on `e4d9c53`. Both matrices returned CLI exit 3, which the
installed wheel reproduced offline. Full flagged changes to coverage
and review rules. SDK flagged
the intentional qdrant-client 1.20.0 → 1.21.0 comparison. The
[verification record](docs/PHASE8_RESULTS.md#github-actions-reviews)
documents the advisories and unchanged baselines.

Further backend expansion, a separate ANN study, public deployment and
paid cloud checks remain deferred.
