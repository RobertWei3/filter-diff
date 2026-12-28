# Adding a comparison adapter

The smallest example is [Native](../src/filter_diff/adapters/qdrant.py). The comparison [registry and runner](../src/filter_diff/portability.py) use a tuple of framework, backend and mode. The existing Phase 1 `Target` API still serves Haystack document-store checks.

## Another Qdrant integration

1. Add an optional dependency and import it inside the adapter. Listing targets and running the fake contract tests must work without the integration.
2. Subclass `QdrantAdapter`. Set `framework`, `packages`, `prefix` (including a trailing dot for nested metadata) and `limitations`. Declare `scan_unavailable` with a reason when the public API lacks a complete filtered scan. The current registry requires filtered vector retrieval. Register only supported modes in `REGISTRY`.
3. The constructor receives a private server or None and a fresh logical ID to vector mapping. Keep the generated collection name. Use `super().setup()` when the integration accepts a pre-created client. Otherwise create its store at `self.location`, use the same dot-product configuration and retain the client's handle for diagnostics. Provide a reverse point ID map if the framework chooses IDs. Make `close()` safe after partial setup.
4. Implement `write(docs)` through the integration. Keep metadata and vectors intact. Wait for acknowledgement. The shared read-back path uses SDK scroll only for evidence. Missing documents prevent assertions from passing on an empty collection.
5. Implement `translate(expr)` in the framework dialect. Inherit the SDK dialect only if the API accepts that model. Raise `Unsupported` on an unmapped operand. Recognize explicit framework refusals in `refused(exc)`. Keep unrecognized exceptions visible.
6. Implement `scan(condition)` returning every logical ID when applicable and `vector(condition)` returning ordered pairs of logical ID and score. Query through the framework. Do not sort, truncate, repair or re-filter its hits. Declare `exact = False` for approximate search. Use the framework's pagination or exhaust its cursor.
7. Capture a copy of returned user metadata in `self.returned` keyed by logical ID. List automatically added metadata keys in `generated_fields`. The observer retains them when the SDK payload already contains a user field of that name.
8. Verify the observer sees the integration's actual SDK calls. It wraps only this collection's private client during a query and passes through every argument and response. If the integration uses a different SDK method, adapt the observer. A path with no observed call is incomplete. Haystack's private client handle is version-sensitive.

A different database needs its own resource configuration, fixture inspection, filter mapping and observation boundary. Reuse comparison decisions where the semantics match. Keep unsupported combinations out of the registry. The current server session and report title are Qdrant-specific.

## Contract checks

```bash
python -m pip install -e '.[dev]'
python -m pytest -q tests/test_portability.py
python -m pip install -e '.[compare]'
export HAYSTACK_TELEMETRY_ENABLED=false
python -m pytest -q tests/live_qdrant.py -k broken_mapping
filter-diff compare --framework langchain --case eq-string --check --out report/positive
filter-diff compare --framework langchain --case in-empty-list --check --out report/negative
python -m pytest -q tests/live_qdrant.py
```

The fake adapter tests exercise failures at setup, write, read-back, translation and query, result loss, ties, approximate retrieval, pagination, reporting and replay. The live mapping test changes one field in a test subclass and requires exactly one affected result. The last command also starts isolated containers and verifies concurrent interruption and startup failure cleanup.

For each new path, repeat both controls in both modes, then use the [full comparison procedure](PHASE2.md). Verify the first divergent field, captured SDK IDs, collection ownership and version metadata. The Phase 2 evidence verifier intentionally targets the original six paths and catalog.

## Opt-in compatibility paths

Use [the separate registry](../src/filter_diff/compat/vectors.py) for the fixed scalar vector experiment. The original registry defines the Phase 2 matrix, review targets and behavior driver. Registering additional paths there changes historical selection. Implement write, independent read-back, real public retrieval, trace and idempotent teardown. Preserve SDK order and repeated IDs through the scoring boundary. Scope any interception to the private instance and restore methods in a finally block. Declare unsupported operations before invoking the adapter. Define distance, score conversion, input types, candidate count, order and ties against the fixture. A bounded get without a continuation cursor cannot establish exhaustive scanning.

Run `python -m pytest -q tests/test_compat*.py` before the [live procedures](PHASE5.md). Add a positive result, a higher ranked excluded item, a zero-match request and a fault that independently violates the contract for each new path. Use the public integration for operations. Restrict native diagnostic calls to setup, inspection, independent controls and cleanup. Memory and managed retrieval use separate plans.
