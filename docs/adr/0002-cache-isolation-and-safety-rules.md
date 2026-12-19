# 0002. Cache isolation and safety rules

- Status: Accepted
- Date: 2026-12-19

## Context
A shared cache can leak one tenant's prompts and responses to another. This is
especially true of the semantic tier, where a merely *similar* prompt can match.
Some requests should never be served from cache at all.

## Decision
- **Scope** is `team_id` by default, or the key's own ID when
  `virtual_keys.isolate_cache = true`. There is never a global cache. Exact
  keys are `cache:exact:{scope}:{sha256}`, and every pgvector query filters on
  the scope.
- **Exact hash:** SHA-256 of a canonical JSON form of the request: model,
  messages, temperature and every other output-affecting parameter. Transport
  fields (`stream`, `stream_options`, `user`) are excluded.
- **Semantic match** also requires the same model and the same fingerprint of
  the non-message parameters, and is skipped when `len(messages) > 2`.
  Threshold is per key (default `0.92`).
- **Never cache** requests with `tools`/`functions`, `n > 1`, or
  `temperature > max_cacheable_temp` (per key, default `0.0`). Never cache
  errors or partial streams.
- **Bypass** on `Cache-Control: no-cache` or `X-PennyGate-Cache: bypass`.

## Consequences
Lower hit rate than a global cache, in exchange for no cross-tenant leakage.
Every cache code path needs a scope argument, and the tests must include
cross-team leak cases.
