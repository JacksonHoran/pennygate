# 0004. Hard budgets: integer micro-dollars, reserve then settle

- Status: Accepted
- Date: 2026-12-19
- Departs from: spec §3.5 and §4 (`INCRBYFLOAT` spend counters)

## Context
A check-then-spend budget overshoots under concurrency: many in-flight requests
all pass the check before any of them records cost. Float counters
(`INCRBYFLOAT`) also accumulate rounding error, which is unacceptable for money.

## Decision
- Redis budget counters hold **integer micro-dollars** (1 USD = 1,000,000).
  Python uses `Decimal`. PostgreSQL uses `NUMERIC`.
- Before calling upstream, a Lua script atomically **reserves** the worst-case
  cost: an estimated input cost plus `max_tokens` (or the model's
  `max_output_tokens`) at the output price. If the reservation would exceed
  the daily or monthly cap, the request is rejected with `402`.
- After the response, the reservation is **settled** to the actual cost. If
  usage is unknown, the full reservation is kept (fail closed).
- Token rate limits are a separate counter and return `429`.

## Consequences
The cap is never exceeded, even under concurrency. Near the cap, a request
can be refused even though its actual cost would have fit. `model_pricing`
needs a `max_output_tokens` column.
