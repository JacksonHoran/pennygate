# AGENTS.md — PennyGate

This file is the single source of truth for how work is done in this
repository. It applies to every contributor, human or agent (Claude Code,
Codex, Gemini CLI, or any other). `CLAUDE.md` and `GEMINI.md` are symlinks to
this file. Do not create agent-specific rule files that diverge from it.

If a rule here conflicts with a request, stop and ask the human maintainer.
Do not quietly pick one.

---

## 1. What PennyGate is

PennyGate is an LLM gateway with two sides:

- **Client side:** apps call PennyGate with the SDK they already use: the
  OpenAI, Anthropic or Google Gemini SDK. They change only the base URL and
  API key, with no PennyGate-specific code.
- **Provider side:** each request is routed to any supported upstream
  (OpenAI, Anthropic, Google Gemini, Ollama), picked by the request's model
  name or alias.

The two choices are independent. An app on Anthropic's SDK can be answered
by a Gemini model, and vice versa (ADRs 0006 and 0007).

Between the two, PennyGate:

- hides upstream provider keys behind internal **virtual keys**;
- enforces **hard dollar budgets** (`402`) and **token rate limits** (`429`);
- serves responses from a **two-tier cache** (exact SHA-256 match, then
  semantic similarity via local embeddings and pgvector);
- streams SSE in real time and logs cost **off the critical path**;
- fails over between providers **before the first byte** of a response.

Reference documents, in order of authority:

1. `AGENTS.md` (this file): rules and process.
2. `docs/adr/`: accepted architecture decisions, indexed with their status
   in `docs/adr/README.md`. An ADR overrides the roadmap and the spec.
3. `docs/roadmap.md`: milestone order and scope.
4. `docs/original-spec.md`: the original project spec, kept as history.
   **Frozen:** never implement from it and never edit it, its notice
   included. The ADR index tracks which of its sections are superseded.

---

## 2. Prime directives (non-negotiable)

1. **No vibe coding.** Every change traces to a GitHub issue and a written
   plan. Code you cannot explain line by line does not get committed.
2. **Agents never merge.** Agents open PRs. Only the human maintainer reviews
   and merges. Never push to `main`.
3. **Never weaken a quality gate to get green.** Do not lower the coverage
   floor, add blanket `# type: ignore` / `# noqa`, skip tests, delete
   failing assertions, or use `--no-verify`. Fix the cause or stop and ask.
4. **No live provider calls in tests.** All upstream HTTP is mocked with
   `respx`. The test suite must run offline with no API keys.
5. **No secrets in the repo.** Real keys live only in `docker/.env`
   (git-ignored). `docker/.env.example` documents every setting with
   placeholder values.
6. **Non-blocking critical path.** Never await a PostgreSQL write, an
   embedding computation, or a cache write before the client gets its
   response, unless an ADR says otherwise.
7. **Report honestly.** If tests fail, a step was skipped, or something was
   not verified, say so plainly in the PR and in chat.

---

## 3. Workflow: issue → plan → branch → PR → human merge

1. **Issue.** Every unit of work is a GitHub issue, assigned to its GitHub
   milestone (`M0`…`M6`, see `docs/roadmap.md`) and labelled as below. One
   issue ≈ one PR.
2. **Plan first.** Before writing code, post a short plan as a comment on the
   issue: the files you will touch, the approach, the tests you will add, and
   open questions. For anything non-trivial, wait for the maintainer's OK.
3. **Branch.** `<type>/<issue-number>-<short-slug>`, for example
   `feat/12-exact-match-cache`. Types match Conventional Commits.
