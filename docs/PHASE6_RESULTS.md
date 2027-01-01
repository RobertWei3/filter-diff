# Phase 6 local verification

**Closed locally on 2027-01-01 UTC.** The [final acceptance](#final-acceptance)
covers tree `cadc515f4947d4a4d5757498a0a6ef72961e0044` against base
`e7c6ce9`. The documentation update recording this decision follows that
snapshot. No hosted run, release, managed gateway test or baseline promotion
is attributed to this candidate.

## Historical evidence

All four original hosted ZIPs rescored against the catalog. Each side had
795 passes, 336 observations, 69 failures and 116 exclusions. Each comparison
had 1,131 unchanged, 69 pre-existing and 116 inapplicable decisions. Of 1,317
JUnit entries, the 186 skips include one advisory. Phase 4 Full flagged
coverage rules. Phase 5 Full also flagged dependency inputs. Both sweeps
flagged the alternate environment. Each exited 3. Both sweeps changed only
qdrant-client 1.20.0 to 1.21.0 among 140 pins with Qdrant 1.20.0.

Across 5,264 corresponding observations the 276 failure pairs matched.
The 69 keys share 50 fingerprints. Exceptions account for 43, wrong ID sets
for 20 and storage changes for six. Counts by backend are Chroma 22,
Weaviate 21, Qdrant 18, pgvector five and one each for Elasticsearch,
OpenSearch and FAISS. Three legal ties and eight stress rankings changed.
The pre-commit tree 46adb9e8 is separate. The compatibility export has
1,432 rows and 77 failures including eight release observations.

## Initial local results

Locked CPython 3.14.8 on macOS arm64. The [commands](PHASE6.md) yield an
empty OR scan returning foo0 with should empty, despite an empty application
expectation. The positive page control passed. Chroma dropped e.nested
while a.tag survived. Reductions took 18 documents to one and five to two.
Two repeat checks each and independent replays reproduced the same violation.
The Chroma path probe separately matched top-only on both team and absent
author.team. No historical SDK trace is inferred from this later probe.

The five embedded Haystack releases show failures through 14.0.1 and
recovery at 14.0.2 through 15.0.1. All three SDK controls passed. The
release boundary is observational. Frozen ANN results give 160 main
builds, 640 paired reads and seven zero, 23 half and two full recalls
among 32 default LangChain builds, eight short. All 48 dependent rebuild
cycles yielded 17 zero and 31 half recalls combined. Session 43 includes
an ACORN miss. These figures describe the frozen sample only.

## Independent review round one

### Spec

| ID | Finding | Disposition and recheck |
|---|---|---|
| A1 P0 | Adjacent manifest could reauthorize modified history | Enforced the independent projection pin. Replacing the legacy pin fails. |
| A2 P0 | Missing packages and inconsistent SDK calls could pass rescoring | Exact package sets and controller trace scoring. Individually changed SDK IDs, selector, page count, version, vectors and filter rejected after member rehashing. |
| A3 P1 | Verified read-back repair flag lost | Retained the flag after independent inspection. Missing evidence remains incomplete. |
| A4 P1 | Framework loss after a completed SDK call appeared unknown | Tested conversion using observed SDK and framework arrays. No inferred server response. |
| A5 P1 | Interrupted comparison had no failure record | Separate incomplete receipts retain confirmed violations. A missing side cannot be admitted. |

### Standards

| ID | Finding | Disposition and recheck |
|---|---|---|
| B1 P1 | Independent pin ignored | Same counterexample as A1. |
| B2 P1 | Verified repair lost | Same boundary as A3. |
| B3 P1 | Runtime drift ignored | Compare actual images, server versions and package pins. Unknown version returns 2. |
| B4 P1 | Required scans could disappear | Required native exclusion is incomplete. The declared LangChain exclusion remains. |
| B5 P1 | Missing dependency could return violation code | Package and subprocess failures now return 2. |
| B6 P1 | Timeout bypassed cleanup | Terminate, allow bounded unwind, then recheck exact owner. Subprocess timeout tested with a simulated Docker interface. See the real timeout check below. |
| B7 P2 | Replay ignored control and operation | Require the exact synthetic payload before testing. |
| B8 P3 | Repeated lock parsing | Shared checked lock loader. |

Five spec findings, highest P0. Eight standards findings, highest P1.

## Independent review round two

Two new reviewers repeated key checks after the first fixes. Both confirmed
the projected ledger. New counterexamples showed that the first round was
insufficient for selector semantics, runtime attribution and interruption.

### Spec

| ID | Finding | Correction and counterexample |
|---|---|---|
| C1 P0 | Changed equality operand or string-valued exact mode accepted | Compare typed SDK operands, operator, framework and trace. Require the literal boolean true on every exact fixture. The original negative sample now rejects both changes. |
| C2 P1 | A later dataset masked an unknown server | Cross-check every dataset's version, image and lock before recording the target. |
| C3 P1 | Mapping plus dropped IDs reported conversion first | Use the observed field violation first and retain conversion as secondary. |
| C4 P1 | Flushed records lost before normalization | Score pending and interrupted records without SDK calls. The Chroma counterexample retains two scan failures and a storage loss, once per key. |

### Standards

| ID | Finding | Correction and counterexample |
|---|---|---|
| D1 P1 | Single selector drift | C1 plus explicit cross-run trace comparison. |
| D2 P1 | Runtime and import path drift | C2 plus exact module-to-path map for both source sides. |
| D3 P1 | SIGTERM escaped without receipt | Capture controller identity and incomplete evidence before propagating interruption. The signal test uses the real termination handler and a simulated worker. |
| D4 P2 | Receipt admitted inside store | Reject before writing any side. |
| D5 P2 | Missing alternate environment exposed a traceback and exit 1 | Sanitize startup failures and return 2. |

Four spec findings, highest P0. Five standards findings, highest P1.
Corrections were rechecked locally before Docker access became available.

## Initial acceptance attempt

This table records the earlier sandbox-limited attempt under report/phase6. Use the [guide](PHASE6.md)
for clean destinations. The source base and effective source tree are
different identities. The original .venv had no langchain_qdrant and ran
347 tests with one skip. The locked environment included all 140 pins.
The original hosted CI identifier 52392387667 is context from the kickoff,
not a newly dispatched or independently retrieved run.

| Gate | Input and command | Evidence and limits |
|---|---|---|
| 6A | Import Phase 4 and Phase 5 Full and sweep ZIPs, then history reconcile | final/archive/ledger, 69 keys. Substitution, dropped rows, missing pages, identity conflicts, concurrent append and interruptions tested. |
| 6B | Compare each pair and diagnose the verified results | final/archive/52264875763-diag contains six storage and twelve translation observations, 51 unknowns and two additional ANN changes. Weaviate has eight mismatches in 24 archived controls. No new Weaviate server ran. |
| 6C | history reduce and history replay in the locked environment | final/semantic and final/storage contain locks, fixtures, timing, stopping reason and two fresh replays. Empty OR shrank from 18 documents and 60 fields to one and one. Storage shrank from five documents and 16 fields to two and two. |
| 6D | scripts/phase6_ann.py with the pinned public ANN sample | final/ann/frozen.json. Mean default recall 0.421875, short rate 0.25. Stable and sustained synthetic declines separated from invalid hit checks. Fresh experiment blocked. |
| 6E | scripts/phase6_versions.py with eight environment selections | final/releases includes raw SDK calls, declared and installed versions, paired controls and gaps. Tested a non-monotone sequence separately. Embedded only. |
| 6F | ruff check . and python -m pytest -q | final/ruff.log and final/unit.log. Independent source export and wheel-only offline comparison against the ledger and diagnoses. |
| Legacy | filter-diff compare --mode local --suite all --check | local/report.md, 264 cells with 106 pass, nine failure, 105 observed and 44 exclusions. The two-mode run was pending. |
| Adapter controls | python -m pytest -q tests/live_qdrant.py -k 'not docker' | Four live passes including broken mapping and earlier-page loss. |
| Behavior | filter-diff behaviors --mode local --count 64 | final/behaviors, 246 pass and 15 exclusions. All six fault suites in final/fault-* detected violations. The audit of 496 passes and 24 killed mutants uses archived evidence. |
| Memory | filter-diff-compat capture memory with a separate ledger, then build | final/check-memory, ten passed, two managed checks untested. |
| Offline export | filter-diff-compat build and audit | export and final/audit, original HTML unchanged. No deployment. |
| Review | scripts/phase6_candidate.py on the working tree | final/candidate/snapshot.json records file hashes, tree, controller and launcher. Full and sweep each returned 2 before workers started. No new coverage or regression claim. |

The sandbox denied Docker API access before service startup in this attempt.
The later [final acceptance](#final-acceptance) records the completed runs.

## Remediation review

These checks apply to the uncommitted successor of the initial local
candidate. The historical counts above are frozen observations. Injection
uses copies of the records in memory and is never counted as a fresh run.

### Original gap review

| Finding | Change | Regression evidence |
|---|---|---|
| Spec P0, changed scores hidden by projection | Bind the full comparable result digest before redaction. Ignore only independently validated ranking variation. | Two invalid scores 5 and 999 give changed_failure and exit 1 with and without advisory. JUnit records a failure. |
| Spec and engineering P1, nested negation | Verify each selector group and its operands recursively. | Replacing the inner must with must_not fails rescoring. |
| Spec and engineering P1, interrupted loss | Score points independently of queries and preserve completed behavioral violations. | A vector timeout cannot erase an observed storage difference. |
| Spec P1, exact control | Preserve nested diagnostics. Require a parameter or request-count violation for request attribution. | Incorrect score or returned IDs alone give unknown. |
| Spec P1, point identity and vectors | Use the controller's point checker for local receipts and checkpoints. | An altered vector yields regression and storage_change. |
| Engineering P1, ANN exit and records | Save raw trials before scoring and persist verified violations separately. | A contract failure and an interpreter error have different summaries. |
| Engineering P1, replay identity | Check original stage, incorrect IDs and selectors or exact metadata changes against the verified source. | An SDK exception cannot stand in for an empty OR result. |
| Engineering P1, incomparable versions | Check the parent plan, pins, runtime and independent rescore before recording each event. | Wrong plan rejected, missing events remain gaps. |
| Engineering P2, reduction | Search document subsets, then try field and document deletion with required controls. | One document for empty OR and two for Chroma. No global minimum claimed. |
| Engineering P2, reversals | Count transitions in both directions among observed releases. | Both pass-fail-pass and fail-pass-fail are nonmonotone. |
| Engineering P2, snapshot replay | Recreate and compare the complete manifest in the local launcher. | The same tree reached the Docker boundary. Altered manifests were rejected. |

### First independent remediation review

| ID | Finding | Disposition and check |
|---|---|---|
| R1-A1 P0 | Boolean range and matrix parameter coercion | Validate numeric endpoints and recursively compare query, page size and top-k types. Boolean and string counterexamples rejected. |
| R1-A2 P1 | Successful storage control absent in another run | Bind verified successes separately. Expand only for an opposing failure. Both directions and missing evidence tested. |
| R1-A3 P1, R1-B4 P2 | Malformed sibling erased a valid failure | Isolate checkpoint entries after checking the common identity. The valid score failure and Chroma loss survive invalid siblings. |
| R1-A4 P1 | Postimages and public read-backs invisible | Preserve before and after differences at separate observed boundaries. |
| R1-A5 and R1-B2 P1 | Unknown SDK IDs and changed point snapshots lost | Preserve invalid client hits and both point digests. Missing pages stay incomplete. |
| R1-B1 P1 | ANN control timeout hid storage damage | An injected run-41 vector change survives an exact-control timeout alongside incomplete execution. |
| R1-B3 P1 | Invalid version probe parameters admitted | Reject foreign ownership, wrong types and unverified exact flags before counting events. |
| R1-B5 P2 | Standalone replay could enable telemetry | Disable integration telemetry during explicit reduction and replay. Include settings in the fixture instructions. |

The first remediation reviewers reported five specification findings
(highest P0) and five engineering findings (highest P1).

### Second independent remediation review

Two new reviewers checked the first round's changes and extended the
injections to malformed siblings, repeated calls and conflicting scores.

| ID | Finding | Disposition and check |
|---|---|---|
| R2-A1 P0 | A missing scan page or repeated ordinary vector call could pass | Reconcile completed behavioral calls with SDK hit count and operation. Removing a page from seed 13 and duplicating runtime calls both fail admission. |
| R2-A2 P0 | Different invalid requests shared a generic violation | Bind sanitized call count, typed parameter and selector digests, mismatched fields and boundary checks before comparison. A bad limit versus an incorrect exact flag blocks in both directions. Random collection names stay out of the comparison. |
| R2-A3 P1 | SDK selector drift blamed on framework translation | Independently check the framework condition and actual selector. A selector-only change is a request mismatch. |
| R2-A4 P1 | A malformed interrupted request could hide completed storage observations | Independently score snapshots where query validation fails. A bad limit followed by timeout preserves prior vector drift. |
| R2-A5 and R2-B2 P1 | A malformed point erased valid siblings or queries | Isolate point and query processing. Valid differences survive malformed points in either order. |
| R2-A6 and R2-B1 P1 | A self-reported release status could fabricate an interval | Recompute from raw IDs, scores, typed parameters, selectors and independent expectations. Reject contradictory or missing evidence as a gap. |
| R2-B3 P1 | A subsequent client timeout could hide an invalid hit | Check each client response before making another call. Return structured invalid hits to the parent for independent confirmation. |

The second remediation reviewers reported six specification findings
(highest P0) and three engineering findings (highest P1). All findings
above were addressed locally. The live checks followed these corrections.

The archived Full injection compares 5 versus 999 scores, then a changed
limit versus a changed exact flag. Both return 1 with or without independent
advisories. The exact-control outcome without a request violation remains
unknown. A separate cross-run storage injection adds one comparison only
when needed. Forward gives regression, reverse gives fixed, and missing proof
returns 2. The unchanged historical denominator stays at 1,316.

The historical mutation audit initially rejected the new derived request
digest. Its Phase 4 decoder now reconstructs the original schema without
that newly computed field. Every archived observation, score and original
field still participates in the byte comparison. The unmodified archive
again verifies 24 killed mutants and no survivors. This is historical
evidence only.

## Final acceptance

All six local exit tests in the [roadmap](../ROADMAP.md) were demonstrated.
The private evidence directory is `report/phase6/docker-validation`. Its
`candidate/snapshot.json` covers 147 paths. The controller ran CPython
3.14.8 on macOS arm64. The three inspected worker images ran CPython 3.14.11
on Linux arm64. The [reproduction guide](PHASE6.md) describes the receipt
boundary. Exact replay needs the original tree, including its documentation.

### Review of the two advisories

| Comparison | Only intended change | Unchanged | Existing failures | Inapplicable | Execution errors |
|---|---|---:|---:|---:|---:|
| Full | Base to candidate source | 1,131 | 69 | 116 | 0 |
| SDK | qdrant-client 1.20.0 to 1.21.0 on candidate source | 1,131 | 69 | 116 | 0 |

Each run covered 12 targets and seeds 1–64. Each side had 795 passes,
336 observations, 69 failures and 116 exclusions. Both original exits remain
3. The following checks resolve the advisories for local phase acceptance.

- **Full dependency inputs.** The only parsed change in pyproject.toml
  packages the pinned Phase 5 diagnostic fixture in the wheel. Dependency
  declarations, review lock, worker recipe and case catalog were unchanged.
  Both sides used the same worker image.
- **Full scoring and coverage.** The changes tighten type checks, validate
  completed calls, retain distinct invalid requests and recover storage
  evidence independently of later query failures. The historical decoder
  omits the new derived digest only when reproducing the older schema.
  The base and candidate controllers separately rescored all four captured
  sides. Their complete per-side scores matched byte for byte and both
  reproduced every original decision. No case or exception was added to
  waive a failure.
- **SDK environment.** The source tree was identical on both sides.
  Installed versions in each worker matched all 140 requested pins. Only
  qdrant-client changed. The two stable images had identical filesystem
  layers. The alternate image differed in its last two layers. The server
  image and version stayed fixed at Qdrant 1.20.0. The reviewed dependency
  change includes its rebuilt environment.
- **Ranking differences.** Full had one tie change and two approximate
  changes. SDK had two of each. In all three ties the top item was d at
  score 3 and the second item changed between a and b at score 2. All four
  approximate changes retained valid filtered IDs, order, limits and scores.
  Exact controls returned p2046 and p2044. No other normalized output or
  recorded comparison trace changed within either pair.

### Diagnosis, replay and versions

- **6A.** Reimporting the four pinned ZIPs reproduced the previous archive
  outputs byte for byte, including 5,264 paired observations. The privacy
  scan passed. Both new pairs passed separate receipt verification, import,
  comparison and diagnosis. All 69 failure keys and fingerprints matched
  the archived Phase 5 Full run.
- **6B.** Each live pair had six storage changes, 12 translation findings and
  51 failures with insufficient evidence to identify a cause. Two additional
  ANN changes were reported separately. The live Weaviate probe reproduced
  eight mismatches in 24 checks. FIELD tokenization plus UTC dates passed
  all six controls. These observations do not fill missing historical calls.
- **6C.** Using the verified Full comparison, the empty OR scan shrank from
  18 documents to one and Chroma's nested metadata loss from five to two.
  Each retained its positive control, reproduced twice and returned 1 on a
  separate replay.
- **6E.** In both embedded and Docker modes the empty membership case failed
  for scan and vector on qdrant-haystack 14.0.0 and 14.0.1. It passed on
  14.0.2, 15.0.0 and 15.0.1. Both additional client controls passed.
  Across seven environments the release checks recorded 48 passes and eight
  failures. This bounds the observed transition within the tested sample.

### 6D. Filtered approximate retrieval

| Default LangChain group | Builds | Mean Recall@2 | Fewer than two hits |
|---|---:|---:|---:|
| Frozen | 32 | 0.421875 | 8 |
| Fresh | 32 | 0.296875 | 13 |
| Supplementary crossover, writer 1.20.0 | 32 | 0.328125 | 11 |
| Supplementary crossover, writer 1.21.0 | 32 | 0.328125 | 10 |

The fresh run used 160 unique builds across five profiles. All 640 paired
reads agreed with HTTP and all 160 exact controls passed. The default mean
fell by 0.125. The predeclared independence screen requires a decline of at
least 0.20 exceeding the 0.3395 bound for these sample sizes. It did not
alert. Writers were clustered by session, so the original attribution
remains confounded. This test cannot exclude smaller regressions.

On the 32 default builds, queries on each fixed index were stable. Raising
the search width to 2,048 left the hits unchanged. Unfiltered queries and
the ACORN control recovered their respective top two on all 32. The spread
profile also had full recall on all 32 builds. Restoring the original index
configuration with identical stored points changed the ranking in 62 of 64
rebuilds and recall in 39. These are dependent observations.

The additional crossover used four new server sessions. Each had four
blocks of four default builds, alternating ABBA and BAAB schedules between
sessions. A and B denote the two SDK writers. Point digests, configuration
and requests matched the original default profile. All 256 client reads
matched HTTP. The equal writer means and within-index stability support
build sensitivity on this [filtered stress fixture](PHASE4_ANN.md).
They do not establish the precise cause of the between-run decrease or
guarantee equal production recall. The crossover was kept separate from
the predeclared sample.

### 6F. Integration and cleanup

The two 528-cell runs agreed, including 18 known failures each. All 161
required seven-store decisions agreed between CLI and pytest. Six remained
incomplete because three stores rejected mixed author types. The review
matrices independently validated the corresponding mapping controls.
The behavior suite recorded 496 passes, 28 exclusions and 24 killed viable
mutants. Six synthetic PR scenarios and their replays matched expectations.
All 14 live isolation and integration tests and 417 unit tests passed.

A real six-second ANN timeout retained ten completed trials and left no
owned server. A separate SIGTERM run returned 143. Its partial receipt
retained 22 confirmed Chroma failures and diagnosis correctly returned 2.
No complete receipt was issued for the interrupted run.

The initial strict network ID comparison failed. Docker logs tied the old
ID to the built-in bridge and inspection identified the replacement as the
built-in bridge. The SDK report completed at 06:59:49 UTC. Docker Desktop
stopped the idle VM at 07:04:56 and restarted it at 07:10:36, immediately
before the final inventory. This explains the bridge turnover after the
tests. No owned containers or networks remained and all six pre-existing
volume IDs matched. The supplementary crossover repeated the strict
inventory check within one VM session and matched all IDs.
