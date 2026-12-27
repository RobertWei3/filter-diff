# Qdrant comparison findings

These are observations for the [measured versions](PHASE2_RESULTS.md). No issue or pull request was submitted. The catalog describes the application's contract. It does not establish a vendor guarantee for empty logical groups or implicit conversions.

## Empty OR can silently remove a constraint

**Impact.** A query builder that represents an empty list of alternatives as `should=[]` can return every point in a scan or the highest-scored points in retrieval. This matters when the application expects an empty set to match nothing.

**Reproduce** with the [single-document fixture](repro/empty-or.yaml).

```bash
filter-diff compare --cases docs/repro/empty-or.yaml --mode all --check --out report/empty-or
```

The input is `{"op":"OR","conditions":[]}` with expected IDs `[]`. The following results reproduced in both modes.

| Path | SDK input | Scan | Top 2 |
|---|---|---|---|
| Haystack | No SDK call | FilterError | FilterError |
| LangChain | `{"should":[]}` | N/A | `one` |
| Native | `{"should":[]}` | `one` | `one` |

The full `draft-or-empty` fixture returns all 18 points in Native scans and `[ones2, zeros2]` in both applicable vector paths that accept the expression. The SDK IDs and framework outputs agree. The local client's `qdrant_client/local/payload_filters.py` explicitly treats an empty should list as unconstrained. The pinned server exhibits the same behavior. This is a portability hazard in the neutral OR to Qdrant mapping. The data does not support a new LangChain or server bug claim.

## Empty membership in an older Haystack integration

**Impact.** A query for membership in an empty list can return unrelated documents without raising. This is the [known historical regression](../ROADMAP.md#14-replay-real-regressions).

Hold Haystack 3.6.0, qdrant-client 1.20.0 and the pinned server constant. Run the following once in each of two isolated environments, substituting `15.0.1` for `14.0.0` in the second.

```bash
version=14.0.0
python -m pip install -e '.[compare]' "qdrant-haystack==$version" 'haystack-ai==3.6.0' 'qdrant-client==1.20.0'
HAYSTACK_TELEMETRY_ENABLED=false filter-diff compare --mode all --case in-empty-list --check --out "report/empty-$version"
```

| qdrant-haystack | Haystack SDK input | Scan | Vector |
|---|---|---|---|
| 14.0.0 | `{"should":[]}` | a, b, c, d, e | e, d |
| 15.0.1 | `{"must":[{"key":"meta.tag","match":{"any":[]}}]}` | empty | empty |

Both modes agreed. The same change affected `draft-in-empty-list` on 18 documents. The older package failed eight additional required comparisons across two fixtures, two operations and two modes. Its source distribution differs from the fixed integration source used for Phase 1. The separate historical replay also reproduced the parent and fix on the scan path. This evidence identifies translation as the first change. It does not date the first fixed distribution.

## Numeric equality and null handling

```bash
filter-diff compare --case eq-int-vs-float --mode all --out report/number
filter-diff compare --case eq-none --mode all --out report/null
```

- Point `b` retained a float `2.0`. For integer equality with 2, Haystack generated a closed numeric range and returned `b`. The comparison's SDK mapping uses an integer MatchValue. Native and LangChain returned no hits. The difference starts at the filter expression.
- Point `c` stored an explicit null tag. Points `d` and `e` had no tag. IsNull returned only `c`. Haystack raised FilterError before either query reached the SDK. This identifies a mapping limitation.
- None of these exploratory cases has a YAML contract. The evidence does not establish a universal coercion or missing-key rule.

## Empty groups rejected by Haystack

Run `filter-diff compare --framework haystack --suite kit --case draft-and-empty --mode all --check` and repeat with `draft-or-empty` and `draft-not-empty`. All three raised FilterError before submission, accounting for 12 failed checks. The three project expectations are respectively every document, no documents and no documents. The integration requires nonempty conditions. This is a known limitation. No silent error occurred on these Haystack paths.