4. **Implement in small, coherent commits.** Commit messages follow
   [Conventional Commits](https://www.conventionalcommits.org/):
   `feat:`, `fix:`, `refactor:`, `test:`, `docs:`, `build:`, `ci:`,
   `chore:`, `perf:`. Use a scope where useful: `feat(cache): ...`.
   Every branch commit lands in `main`, so no `wip` or `fix typo`
   commits: tidy your branch history before asking for review.
5. **Run every local gate** (section 9) before opening the PR.
6. **Open a PR** using the template. Link the issue (`Closes #N`). The PR
   title is a Conventional Commit. Fill in every section, including what was
   *not* verified.
7. **Human review and merge commit.** PRs merge with a merge commit (squash
   and rebase merges are disabled), so the git graph keeps each branch. The
   merge commit is a single line: the PR title, with GitHub appending
   `(#N)`, e.g. `ci: add GitHub Actions quality gates (#16)`. The PR
   description stays on the PR. Because the PR title becomes `main`'s merge
   history, it must be a Conventional Commit. The branch is deleted after
   merge.

**Pushing.** Never push to `main`; it is protected and changes only through
merged PRs. On your own feature branch, rewriting history is allowed with
`git push --force-with-lease` only. Never use plain `--force`.

**PR size.** Aim for under ~400 changed lines, excluding `uv.lock` and
generated migrations. If a change grows past that, split it and say so in the
issue.

**Scope discipline.** Touch only what the issue needs. If you find an
unrelated problem, open a new issue instead of fixing it in passing.

### Labels

An issue has **at most two labels**: exactly one `type:*` label, plus at most
one status label. Too many labels make labels useless.

- **`type:*`** matches the Conventional Commit type of the work: `feature`,
  `fix`, `docs`, `build`, `ci`, `test`, `refactor`, `perf`.
- **Status (optional, at most one):**
  - `good first issue`: small and fully specified. Good for a first
    contribution.
  - `help wanted`: fully specified and open to contributors.
  - `blocked`: waiting on an open question or a decision.
  - `needs-decision`: the maintainer must decide before work starts.

An issue with no status label is maintainer-owned, usually because it defines
an interface that other issues build on. Order between issues is recorded in
each issue's "Depends on" section. Do not create new labels without updating
this list in the same PR.

### Issue specs

Issues follow `.github/ISSUE_TEMPLATE/task.md`: Context, What to build, Rules,
Tests, Out of scope, Done when, Depends on, References. An issue labelled
`good first issue` or `help wanted` must be specific enough that a new
contributor can start without asking where things go.

### Outside contributors

Contributors without write access fork the repository, push their branch to
the fork, and open a PR against `main`. Branch names and every other rule in
this file stay the same. CONTRIBUTING.md gives the commands.

---

## 4. Repository layout

```
src/pennygate/
  main.py            # app factory and lifespan only; no logic
  api/               # FastAPI routers. Thin: parse, call a service, respond
  clients/           # one adapter per client SDK format (ADR 0006)
  services/          # business logic: auth, budgets, caching, routing
  providers/         # one adapter per upstream provider (ADR 0006)
  repositories/      # all PostgreSQL and Redis access
  embeddings/        # Embedder protocol and the sentence-transformers impl
  schemas/           # PennyGate's neutral internal format (Pydantic)
  db/                # SQLAlchemy models and session management
  core/              # settings, logging, errors, money and time helpers
alembic/             # migrations (versions/ is excluded from lint/types)
tests/
  unit/              # fast, no containers, upstream mocked with respx
  integration/       # testcontainers: real pgvector Postgres and Redis
docker/              # Dockerfile, Compose stack and .env.example
scripts/             # benchmark and dev utilities
toolkit              # Bash script: short names for common development commands
docs/
  adr/               # architecture decision records; README.md is the index
  roadmap.md
  original-spec.md   # historical and frozen; never edited
```

### Layering rules

- Dependencies point **down only**: `api → (clients, services)`, and
  `services → (repositories, providers, embeddings) → core`. `schemas` and
  `core` may be imported from anywhere. Nothing imports `api`.
- `clients/` and `providers/` translate formats and nothing else. They never
  import each other, and never contain budget, cache or routing logic.
- Route handlers contain no business logic and no direct DB or Redis calls.
- Services never import `httpx`, SQLAlchemy sessions, or the Redis client
  directly. They go through `providers/` and `repositories/`.
- Wire dependencies with FastAPI `Depends` and constructor injection. Do not
  use module-level singletons, except for clients created in the app
  lifespan.

---

## 5. Domain rules

These are the invariants most likely to be broken by a plausible-looking
change. Each one links to the ADR that records the reasoning.

### Adapters and routing (ADRs 0006, 0007)
- Internally, every request is PennyGate's **neutral format** in
  `schemas/`. No SDK's or provider's schema is canonical.
- Each **client SDK format** (OpenAI, Anthropic, Gemini) has a
  client-side adapter in `clients/`. It translates requests in, and
  responses, stream events and errors out, and reads the virtual key from
  that SDK's usual header.
- Each **provider** implements the `ProviderAdapter` protocol in
  `providers/`. It translates requests, responses, stream chunks, errors and
  token usage both ways.
- SDK- and provider-specific code never leaks outside its adapter module.
- Responses, streams, cached replays and errors always use the **calling
  SDK's** format, whichever provider served the request.
- A feature with no neutral equivalent passes through only when the client
  format and provider match. Otherwise reject with `400`. Never silently drop
  a parameter.
- Routing: resolve alias → check the key's allowed models (`403`) → pick the
  provider from the model registry (unknown model: `400`) → fallback chain.
- Cost is always computed for the model and provider that **actually served**
  the request, which may be a fallback.

### Money and budgets (ADR 0004)
- **Never use `float` for money.** Use `decimal.Decimal` in Python,
  `NUMERIC` in PostgreSQL, and **integer micro-dollars** (1 USD = 1,000,000)
  in Redis counters, updated atomically with Lua scripts.
- Budgets are **hard caps**: reserve the worst-case cost before calling
  upstream, then settle to actual usage. If usage is unknown, charge the
  reservation. Fail closed.
- Budget exceeded → `402`. Rate limit exceeded → `429`.
- All time windows (daily/monthly budgets, rate limits) are in **UTC**.

### Caching (ADR 0002)
- Cache scope is the **team**. A key with `isolate_cache = true` gets its own
  scope. **There is never a global cache.**
- Every exact-cache Redis key includes the scope. Every pgvector query filters
  on the scope. No exceptions, including in tests and scripts.
- These rules are evaluated on the **neutral format**, whatever name the
  client SDK used for a field. ADR 0002 states them in OpenAI's terms
  (`tools`/`functions`, `n`, `len(messages) > 2`). They mean the same thing.
- Never cache: requests that define tools, requests for more than one
  candidate response, or requests whose temperature is above the key's
  `max_cacheable_temp` (default `0.0`).
- Semantic cache applies only to **single-turn** requests: at most a system
  prompt and one user message. Exact cache still applies to multi-turn
  requests.
- Honor `Cache-Control: no-cache` and `X-PennyGate-Cache: bypass`.
- Cache hits on streaming requests are replayed as simulated SSE in the
  calling SDK's format.

### Streaming and failover (ADR 0003)
- Failover happens **only before the first byte** reaches the client, on
  upstream timeout, `429` or `5xx`.
- If the upstream fails mid-stream, emit one structured SSE error event in
  the calling SDK's format, close the stream, do not cache, and log the
  partial request.
- Stream chunks are forwarded as they arrive. Buffering for cost and cache
  happens alongside forwarding, never instead of it.

### Embeddings (ADR 0001)
- Embeddings are computed locally with `sentence-transformers` behind the
  `Embedder` protocol. Inference is CPU-bound, so run it in a worker thread
  and never on the event loop.
- Unit tests use a deterministic fake `Embedder`. Only explicitly marked
  tests load the real model.

### Security and privacy
- Virtual keys are random, high-entropy strings shown once at creation. Only
  their SHA-256 hash is stored.
- Upstream keys and virtual keys are never logged, returned, or put in
  exceptions or URLs.
- Prompt and completion text is **not** written to logs by default.
  `request_logs` stores metadata and cost, not content.
- Admin endpoints use a separate admin credential, never a virtual key.

---

## 6. Python style

The baseline is the **Google Python Style Guide**, enforced by `ruff`. The
exact settings live in `pyproject.toml`, which is the source of truth for
tool config. Do not restate or override them elsewhere.

- Python **3.12+**. Use modern syntax (`X | None`, `list[int]`,
  `type` aliases).
- **80-character lines.**
- **Google-style docstrings** (`Args:`, `Returns:`, `Raises:`) on every
  public class, function and method. Module docstrings are optional; add one
  where the module's purpose is not obvious from its name.
- **Imports:** one per line, sorted, no wildcards. Import modules rather than
  names, with a pragmatic exception for framework primitives (`fastapi`,
  `pydantic`, `sqlalchemy`, `typing`, `collections.abc`).
- **Types:** `mypy --strict` must pass on `src/`. Untyped third-party
  packages (e.g. `sentence_transformers`, `torch`) get a narrow
  `ignore_missing_imports` override in `pyproject.toml` and are wrapped
  behind a typed interface. Every `# type: ignore[code]` must carry a code
  and a reason.
- **Async:** all I/O is async. No blocking calls (sync HTTP, `time.sleep`,
  sync DB drivers, model inference) on the event loop.
- **Errors:** raise domain exceptions from `core/errors.py`. They are mapped
  to HTTP responses in exactly one place, an exception handler in `api/`.
  Error bodies use the calling SDK's error shape, rendered by its client-side
  adapter, so each SDK raises its normal exceptions. Never swallow
  exceptions silently.
- **Logging:** structured JSON via the logger in `core/`. No `print`.
  Include `request_id` on every log line within a request.
- **Comments** explain *why*, not *what*. Delete commented-out code.
- **Config** comes only from `pydantic-settings`. Do not read `os.environ`
  anywhere else.

---

## 7. Testing

- **Unit tests** (`tests/unit/`): `pytest` with `respx` for all upstream
  HTTP, including SSE streams. No network and no containers.
- **Integration tests** (`tests/integration/`): `testcontainers` running
  `pgvector/pgvector:pg16` and Redis.
  - Containers are **session-scoped** in `conftest.py`.
  - Alembic migrations run once per session.
  - Each test is isolated by a rolled-back Postgres transaction and a Redis
    `FLUSHDB`.
- **Coverage floor: 80%** on `src/` (excluding `alembic/`, `main.py` and
  pure configuration modules). The floor only goes up.
- **Every bug fix ships with a regression test** that fails without the fix.
- **Every domain rule in section 5 has a test** that would fail if the rule
  were broken, e.g. a cross-team cache-leak test or a concurrent
  budget-overshoot test.
- Tests are deterministic: no sleeps for timing, no real clocks in budget
  logic (inject the clock), and no dependence on test order.
- Test names describe behaviour, for example
  `test_semantic_cache_skipped_for_multi_turn_requests`.

---

## 8. Dependencies

- Manage dependencies with `uv` only. Commit `uv.lock`. CI uses
  `uv sync --frozen`.
- Every new runtime dependency must be justified in the PR description: why
  it is needed, and why the standard library or an existing dependency will
  not do.
- Dev-only tools go in a dependency group, not runtime dependencies.

---

## 9. Commands and quality gates

Run these locally before opening a PR. CI runs the same sequence, and every
step must pass.

```bash
uv sync --frozen
uv run ruff check .
uv run ruff format --check .
uv run mypy src/
uv run pytest --cov=src --cov-fail-under=80
```

`pre-commit` runs fast checks only (`ruff check --fix`,
`ruff format --check`). It does not replace the full sequence above.

Local stack: `docker compose -f docker/docker-compose.yml up` starts the API,
PostgreSQL (pgvector) and Redis.

---

## 10. Documentation

- **Write an ADR** (`docs/adr/NNNN-kebab-title.md`, 10–20 lines: Context,
  Decision, Consequences) for any decision that changes a domain rule, adds
  infrastructure, or departs from the spec. ADRs are never edited after
  acceptance, except the old ADR's `Status:` line when a new ADR supersedes
  or amends it. Update `docs/adr/README.md` in the same PR. The process is
  in that file.
- **Never edit `docs/original-spec.md`.** Departures from it are tracked in
  the ADR index.
- **Update the README** in the same PR as any change to setup, configuration
  or the public API.
- **Update `docker/.env.example`** in the same PR as any new setting.
- **Update this file** when a rule changes. Rule changes are their own PR,
  titled `docs(agents): ...`.

---

## 11. Agent conduct

- At the start of each task, read this file, the ADRs that touch the area,
  and the issue. Then post the plan.
- When the issue, spec and ADRs leave a decision open, ask. Do not invent
  product behaviour.
- Prefer the smallest change that satisfies the issue. Do not add speculative
  abstractions, config flags or features "for later."
- Do not reformat, rename or reorganize code outside the issue's scope.
- Never fabricate output: test results, benchmark numbers, coverage figures.
  Benchmark numbers in the README must come from `scripts/` runs that anyone
  can reproduce.

---

## 12. Definition of done

A change is done when **all** of the following hold:

- [ ] It is linked to an issue, with a plan posted before the code.
- [ ] Every gate in section 9 passes locally and in CI.
- [ ] New behaviour has tests, and bug fixes have regression tests.
- [ ] Domain rules (section 5) are upheld, with no new exceptions.
- [ ] Docs are updated: README, `docker/.env.example`, an ADR if needed.
- [ ] The PR description states what was verified and what was not.
- [ ] The human maintainer has reviewed and merged it.
