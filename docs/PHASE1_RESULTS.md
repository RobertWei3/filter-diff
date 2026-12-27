# Phase 1 verification

Each cell below comes from a real run. Both JUnit files and the CLI JSON agree on every required case.
An incomplete result means the fixture could not be prepared. It is excluded from query failures.

| Store | Passed | Failed | Incomplete | CLI exit |
|---|---:|---:|---:|---:|
| FAISS | 22 | 1 | 0 | 1 |
| Chroma | 4 | 19 | 0 | 1 |
| Qdrant | 20 | 3 | 0 | 1 |
| pgvector | 18 | 5 | 0 | 1 |
| Elasticsearch | 20 | 1 | 2 | 2 |
| OpenSearch | 20 | 1 | 2 | 2 |
| Weaviate | 5 | 16 | 2 | 2 |
| **Total** | **109** | **46** | **6** | |

## Case results

Required rows use explicit ID sets. Exploratory rows describe agreement with the live reference.
A rejection or difference alone does not establish a backend bug.

| Case | Rule | FAISS | Chroma | Qdrant | pgvector | Elasticsearch | OpenSearch | Weaviate |
|---|---|---|---|---|---|---|---|---|
| `eq-string` | required | pass | pass | pass | pass | pass | pass | pass |
| `ne-missing-field` | exploratory | same | same | same | same | same | same | same |
| `eq-none` | exploratory | same | explicit_error | explicit_error | same | same | same | same |
| `eq-int-vs-float` | exploratory | same | same | same | same | same | same | same |
| `eq-bool-vs-int` | exploratory | same | different | different | unexpected_error | unexpected_error | unexpected_error | unexpected_error |
| `eq-int-vs-bool` | exploratory | same | different | different | unexpected_error | unexpected_error | unexpected_error | unexpected_error |
| `in-list` | exploratory | same | same | same | same | same | same | same |
| `not-in-missing-field` | exploratory | same | same | same | same | same | same | same |
| `in-empty-list` | required | pass | ChromaDocumentStoreFilterError | pass | pass | pass | pass | WeaviateInvalidInputError |
| `not-in-empty-list` | exploratory | same | explicit_error | same | same | same | same | unexpected_error |
| `in-non-list` | exploratory | same | same | same | same | same | same | same |
| `gt-number` | exploratory | same | same | same | same | same | same | same |
| `gte-number` | exploratory | same | same | same | same | same | same | same |
| `gt-none` | exploratory | same | explicit_error | explicit_error | same | same | same | same |
| `gt-plain-string` | exploratory | answers_when_ref_refuses | same | same | same | same | same | same |
| `gt-date` | exploratory | same | explicit_error | same | same | same | same | same |
| `eq-date-timezone` | exploratory | different | different | different | different | same | same | different |
| `and-basic` | exploratory | same | same | same | same | same | same | same |
| `or-basic` | exploratory | same | same | same | same | same | same | same |
| `not-semantics` | exploratory | same | explicit_error | same | explicit_error | same | same | same |
| `and-empty` | exploratory | same | unexpected_error | explicit_error | explicit_error | same | same | unexpected_error |
| `or-empty` | exploratory | same | unexpected_error | explicit_error | explicit_error | different | different | unexpected_error |
| `nested-logic` | exploratory | same | same | same | same | same | same | same |
| `nested-key` | required | pass | wrong IDs | pass | pass | pass | pass | DocumentStoreError |
| `nested-eq` | required | pass | wrong IDs | pass | pass | pass | pass | DocumentStoreError |
| `nested-ne` | required | pass | wrong IDs | pass | pass | pass | pass | DocumentStoreError |
| `nested-in` | required | pass | wrong IDs | pass | pass | pass | pass | DocumentStoreError |
| `nested-not-in` | required | pass | wrong IDs | pass | pass | pass | pass | DocumentStoreError |
| `nested-gt` | required | pass | wrong IDs | pass | pass | pass | pass | DocumentStoreError |
| `nested-eq-3-levels` | required | pass | wrong IDs | pass | pass | pass | pass | DocumentStoreError |
| `nested-and` | required | pass | wrong IDs | pass | pass | pass | pass | DocumentStoreError |
| `nested-eq-odd-shapes` | required | pass | wrong IDs | pass | pass | write rejected | write rejected | write rejected |
| `nested-ne-odd-shapes` | required | pass | wrong IDs | pass | pass | write rejected | write rejected | write rejected |
| `draft-in-empty-list` | required | pass | ChromaDocumentStoreFilterError | pass | pass | pass | pass | WeaviateInvalidInputError |
| `draft-not-in-empty-list` | required | pass | ChromaDocumentStoreFilterError | pass | pass | pass | pass | WeaviateInvalidInputError |
| `draft-and-empty` | required | pass | IndexError | FilterError | FilterError | pass | pass | WeaviateInvalidInputError |
| `draft-or-empty` | required | pass | IndexError | FilterError | FilterError | wrong IDs | wrong IDs | WeaviateInvalidInputError |
| `draft-not-empty` | required | FilterError | ChromaDocumentStoreFilterError | FilterError | FilterError | pass | pass | WeaviateInvalidInputError |
| `or-with-nested-and` | required | pass | pass | pass | pass | pass | pass | pass |
| `not-with-nested-or` | required | pass | ChromaDocumentStoreFilterError | pass | FilterError | pass | pass | pass |
| `strong-comparison-equal` | required | pass | pass | pass | pass | pass | pass | pass |
| `strong-and-operator` | required | pass | pass | pass | pass | pass | pass | pass |
| `strong-not-operator` | required | pass | ChromaDocumentStoreFilterError | pass | FilterError | pass | pass | wrong IDs |
| `strong-comparison-less-than-with-iso-date` | required | pass | ChromaDocumentStoreFilterError | pass | pass | pass | pass | wrong IDs |

