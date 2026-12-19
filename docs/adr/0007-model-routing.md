# 0007. Model routing: registry, allowed models and aliases

- Status: Accepted
- Date: 2026-12-19

## Context
Under ADR 0006, the request's model name decides which provider answers. The
mapping from model names to providers was never specified, and apps that
hard-code a model name are tied to that provider.

## Decision
- A **model registry** (the `model_pricing` table) maps every model name to
  its provider, prices and `max_output_tokens`. An unknown model gets a `400`.
- Each virtual key may list **allowed models**. An empty list means all
  registered models. A model not on the list gets a `403`.
- **Aliases** (e.g. `support-bot`) map to a registered model. Callers can
  send an alias wherever a model name is accepted, so switching providers is a
  config change with no change to app code.
- Routing order: resolve alias → check allowed models → pick provider
  → apply fallback chain (ADR 0003). Cost and logs record the model that
  actually served the request.

## Consequences
Switching AI companies needs no app changes. The cache hashes the *resolved*
model, so pointing an alias at a new model never serves the old model's
answers. Whether aliases are per key or per team is part of open question Q1.
