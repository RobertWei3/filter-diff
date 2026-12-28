# Behavior checks

Use only trusted local installations, synthetic inputs and a local Docker engine. There is no remote URL option. The comparison extras provide all three clients. Use the Python 3.14 lock for the measured setup.

```bash
python -m pip install -r ci/review.txt
python -m pip install --no-deps .
export HAYSTACK_TELEMETRY_ENABLED=false LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false
filter-diff behaviors --framework native --mode local
filter-diff behaviors --mode all --seed 1 --count 64 --out report/behaviors
python scripts/verify_behaviors.py --out report/proof
python -m pytest -q tests/live_behaviors.py tests/live_qdrant.py
```

The verifier needs Docker and fresh destinations. Reports include full synthetic observations. Each target uses private collections, fixed dot-product vectors and either an embedded client or a separate digest-pinned Qdrant server bound only to loopback. Every probe closes its client. The server owner removes its container and volumes, including on ordinary exceptions and handled interruptions. An unavailable daemon or SIGKILL may require manual inspection.

## Contracts

| Suite | Required observations |
|---|---|
| storage | Verify Haystack and LangChain public reads and compare every physical point against the independently computed UUID, complete payload and vector. Preserve missing versus null, container shape, array order, numeric types, Unicode and booleans. A second write of ID a must reject on Haystack or overwrite on LangChain and Native. Check both snapshots. |
| consistency | On fresh copies of the same five documents, check scan, count, update and delete for the two matches a and d, then for zero matches. Independently reconstruct the complete postimage including all unrelated fields and vectors. Check the Haystack affected counts and native acknowledgments. |
| retrieval | Use top two by dot product. Exercise runtime, initialization, replacement and merge with different fields. Check a negative filter and a tie at the cutoff. Exact scores must match when exposed. Check membership, uniqueness and K independently of approximate recall. |
| generated | Run the promoted catalog, then 1–256 independent seeds. The grammar has 3–6 documents and depth at most two above equality leaves. Fields have homogeneous types and are always present. A separate input-only set oracle computes AND, OR and unary NOT. |
| metamorphic | Verify each answer independently and compare against the original AND query after reordering, repeating a term and adding a high-scoring document matching only one operand. |
| mutation | Verify the original query suite first. Install single-instance translation or result faults on the same real clients. Report the responsible tests, survivors, invalid and equivalent variants. Infrastructure errors and unusable controls invalidate scoring. |

Haystack and Native use complete scans for generated, metamorphic and mutation cases. LangChain uses top-two vector retrieval. Its public API lacks complete filtered scans, counts and filtered writes. LangChain's retriever accepts initial search arguments and a runtime replacement. Only Haystack exposes the tested merge policy. The native SDK has no retriever constructor policy. For approximate retrieval, Native and LangChain request server search with exact disabled after verifying 2,048 indexed vectors. Report Recall@2 against independent exact ranks. The server chooses its internal query plan. No assertion depends on an exact tie winner or a recall threshold.

The [filtered ANN experiment](PHASE4_ANN.md) compares two vector geometries, search settings, payload indexing, two SDKs and two server versions. The Docker retrieval suite keeps the original stress case and adds a directionally diverse control. Both check exact results on the same index, then report approximate recall and result shortfall separately in JSON, Markdown and JUnit. A passing contract can still have low recall.

The controller checks raw observations and never filters backend hits to repair results. The original 44-case catalog retains its ID contracts. Review compares storage changes independently, including changes on documents outside a filter. Unchanged intact fixtures remain in the raw evidence. Missing required evidence takes precedence over contract failures.

### Evidence on exceptions

The controller reconstructs the sequence of stages from the probe and target. An exception must carry the fields of every completed stage. Later stages cannot supply evidence retroactively. The driver distinguishes indexing, the initial snapshot, framework reads, translation, the operation, the same-index exact control and the final snapshot. A query that fails before the first SDK call has an empty request trace. After an SDK call the driver saves the actual filters, IDs returned so far and the completion flag for the last call, even when framework conversion or a later page fails. The evaluator checks each filter and detects duplicate or out-of-filter IDs without claiming an interrupted scan is exhaustive.

