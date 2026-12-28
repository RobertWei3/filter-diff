# Filtered approximate retrieval investigation

## Finding

The short results originate in the server response for a particular combination of geometry, filter and index settings. Changing the Python SDK did not change any response on a fixed index. Rebuilding the same collection frequently did. The Phase 4 fixture exercises a difficult case and is a poor standalone baseline for general recall.

The original 2,048 vectors are `[i+1, 1, 0, 0]`. The query is `[1, 0, 0, 0]`. Point `p{i}` scores `i+1`, and the dot product between two stored points is `(i+1)(j+1)+1`. Every stored point ranks the other points by the same coordinate. The boolean filter keeps even indices, so 1,024 points qualify and the exact top two are p2046 and p2044. The highest scoring unfiltered point, p2047, is excluded.

The evidence is consistent with limited graph reachability under filtering. Increasing search width did not recover the missing hits. A request allowing ACORN on the **same index** recovered the exact two hits for the original fixture in the confirmation run. Qdrant describes how [filtered HNSW and ACORN](https://qdrant.tech/documentation/manage-data/indexing/#the-acorn-search-algorithm) handle filtered neighbors. We did not inspect internal graph edges or trace each server query plan. A specific server implementation defect or release regression has not been established.

## Reproduction

Use a local Docker engine and two trusted CPython 3.14 environments. Run from the repository root. The commands install the project in a fresh environment and keep the comparison SDK separate.

```bash
mkdir -p report/ann
python3.14 -m venv report/ann/base
python3.14 -m venv report/ann/alternate
sed 's/^qdrant-client==1.20.0$/qdrant-client==1.21.0/' ci/review.txt > report/ann/alternate.txt
report/ann/base/bin/python -m pip install --only-binary=:all: -r ci/review.txt
report/ann/base/bin/python -m pip install --no-deps .
report/ann/alternate/bin/python -m pip install --only-binary=:all: -r report/ann/alternate.txt
for run in first second; do
  report/ann/base/bin/python scripts/verify_ann.py --rebuilds 10 \
    --alternate-python report/ann/alternate/bin/python --out "report/ann/$run"
done
```

The [experiment](../scripts/verify_ann.py) uses two digest-pinned Docker servers, each bound only to a random loopback port. It uses UUIDs derived from logical IDs, one upsert per collection and a new collection per rebuild. It verifies green status, the indexed count, effective settings and every stored point. All 200 measured collections had 2,048 indexed vectors, two segments, M = 16 and ef_construct = 100. The fixture and permutation use seed 42. Server graph construction has no fixed seed in this experiment. Expect different ordered pairs across rebuilds. Compare the controls and distributions.

Each collection receives direct HTTP queries before and after calls through qdrant-client 1.20.0 and 1.21.0, each with and without LangChain 1.1.0. These clients query the **same physical collection** with the same payload key. SDK compatibility warnings are disabled in the isolated comparison clients for the older server. This tests these specific calls, without claiming general client compatibility. Normal behavior tests still use each adapter's own schema and tracing.

The experiment computes truth independently from the even, odd or unfiltered sequence. It checks membership, uniqueness, score, order and the K upper bound before measuring recall and shortfall. No returned list is repaired. Exact controls must recover every expected hit. The experiment rejects repeat or client disagreement. Each output directory contains per-index requests, hits, scores and settings in `observations.json` and aggregate results in `summary.json`. Numeric point IDs in this file denote the suffix of the corresponding logical ID.

## Measurements

Two local rounds on macOS arm64 with CPython 3.14.8 produced 200 independent indexes. Each row below has 20 builds per server. The first round omitted the ACORN request, which was added for confirmation. Repeated calls do not increase the sample size.

| Single change from the original | 1.20.0 mean Recall@2 | 1.20.0 short | 1.17.0 mean Recall@2 | 1.17.0 short |
|---|---:|---:|---:|---:|
| None | 0.375 | 9/20 | 0.500 | 2/20 |
| Shuffle insertion order | 0.450 | 5/20 | 0.375 | 7/20 |
| Index the boolean payload before writing | 1.000 | 0/20 | 1.000 | 0/20 |
| Raise full_scan_threshold from 10 to 64 KiB | 1.000 | 0/20 | 1.000 | 0/20 |
| Spread directions at nearly constant norm | 1.000 | 0/20 | 1.000 | 0/20 |

- All 800 exact controls passed, covering even K=2, odd K=2, even K=10 and unfiltered K=2. Unfiltered approximate K=2 was also exact on all 200 builds.
- Across all 200 indexes, the three direct HTTP calls with the original search parameters agreed within each index. All 800 corresponding SDK and LangChain rankings and scores agreed with HTTP. The original fixture produced 18 distinct ordered results on 1.20.0 and 14 on 1.17.0 across rebuilds.
- The original filtered K=2 request fell short on 11 of 40 builds. Mean Recall@2 was 0.4375. Only three builds recovered both exact hits. At K=10, 30 of 40 results fell short and mean Recall@10 was 0.1225. The 11 K=2 short results also returned just one hit at K=10.
- Setting hnsw_ef to 512 or 2,048 returned identical hits to the regular request on every index. The confirmation round also requested ACORN with max_selectivity 1.0. It recovered both exact hits on 20 of 20 original indexes, and 19 of 20 shuffled indexes. The sample does not establish a general recall guarantee.
- The [scan threshold](https://qdrant.tech/documentation/manage-data/indexing/) uses vector data size. The complete fixture contains only 32 KiB of float32 coordinates. The 64 KiB condition allows the planner to favor scanning. It is a diagnostic control and cannot establish graph search quality. The payload-index condition may also change planning.

## Phase 4 changes

The original pressure case remains `approximate`. Its companion `approximate-spread` keeps the IDs, metadata, scores, filter, ingestion order and index settings. Only the three coordinates orthogonal to the query change. Rounding to integers makes float32 read-back exact. Each case makes an additional exact call on its own index. The trusted evaluator verifies the trace and result against the independent oracle, including the collection, filter and search mode.

Both reports expose returned IDs, shortfall and recall independently of contract status. Wrong scores, increasing score order, missing exact results, duplicates, out-of-filter points and excess hits fail checks. Legal differences in approximate selection do not affect regression fingerprints. Keep the stress case and the distributed control together. For exact completeness requirements use exact search. For this filtered ANN workload the boolean payload index is the first configuration to test.

## Verification after the change

The updated wheel ran against commit `5135d59` on both sides of the full local SDK sweep. All 36 Python files in the wheel matched the working tree. Only qdrant-client differed across the two sets of 140 pins. The controller supplied the updated behavior driver and fixtures to both workers.

- All 260 unit tests and 14 live tests passed. Ruff and the installed environment dependency check passed.
- The behavior verifier recorded 496 passes and 28 inapplicable checks. All six negative controls and their replays were detected.
- Recomputing the 1,316 decisions from the raw worker observations confirmed 1,131 unchanged, 69 pre-existing and 116 inapplicable. The 1,314 prior decisions and all existing failure fingerprints agreed with the [hosted SDK control](https://github.com/RobertWei3/filter-diff/actions/runs/52208659308). The two additional decisions cover the spread fixture on Native and LangChain Docker. Exit 3 reflects the explicit alternate environment.
- In this sweep both clients and both adapters returned two hits at Recall@2 of 0.5 on the original fixture and 1.0 on the spread fixture. All eight same-index exact queries returned p2046 and p2044 with scores 2047 and 2045. The evaluator preserved the original approximate observations. JSON, Markdown and JUnit agreed.

## Hardening rerun

Two further ten-rebuild rounds used the same five profiles and two servers, adding 200 independent indexes. The exact controls recovered both expected hits on every index. Repeated HTTP requests, Native and LangChain agreed on the same index with both SDKs.

| Profile | 1.20.0 mean Recall@2 | Short | 1.17.0 mean Recall@2 | Short |
|---|---:|---:|---:|---:|
| Original | 0.325 | 8/20 | 0.475 | 4/20 |
| Shuffled | 0.400 | 6/20 | 0.500 | 5/20 |
| Payload index | 1.000 | 0/20 | 1.000 | 0/20 |
| Scan threshold | 1.000 | 0/20 | 1.000 | 0/20 |
| Spread | 0.975 | 0/20 | 1.000 | 0/20 |

One spread index on 1.20.0 returned p2044 and p2042. Both hits satisfied the filter, but the response missed p2046. Exact search and ACORN returned p2046 and p2044 on that index. This illustrates why a full result count and complete recall need separate measurements. The spread fixture has no guaranteed recall threshold.

In a separate stable matrix run the Native Docker spread probe returned only p1904 on one graph. The exact request on that collection returned p2046 and p2044. The other revision, using identical code and client versions on an independently built graph, returned both expected hits. A targeted follow-up on 40 more spread indexes on 1.20.0 recovered both hits in every build. The short response remains in the original matrix evidence. Its frequency cannot be reliably estimated from this sample.

After the independent review fixes, another 200-index run again produced identical responses across both SDKs and HTTP on each index. Original-profile mean Recall@2 was 0.200 on 1.20.0 with 12 short responses in 20 trials and 0.450 on 1.17.0 with six in 20. The payload, scan and spread profiles each recovered both hits in all 20 trials per server. The separately built indexes explain why these run-specific measurements should remain separate from comparisons of client behavior on a fixed index.
