# ADR 0007: A local multilingual embedding model, with full-text search as fallback

- **Status:** accepted
- **Date:** 2026-11-28

## Context

The FAQ search needs embeddings for Spanish text. Anthropic offers no embeddings API. The
definition of done asks for `docker compose up` from a clean clone with no secrets, and a
public demo mode. The only paid key the project should need is the LLM's.

## Options

1. **A local model on CPU** with fastembed (ONNX Runtime, no PyTorch):
   `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, 384 dimensions, ~220 MB.
2. **OpenAI's API** (`text-embedding-3-small`): better quality, cheap per call, but it needs a
   second API key and a network call per question, and the demo would not work offline.

## Decision

Option 1, behind an `Embedder` protocol so option 2 can be added later as one more class.
`EMBEDDINGS_PROVIDER` chooses `local` (default), `hash` (word overlap only, for tests) or
`none` (Postgres full-text search in Spanish, no embeddings).

A chunk counts as relevant only if its cosine similarity is at least the model's threshold
(`EmbedderLocal.umbral = 0.35`). No relevant chunk means the tool tells the model to say it does
not know. The threshold leans towards recall: a loosely related chunk is filtered again by the
model, which is told to answer only if the chunk answers the question; a missing chunk forces a
"no sé".

## Measurements (2026-11-28, demo documents, `tests/conocimiento/test_modelo_local.py`)

- 10 in-domain barbería questions: the right section is in the top 3 for 8. Misses:
  "aceptan redcompra?" (a card brand the model does not relate to payments) and "dónde queda la
  barbería?" (generic sections rank above the location one).
- Out-of-domain questions ("¿tienen wifi?", "¿cuál es la capital de Francia?", prices): highest
  similarity 0.29, so none passes the threshold.
- The larger `paraphrase-multilingual-mpnet-base-v2` (1 GB) did not do better on the same set
  (top 3: 8/10), so the small model stays.
- In the Docker image: ~2 s to load, ~20 ms per question, ~680 MB peak RSS for the Python
  process with the model loaded. The image grew to ~1.6 GB.

These are a handful of questions, which is enough to choose a threshold and catch regressions,
but it does not measure quality. The evals (Phase 5) measure FAQ answers in full conversations.

## Consequences

- No extra key and no cost per question. The model is baked into the Docker image, so the
  container starts without downloading it. CI caches it.
- The vectors are not normalised by the model. The code normalises them, so the dot product
  equals cosine similarity.
- **Risk for Phase 8:** 680 MB does not fit a 512 MB free instance. The options are an instance
  with 1 GB, `EMBEDDINGS_PROVIDER=none` (full-text search) or an API embedder.
- Embedding is CPU-bound and runs in a worker thread so it does not block the event loop.
- Known improvement, left as future work: hybrid search (vectors + full text combined with
  reciprocal rank fusion) helps with exact words that appear in the documents but that the
  model does not relate (product or brand names). It would not fix "redcompra": the word is not
  in the documents. That one is a content fix (writing "débito (Redcompra)").
