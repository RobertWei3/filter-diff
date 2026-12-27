# Reviewing a pull request

Run the installed **trusted** harness in a disposable environment. Both revisions execute inside isolated Linux containers. Use a local Docker engine and a trusted checkout of the harness. Even an embedded review needs Docker for process isolation. A documentation-only diff needs no worker. Never use a production Docker endpoint, credentials or a self-hosted runner for an untrusted change.

## Quick start

Use Python 3.14 and a clean virtual environment for the measured lock. Install from a trusted checkout, then point the command at a Git repository that contains both commits. No files are installed in that repository.

```bash
python -m pip install -r ci/review.txt
python -m pip install --no-deps .
filter-diff review --repo . --base HEAD^ --head HEAD --scope local
filter-diff review --repo /path/to/haystack-core-integrations \
  --base 66d5c0db5682c5bb71b6d13a8ad034d267f00f2c \
  --head 01d363fb874baaf90917325312a0cf22bc212084
```

The first run is a local preview. The second should flag changed test coverage while identifying fixes to empty membership. The default suite is all 44 cases. Narrow an investigation with `--suite core` or `--case in-empty-list`. A focused replay establishes only the selected coverage. A review uses committed trees and ignores working-tree edits.

## Selection and provenance

- `--scope auto` compares the two supplied trees, including deleted paths and both names of renames. A Haystack integration under `integrations/<store>/src` selects its store. The Qdrant store runs both operations and modes. The six other stores run the Phase 1 scan. A server-only selection adds a local native smoke check.
- `libs/partners/qdrant/langchain_qdrant` selects LangChain. Changes under `qdrant_client/` or to the shared Qdrant adapter select all six Qdrant paths. Shared and unknown files fall back to all twelve targets. Unrecognized repositories without supported sources are incomplete. A documentation-only diff of root or docs Markdown and reStructuredText files produces a summary with zero cells.
- `--scope full` always runs the stable matrix. `--scope local` omits Docker for an explicitly requested preview. Changes to tests, fixtures, review policy, evaluation or dependency inputs require human review. The proposal cannot approve its own exception or change the trusted YAML.
- For an intentional dependency comparison, prepare a second trusted site-packages directory and pass `--head-site /path/to/site-packages`. The CLI reads version metadata for the packages in the trusted lock and builds a separate Linux image. It never mounts or executes the supplied installation. An explicit dependency comparison runs even when the Git trees are identical. A dependency change requires human review. Never install a PR-provided requirements file automatically.

## Evidence isolation

The trusted CLI owns revision selection, the full catalog and expectations, operation plan, exception rules, service endpoints, versions, scoring and file creation. It builds the worker image from the packaged Dockerfile and exact dependency pins in a dedicated context. No build instruction comes from the reviewed repository. The first build needs public package and image access. Later runs reuse Docker layers. Both sides use the same image ID unless explicitly testing dependency versions.

Each revision and target receives a separate non-root, read-only container. The only host bind is a read-only, newly exported source tree and adapter entry point. External integrations also receive a copy of the adapter package. No working checkout, host environment, Docker socket, previous output, GitHub command files or writable host directory is exposed. Scratch space is temporary. Capabilities are dropped, privilege escalation is disabled and CPU, memory, process count, elapsed time and response size are bounded. There is no host execution fallback.

