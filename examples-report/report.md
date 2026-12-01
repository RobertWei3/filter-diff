# filter-diff report

Run at 2026-12-01 02:09 UTC, Python 3.13.18. Reference: **InMemory (reference)** (`haystack/inmemory`).

## Versions

| target | packages |
|---|---|
| InMemory (reference) | haystack-ai 3.5.0 |
| FAISS | haystack-ai 3.5.0, faiss-haystack 3.1.1, faiss-cpu 1.16.0 |
| Chroma | haystack-ai 3.5.0, chroma-haystack 5.1.1, chromadb 1.5.9 |
| Qdrant | haystack-ai 3.5.0, qdrant-haystack 14.0.0, qdrant-client 1.20.0 |

## Legend

- ✅ same as reference
- ⚠️ clear 'not supported' error
- ❓ unexpected error
- 🔸 reference refuses, target returns results
- ❌ silently returns different documents

In ❌ cells, `+x` means the target also returned document x, `−x` means it missed document x.

## Summary

| target | ✅ | ⚠️ | ❓ | 🔸 | ❌ |
|---|---|---|---|---|---|
| FAISS | 21 | 0 | 0 | 1 | 2 |
| Chroma | 12 | 6 | 2 | 0 | 4 |
| Qdrant | 16 | 4 | 0 | 0 | 4 |

## Matrix

| case | reference | FAISS | Chroma | Qdrant |
|---|---|---|---|---|
| `eq-string` | `a` | ✅ | ✅ | ✅ |
| `ne-missing-field` | `b, c, d, e` | ✅ | ✅ | ✅ |
| `eq-none` | `c, d, e` | ✅ | ⚠️ `ChromaDocumentStoreFilterError` | ⚠️ `FilterError` |
| `eq-int-vs-float` | `b` | ✅ | ✅ | ✅ |
| `eq-bool-vs-int` | `a` | ✅ | ❌ `−a` | ❌ `−a` |
| `eq-int-vs-bool` | `a` | ✅ | ❌ `−a` | ❌ `−a` |
| `in-list` | `a, b` | ✅ | ✅ | ✅ |
| `not-in-missing-field` | `b, c, d, e` | ✅ | ✅ | ✅ |
| `in-empty-list` | `(none)` | ✅ | ⚠️ `ChromaDocumentStoreFilterError` | ❌ `+a,b,c,d,e` |
| `not-in-empty-list` | `a, b, c, d, e` | ✅ | ⚠️ `ChromaDocumentStoreFilterError` | ✅ |
| `in-non-list` | error `FilterError` | ✅ | ✅ | ✅ |
| `gt-number` | `b, c` | ✅ | ✅ | ✅ |
| `gte-number` | `b, c` | ✅ | ✅ | ✅ |
| `gt-none` | `(none)` | ✅ | ⚠️ `ChromaDocumentStoreFilterError` | ⚠️ `FilterError` |
| `gt-plain-string` | error `FilterError` | 🔸 `b, c, d, e` | ✅ | ✅ |
| `gt-date` | `e` | ✅ | ⚠️ `ChromaDocumentStoreFilterError` | ✅ |
| `eq-date-timezone` | `e` | ❌ `−e` | ❌ `−e` | ❌ `−e` |
| `and-basic` | `b` | ✅ | ✅ | ✅ |
| `or-basic` | `a, c` | ✅ | ✅ | ✅ |
| `not-semantics` | `a, c, d, e` | ✅ | ⚠️ `ChromaDocumentStoreFilterError` | ✅ |
| `and-empty` | `a, b, c, d, e` | ✅ | ❓ `IndexError` | ⚠️ `FilterError` |
| `or-empty` | `(none)` | ✅ | ❓ `IndexError` | ⚠️ `FilterError` |
| `nested-logic` | `a, d` | ✅ | ✅ | ✅ |
| `nested-key` | `e` | ❌ `−e` | ❌ `−e` | ✅ |

## Storage fidelity

Documents are written one by one and read back before any filter runs. A filter cannot match a value the store never kept.

**Chroma**

- `c`: dropped `tag` (was None)
- `e`: dropped `nested` (was {'k': 1})

## Details

### `eq-none` (equality)

Is "field is null" the same as "field is missing"? Some stores cannot store null at all.

```json
{"field": "tag", "op": "==", "value": null}
```

- **Reference** returns `c, d, e`
- ⚠️ **Chroma** raises `ChromaDocumentStoreFilterError` (explicit): Invalid 'metadata filter' : Expected where operand value to be a str, int, float, bool, or list of those type, got None
- ⚠️ **Qdrant** raises `FilterError` (explicit): 'field' or 'value' not found for '=='

