# 0003. Failover before first byte; fail fast mid-stream

- Status: Accepted; amended by ADR 0006 (error event format)
- Date: 2026-12-19

## Context
Failover to another provider is invisible to the client only until response
bytes have been sent. After that, switching providers would splice two
different completions into one stream.

## Decision
- **Before the first byte:** on upstream timeout, `429` or `5xx`, retry the
  next entry in the key's fallback chain. Cost is billed for the model that
  actually served the request.
- **After the first byte:** if the upstream drops or errors, emit one
  structured SSE error event (OpenAI error shape), close the stream, and stop.
  The client decides whether to retry.
- Partial streams are never cached. They are logged with their partial status
  and billed at the best available usage estimate, never zero.

## Consequences
Clients may see a mid-stream error instead of a silently "healed" response.
That is the honest behaviour, and it matches what providers already do.
Retrying is the client's responsibility.