For local targets the worker runs on a [Docker network with no external interfaces](https://docs.docker.com/engine/network/drivers/none/). For server targets the controller starts a fresh pinned database without published ports and probes it before sharing only its offline network namespace with the corresponding worker. Separate targets never share the same server. Cleanup uses unique ownership labels, including on timeout.

The worker receives synthetic documents, deterministic vectors, neutral filters and a per-request nonce via stdin. It has no authority to issue a verdict. A bounded JSON reply carries only observations and import evidence. The controller checks identity, import paths, result shape, operation coverage, SDK traces and actual IDs. It evaluates the Phase 1 reference independently, rechecks vector ranking and conversion, and writes the baseline and final artifacts outside the worker. Invalid replies, timeouts, missing Docker or a failed image build give exit 2. Replays include both SHAs and the trusted catalog digest.

This boundary protects the evaluator and stored evidence. It cannot prove that arbitrary Python honestly reported each internal SDK call. Treat trace contents as claims from the subject. Trust the Docker host, kernel, dependency sources and the workflow definition. Use an independently pinned trusted workflow or repository rules for enforcement. A workflow a contributor can rewrite in the same PR is not a trustworthy approval authority.

## Decisions

| Exit | Meaning |
|---|---|
| 0 | No new violation or review request. Existing failures, fixes, approved exceptions and unavailable optional operations remain visible. |
| 1 | Required regression, loss of capability, more incorrect IDs, or a changed failure signature. |
| 2 | Incomplete evidence. This takes precedence over all other decisions. |
| 3 | Review an observable change without an explicit contract, a coverage or policy change, or a dependency change. |

Cells are keyed by target (including mode), operation, dataset and case. Exact matches of existing failures are pre-existing. An increased number of missing and extra IDs is a worsening. Other changed failures block separately. An exploratory query with a changed result requires review. The comparison excludes diagnostics relative to other clients and normalizes ephemeral Weaviate index and shard names. Original messages remain in the raw evidence.

Use a new or empty `--out` directory. Otherwise a fresh directory under `report/` is printed. Read `report.md` for the decision, impact and replay command, `results.json` for structured outcomes and `junit.xml` for the summary and per-cell statuses. Each completed side also supplies `base.json` or `head.json`. Each new failure has a single-case YAML fixture. It retains the original documents in order because that order determines the synthetic vectors and non-matching controls. Use the printed command with `--case ID` for a focused repeat on the same revisions.

## Approved exceptions

Only the base tree's `.filter-diff/exceptions.yaml` is trusted. Copy the exact fingerprint from a reviewed regression. An example entry follows.

```yaml
- target: native/qdrant/local
  operation: scan
  dataset: core
  case: eq-string
  owner: storage-team
  reason: "Tracking the approved temporary behavior in issue 123"
  review_by: "2027-01-31"
  fingerprint: "0000000000000000000000000000000000000000000000000000000000000000"
```

The UTC date is inclusive. Only the matching new failure can be excepted. An expired exception on a known failure requires review. Incomplete jobs, capability loss and changed failures cannot be waived. Editing policy in the proposal triggers review.

## Actions

[The workflow](../.github/workflows/review.yml) handles pull requests, manual runs, a nightly full comparison against the previous commit and a weekly dependency sweep on the same source. It also exposes `workflow_call`. External callers should pin the workflow to a reviewed commit and set `harness-repository` to the trusted filter-diff repository and `harness-sha` to its full commit ID. The subject is the caller repository. The default harness for this repository comes from the base SHA. Bootstrap needs a trusted commit containing Phase 3. A PR introducing the workflow on an older base cannot use its own harness to approve itself. The job fails closed if the trusted lock is missing. Every relevant run first executes the trusted unit suite, then exercises local targets against both revisions.

The stable **filter-diff summary** job runs even for documentation and failed setup. It reads artifacts on a separate hosted runner and never executes the subject. Advisory mode publishes exit 1 and 3 without failing the workflow. Exit 2 and missing jobs fail the check. The comparison and summary jobs remain advisory during hosted validation. Only the trusted controller creates artifacts. The summary job treats the Markdown as data. Superseded PR runs cancel. No secrets, write permission, PR comments or cloud checks are used. Keep credentialed checks in a separate trusted workflow.

Run `python -m pytest -q tests/live_review_isolation.py` for the real container boundary and timeout probes. Run `python scripts/verify_review.py --out report/review-proof` from a trusted checkout with the CLI on PATH. The verifier creates a synthetic bare repository inside the new evidence directory and checks every scenario twice. See [measured results](PHASE3_RESULTS.md).
