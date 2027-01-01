# Phase 7 discovery protocol

Use the opt-in scripts only. Leave the Phase 4 generator, seeds and catalog
unchanged. Use the review lock, synthetic data and fresh embedded Native and
Haystack Qdrant collections. Both support a complete paged scan with page
size two, scalar string equality, string membership (including empty), dotted
object paths, AND, OR and unary NOT. Exclude nulls, missing fields, mixed
types and empty groups from discovery.

Use seeds 1 through 64 twice. Extend the existing generator's three to six
documents with a present nested team and a constant marker. Use a seeded
nested equality, flat equality and empty membership under logical composition.
Compute expected IDs by walking the original documents and evaluating the
predicate in Python before any store call. Compare both results to the oracle
and to the original scan after reversing AND and duplicating an OR branch.
Include a marker equality positive control for every seed. Keep all four
scans per seed and target, including exceptions. Count the repeat separately.
Budget 512 scans per pass, 120 seconds per pass. Stop on infrastructure
errors with incomplete coverage. Preserve complete checkpoints. Retry in
a fresh destination or resume verified deterministic units.

Separately inject a wrong translated field, loss after SDK return and a
truncated first page on a multi-page match. Require the unmodified control
to pass. Keep these out of the discovery counts. Reduce a reproducible
finding with at most 96 candidates, retaining the observed boundary and a
positive control. Require two independent fresh-store replays. Exclude
known historical behaviors, infrastructure errors and injected results
from new findings. Report a zero yield without inferring general correctness.
