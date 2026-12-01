# filter-diff

**Same filter, different vector store, different answer?**

RAG frameworks let you write one metadata filter and run it on any vector store.
Under the hood, every store has its own translator from the framework's filter
language to the store's native query. Those translators are written by different
people, and they don't always agree.

`filter-diff` runs one set of framework-neutral filter cases on a reference
implementation and on each store, then prints a compatibility matrix:

| verdict | meaning |
|---|---|
| ✅ | same documents as the reference |
| ⚠️ | the store clearly says "not supported" (an honest limitation) |
| ❓ | an unexpected error such as `IndexError` |
| 🔸 | the reference refuses the filter, but the store returns results anyway |
| ❌ | **the store silently returns different documents** |

❌ is the one that hurts: no error, wrong context for your LLM.

## Current scope (v0.1)

- Framework: **Haystack 2.x**, with `InMemoryDocumentStore` as the reference
- Stores: **FAISS**, **Chroma**, **Qdrant** (all run in-process, no Docker needed)
- 24 cases: missing fields and nulls, int vs float, bool vs int, empty lists,
  string and date ranges, timezones, NOT semantics, empty AND/OR, nested keys

Planned: LlamaIndex (`MetadataFilters`) and LangChain (`structured_query`
translators), more stores via Docker, a scheduled CI run and a published matrix.

## Quick start

```bash
git clone <this repo> && cd filter-diff
python -m venv .venv && source .venv/bin/activate
pip install -e ".[all,dev]"

filter-diff targets          # list available targets
filter-diff run              # writes report/report.md and report/results.json
filter-diff run --targets haystack/qdrant
```

On macOS, if FAISS hangs, set `OMP_NUM_THREADS=1`.

## Writing cases

Cases live in YAML (`cases/core.yaml`). Filters use a small neutral syntax:

```yaml
- id: in-empty-list
  group: membership
  filter: {field: tag, op: in, value: []}
  why: Empty in should match nothing.
```

- comparison: `{field, op, value}` with `op` in `== != > >= < <= in "not in"`
- logic: `{op: AND|OR|NOT, conditions: [...]}`
- dotted fields address nested metadata: `nested.k`

Expected results are not written by hand: they come from the reference implementation.

## How it works

1. Every target gets a fresh store. Documents are written one at a time.
2. Documents are read back and compared with what was written (type-strict),
   so you can tell "the translator is wrong" from "the store dropped the value on write".
3. Each case is translated by the target's adapter and run as a metadata-only
   `filter_documents` call (no embeddings involved).
4. Outcomes are classified against the reference and rendered as Markdown and JSON.

Adding a store means writing one small adapter class (`src/filter_diff/adapters/`).

## Reading the results responsibly

A difference is not automatically a bug. Stores have documented limits, and the
reference has quirks of its own (Haystack treats `True == 1`, for example).
Before opening an upstream issue: check the store's docs, search existing
issues and PRs, and confirm a real user would be affected. Every report records
exact package versions; please include them.

## License

Apache-2.0
