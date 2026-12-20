# Contributing to PennyGate

The rules for how work is done (workflow, style, testing, definition of done)
live in [AGENTS.md](AGENTS.md). They apply to humans and agents alike. This
file covers only getting a working development environment.

## Prerequisites

- [uv](https://docs.astral.sh/uv/) manages Python, dependencies and tools.
- [Docker](https://docs.docker.com/get-docker/) runs the local stack and the
  integration tests.

You do not need a particular Python installed. uv provides the version pinned
in `.python-version`.

## Setup

```bash
uv sync                      # create .venv with the exact versions in uv.lock
uv run pre-commit install    # install the git hook (fast ruff checks)
uv run pytest                # sanity check
```

There is no `requirements.txt`. `uv.lock` is the single source of truth for
dependency versions. If a platform ever needs a requirements file, generate it
with `uv export`. Never maintain one by hand.

## Quality gates

Run these before opening a PR. CI runs the same sequence.

```bash
uv sync --frozen
uv run ruff check .
uv run ruff format --check .
uv run mypy src/
uv run pytest --cov=src --cov-fail-under=80
```

## Dependencies

Add runtime dependencies with `uv add <package>`, and dev tools with
`uv add --dev <package>`. Commit `pyproject.toml` and `uv.lock` together, and
justify every new runtime dependency in the PR description (AGENTS.md §8).
