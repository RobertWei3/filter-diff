# Automated failure diagnosis and continuous regression analysis

## ANN design (predeclared)

Each independent collection build contributes one ordered ranking. Repeated
HTTP calls and four client reads share that graph. Restored graphs on a
collection form a dependent series, never additional independent samples.
Alternate writer 1.20.0 and 1.21.0 over four server sessions with eight
builds per profile per session, seeds 61–64. Keep stress, spread, payload
filter, unfiltered, repeat and exact controls. Retain the full request,
optimizer, point digest and collection receipts from the path verifier.

For two comparable independent groups of at least 30 builds each, warn on
a mean Recall@2 decline of at least 0.20 exceeding a two-sided 95% Hoeffding
bound for the difference. Otherwise report no statistical alert. This
conservative screen assumes independent builds and cannot identify a cause.
Server-session clustering or changes to other variables withhold attribution.
Empty responses count as zero recall and short. Invalid membership, order,
duplicates, scores, controls or limits remain separate contract issues.

## Offline reproduction

From a clean checkout or installed base wheel, use new report destinations.
A comparison and its diagnosis below each return advisory 3.

```bash
filter-diff history import --from bundled --store report/history
filter-diff history reconcile --store report/history --out report/reconciled
filter-diff history compare --store report/history --baseline 52264875763-base --candidate 52264875763-head --axis source --out report/full
filter-diff diagnose --from report/full/results.json --out report/diagnoses
filter-diff history compare --store report/history --baseline 52266425938-base --candidate 52266425938-head --axis sdk --out report/sdk
```

The four pairs use IDs 52241948161 and 52243248383 (Phase 4), then
52264875763 and 52266425938 (Phase 5). Append -base or -head. Attempt
one is pinned. A unique SHA prefix of at least seven digits also works.
The same SHA can select several roles, controllers and SDKs. Choose the
direction yourself. No run becomes a baseline implicitly. Axis none
permits no change, source permits a revision change, sdk permits the
Qdrant client change and its rebuilt worker. Uncontrolled runtime changes
confound attribution. Generator, contract or seed drift prevents approval.

History schema filter-diff/history-1 retains input and normalized output
digests. Use target, operation, dataset and case together. The compact
[hosted projection](../src/filter_diff/history/hosted.json) encodes changes
relative to the matching [historical executions](../src/filter_diff/compat/data/history.json).
The installed [manifest](../src/filter_diff/history/manifest.json) is trusted.
The projection reconstructs keys, plans, selected traces and normalized
digest comparisons. It cannot independently reconstruct private error
messages or prove that a worker honestly described a call. An absent raw
server response remains unknown. A matching fingerprint never deduplicates
cases. Inspect comparison.json at the JSON pointer in each diagnosis.

For full private verification import each of the four original artifact.zip
files separately in place of bundled. Only the four externally pinned ZIP
identities are admitted. In-memory decoding by exact member name precedes
plan validation, rescoring and comparison of report bytes. Members are
never extracted or executed. Private local full runs require an independent
trusted receipt outside both the store and the evidence directory. Retain
the controller-owned receipt separately. Never accept a supplier's receipt
as authority. Reuse --receipt on compare and --store with --receipt on
diagnose. No public distribution of local evidence is supported.

```bash
python scripts/phase6_candidate.py --alternate-site /path/to/alternate/site-packages --out report/candidate
filter-diff history import --from report/candidate/full --receipt report/candidate/full.receipt.json --store report/private
```

The launcher is limited to this development base and the current trusted
worktree. Inspect the manifest before use. The temporary object database
adds no commits, references or exceptions. It requires a trusted Docker
engine and the existing review environments. The comparison CLI remains
commit-only. Local runs without complete evidence issue no receipt.
Unknown policy exceptions fail closed. Use a local filesystem supporting
atomic hard links. Interrupted imports can be repeated. Each completed
side is independently immutable within the controller trust boundary.

Import, reconciliation and reduction exit 0 for operational success. Compare
and diagnose use review precedence 2 incomplete, 1 blocking change, 3
review, 0 no new violation. Known failures stay visible even at 0.
A replay returning 1 reproduces the requested violation. Invalid evidence,
missing dependencies and unavailable replay evidence return 2.

## Explicit experiments

Use trusted CPython 3.14.8 environments with ci/review.txt. Keep telemetry
disabled as in the [compatibility guide](PHASE5.md). All data is synthetic.

```bash
filter-diff history reduce --from report/full/results.json --kind semantic --out report/semantic
filter-diff history replay --from report/semantic/fixture.json
filter-diff history reduce --from report/full/results.json --kind storage --out report/storage
filter-diff history replay --from report/storage/fixture.json
python scripts/phase6_ann.py --out report/frozen
python scripts/phase6_ann.py --out report/graphs --alternate-python /path/to/alternate/bin/python
python scripts/phase6_versions.py --envs report/envs --out report/versions
```

Reductions specialize the Phase 4 bounded search to a single empty OR scan
and one nested read-back. The scalar control and violation must survive each
accepted reduction. No global minimality claim. For the version probe,
prepare locked and version-named environments under the supplied root.
The shared endpoints use locked. Each child checks the complete lock and
runs both scan and vector controls. Missing probes remain gaps. Only
the alternate-python ANN form launches Docker. No fixed ranking is promised.

For interrupted runs, the launcher instead issues a failure-only partial
receipt. Inspect it with the following command. An interrupted run always
returns incomplete. Completed rows and independently checked flushed
observations are retained where the recorded data permits verification.
A process killed before its first checkpoint cannot provide these records.

```bash
filter-diff diagnose --from report/candidate/full --receipt report/candidate/full.partial.json --out report/interrupted
```

Keep raw files and controller receipts private. The publisher remains
limited to the reviewed corpus. The extra bundled configuration controls
are separately pinned. The new diagnostics link probes to historical keys
as hypotheses. They do not fill missing historical calls.

## Rechecking a candidate

The local replay line in each candidate report calls the launcher with
`--verify-snapshot`. It rebuilds a new private object database and checks
the manifest byte for byte before starting either matrix. Use a new output
directory for every attempt. The public review command still requires commits.

Local histories keep a digest of the full comparable result separately from
the display projection. Verified successful read-backs outside the historical
catalog are available on demand when another run contains a storage failure.
A missing observation never proves a repair. For local reductions provide the
same `--store` and external `--receipt` arguments as for diagnosis. Reduction
supports the empty OR and nested metadata witnesses. Their operations require
the positive control and the failing observation. There are no child clauses
to remove from the empty OR and storage read-back has no filter.

Fresh ANN runs keep the current trial in pending.json until its raw record is
saved. Invalid hits and exact control failures have a violation record and
exit 1. An incomplete run exits 2 and retains links to known violations.
A distribution alert alone remains advisory. A release probe with mismatched
ownership, query mode, plan or runtime is a gap, even if a library reported
a successful query. The embedded writer uses the SDK default exact flag
(null) and the controller checks the exact results independently.

For behavioral retrieval the controller verifies page counts against the
completed SDK IDs, using the pinned page size. A completed vector request
has exactly one call. On a mismatch the full run cannot be admitted.
When call parameters violate the plan, their digests use an ownership
boolean in place of the random collection name. The private frame holds
the actual values. The controller separately checks framework translation
and the final SDK selector. A score or ID error in the exact control alone
does not establish a request mismatch.

The current launcher's receipt requires complete legacy read-back records.
Older controller receipts can prove recorded deltas only. They cannot
establish a repair without an independently verified successful read-back.