The controller scores completed snapshots and operation results even if a later stage fails. Identical scan exceptions with different initial storage violations produce a changed failure. A missing required field, malformed trace, failed read, unavailable service or exception in the exact control leaves the run incomplete. A completed exact control with incorrect hits is a contract failure. A completed ANN response retains its metrics if the exact control then raises. Exceptions during update, delete or duplicate writes leave the run incomplete because the postimage is unverified. The standalone JSON keeps serializable observations rejected by the evaluator under `partial` in the report, reduction row or individual mutation experiment. The isolated comparison keeps its partial revision file.

See the [local acceptance results and upstream probes](PHASE4_RESULTS.md#evidence-hardening) for the fault injection, Chroma path collision and Weaviate schema controls.

## Reproduce failures

Add the flags in each row to `filter-diff behaviors --framework native --count 1`. Every command should exit 1. Omit the fault for its corresponding passing control.

| Flags | Effect |
|---|---|
| `--suite storage --fault coerce` | Write integer 1 in place of true |
| `--suite consistency --fault ignore-filter` | Use a selector matching all five records even for destructive operations |
| `--suite retrieval --fault ignore-filter` | Omit the constraint and return higher-ranked outsiders |
| `--suite generated --seed 1 --fault ignore-filter` | Return all IDs and reproduce the promoted mismatch |
| `--suite metamorphic --fault order-sensitive` | Use only the first term after reordering |
| `--suite mutation --fault weak-suite` | Run only the positive equality test, leaving two survivors |

The reducer tries smaller expression trees and nonempty document subsets, pruning unused fields. It preserves the failure signature and records attempts and minimality within this search. At the 96-candidate limit an unproven minimum is marked explicitly. Replay the seed and fault from the report. Run the promoted fixture independently with `filter-diff compare --suite generated --check`. Promotion is reviewed and explicit. No test rewrites the trusted catalog.

## Evidence and review

Each invocation uses a new or empty folder. Read `report.md`, `results.json`, `junit.xml` and failure YAML. Exit 0 requires applicable checks, 1 indicates a violation or surviving mutant and 2 means incomplete execution or invalid input. The JSON contains the replay identity, installed versions, inputs and observations. Replay binds the generator, catalog, harness, selected workload, Python implementation and version, platform, server image and installed versions of packages named in the trusted lock. This check cannot attest to arbitrary local changes inside an installed package or the entire process environment. The source revision of a working checkout describes HEAD. The harness digest includes uncommitted Python changes.

Use `filter-diff review --base BASE --head HEAD --behaviors 4` on committed subjects. The trusted controller prepares the behavior plan, sends inputs without expectations to the isolated worker and scores observations outside it. The driver is supplied by the trusted harness. Worker traces are claims from subject code. Review replay also checks pinned dependencies, both revision IDs and executable image layers. Rebuilds with different layers require a new comparison. Workers flush one frame per dataset and behavior probe. The controller checks the actual SDK collection, vector, limit and explicit search mode, as well as filter structure and operands across all pages. The controller validates identities and coverage, preserving completed frames in diagnostic partial revision files if a later operation fails. Review retains its advisory exit codes including 3. Mutation testing measures the controller's test suite and runs separately on the installed package.

CI checks the wheel and bounded local controls. Regression Review uses four seeds per selected Qdrant path on PRs. Full Compatibility Matrix calls that workflow with full scope for 64 seeds per path. The 55-minute comparison job allows a 45-minute comparison step for up to two 480-second builds and two 540-second revisions plus overhead. The workflow uploads evidence even on failure. If the trusted base predates the new CLI, the workflow warns and retains the Phase 3 comparison. It never borrows a new evaluator from the proposal.
