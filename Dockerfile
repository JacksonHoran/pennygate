# syntax=docker/dockerfile:1
# Multi-stage build: uv resolves the locked dependencies in the build stage,
# and only the virtualenv and source reach the slim run stage.

FROM python:3.12-slim AS build

COPY --from=ghcr.io/astral-sh/uv:0.14 /uv /bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0

WORKDIR /app

# Dependencies first, so code changes don't invalidate this layer.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --frozen --no-dev --no-install-project

COPY pyproject.toml uv.lock README.md LICENSE ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev


FROM python:3.12-slim

RUN groupadd --system app \
    && useradd --system --gid app --no-create-home app

WORKDIR /app

# Owned by root, so the app user cannot modify its own code.
COPY --from=build /app/.venv /app/.venv
COPY --from=build /app/src /app/src

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1

USER app

EXPOSE 8000

CMD ["uvicorn", "pennygate.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
