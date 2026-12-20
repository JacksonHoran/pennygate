# PennyGate roadmap

Milestones are an **ordering**, not a calendar. Each milestone is broken into
GitHub issues labelled `M0`…`M6`. A milestone is complete when every issue in
it is merged and its exit criterion is shown working.

This roadmap replaces §5 of `docs/original-spec.md`. Changes from the spec
are noted inline.

---

## M0 — Repository foundation
- `pyproject.toml` (uv, ruff, mypy, pytest config), `uv.lock`, `.env.example`.
- `pre-commit` config and GitHub Actions CI running the full gate sequence.
- Branch protection on `main`: PR required, CI required.
- `docker-compose.yml`: API, `pgvector/pgvector:pg16`, Redis.
- App factory with `GET /healthz`, settings, structured JSON logging,
  domain error hierarchy and its HTTP handler.
- Alembic set up. Session-scoped testcontainers fixtures in `conftest.py`.
- **Exit:** CI is green on a skeleton app, and `docker compose up` serves
  `/healthz`.

## M1 — Two-sided adapters, routing and virtual keys
- PennyGate's neutral internal format in `schemas/` (ADR 0006).
- Client-side adapter protocol plus the OpenAI client adapter:
  `POST /v1/chat/completions`, non-streaming. *(New: ADR 0006.)*
- `ProviderAdapter` protocol plus the OpenAI-compatible provider adapter
  (OpenAI and Ollama).
- Model registry (`model_pricing`: provider, prices, `max_output_tokens`),
  per-key allowed models and aliases (ADR 0007).
  Aliases are blocked by Q1.
- `virtual_keys` table (hashed keys, team, budgets, cache settings, allowed
  models) and auth, with each client adapter reading its SDK's key header.
- Admin API: create, list and revoke keys, behind an admin credential.
  *(New: not in spec.)* Blocked by Q1.
- **Exit:** the official OpenAI Python SDK works against
  `http://localhost:8000/v1` using a virtual key.

## M2 — Streaming, cost logging, second provider
- Streaming on the OpenAI path: forward chunks as they arrive, buffering
  alongside for cost and cache.
- Capture token usage from streams. Each provider adapter requests usage in
  whatever way its provider supports.
- `request_logs` table. Cost comes from the M1 model registry
  (`model_pricing`).
- Background cost logging off the critical path.
- Mid-stream failure: SSE error event and partial logging (ADR 0003).
- Anthropic provider adapter, including stream translation. *(Moved earlier
  than the spec.)*
- Anthropic client adapter: `POST /v1/messages`, streaming and not.
  *(New: ADR 0006.)* This proves both adapter interfaces against a second
  wire format.
- **Exit:** the OpenAI SDK and the Anthropic SDK can each call both an
  OpenAI model and a Claude model, streamed and not. Every call produces a
  correct `request_logs` row with cost.

## M3 — Hard budgets, rate limits, exact cache
- Micro-dollar reserve-then-settle via Lua; `402` when over budget
  (ADR 0004).
- Per-key token rate limit; `429` when exceeded. Blocked by Q3.
- Exact-match cache with team scoping and the safety rules (ADR 0002).
  **Blocked by open question Q2** (end-customer cache isolation): the
  exact-cache issue cannot start until Q2 is decided. Budgets in this
  milestone are not blocked by Q2.
- Simulated SSE replay for cached hits; cache-bypass headers.
- **Exit:** a concurrency test proves the cap is never exceeded, and a test
  proves teams never share cache entries.

## M4 — Failover and full provider coverage
- Per-key fallback chains; failover before first byte on timeout, `429`
  or `5xx`. Blocked by Q1.
- Google Gemini provider adapter.
- Gemini client adapter: `generateContent` and `streamGenerateContent`.
  *(New: ADR 0006.)*
- **Exit:** a mocked primary-provider outage is served by the fallback, and
  billed at the fallback's price. The Google Gemini SDK can call models from
  all three providers.

## M5 — Semantic cache
- `Embedder` protocol and the sentence-transformers implementation, run in a
  worker thread.
- pgvector embeddings table with an HNSW index and scope filtering. Scope
  follows the Q2 decision, which must already be made in M3.
- Multi-turn bypass, per-key threshold, parameter fingerprint matching.
- **Measure** embedding and lookup latency, and record the result. Revisit
  ADR 0001 if the semantic tier is not worth its cost.
- **Exit:** paraphrased prompts hit the cache within the same scope and miss
  across scopes. Latency numbers are recorded.

## M6 — Observability and proof
- `GET /admin/stats`: total spend, exact/semantic hit rates, estimated
  savings, p95 latency.
- `scripts/benchmark`: a reproducible workload against a mocked or local
  upstream that reports hit rates, latency and dollars saved. Blocked by Q4.
- README: architecture diagram, quick start, `curl` examples, benchmark
  results.
- **Exit:** a stranger can clone the repo, run `docker compose up` and the
  benchmark, and reproduce the README's numbers.

---

## Open questions

Each question names the work it blocks. It must be resolved, usually as an
ADR, before that work starts. Questions are ordered by the milestone they
block.

### Q1. Admin credential, aliases and fallback configuration (blocks M1, M4)
What form the admin credential takes (a static env secret is simplest), and
whether model aliases (ADR 0007) are defined per key or per team. These block
M1. Where fallback chains are configured, per key or per model, blocks M4
failover.

### Q2. End-customer cache isolation (blocks the M3 exact-cache issue and M5)

**Problem.** ADR 0002 isolates the cache by team, which stops one company
seeing another's data. It does not isolate the *end customers* of one
application from each other. Example: a bookstore's support bot sends
"Where's my order? I'm John Smith, 12 Oak St." A different customer later
asks a similar question, and the semantic cache serves John's answer.

**Current partial protections** (none of them a guarantee): tool calls are
never cached; multi-turn requests skip the semantic tier; the calling app
can send `X-PennyGate-Cache: bypass` on personalized requests.

**Options to decide between:**
1. *Per-end-user scope.* Add the request's `user` field to the cache scope
   when a key opts in. This is safe, but hit rates drop for shared questions.
2. *Opt-in caching.* Cache only requests the app marks as general (e.g. a
   `X-PennyGate-Cache: shared` header). This is safe by default, but the app
   has to do the work.
3. *Status quo plus documentation.* Keep team scope and document that apps
   must bypass the cache on personalized requests. This is simplest, but
   unsafe if the app forgets.
4. *A combination,* e.g. option 1 for the semantic tier and team scope for
   the exact tier.

**Why it blocks M3.** The exact-cache issue builds the scope derivation and
fixes which request fields go into the hash. ADR 0002 currently excludes
`user` from the hash, so option 1 or 4 would change that code and that ADR.
Deciding first avoids building the scope logic twice. M5 is a hard block:
the semantic tier is where the leak actually happens, and the pgvector
schema depends on the scope design. M0–M2 are not affected. Any new
`virtual_keys` column can be added in an M3 migration.

**Resolution.** A new ADR that supersedes or amends ADR 0002, plus a
cross-customer leak test in the M3 exit criteria.

### Q3. Token rate-limit definition (blocks M3 rate limiting)
Whether the limit is tokens per minute per key, and whether it is also
enforced per team.

### Q4. Benchmark workload (blocks M6 benchmark)
Whether the benchmark uses a real paraphrase dataset or a generated one.
