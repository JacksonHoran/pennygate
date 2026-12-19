# 0005. Provider-agnostic core via adapters

- Status: Superseded by ADR 0006
- Date: 2026-12-19

## Context
PennyGate must support OpenAI, Anthropic, Google Gemini and local models
(Ollama) without provider details leaking into caching, budgets or routing.

## Decision
- The inbound API is OpenAI-compatible, and its Pydantic models in
  `schemas/` are the **canonical internal format**.
- Each provider implements a `ProviderAdapter` protocol in `providers/`. The
  adapter converts the canonical request into the provider's request, and
  converts the provider's response, stream chunks, errors and token usage
  back into canonical form.
- Services depend only on the protocol. Routing picks an adapter from the
  model name and the key's fallback chain.
- OpenAI-compatible upstreams (OpenAI, Ollama) share one adapter that is
  configured per base URL.

## Consequences
More up-front work, since stream translation for Anthropic and Gemini is
non-trivial. In return, caching, budgets and logging are written once.
Features with no equivalent in the canonical schema are rejected with a
clear `400`, not silently dropped.
