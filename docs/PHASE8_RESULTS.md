# Phase 8 verification record

**Phase 8 closed on 2027-01-02 UTC.** All four [milestones](PHASE8.md)
passed their exit checks. The [GitHub Actions reviews](#github-actions-reviews)
and independent offline verification agreed on every decision. Neither
matrix introduced a blocking regression or an incomplete case.

Evidence paths below are relative to the ignored `report/phase8/` directory
unless otherwise indicated. Do not publish private archives or receipts.

## Reproduce a Phase 7 review

Install the base wheel and PyYAML 6.0.5 in a fresh CPython environment.
Use the original ZIP without extracting or repacking it. The two IDs
select independent [review records](../src/filter_diff/history/reviews.json)
included in the wheel. Run each command separately. Exit 3 means the
archive verified and the comparison requires review.

```sh
filter-diff history verify --from full.zip --run 53121203173 --out full-check
filter-diff history verify --from sdk.zip --run 53143177936 --out sdk-check
```

The verifier checks bytes before opening members and never executes a
replay. It checks the plan, catalog, locked versions, source imports,
server evidence, raw frames, decisions and rendered reports. Failure
fixtures must match the rescored rows and their inputs. The new controller
also preserves legacy store read-backs. A Phase 7 archive can establish
its recorded storage discrepancy but cannot supply an absent read-back.

Each output directory belongs to one immutable attempt. A successful
verification produces `identity.json` and a canonical `results.json`.
The latter records both controller and verifier identities, source
hashes, environment, outcomes, decisions, per-member digests and sorted
changes. Keep the original ZIP. The summary alone has no authority.
Identical retries can share a directory on a filesystem with atomic hard
links. A conflicting writer fails. Use a new directory for another attempt
or a different verifier build.

| Exit | Meaning |
|---|---|
| 2 | Incomplete or untrusted evidence. No eligible result. After plan validation, `incomplete.json` can retain independently confirmed violations. |
| 1 | Verified blocking change, even if there is also an advisory. |
| 3 | Review required. This does not record approval. |
| 0 | Clean comparison, unchanged known failures, repairs or a valid exception without another advisory. |

### 8A results

The initial revision was `860cb19f8f3fddf8f1d1fa1bc8c908ae06735f50`.
The working tree already contained the roadmap edit and Phase 8 plan.
The historical importer rejected Full #14 with exit 2 in a fresh store.
No history pin changed. The installed verifier reproduced both original
exit codes and all 1,316 decisions per run. Each had 1,131 unchanged,
69 pre-existing and 116 inapplicable decisions with zero blocking or
incomplete cases. On every side the 795 passes, 336 observations,
69 failures and 116 exclusions matched. All 69 failure keys retained
their fingerprints. Each run covered 12 targets, seeds 1–64 and
Qdrant server 1.20.0.

| Original run | Comparison | Legal tie changes | Approximate changes | Exit |
|---|---|---:|---:|---:|
| [Full #14](https://github.com/RobertWei3/filter-diff/actions/runs/53121203173) | `eee605d` → `cb741ca` | 2 | 2 | 3 |
| [SDK #16](https://github.com/RobertWei3/filter-diff/actions/runs/53143177936) | `cb741ca` on both sides, only qdrant-client 1.20.0 → 1.21.0 among 140 pins | 3 | 2 | 3 |

All nine changes passed the existing retrieval contracts. The exact
controls passed. Retain hit order and scores in `changes`. Approximate
variation alone does not establish a recall trend. The Full advisories
cover the standalone requirements and test coverage. The SDK advisory
identifies the requested dependency change. See the
[original disposition](PHASE7_RESULTS.md#github-actions-reviews).

The final wheel contained filter-diff 0.1.0 and was tested with only
PyYAML installed alongside it. The wheel SHA-256 was
`3413339bcdb3a2090fc72fac55d4a4a708589cd4afcff3cbde2b56bf46aa6eca`.
With Python hash seeds 17 and 42, separate output paths outside the
install and an empty credential environment, both summaries matched
byte for byte. A further run with Python audit hooks rejecting sockets
and subprocess launches matched both summaries. See `final-wheel.log`,
`noio.log` and `final-wheel/`. The [offline baseline](PHASE7.md#baseline-check)
reproduced the original four pairs, 5,264 observations and diagnoses byte
for byte with both the checkout and wheel. See `baseline-final.log`,
`baseline.diff` and `check-wheel.log`.

## Authorize a new matrix

Use an independent trusted controller and an authenticated record of
the selected run attempt. Never accept a record merely because it is
beside the ZIP. Use the field names in the bundled records with
`schema` set to `filter-diff/run-1` and `policy` set to `review-1`.
New hosted records require a controller that emits `execution` in
its Full and SDK results. No command automatically promotes a run.

| Fields | Independent source |
|---|---|
| `repository`, `workflow`, `revision` | Verify the Actions run belongs to `RobertWei3/filter-diff` and `.github/workflows/matrix.yml`. Review the workflow and trusted checkout at the full head SHA. |
| `run`, `attempt`, `artifact`, `size`, `sha256` | Match the selected attempt, compare job and upload link to the artifact service metadata. Use integer IDs and byte count, and the service digest without its `sha256:` prefix. Refuse ambiguous attempts. |
| `axis`, `base`, `head`, `changed` | Use the actual trusted job inputs. For `full`, select the parent or the initial commit itself. For `sdk`, hold the source fixed. Use full SHAs and the ordered names from `git diff --no-ext-diff --no-renames --name-only -z BASE HEAD --` in the trusted repository. |
| `config`, `exit`, `date` | Use the trusted controller log's configuration SHA-256, actual numeric CLI status and UTC evaluation date. The configuration hash binds the controller, worker images, layers, runtime and selection. Never calculate this authority from downloaded results. |
| `harness`, `catalog`, `lock`, `server` | In a clean trusted checkout at the reviewed revision with the review lock installed, read these four fields from `filter_diff.behaviors.identity.manifest()`. Check the generator and recipe are supported by the verifier. |
| `targets`, `seeds`, `exceptions` | Use sorted `filter_diff.review.plan.ALL` and `[1,64]`. Read the reviewed base revision's `.filter-diff/exceptions.yaml` as a JSON list with ISO dates, or use `[]` only if absent. Never take exceptions from the proposal. |

The controller and artifact service remain trusted for provenance,
isolation, reported imports and observed calls. Offline checks cannot
attest to a server response that the runner did not record. A valid
record is an explicit trust input. It does not authenticate itself.
Keep it separate from untrusted downloads. Private test records use
`local/control` or `local/snapshot` as the workflow and local integer IDs.
They have no GitHub run identity. The [separate local receipt protocol](PHASE6.md#offline-reproduction)
remains available through `history import --receipt`. It uses the same
archive scorer. A receipt can bind `evaluation` with the policy, date
and base exceptions for a new controller. Existing receipt hashes remain
valid.

```sh
filter-diff history verify --from review.zip --record trusted/run.json --attempt 1 --out check
```

### 8B and 8C controls

Run the following from the checkout with a private Full directory and
its independently retained Phase 6 or 7 receipt that includes read-backs.
The driver first checks the original receipt. Its derived pairs are
synthetic controls. They do not count as integration observations.

```sh
python scripts/verify_matrices.py --source report/phase7/candidate/full \
  --receipt report/phase7/candidate/full.receipt.json --out report/phase8/control-final
```

All four exits were observed. A matching exception on its last UTC
date returned 0. The next day it returned 1 for a new regression and 3
for an expired pre-existing match. A blocking change with an advisory
returned 1. Removing the report, failure fixture or head frame returned
2 with confirmed findings and no complete record. See `control-final.log`.
The controlled missing ID is `a` on `native/qdrant/local / scan / core / eq-string`.

| Direction | Decision for the selected key | Exit |
|---|---|---:|
| A → B | regression | 1 |
| B → C | pre-existing | 0 |
| A → C | regression | 1 |
| C → D | fixed | 0 |
| A → D | unchanged pass | 0 |
| D → C | regression | 1 |

The driver checked JSON, Markdown, JUnit and process status. Each
`--evidence` reopens an original ZIP against its own record or reviewed
run ID. Select sides as `matrix-RUN-ATTEMPT-base` or
`matrix-RUN-ATTEMPT-head`. To reproduce the adjacent and reference
views, run the following separately inside the control directory.

```sh
filter-diff history compare --evidence known.zip known.json \
  --baseline matrix-2-1-base --candidate matrix-2-1-head --out adjacent
filter-diff history compare --evidence broken.zip broken.json --evidence known.zip known.json \
  --baseline matrix-1-1-base --candidate matrix-2-1-head --out reference
filter-diff diagnose --from reference/results.json --evidence broken.zip broken.json \
  --evidence known.zip known.json --out reference-diagnosis
```

`pair_exits` preserves the original pair statuses separately from the
directional comparison. The result includes the expected and observed
values, frame hashes, confidence and first supported divergence.
The validated replay reproduces the candidate's original matrix. Use
the offline comparison to reproduce the separate baseline decision.
Execute replays only in a reviewed checkout with the stated controller,
dependencies and services. For SDK replays, prepare the alternate
site-packages directory `sweep` at the repository root.

For the historical questions use the reviewed Full archive.

```sh
filter-diff history compare --evidence full.zip 53121203173 \
  --baseline matrix-53121203173-1-base --candidate matrix-53121203173-1-head --out historical
python - <<'PY'
import json
with open("historical/results.json") as stream:
    for row in json.load(stream)["results"]:
        if (row["operation"], row["dataset"]) == ("scan", "core") and (
            row["target"], row["case"]
        ) in {("haystack/chroma/local", "nested-key"), ("haystack/qdrant/docker", "in-empty-list")}:
            print(row["target"], row["case"], row["decision"], row["head"])
PY
```

Chroma expected `e` and returned no ID. Its existing failure remains
unattributed. The Qdrant empty membership case passed on both sides.
The [flat-key intervention](repro/phase7/chroma/README.md) and
[release control](repro/phase7/membership/README.md) are independent
observations. Neither changes a historical verdict.

Additional private checks (`faults.py`, `faults.log`, `additional.py`,
`additional.log`) used fresh test authority for altered archives.
All 20 malformed or incomplete variants returned 2. These included a
wrong attempt, swapped sides, duplicate member, duplicate JSON key and
decision key, unsafe path, extra or changed fixture, boolean score,
changed score, missing page, selector, version, missing read-back,
advisory, Markdown, JUnit, timeout, plan and replay. SIGTERM after
base scoring left no complete output. Two concurrent writers and two
retries matched the clean record byte for byte. A conflicting retry
returned 2 without replacing it.

Separately rescored worsening, changed failure, capability loss, wrong
filter hits, wrong numeric scores and failed exact controls all blocked.
Replacing one failure with another gave one fix and one regression with
unchanged total failures. Distinct keys sharing a fingerprint survived.
A restored Chroma fixture with positive read-back evidence gave a fix.
Changed seeds, generator, contract or case input returned 2.

## 8D workflow checks

Both [manual matrices](../.github/workflows/matrix.yml) and trusted
[reusable callers](../.github/workflows/review.yml) accept
`fail-on-regression`, default false. Only the tested pair is gated.
The read-only summary checks the controller status and member digest
after upload and download. It reports comparison status, references,
counts, SDK versions and the evidence link. Blocking results include
a fixture and replay. PR cancellation stays grouped by PR number.
Full and SDK use different groups on the same ref.

The actual workflow scripts ran locally. Both modes passed for 0 and
3. Only the opt-in mode failed for 1. Both failed for 2, unavailable
jobs, missing or changed evidence, download errors, status disagreement
and summary failure. Documentation-only selection and trusted bootstrap
tests passed. The hosted runs used the default advisory mode. Branch
rules stayed unchanged.

## Local acceptance

The trusted controller ran from a verified development tree on
Darwin arm64 with CPython 3.14.8. The original checkout stayed at
`860cb19f8f3fddf8f1d1fa1bc8c908ae06735f50`. The private candidate
`05a98c71c8413f983ac2644b7c9de5b1efcfa9b6` references tree
`afcc9e09b9c8f162457cc4ff93259e0aec46be4b` in an isolated bare
repository. All 168 files were compared byte for byte with the exported
tree. The results document and completion status follow that snapshot.
No branch or hosted run points to this private subject.

| Input | SHA-256 |
|---|---|
| Controller source | `1a90dd9a13e9f60065a428199ddae2b84f0ca1e165ac86437f49362c82e432f9` |
| Review lock | `2d6dff9ce624a550017afb2de44f4920188dd449b7ca2d5690c64602036e613a` |
| Full ZIP | `709e29992d0b62576baabc415987459c72e1867dc64b8cd063500c3f819b8375` |
| SDK ZIP | `e30b448e340f79ad08c235dc6121e448c00085307a45e0cccf5a27f14b8fa6f4` |

Use a fresh environment with the dependencies in `ci/review.txt`
and filter-diff installed. These commands assume Docker is available
for the lifecycle and synthetic adapter tests. The offline commands
above require no service.

```sh
export HAYSTACK_TELEMETRY_ENABLED=false ANONYMIZED_TELEMETRY=False
export LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false HF_HUB_OFFLINE=1
ruff check .
python -m pytest -q
python -m pytest -q tests/live_behaviors.py tests/live_isolation.py tests/live_qdrant.py tests/live_review_isolation.py
python scripts/verify_review.py --out report/scenarios-new
```

Ruff passed. The clean export passed 456 tests, 23 more than Phase 7,
with no skips. A first checkout run followed a temporary alternate
site-packages link and collected third-party tests. See `unit.log`
for that collection error and `unit-export.log` for the verified
export. After detaching the temporary link, the repository-root run
also passed all 456 tests with no skips (`unit-final.log`). The 14 live tests passed, including cleanup on assertion failure,
timeout and interruption. Six synthetic PRs and six replays passed
with the intended outcomes. The broken adapter dropped ID `a` and the
repair restored it. See `live.xml`, `live.log`, `scenarios.log` and
`scenarios/`.

For another local matrix use a reviewed candidate and its parent in
a local clone. Install a separate copy of the 140 pins in the
`sweep` directory, replacing only qdrant-client 1.20.0 with 1.21.0.
Run from the trusted checkout. Use two new output paths.

```sh
base=$(git rev-parse HEAD^)
head=$(git rev-parse HEAD)
filter-diff review --repo . --base "$base" --head "$head" --scope full --suite all \
  --behaviors 64 --timeout 540 --out report/full-new
filter-diff review --repo . --base "$head" --head "$head" --scope full --suite all \
  --behaviors 64 --head-site sweep --timeout 540 --out report/sdk-new
```

For the measured local evidence the private launcher `fresh.py`
assigned distinct local run IDs before execution, captured the trusted
configuration and UTC date in the controller, and archived only the
review outputs. Each ZIP has a separately stored record and a local
directory receipt. Use the retained inputs directly from the checkout.

```sh
c=report/phase8/candidate
filter-diff history verify --from "$c/full.zip" --record "$c/full.json" --out report/full-checked
filter-diff history verify --from "$c/sdk.zip" --record "$c/sdk.json" --out report/sdk-checked
```

### Fresh results and advisory disposition

| Local pair | Coverage | Changes within the pair | Disposition |
|---|---|---|---|
| Full, parent → candidate | 12 targets, seeds 1–64, 289.381 seconds | 1 tie and 2 approximate | Exit 3. Reviewed changes to evaluation, coverage and workflow rules. Keep the existing baseline. |
| SDK, candidate on both sides | 12 targets, seeds 1–64, 291.069 seconds | 2 ties and 2 approximate | Exit 3. Accept the intentional alternate qdrant-client 1.21.0 environment for this comparison only. Keep the 1.20.0 lock. |

Both local pairs reproduced 1,131 unchanged, 69 pre-existing and
116 inapplicable decisions. No blocking changes, fixes or incomplete
decisions occurred. Each side retained 795 passes, 336 observations,
69 failures and 116 exclusions. All six storage differences persisted.
The private receipts and installed wheel agreed on the decisions.
The wheel reproduced the checkout verification bytes for both ZIPs.

| Pair | Docker target | Case | Before → after |
|---|---|---|---|
| Full | LangChain Qdrant | approximate | p2046, p2044 → p2046, p2016 |
| Full | Native Qdrant | approximate | p1698 → p2046, p2036 |
| Full | Native Qdrant | tie | d, b → d, a |
| SDK | Haystack Qdrant | tie | d, a → d, b |
| SDK | LangChain Qdrant | approximate | p2046, p1702 → p1100 |
| SDK | LangChain Qdrant | tie | d, a → d, b |
| SDK | Native Qdrant | approximate | p2046, p1838 → p1946 |

All exact controls passed. Every approximate hit was eligible and
correctly scored. The short lists remain measurements. Each tie
preserved scores 3 and 2. These changes do not establish a causal SDK
effect. See `full-accept.log`, `sdk-accept.log` and the corresponding
`candidate/*-verified/results.json` for exact scores and keys.

The audit also compared each raw side to its corresponding original
hosted side, checking all 1,316 keys, failure fingerprints and matrix
traces. Seven side-level outputs differed for Full and five for SDK,
all passing ties or approximate results. These are separate from the
within-pair counts above. See `candidate/*.prior-deltas.json`. Reimporting
the four original ZIPs produced the same ledger as the bundled baseline
(`raw-import.log`, `raw-ledger/`). The final Docker census matched the
initial network list and left zero owned containers. Reports were
checked for credential patterns and private paths. Raw data, local
receipts and diagnostic logs remain ignored.

## GitHub Actions reviews

On 2027-01-02 UTC, [CI #13](https://github.com/RobertWei3/filter-diff/actions/runs/53270380559)
passed on [`e4d9c53`](https://github.com/RobertWei3/filter-diff/commit/e4d9c5327078c91549b24bb0dfb4837fc91e4166).
Ruff, 456 unit tests, three Docker isolation tests and the behavior and
mutation controls passed. Both manual matrices ran concurrently on
`main` at that commit. Each completed on attempt 1 with
`fail-on-regression=false`. The comparison and summary jobs succeeded
on both axes.

| Run | Reviewed inputs | Controller / offline exit | Advisory disposition |
|---|---|---|---|
| [Full #17](https://github.com/RobertWei3/filter-diff/actions/runs/53270394876) | Parent `860cb19` → `e4d9c53` | 3 / 3 | The Phase 8 changes include test coverage and review rules. Keep the existing baseline. |
| [SDK #18](https://github.com/RobertWei3/filter-diff/actions/runs/53270397167) | `e4d9c53` on both sides | 3 / 3 | Only qdrant-client changed among 140 pins. The 1.21.0 comparison leaves the 1.20.0 lock in place. |

Each matrix covered 12 targets and seeds 1–64. Of 1,316 decisions per
pair, 1,131 were unchanged, 69 pre-existing and 116 inapplicable.
All 69 historical failure keys and fingerprints matched. Both comparisons
had zero blocking regressions, fixes or incomplete cases. Each side
recorded 795 passes, 336 observations, 69 failures and 116 exclusions.

Each pair had one allowed tie and two approximate retrieval changes.
The native Qdrant tie moved from `d, b` to `d, a` in both runs, with
scores 3 and 2. All approximate hits were eligible, scores were valid
and exact controls passed. The shorter SDK results remain measurements.

| Docker target | Full #17 approximate IDs | SDK #18 approximate IDs |
|---|---|---|
| LangChain Qdrant | p2046, p2024 → p2046, p2044 | p2046, p2024 → p2026 |
| Native Qdrant | p1566 → p2046, p1046 | p288 → p2042 |

### Verify the hosted artifacts

The upload, download and GitHub artifact service digests matched the
original ZIP bytes. The verifier also matched the controller's digest
of the individual members. The installed wheel and checkout produced
byte-identical verification summaries for each run.

| Run | Artifact ID | ZIP bytes | SHA-256 |
|---|---:|---:|---|
| Full #17 | 18454693259 | 763312 | `39cc7099214190363881d7b4ae733787f759b9fc9acc30c7f3d982acef549dd8` |
| SDK #18 | 18454163401 | 763492 | `8440d443c358c44994b59b787aaeceec6b3d1d8b553069431661f6724b567013` |

The [independent run records](#authorize-a-new-matrix) bind GitHub
metadata, controller logs, reviewed revisions and base policy. The
original ZIPs, records and verification logs remain private under
`report/phase8/hosted-e4d9c53/`. From the checkout, run each command
separately with the retained evidence. Both should return 3.

```sh
h=report/phase8/hosted-e4d9c53
filter-diff history verify --from "$h/full.zip" --record "$h/full.trusted.json" --attempt 1 --out "$h/full-recheck"
filter-diff history verify --from "$h/sdk.zip" --record "$h/sdk.trusted.json" --attempt 1 --out "$h/sdk-recheck"
```

**Scope of closure.** Phase 8 verifies the complete matrix and current
policy. Partial PR selections keep the existing review path. Exit 3
records a request for review and grants no approval. No baseline was
promoted. The 69 known failures remain open for investigation.
