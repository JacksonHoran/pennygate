> [!WARNING]
> **Historical document. Do not implement from this file.**
>
> This is the original project spec, kept unchanged as a record of where
> PennyGate started. It has been superseded. Where it conflicts with the
> documents below, they win (see `AGENTS.md` §1):
>
> | Spec section | Superseded by |
> |---|---|
> | §2 Python 3.11+; Redis vector search option | `AGENTS.md` §6 (Python 3.12+); ADR 0001 (pgvector, local embeddings) |
> | §3 intro; §3.4 OpenAI-only inbound API and single-provider assumptions | ADR 0006 (two-sided adapters), ADR 0007 (model routing) |
> | §3.3 unscoped cache keys; caching rules | ADR 0002 (team-scoped cache, safety rules) |
> | §3.4 failover at any point | ADR 0003 (failover only before first byte) |
> | §3.5, §4 `INCRBYFLOAT` spend counters | ADR 0004 (integer micro-dollars, reserve then settle) |
> | §4 table definitions | ADRs 0002 and 0004 add columns. After M1, the Alembic migrations are the source of truth. |
> | §5 weekly roadmap | `docs/roadmap.md` |
> | §6 coding-agent guidelines | `AGENTS.md` |
>
> New decisions go in a new ADR, never in this file.

# Project Spec: LLM Cost-Control & Caching Proxy

## 1. Project Overview
Build an AI-aware, OpenAI-compatible API gateway in Python that sits between client applications and hosted LLM providers (OpenAI, Anthropic, Google, or local models). Applications point their SDK base URL to this proxy instead of calling providers directly.

**Core Goals:**
* Hide real upstream provider API keys behind internal virtual keys.
* Enforce token-level rate limits and hard dollar budgets to prevent runaway loops.
* Reduce API spend and latency via two-tier caching (exact-match + semantic).
* Support real-time Server-Sent Events (SSE) streaming without blocking on database writes.
* Provide full cost observability and automatic provider failover.

---

## 2. Tech Stack
* **Language & Framework:** Python 3.11+, FastAPI
* **HTTP Client:** `httpx.AsyncClient` (non-blocking upstream calls and streaming)
* **Cache & Rate Limiting:** Redis (exact-match cache, atomic budget counters, vector search for semantic cache)
* **Database:** PostgreSQL (virtual keys, model pricing tables, async request/cost audit logs; optionally `pgvector` if not using Redis Vector Search)
* **Infrastructure & Testing:** Docker, Docker Compose, `pytest`, `respx` / `pytest-httpx` (for mocking upstream LLM APIs)

---

## 3. Request Lifecycle (Architecture Pipeline)
Every request to `POST /v1/chat/completions` flows through the following pipeline:

1. **Virtual Key Auth:** Validate internal API key (e.g., `Bearer team-support-key`), map it to a user/team/feature, and load associated budget/routing rules.
2. **Budget & Rate-Limit Check:** Check Redis atomic counters for token rate limits and hard daily/monthly dollar caps. Reject immediately (`429` or `402`) if exceeded.
3. **Two-Tier Cache Lookup:**
   * **Tier 1 (Exact Match):** SHA-256 hash of `(prompt + model + temperature + relevant params)` looked up in Redis (< 2ms).
   * **Tier 2 (Semantic Cache):** On exact miss (and for stateless/single-turn queries), embed the prompt and run a cosine similarity search. Return cached response if similarity exceeds the key's configurable threshold (default `0.92`).
   * *Note:* If the client requested `stream: true` and the cache hits, simulate SSE chunk streaming back to the client.
4. **Smart Routing & Failover:** On cache miss, forward the request to the upstream provider. If the primary provider times out or returns `429`/`5xx`, automatically fail over to a configured fallback model/provider.
5. **Streaming & Async Cost Logging:**
   * Stream SSE chunks back to the client in real time while buffering chunks in memory.
   * Once complete, extract token usage (`stream_options: {"include_usage": true}`), compute exact dollar cost from the `model_pricing` table, update Redis spend counters (`INCRBYFLOAT`), save the full response to cache, and write the audit log to PostgreSQL via background tasks so proxy latency stays minimal.

