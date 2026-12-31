# PennyGate

[![CI](https://github.com/JacksonHoran/pennygate/actions/workflows/ci.yml/badge.svg)](https://github.com/JacksonHoran/pennygate/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)](pyproject.toml)

PennyGate is an LLM gateway. It sits between your application and AI
providers. It controls cost, caches answers, and lets you change providers
without changes to your code.

> **Status: early development.** The project foundation is in place.
> PennyGate does not have the gateway features below yet. The
> [roadmap](docs/roadmap.md) shows the order of the work.

## Features (planned)

- **Any SDK, any provider.** Call PennyGate with the OpenAI, Anthropic, or
  Google Gemini SDK. PennyGate sends each request to OpenAI, Anthropic,
  Gemini, or a local Ollama model.
- **Hard budgets.** Each key has daily and monthly dollar limits. PennyGate
  stops a request before it can exceed a limit.
- **Rate limits.** Each key has a token rate limit.
- **Two-tier cache.** An exact-match cache and a semantic cache answer
  repeated questions without a provider call. Each team has its own cache.
- **Failover.** If a provider fails before the response starts, PennyGate
  sends the request to a fallback model.
- **Virtual keys.** Applications use PennyGate keys. The real provider keys
  stay on the server.
- **Cost logs.** PennyGate records the tokens, cost, and cache result of each
  request.

## How it works

```
Your app (OpenAI, Anthropic, or Gemini SDK)
        │
        ▼
PennyGate:  auth → budget and rate limit → cache → routing
        │
        ▼
OpenAI · Anthropic · Google Gemini · Ollama
```

A client adapter converts each SDK request into one internal format. A
provider adapter converts that format into the request of the provider. The
[architecture decision records](docs/adr/README.md) explain each design
choice.

## Development

Install [uv](https://docs.astral.sh/uv/) and
[Docker](https://docs.docker.com/get-docker/). Fork the repository, then
clone your fork:

```bash
git clone https://github.com/<your-username>/pennygate.git
cd pennygate
./toolkit setup
./toolkit unit-test
```

`toolkit` is a script with short names for the common commands. Run
`./toolkit help` to list them. It needs Bash, so on Windows use WSL or Git
Bash.

The integration tests start PostgreSQL and Redis in Docker. Docker must be
running:

```bash
./toolkit integration-test
```

`./toolkit setup` copies `docker/.env.example` to `docker/.env` if that file
does not exist. The API needs it, because `PENNYGATE_DATABASE_URL` has no
default. Start the API from the repository root and check that it is up:

```bash
uv run uvicorn pennygate.main:create_app --factory
curl http://localhost:8000/healthz
```

To run the full stack (API, PostgreSQL with pgvector, and Redis) in Docker:

```bash
./toolkit compose up
```

PennyGate does not apply database migrations at startup. Apply them from your
machine while PostgreSQL is running:

```bash
./toolkit migrate
```

A request can only use a registered model. Register two example models:

```bash
uv run python scripts/seed_models.py
```

### Create a virtual key

Each application gets its own virtual key. You manage keys with the admin
API, which needs an admin token. Generate one:

```bash
openssl rand -hex 32
```

Set `PENNYGATE_ADMIN_TOKEN` to that value in `docker/.env`, then restart the
API. If it runs in Docker, use `./toolkit compose up -d api`, because
`compose restart` does not reload `docker/.env`. Create a key:

```bash
curl http://localhost:8000/admin/keys \
  -H "Authorization: Bearer <your-admin-token>" \
  -H "Content-Type: application/json" \
  -d '{"name": "support bot", "team_id": "team-a"}'
```

The response contains the plain key in `key`. Save it now: PennyGate stores
only its hash and cannot show it again.

If a create request fails before you see the response, list the keys first.
If the new key is there, revoke it and create another.

List the keys, or revoke one by its `id`:

```bash
curl http://localhost:8000/admin/keys \
  -H "Authorization: Bearer <your-admin-token>"
curl -X DELETE http://localhost:8000/admin/keys/<key-id> \
  -H "Authorization: Bearer <your-admin-token>"
```

[CONTRIBUTING.md](CONTRIBUTING.md) gives the full setup, the fork workflow,
and the quality checks.

## Documentation

| Document | Contents |
|---|---|
| [AGENTS.md](AGENTS.md) | Project rules for all contributors, human or AI agent |
| [docs/roadmap.md](docs/roadmap.md) | Milestones and open questions |
| [docs/adr/](docs/adr/README.md) | Architecture decision records |

## Contributing

Contributions are welcome. Select an issue labelled
[`good first issue`](https://github.com/JacksonHoran/pennygate/labels/good%20first%20issue)
or [`help wanted`](https://github.com/JacksonHoran/pennygate/labels/help%20wanted).
Fork the repository, then follow [CONTRIBUTING.md](CONTRIBUTING.md). Each
issue gives its scope, its tests, and its completion criteria.

## License

PennyGate is licensed under the [Apache License 2.0](LICENSE).
