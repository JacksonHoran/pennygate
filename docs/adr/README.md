# Architecture decision records

ADRs record decisions that change a domain rule, add infrastructure, or depart
from the original spec. They outrank `docs/roadmap.md` and
`docs/original-spec.md` (see `AGENTS.md` §1).

## Index

| ADR | Title | Status |
|---|---|---|
| [0001](0001-pgvector-over-redis-stack.md) | pgvector for the semantic cache, local sentence-transformers embeddings | Accepted |
| [0002](0002-cache-isolation-and-safety-rules.md) | Cache isolation and safety rules | Accepted |
| [0003](0003-mid-stream-failure-handling.md) | Failover before first byte; fail fast mid-stream | Accepted; amended by 0006 |
| [0004](0004-budget-accounting.md) | Hard budgets: integer micro-dollars, reserve then settle | Accepted |
| [0005](0005-provider-adapter-architecture.md) | Provider-agnostic core via adapters | Superseded by 0006 |
| [0006](0006-two-sided-adapters.md) | Two-sided adapters and a neutral internal format | Accepted |
| [0007](0007-model-routing.md) | Model routing: registry, allowed models and aliases | Accepted |
| [0008](0008-admin-credential-and-alias-scope.md) | Static admin token and per-team model aliases | Accepted |

## Changes from the original spec

`docs/original-spec.md` is frozen. This table is where its superseded
sections are tracked.

| Spec section | Superseded by |
|---|---|
| §2 Python 3.11+; Redis vector search option | `AGENTS.md` §6 (Python 3.12+); ADR 0001 |
| §3 intro, §3.4: OpenAI-only inbound API, single provider | ADR 0006, ADR 0007 |
| §3.3 unscoped cache keys; caching rules | ADR 0002 |
| §3.4 failover at any point | ADR 0003 |
| §3.5, §4 `INCRBYFLOAT` spend counters | ADR 0004 |
| §4 table definitions | ADRs 0002, 0004 and 0007 add columns. After M1, the Alembic migrations are the source of truth. |
| §5 weekly roadmap | `docs/roadmap.md` |
| §6 coding-agent guidelines | `AGENTS.md` |

## Adding an ADR

1. Copy the shape of an existing ADR: title, Status, Date, then Context,
   Decision and Consequences, in 10–20 lines.
2. Number it with the next free number. Numbers are never reused.
3. Accepted ADRs are not rewritten. To change a decision, write a new ADR
   that supersedes or amends the old one. Then update only the old ADR's
   `Status:` line.
4. In the same PR, update the index above, and the spec table if the ADR
   departs from the original spec.
