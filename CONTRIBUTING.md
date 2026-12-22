# Contributing to PennyGate

The rules for how work is done (workflow, style, testing, definition of done)
live in [AGENTS.md](AGENTS.md). They apply to humans and agents alike. This
file covers how to pick an issue, set up your environment, and open a PR.

## Pick an issue

1. Choose an issue labelled
   [`good first issue`](https://github.com/JacksonHoran/pennygate/labels/good%20first%20issue)
   or [`help wanted`](https://github.com/JacksonHoran/pennygate/labels/help%20wanted).
   Other issues are maintainer-owned.
2. Check its "Depends on" section. Start only when those issues are closed.
3. Comment on the issue to claim it, with a short plan: the files you will
   change, your approach, and your tests. Wait for a 👍 before you write code.

## Prerequisites

- [uv](https://docs.astral.sh/uv/) manages Python, dependencies and tools.
- [Docker](https://docs.docker.com/get-docker/) runs the local stack and the
  integration tests.

You do not need a particular Python installed. uv provides the version pinned
in `.python-version`.

## Fork and set up

You work in your own fork. You do not clone or push to the main repository.

1. **Fork.** On the [repository page](https://github.com/JacksonHoran/pennygate),
   click **Fork**. This creates `github.com/<your-username>/pennygate`.
2. **Clone your fork** and add the main repository as `upstream`:

   ```bash
   git clone https://github.com/<your-username>/pennygate.git
   cd pennygate
   git remote add upstream https://github.com/JacksonHoran/pennygate.git
   git remote -v   # origin = your fork, upstream = the main repository
   ```

   With the GitHub CLI, `gh repo fork JacksonHoran/pennygate --clone` does
   steps 1 and 2 and sets both remotes.
3. **Install the environment:**

   ```bash
   uv sync                      # create .venv with the versions in uv.lock
   uv run pre-commit install    # install the git hook (fast ruff checks)
   uv run pytest                # sanity check (Docker must be running)
   ```

If your clone still has a `.env` in the root, move it to `docker/.env`. If its
folder is not named `pennygate`, the local stack also starts with a new, empty
database, so apply the migrations again (see the
[README](README.md#development)).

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

The integration tests in `tests/integration/` start their own PostgreSQL and
Redis containers, so Docker must be running. They do not touch the databases
in your `docker/.env` or the `docker compose` stack. To run one group of tests:

```bash
uv run pytest -m integration          # needs Docker
uv run pytest -m "not integration"    # does not need Docker
```

## Dependencies

Add runtime dependencies with `uv add <package>`, and dev tools with
`uv add --dev <package>`. Commit `pyproject.toml` and `uv.lock` together, and
justify every new runtime dependency in the PR description (AGENTS.md §8).

## Open a pull request

```bash
git fetch upstream
git switch -c feat/22-virtual-keys upstream/main   # <type>/<issue>-<slug>
# ... commit your work (Conventional Commits) ...
git push -u origin feat/22-virtual-keys
```

Always start a branch from `upstream/main`, never from your fork's `main`,
which can be out of date. Push the branch to your fork (`origin`), then open
the PR from your fork against `JacksonHoran/pennygate:main` and fill in the PR
template. CI must pass, and the maintainer reviews every PR before it merges.

To pick up new changes from `main` while your PR is open:

```bash
git fetch upstream
git rebase upstream/main
git push --force-with-lease
```
