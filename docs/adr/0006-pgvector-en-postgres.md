# ADR 0006: Vectors in Postgres (pgvector), not a separate vector database

- **Status:** accepted
- **Date:** 2026-11-28

## Context

FAQ answers come from each business's Markdown documents (policies, FAQ), split into chunks
and searched by meaning (embeddings). The corpus is tiny: each demo business has 13 chunks, and
a real small business would have tens, not millions. Every search is scoped to one business.
The project already runs Postgres, and the image (`pgvector/pgvector:pg16`) ships pgvector.

## Decision

Store the vectors in a `vector(384)` column of `fragmento`, next to the chunk text and the
Spanish full-text column that already existed. Search with pgvector's cosine distance (`<=>`),
filtered by `negocio_id` and by `embedding_modelo`. No approximate index (HNSW/IVFFlat): with
a few dozen rows per business an exact scan is fast and never misses a result.

## Alternatives considered

- **A separate vector database (Qdrant, Pinecone, Chroma).** Built for millions of vectors
  and approximate search. Here it would add a service to run and deploy, a second source of
  truth to keep in sync with `documento` (deletes, re-ingestion), and a network hop per search.
  Isolation by business would rely on a metadata filter instead of a SQL `WHERE` in the same
  query as everything else.
- **Vectors in memory (numpy) loaded at startup.** Simple, but every API instance would have to
  reload them on every document change.

## Consequences

- One database, one transaction: re-ingesting a document replaces its chunks and vectors
  atomically, and tests run against the same Postgres as everything else.
- Neon and Supabase both offer pgvector, so the deployment plan (Phase 8) does not change.
- The vector size is fixed by the column. Changing to a model with another size needs a
  migration. `embedding_modelo` prevents comparing vectors from different models: a search
  only uses chunks embedded with the current model and otherwise falls back to full-text
  search.
- If a business ever had many thousands of chunks, an HNSW index can be added in a migration.