---

## 4. Suggested Data Models

### PostgreSQL Tables
* `virtual_keys`: `id`, `key_hash`, `name`, `team_id`, `monthly_budget_usd`, `daily_budget_usd`, `semantic_cache_enabled`, `similarity_threshold`, `is_active`, `created_at`
* `model_pricing`: `model_name`, `provider`, `input_cost_per_1m_tokens`, `output_cost_per_1m_tokens`, `updated_at`
* `request_logs`: `id`, `virtual_key_id`, `model`, `provider`, `prompt_tokens`, `completion_tokens`, `total_cost_usd`, `cache_status` (`HIT_EXACT`, `HIT_SEMANTIC`, `MISS`), `latency_ms`, `status_code`, `created_at`

### Redis Keys
* `cache:exact:{sha256_hash}` -> Cached JSON response (with TTL)
* `budget:daily:{virtual_key_id}:{YYYY-MM-DD}` -> Float counter (`INCRBYFLOAT`)
* `budget:monthly:{virtual_key_id}:{YYYY-MM}` -> Float counter (`INCRBYFLOAT`)
* Vector index for Tier-2 semantic cache embeddings

---

## 5. Implementation Roadmap

### Week 1: Core Passthrough & Virtual Auth
* Set up clean project structure (`api/`, `services/`, `repositories/`, `core/`) and `docker-compose.yml` (FastAPI, PostgreSQL, Redis).
* Implement `POST /v1/chat/completions` passthrough using `httpx.AsyncClient`.
* Implement `virtual_keys` table and Bearer token auth middleware.
* **Milestone:** Official OpenAI Python SDK works seamlessly when pointed at `http://localhost:8000/v1`.

### Week 2: Streaming & Async Cost Logging
* Support `stream: true` using FastAPI `StreamingResponse` while buffering chunks in memory.
* Inject `stream_options: {"include_usage": true}` to capture final token counts on streamed calls.
* Create `model_pricing` and `request_logs` tables.
* Offload PostgreSQL logging to FastAPI `BackgroundTasks` (or a Redis queue) to keep response latency near zero.

### Week 3: Exact-Match Cache & Hard Budgets
* Implement SHA-256 request hashing and Redis exact-match caching.
* Add simulated SSE streaming for cached responses when `stream: true`.
* Implement Redis `INCRBYFLOAT` spend tracking against daily/monthly caps; return `429`/`402` when over budget.

### Week 4: Semantic Caching & Failover Routing
* Implement Tier-2 semantic caching using embeddings + cosine similarity (Redis Vector Search or `pgvector`).
* Bypass semantic cache for multi-turn conversations (where `len(messages) > 2` or system/context-heavy threads).
* Add provider failover logic for `429`, `5xx`, and upstream timeouts.

### Week 5: Testing, Metrics & Admin Endpoints
* Build `/admin/stats` endpoint returning total spend, cache hit rate (exact vs. semantic), estimated savings, and p95 latency.
* Write comprehensive `pytest` suite using `respx` / `pytest-httpx` to mock upstream APIs (covering streaming, cache hits, budget cutoffs, and failovers).
* Add structured JSON logging and a `README.md` with architecture diagram and `curl` examples.

---

## 6. Engineering Guidelines for the Coding Agent
* **Separation of Concerns:** Keep FastAPI route handlers thin; put business logic in `services/` and DB/Redis access in `repositories/`.
* **Zero-Cost Testing:** Mock all upstream LLM HTTP calls in `pytest` using `respx` or `pytest-httpx`. Never require live API keys to run tests.
* **Non-Blocking Critical Path:** Never perform synchronous PostgreSQL writes before returning a response to the client.
* **Start Here:** Begin with **Week 1** by scaffolding the directory layout, `docker-compose.yml`, database models, and the basic OpenAI-compatible passthrough endpoint.