## Run metadata

### FAISS

- 2026-12-27 04:38 UTC, Python 3.14.8, embedded
- Integration source `3b5a24ae3e3cde9d294afc23305b254f77c2deb8`
- Installed distributions haystack-ai 3.5.0, faiss-haystack 3.1.1, faiss-cpu 1.16.0
- FAISS requires at least one NOT condition.

### Chroma

- 2026-12-27 04:38 UTC, Python 3.14.8, embedded
- Integration source `3b5a24ae3e3cde9d294afc23305b254f77c2deb8`
- Installed distributions haystack-ai 3.5.0, chroma-haystack 5.1.1, chromadb 1.5.9
- Chroma may drop nested metadata on write.
- Membership requires a nonempty list.
- Null comparisons are unsupported.
- Ordered date comparisons are unsupported.
- The integration does not support logical NOT.

### Qdrant

- 2026-12-27 04:38 UTC, Python 3.14.8, embedded
- Integration source `3b5a24ae3e3cde9d294afc23305b254f77c2deb8`
- Installed distributions haystack-ai 3.5.0, qdrant-haystack 14.0.0, qdrant-client 1.20.0
- The integration rejects null comparison operands.
- Qdrant requires nonempty logical groups.

### pgvector

- 2026-12-27 04:37 UTC, Python 3.15.2, docker
- Integration source `3b5a24ae3e3cde9d294afc23305b254f77c2deb8`
- Installed distributions haystack-ai 3.6.0, pgvector-haystack 8.2.2.dev253+g8cdba8ab4, psycopg 3.3.10, pgvector 0.5.1
- Server PostgreSQL 17.12 (Debian 17.12-1.pgdg13+1) on aarch64-unknown-linux-gnu, compiled by gcc (Debian 14.2.0-19) 14.2.0, 64-bit|1.0.0
- Image `pgvector/pgvector:pg17@sha256:5b07d56d9dff59b4dcfa6bb385f1870c9c4a2f30389bab4444e8d361e0739061`
- The integration does not implement logical NOT.
- Logical groups must have conditions.

### Elasticsearch

- 2026-12-27 04:38 UTC, Python 3.15.2, docker
- Integration source `3b5a24ae3e3cde9d294afc23305b254f77c2deb8`
- Installed distributions haystack-ai 3.6.0, elasticsearch-haystack 8.0.1.dev238+g8cdba8ab4, elasticsearch 8.19.3
- Server 8.19.7
- Image `docker.elastic.co/elasticsearch/elasticsearch:8.19.7@sha256:655d2801fa29bdb75c7d7862f32897f74b51ce5c7e0c1fa9ef3f5f40b07a8c88`
- A single mapped field cannot be both an object and a string.

### OpenSearch

- 2026-12-27 04:38 UTC, Python 3.15.2, docker
- Integration source `3b5a24ae3e3cde9d294afc23305b254f77c2deb8`
- Installed distributions haystack-ai 3.6.0, opensearch-haystack 10.0.1.dev212+g8cdba8ab4, opensearch-py 3.2.0
- Server 3.5.0
- Image `opensearchproject/opensearch:3.5.0@sha256:dbb01641baadae5104e18acd888bf05e8fdd9af3567fd30624a76ba3e5a31dec`
- A single mapped field cannot be both an object and a string.

### Weaviate

- 2026-12-27 04:39 UTC, Python 3.15.2, docker
- Integration source `3b5a24ae3e3cde9d294afc23305b254f77c2deb8`
- Installed distributions haystack-ai 3.6.0, weaviate-haystack 8.2.1.dev266+g8cdba8ab4, weaviate-client 4.25.1
- Server 1.41.3
- Image `cr.weaviate.io/semitechnologies/weaviate:1.41.3@sha256:e300d41faf1cff599b567b3120c658a5bb7edc7eef8334951316cafb2ae814c2`
- A single mapped field cannot be both an object and a string.
- Nested property filtering is disabled in the default server configuration.
- Logical groups require at least one operand.
- The client requires nonempty membership operands.
