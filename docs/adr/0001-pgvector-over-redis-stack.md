# 0001. pgvector for the semantic cache, local sentence-transformers embeddings

- Status: Accepted
- Date: 2026-12-19

## Context
The spec allows either Redis Stack vector search or PostgreSQL `pgvector` for
the Tier-2 semantic cache. It also leaves the embedding source open: a hosted
embedding API, or a local model.

## Decision
- Store embeddings in PostgreSQL with `pgvector` (`pgvector/pgvector:pg16`),
  using an HNSW index on cosine distance. Redis stays vanilla and is used only
  for the exact cache, budget counters and rate limits.
- Compute embeddings locally with `sentence-transformers`, behind an
  `Embedder` protocol. Inference runs in a worker thread, off the event loop.

## Consequences
- One fewer infrastructure variant. Similarity matches can be joined and
  queried alongside `request_logs`.
- No per-request embedding cost and no extra network hop. The trade-off is a
  heavier Docker image (torch) and CPU load on the proxy.
- pgvector is slower than in-memory Redis search. Milestone M5 must measure
  embedding and lookup latency, and revisit this ADR if the semantic tier adds
  more than it saves.
