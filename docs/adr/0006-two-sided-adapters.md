# 0006. Two-sided adapters and a neutral internal format

- Status: Accepted
- Date: 2026-12-19
- Supersedes: ADR 0005. Amends: ADR 0003 (error shape).

## Context
ADR 0005 made the OpenAI schema PennyGate's internal format and accepted only
OpenAI-format requests. Apps built with Anthropic's or Google's SDK could not
use PennyGate, and the core quietly favoured one provider.

## Decision
- **Client-side adapters** in `clients/`, one per SDK format: OpenAI
  (`/v1/chat/completions`), Anthropic (`/v1/messages`) and Gemini
  (`/v1beta/models/{model}:generateContent` and `:streamGenerateContent`).
  Each one translates requests in, and responses, stream events and errors
  out. It reads the virtual key from its SDK's usual header
  (`Authorization: Bearer`, `x-api-key`, `x-goog-api-key`).
- **Provider adapters** in `providers/` are unchanged in role (ADR 0005).
- **The internal format is PennyGate's own** neutral model in `schemas/`:
  system prompt, messages with content blocks, tools, sampling parameters and
  token usage. No SDK's schema is canonical.
- The calling SDK and the serving provider are independent. Streams, cached
  replays and error events use the **calling SDK's** format.
- Features with no internal equivalent pass through only when the client
  format and the provider match. Otherwise the request is rejected with a
  clear `400`, never silently dropped.

## Consequences
Auth, budgets, caching, routing and logging are written once. The cache is
shared across SDK formats: the same question through two SDKs hits one entry.
The cost is a translator pair per SDK format, each with its own stream tests.