### `eq-bool-vs-int` (equality)

In Python True == 1. Should a filter inherit that?

```json
{"field": "flag", "op": "==", "value": 1}
```

- **Reference** returns `a`
- ❌ **Chroma** returns `(none)`
- ❌ **Qdrant** returns `(none)`

### `eq-int-vs-bool` (equality)

Mirror of the previous case.

```json
{"field": "n", "op": "==", "value": true}
```

- **Reference** returns `a`
- ❌ **Chroma** returns `(none)`
- ❌ **Qdrant** returns `(none)`

### `in-empty-list` (membership)

Empty in should match nothing. A naive translation produces "no constraint" and returns everything.

```json
{"field": "tag", "op": "in", "value": []}
```

- **Reference** returns `(none)`
- ⚠️ **Chroma** raises `ChromaDocumentStoreFilterError` (explicit): Invalid 'metadata filter' : Expected where operand value to be a non-empty list, and all values to be of the same type got []
- ❌ **Qdrant** returns `a, b, c, d, e`

### `not-in-empty-list` (membership)

Empty not in should match everything, including documents without the field.

```json
{"field": "tag", "op": "not in", "value": []}
```

- **Reference** returns `a, b, c, d, e`
- ⚠️ **Chroma** raises `ChromaDocumentStoreFilterError` (explicit): Invalid 'metadata filter' : Expected where operand value to be a non-empty list, and all values to be of the same type got []

### `gt-none` (range)

Comparing with null. Error, or match nothing?

```json
{"field": "n", "op": ">", "value": null}
```

- **Reference** returns `(none)`
- ⚠️ **Chroma** raises `ChromaDocumentStoreFilterError` (explicit): Invalid 'metadata filter' : Expected operand value to be an int or a float for operator $gt, got None
- ⚠️ **Qdrant** raises `FilterError` (explicit): 'field' or 'value' not found for '>'

### `gt-plain-string` (range)

Plain strings are not orderable in some frameworks; others compare alphabetically.

```json
{"field": "name", "op": ">", "value": "b"}
```

- **Reference** raises `FilterError` (explicit): Can't compare strings using operators '>', '>=', '<', '<='. Strings are only comparable if they are ISO formatted dates.
- 🔸 **FAISS** returns `b, c, d, e`

### `gt-date` (range)

ISO date strings. Some stores only order numbers.

```json
{"field": "date", "op": ">", "value": "2024-06-01"}
```

- **Reference** returns `e`
- ⚠️ **Chroma** raises `ChromaDocumentStoreFilterError` (explicit): Invalid 'metadata filter' : Expected operand value to be an int or a float for operator $gt, got 2024-06-01

### `eq-date-timezone` (range)

Same instant, one string has a timezone and one does not.

```json
{"field": "date", "op": "==", "value": "2025-01-01T00:00:00+00:00"}
```

- **Reference** returns `e`
- ❌ **FAISS** returns `(none)`
- ❌ **Chroma** returns `(none)`
- ❌ **Qdrant** returns `(none)`

### `not-semantics` (logic)

NOT with several conditions means not (A and B), not "neither A nor B".

```json
{"op": "NOT", "conditions": [{"field": "n", "op": ">=", "value": 2}, {"field": "tag", "op": "==", "value": "y"}]}
```

- **Reference** returns `a, c, d, e`
- ⚠️ **Chroma** raises `ChromaDocumentStoreFilterError` (explicit): Unknown operator NOT

### `and-empty` (logic)

By convention an empty AND is true (matches everything).

```json
{"op": "AND", "conditions": []}
```

- **Reference** returns `a, b, c, d, e`
- ❓ **Chroma** raises `IndexError` (unexpected): list index out of range
- ⚠️ **Qdrant** raises `FilterError` (explicit): 'conditions' not found for 'AND'

### `or-empty` (logic)

By convention an empty OR is false (matches nothing).

```json
{"op": "OR", "conditions": []}
```

- **Reference** returns `(none)`
- ❓ **Chroma** raises `IndexError` (unexpected): list index out of range
- ⚠️ **Qdrant** raises `FilterError` (explicit): 'conditions' not found for 'OR'

### `nested-key` (nested)

Dotted path into a nested dict. Some stores flatten or drop nested values.

```json
{"field": "nested.k", "op": "==", "value": 1}
```

- **Reference** returns `e`
- ❌ **FAISS** returns `(none)`
- ❌ **Chroma** returns `(none)` — likely cause: the store changed the filtered field on write for `e`
