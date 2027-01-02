# Phase 7 verification and acceptance

**Phase 7 is complete.** All [required exit checks](PHASE7.md) passed.
The local experiments below cover 7A–7D. The [GitHub Actions reviews](#github-actions-reviews)
verified the committed implementation and found no blocking regression.

## Local verification

The initial working tree contained the Phase 7 proposal and roadmap changes
on `eee605d1cb6b125957396c9488268a04498f2a3b`. The reviewed candidate was
`5b8d20e1eded46b41cfb678bd9ad40a83a7b6da7`, including the uncommitted
scripts, tests, reproduction packages and search protocol. This acceptance
record follows that snapshot. The harness, case catalog, shared adapters,
scoring, generator and review lock were unchanged.

All evidence paths below are relative to the ignored `report/phase7/`.
Use the [Phase 7 baseline commands](PHASE7.md#baseline-check) first and
supply fresh destinations. The controller ran CPython 3.14.8 on macOS arm64
with all 140 pins in [the review lock](../ci/review.txt). The scripts use
the source checkout. The wheel check uses only the installed CLI and PyYAML.

```sh
export PATH="$PWD/report/phase5/locked/bin:$PATH"
export PYTHONPATH="$PWD/src" PYTHONDONTWRITEBYTECODE=1
export HAYSTACK_TELEMETRY_ENABLED=false ANONYMIZED_TELEMETRY=False
export HF_HUB_OFFLINE=1 OMP_NUM_THREADS=1 DO_NOT_TRACK=1
p=$(mktemp -d report/phase7/recheck.XXXXXXXX)
# Set baseline to the directory printed by the baseline commands.
python scripts/phase7_probes.py inventory --baseline "$baseline" --out "$p/keys"
python -m filter_diff history reduce --from "$baseline/52264875763/results.json" --kind semantic --out "$p/semantic"
for i in 1 2; do
  rc=0
  python -m filter_diff history replay --from "$p/semantic/fixture.json" || rc=$?
  test "$rc" = 1
done
python scripts/phase7_probes.py qdrant --out "$p/or"
for step in chroma weaviate remaining; do
  python scripts/phase7_stores.py "$step" --out "$p/$step"
done
```

## 7A — Passed

**Historical account.** Reimport and reconciliation returned 0. Both
comparisons and both diagnoses returned advisory 3. The ledger covers
5,264 paired observations. Each selected pair has 1,316 decisions,
including 1,131 unchanged, 116 inapplicable and 69 pre-existing failures.
The last group contains 51 unknowns, 12 translation findings and six
storage changes. The inventory recomputes the pinned comparisons and
diagnoses, checks the saved bytes and joins on target, operation, dataset
and case. Each row has both original pointers, the predicate and catalog
expectation, observed symptom, alternatives, intervention and missing
observation. See `baseline.lhASEC49/` and `final/keys/inventory.json`.

| Backend | Unknown keys | Fresh evidence and limits |
|---|---:|---|
| Chroma | 19 | Two crossed path probes. Other predicates and exceptions remain unresolved. |
| Weaviate | 18 | Negation and dates tested separately. This does not explain the other rejections. |
| Qdrant | 6 | Empty OR on Native scan and vector, LangChain vector, each in two modes. |
| pgvector | 5 | Three empty groups and two NOT cases explicitly rejected. |
| Elasticsearch | 1 | Empty OR returned all 18 documents. |
| FAISS | 1 | Empty NOT explicitly rejected. |
| OpenSearch | 1 | Empty OR returned all 18 documents. |

**Qdrant.** Native scan shrank from 18 documents and 60 fields to one
document with just page 100. Two CLI replays separately returned 1
(`semantic/`, `semantic.log`). The reduced disjunction has no satisfying
branch. Membership in an empty set independently has no matches.
Equality must return foo0. The initial experiment and two fresh repeats
covered 12 collections across three disposable Qdrant 1.20.0 servers
and embedded stores. Across 54 queries, all 18 positives and 18 empty
membership interventions passed. All 18 empty OR calls returned foo0.
For each server call, the captured HTTP body, response point IDs, decoded
SDK IDs and public IDs agree after physical ID mapping. The server returned
the point for `{"should":[]}` and no point for empty MatchAny. The
embedded observation stops at the SDK. LangChain has no equivalent full
scan. See `or/`. The mismatch is with the project's empty OR contract.

**Chroma.** Each of three runs crossed presence of the nested object with
presence of the flat leaf for both nested.k and author.team. The object
was absent in the payload passed to add, before SDK read-back. Flat
scalars survived. The integration also sent the same leaf-only where
clause for both paths, returning flat and both instead of nested and both.
A literal dotted SDK query returned nothing. A read-back check preceded
every query series. The reduced witness has one flat scalar and no object
to lose. Two fresh collections retained the positive and the false match.
See `final/chroma/` and `final/chroma-reduction.json`.

**Weaviate 1.41.3.** Each of three rounds used four fresh servers and
checked 18 individual write counts, returned IDs, inferred schema and
six queries per server. The independent expectations used the intersection
of number 2 and name_0, its complement and timestamps before the cutoff.
The positive conjunction and native NOT passed throughout. Under WORD,
framework and expanded NOT omitted foo1 and foo2. FIELD restored both.
Without a UTC suffix the date was inferred as text and both date queries
matched the three foobar documents instead of the three foo documents.
Adding Z caused date inference and restored both. There were four, two,
two and zero mismatches per round for WORD/text, WORD/date, FIELD/text
and FIELD/date. Only the native client boundary is available here.
See `weaviate/` and `check_raw.log`.

**Remaining stores.** Seven cases each included positive equality,
three empty groups, conjunction under OR, NOT and NOT over OR. Across
28 decisions, 20 passed, six explicitly rejected the predicate and two
returned incorrect IDs. There was no setup loss. See `remaining/`.
These fresh observations cannot recover missing historical calls or
establish an upstream defect.

## 7B — Passed

```sh
python scripts/phase7_search.py --out "$p/first"
python scripts/phase7_search.py --out "$p/repeat"
diff -r "$p/first" "$p/repeat"
python scripts/phase7_search.py --inject --out "$p/injections"
```

The [protocol](PHASE7_SEARCH.md) was pinned in `prereg.json` before
searching. The opt-in path reuses the original generator and reducer.
It tests embedded Native and Haystack Qdrant scans against one input-only
oracle. The two implementations share a backend. There are 64 distinct
base inputs, seeds 1–64. On each target 54 base filters matched at least
one document and ten matched none. All results preserved AND permutation
and OR duplication. The two complete output directories matched byte for
byte, including the generated inputs and expected IDs.

| Pass | Attempted | Applicable | Failed | Unsupported | Incomplete |
|---|---:|---:|---:|---:|---:|
| First | 512 | 512 | 0 | 0 | 0 |
| Repeat | 512 | 512 | 0 | 0 | 0 |

Each pass includes 128 positive controls. **Zero new real failures** were
observed within the declared limits. Injections separately changed a field,
lost a converted ID and discarded a continuation cursor. Clean controls
passed. The witnesses shrank from four documents to one, one and three
respectively in 1, 1 and 21 attempts, preserving the observed boundary
and control on two fresh replays each. See `final/{first,repeat,injections}`.
A SIGTERM returned 143 with four complete units and no summary. Two retries
recomputed and verified the immutable checkpoints, retained their inodes
and matched the uninterrupted run. Conflicting bytes fail closed. See
`interrupt.log` and [the regression tests](../tests/test_phase7.py).

## 7C — Passed

```sh
python scripts/phase6_versions.py --envs report/phase5 --out "$p/versions"
python scripts/phase7_versions.py --envs report/phase5 --versions "$p/versions" --out "$p/native"
```

The [prepared release environments](PHASE6.md#explicit-experiments)
use the same Python, fixture and embedded mode with one changed package.
All eight installed pin sets, runtime records, ownership, parameters,
selectors and raw results were checked. Equality returned a on both
operations in every integration release. With qdrant-client 1.20.0,
qdrant-haystack 14.0.0 and 14.0.1 failed empty membership. At 14.0.1,
empty should returned a through e for scan and e then d for vector.
At 14.0.2 empty MatchAny returned no IDs. 15.0.0 and 15.0.1 also passed.
This bounds recovery between the observed releases. No introducing
commit was inferred.

With the integration held at 15.0.1, SDK 1.20.0, 1.20.1 and 1.21.0
all passed the membership control. The independent 7A native empty OR
mismatch persisted for scan and vector on all three. Removing the middle
environment from an isolated selection returned 2 with a gap for both
operations. Both pass/fail/pass and fail/pass/fail samples were flagged
as non-monotone across missing versions. See `versions/`, `final/native/`,
`final/missing/`, `final.log` and `focus.log`.

## 7D — Passed

The standalone [Chroma path question](repro/phase7/chroma/README.md)
and [known membership regression](repro/phase7/membership/README.md)
include commands, synthetic data, pinned requirements, an executable
regression assertion and a local issue draft. Each clean environment
passed pip check and matched its own pins. The harness copied only
repro.py to a temporary directory, confirmed filter-diff was unavailable
and ran each script twice with isolated Python and a 30-second deadline.
Both Chroma runs and both 14.0.1 runs returned 1 with the intended
mismatch and a passing positive. Both 14.0.2 runs returned 0. The separate
assertions failed only at the intended checks and passed on the fixed
release. Hiding installed dependencies returned 2. See `standalone.log`.

The known regression was already reported and fixed upstream. The
Chroma example isolates a compatibility question. The package records
the limits of the duplicate search. **Zero newly confirmed upstream
defects.** The reproductions are in the repository. No upstream issue,
pull request or message was submitted.

## Final checks

| Check | Result | Local evidence |
|---|---|---|
| Ruff and locked unit suite | Passed. 433 tests, 16 more than Phase 6, no skips. | `ruff.log`, `unit.log`, `focus.log` |
| Live integration and lifecycle | Passed. 14 tests, including concurrent services, setup and assertion failures, timeout, SIGINT, SIGTERM and worker isolation. | `live.xml`, `live.log` |
| Clean wheel | Passed. The external installation reproduced the ledger, both pairs and diagnoses byte for byte, with comparison and diagnosis exits 3. | `build.log`, `wheel/offline/` |

```sh
ruff check .
python -m pytest -q
python -m pytest -q tests/live_behaviors.py tests/live_isolation.py tests/live_qdrant.py tests/live_review_isolation.py
python -m build -w
```

For wheel verification, export the candidate into a fresh directory and
run the build there. Install the wheel with PyYAML 6.0.5 in a clean venv.
Switch to an empty directory outside both trees and unset PYTHONPATH.
Repeat the baseline block without its PYTHONPATH export. The measured
wheel SHA-256 was
`7896e79d4519e74891fd7266cd08cd02402d3305313fe83f39c9e34949750440`.

### Local candidate reviews

The private launcher used the [Phase 6 receipt protocol](PHASE6.md#offline-reproduction).
The original Phase 6 launcher and its base guard remain unchanged. For
this run a separate local copy was pinned to the full Phase 7 base SHA
above. Only the base constant, launcher location in the replay and root
directory depth differed. A private bare object database captured the
actual files. Archive contents matched all 161 hashes in
`candidate/snapshot.json`. The local command was

```sh
python report/phase7/candidate7.py --alternate-site report/phase5/1.21.0/lib/python3.14/site-packages --out report/phase7/candidate
```

Use a new destination with `--verify-snapshot` and the original tree
for exact replay. A commit-only review of the base checkout omits the
new work. Keep each controller receipt outside its report and history
store. Use it on history import, comparison and diagnosis.

| Run | Compared | Seconds | Unchanged | Existing failures | Inapplicable | Exit |
|---|---|---:|---:|---:|---:|---:|
| Full | Phase 6 base to candidate | 286.728 | 1,131 | 69 | 116 | 3 |
| SDK | Candidate on qdrant-client 1.20.0 and 1.21.0 | 285.510 | 1,131 | 69 | 116 | 3 |

**Passed after local advisory review.** Both runs executed 12 targets
with 64 seeds. Each side recorded 795 passes, 336 observations, 69
failures and 116 exclusions. No execution errors, blocking regressions
or changed failure signatures. Receipt verification, import and rescoring
succeeded independently for each pair. Comparison and diagnosis retained
exit 3. All 69 failure keys and fingerprints matched the archived Full
pair, including the original 51 unknown keys. See `candidate/{full,sweep}`,
the sibling receipt files and `verified-{full,sweep}/{pair,diag,deltas.json}`.

- Full flagged coverage and dependency inputs. The only new dependency
  files are the standalone reproduction pins. The changes add opt-in
  scripts and tests. No production code, review image recipe, lock,
  catalog, scoring or exception changed. Both sides used the same image.
- SDK flagged the alternate environment. Source remained fixed. Installed
  versions matched all 140 requested pins on each side of both runs under
  Linux aarch64 CPython 3.14.11. Only qdrant-client changed. The stable
  image layers matched across runs. The alternate image differed in its
  last two of seven layers. See `runtime.json`.
- Each pair changed one Docker tie from d,a to d,b at scores 3,2
  (Native in Full, LangChain in SDK). Full approximate IDs changed from
  p2042 to p2028 on LangChain and p1982 to p2036 on Native. SDK changed
  p1602 to p2046,p2024 and p2046,p2042 to p2046,p2032 respectively.
  All hits satisfied the filter, score, limit and ordering checks.
  Exact controls returned p2046,p2044. No other normalized output or
  comparison trace changed. This sample cannot attribute ANN variation
  to a client release. The optional independent ANN study was not run.

**Cleanup passed.** Docker 29.10.2. The initial inventory differed by
one network ID before the reviews. Docker Desktop stopped the idle VM
at 07:21:54 UTC and started it at 07:35:15 UTC on 2027-01-01. Docker logs
identify both IDs as the built-in bridge. No other initial ID changed.
The complete pre-review and final inventories matched byte for byte,
including pre-existing volumes. No filter-diff owner container remained.
See `before.txt`, `bridge.log`, `pre-review.txt`, `after.txt` and
`owners.txt`. The source and progress record is `STATUS.md`.

## GitHub Actions reviews

On 2027-01-01 UTC, both manual [matrix runs](../.github/workflows/matrix.yml)
completed successfully on [`cb741ca`](https://github.com/RobertWei3/filter-diff/commit/cb741ca44135462bc1b14d777b7bf25a75fb85cb).
The compare and summary jobs passed in each run. The comparison CLI
returned **3** in both runs, requesting review of the changes described
below. Both advisories were reviewed and accepted for Phase 7.

| Run | Comparison | Unchanged | Pre-existing failures | Inapplicable | Blocking | Incomplete |
|---|---|---:|---:|---:|---:|---:|
| [Full #14](https://github.com/RobertWei3/filter-diff/actions/runs/53121203173) | `eee605d` → `cb741ca` | 1,131 | 69 | 116 | 0 | 0 |
| [SDK #16](https://github.com/RobertWei3/filter-diff/actions/runs/53143177936) | qdrant-client 1.20.0 → 1.21.0 on `cb741ca` | 1,131 | 69 | 116 | 0 | 0 |

Each run covered 12 targets, seeds 1–64 and 1,316 decisions. The hosted
controller ran CPython 3.14.11 on Linux x86_64. Each side recorded 795
passes, 336 observations, 69 failures and 116 exclusions. All 69 failure
keys and fingerprints matched the archived Phase 5 Full pair.

- **Full.** The dependency and coverage advisories came from the standalone
  reproduction pins, opt-in scripts and tests. The review lock, worker
  recipe, case catalog, adapters, scoring and CI configuration stayed fixed.
- **SDK.** The alternate environment was intentional. Only qdrant-client
  changed among the 140 requested pins. Both sides used the same source
  and Qdrant server 1.20.0.
- **Ranking changes.** Full had two tie changes and two approximate retrieval
  changes. SDK had three tie changes and two approximate changes. In each
  tie, `d` ranked first with score 3. The second hit switched between
  `a` and `b`, both scoring 2. All approximate hits met
  the filter, score, limit and ordering checks. Exact controls returned
  p2046 and p2044 throughout. No other scored output or recorded SDK trace
  changed within either pair. These samples cannot establish a change in
  ANN recall attributable to the SDK.

The downloaded `filter-diff-review` ZIPs matched GitHub's SHA-256 digests
for artifacts `18395200575` (Full) and `18403712195` (SDK). Independent
[rescoring](../src/filter_diff/history/archive.py) reproduced every
decision and the Markdown and JUnit reports. Two further local checks
matched the saved summaries on every field after ordering the lists of
changes by target, operation, dataset and case. The private evidence is
under `hosted.PNlrKUPN/` and `acceptance.pcy0BSoE/`. The historical
baselines and the 51 original unknown classifications remain unchanged.
