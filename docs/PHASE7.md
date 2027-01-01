# Phase 7 — Root cause analysis and automated bug discovery

**Proposed scope.** Start from Phase 6 commit `eee605d1cb6b125957396c9488268a04498f2a3b`.
Read the [roadmap](../ROADMAP.md), [Phase 6 acceptance](PHASE6_RESULTS.md#final-acceptance)
and [evidence rules](PHASE6.md). Inspect the current branch and working tree
before editing. Keep unrelated work intact. Use English for code, comments
and technical documentation. Report progress to the user in Chinese.

The goal is to turn unexplained filter failures into independently testable
findings and discover new cases with a reproducible search. Prioritize the
four workstreams below. Keep ANN as a separate investigation. A count of
new upstream bugs, external replies or merged PRs is not an exit criterion.

## Start or resume

1. Check `git status -sb`, the current HEAD and any prior
   `report/phase7/STATUS.md`. Verify saved results against their recorded
   source, fixture and environment before reusing them. Resume at the first
   unfinished check. If the private directory is absent, rebuild the
   baseline below and inspect existing code and tests before repeating work.
2. On first start, write a short plan and implement 7A. Begin with one
   end-to-end Qdrant empty-OR investigation, including a failing assertion,
   passing control, reduced fixture and two independent replays. Then extend
   the same method to Chroma and Weaviate. Continue through 7B–7D and final
   verification unless the user limits the session.
3. Keep raw observations in fresh, ignored `report/phase7/` directories.
   After each milestone or before a pause, update the local status file
   with source and dirty-tree identity, completed checks, commands, exit
   codes, evidence paths, unresolved questions and the next concrete step.
   Separate confirmed findings, hypotheses and incomplete runs. Do not
   mark a milestone complete from a previous summary alone.

## Baseline check

Run from the repository root with CPython 3.14 and the project dependencies.
On this workstation the existing review environment can be selected with
`export PATH="$PWD/report/phase5/locked/bin:$PATH"` if present. Verify
versions against [ci/review.txt](../ci/review.txt) for live runs. The
following offline check uses bundled evidence and requires no Docker.
Both comparisons and both diagnoses should return review status 3.

```bash
set -eu
export PYTHONPATH="$PWD/src" PYTHONDONTWRITEBYTECODE=1
mkdir -p report/phase7
out=$(mktemp -d report/phase7/baseline.XXXXXXXX)
echo "$out"
python -m filter_diff history import --from bundled --store "$out/store"
python -m filter_diff history reconcile --store "$out/store" --out "$out/ledger"
for pair in 52264875763 52266425938; do
  axis=source
  if [ "$pair" = 52266425938 ]; then axis=sdk; fi
  rc=0
  python -m filter_diff history compare --store "$out/store" \
    --baseline "$pair-base" --candidate "$pair-head" --axis "$axis" \
    --out "$out/$pair" || rc=$?
  test "$rc" = 3
  rc=0
  python -m filter_diff diagnose --from "$out/$pair/results.json" \
    --out "$out/$pair-diag" || rc=$?
  test "$rc" = 3
done
```

The two selected pairs are archived Phase 5 inputs. The ledger spans four
hosted pairs and 5,264 paired observations. Each selected comparison has
1,316 decisions, including 1,131 unchanged, 69 pre-existing and 116
inapplicable. Select only diagnoses with `decision == "pre_existing"`.
Expect 51 unknown, 12 translation and six storage changes. Count each
`(target, operation, dataset, case)` once across the two pairs. Do not merge
different keys with the same fingerprint or count ANN variation as failure.

| Backend | Unknown keys |
|---|---:|
| Chroma | 19 |
| Weaviate | 18 |
| Qdrant | 6 |
| pgvector | 5 |
| Elasticsearch | 1 |
| FAISS | 1 |
| OpenSearch | 1 |

The Phase 6 local Full and SDK diagnoses match these keys and categories.
Local evidence, when available, is under `report/phase6/docker-validation/`.
Follow the [receipt verification rules](PHASE6.md) before using private
observations. Keep the historical classification immutable. New probes
can explain a fresh reproduction but cannot recover a missing historical
response. The Phase 6 candidate launcher is pinned to an older development
base. Do not relax its guard or present an earlier matrix as a Phase 7 run.

## 7A. Isolate causes with controlled experiments

Build a reproducible inventory of all 51 unknown keys. Record the original
evidence pointer, expectation source, observed symptom, competing explanations,
one discriminating test and the smallest missing observation. Group work by
hypothesis while retaining every original key. Reuse [diagnosis.py](../src/filter_diff/history/diagnosis.py)
and the existing adapters and controls.

| First investigations | Discriminating checks |
|---|---|
| Qdrant, `draft-or-empty` | Compare empty OR, explicit empty membership and a known positive equality. Trace the actual selector, SDK IDs and framework IDs. Check scan and vector separately in embedded and server modes where supported. |
| Chroma, `nested-key` and nested equality | Check stored metadata before querying. Vary flat and nested fields independently. Distinguish write loss from changed field paths. |
| Weaviate, negation and ISO dates | Vary tokenization and UTC typing one at a time. Verify inferred schema, write acknowledgements and a native query control. |
| Remaining backends | Test empty groups, NOT and nesting against the declared semantics. Preserve unsupported operations, rejected inputs and setup errors as distinct outcomes. |

**Exit check.** Account for 51 distinct keys without altering the original
69. Run a controlled investigation on each of the first three backends,
with an independently calculated expectation and two fresh replays per
representative case. Require a passing control and a targeted intervention
before assigning a mechanism. Record observed boundaries and remaining
uncertainty when a probe cannot distinguish layers. A native SDK call is
a control. Only a captured server response establishes what the server sent.
A mismatch with the project contract alone does not establish an upstream bug.

## 7B. Discover and minimize new cases

Extend the existing [generator and reducer](../src/filter_diff/behaviors/generate.py)
through an opt-in path. Preserve previous seeds and their expected outputs.
Predeclare the supported grammar, independent oracle, target capabilities,
seed range and run budget. Start with empty membership, nested fields and
logical composition. Keep ambiguous null, missing-field and mixed-type
semantics exploratory unless an explicit contract settles them.

**Exit check.** Run at least 64 deterministic seeds on two comparable
implementations. Check at least two valid metamorphic relations, such as
permuting AND operands and duplicating an OR operand. Verify input and
oracle equality on repeat. Detect injected faults in translation, result
conversion and page handling, and show that clean controls pass.
Keep injected results separate from real findings. Reduce each promoted
finding while retaining its failure boundary and positive control.
Replay twice in fresh stores. Report attempted, applicable, failed,
unsupported and incomplete counts, search limits and unique new cases.

## 7C. Locate version transitions

Reuse the [release probes](../scripts/phase6_versions.py). Change one package
at a time while holding the fixture, server, Python and other dependencies
fixed. Validate actual installation, parameters and raw results. Treat missing
versions as gaps and handle reversals before narrowing any interval.

**Exit check.** Reproduce the known empty-membership failure on
`qdrant-haystack` 14.0.1 and recovery on 14.0.2 with a passing equality
control for scan and vector. Test a missing release and both directions of
non-monotone change. Apply the workflow to a 7A or 7B case on at least two
comparable versions. A stable result is valid. Report only observed bounds.
Claim an introducing commit only with direct before-and-after evidence.

## 7D. Prepare upstream reproductions

Produce a local, reviewable package for each promoted finding. Include a
standalone minimal script, synthetic data, pinned requirements, commands,
expected and actual results, positive control, regression test and English
issue draft. Cite the relevant upstream contract or label the discrepancy
as an open compatibility question. Check for existing reports before
recommending submission. Keep provider credentials and private paths out.

**Exit check.** Verify at least one complete package in a clean environment
without importing filter-diff. A known regression may serve as the control
if discovery yields no new defect. Run it twice, verify the intended failure
and passing control, and exercise a fixed version where available. A missing
dependency or timeout cannot count as reproduction. Do not submit issues,
PRs or messages, push, deploy or publish without explicit authorization.

## Final verification and handoff

- Add focused regression tests for meaningful fixes. Use the existing CLI,
  evidence formats and exit semantics where applicable. Preserve immutable
  baselines and reject malformed or conflicting evidence. Test interruption,
  retries, partial results and idempotent resume.
- Run `ruff check .` and `python -m pytest -q` under the review lock.
  Phase 6 had 417 passing tests. Investigate missing coverage and new skips.
  Build a clean wheel and repeat the offline checks outside the checkout.
- Use disposable local resources, synthetic data, disabled telemetry and
  bounded timeouts. Request Docker execution permission as needed. Verify
  isolation and cleanup after success, failure, timeout and interruption.
  For changes to shared evaluation, adapters or coverage, rerun affected
  live tests and the [Full and SDK reviews](PHASE3.md) with 64 seeds on
  the actual candidate. Record both source identities and review all deltas.
  A commit-only review ignores uncommitted edits. Do not count it as proof
  of those edits.
- Write `docs/PHASE7_RESULTS.md` with commands, environment, coverage,
  evidence references, unresolved causes and a verdict for each exit check.
  Summarize the 51 original keys separately from newly generated cases and
  upstream-confirmed defects. Keep private logs and receipts out of Git.
  Only close Phase 7 when all required checks have saved evidence.
- Optional ANN work follows the [predeclared Phase 6 design](PHASE6.md#ann-design-predeclared).
  Keep repeated reads, independent builds and dependent rebuilds separate.
  Report recall changes independently from contract failures.
