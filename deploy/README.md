# Self-hosted release deployment

These Compose files use prebuilt, versioned images. They are intended for evaluating Provena on one machine. Ports bind to loopback by default; place an authenticated TLS reverse proxy in front of the service before exposing it to a network.

## Download the release files

```bash
mkdir provena-server && cd provena-server
curl -LO https://github.com/admiralpunk/Provena/releases/latest/download/compose.yaml
curl -LO https://github.com/admiralpunk/Provena/releases/latest/download/compose.ollama.yaml
curl -Lo .env.example https://github.com/admiralpunk/Provena/releases/latest/download/default.env.example
```

These files are also available from the [latest GitHub release](https://github.com/admiralpunk/Provena/releases/latest). Keep the `.env` file and PostgreSQL volume when updating the deployment files.

## Core mode

Core mode supports explicit memories, manual claims, review, provenance, and full-text retrieval without downloading an extraction model.

```bash
cp .env.example .env
python -c 'import secrets; print(secrets.token_urlsafe(32))'
docker compose pull
docker compose up -d postgres api
docker compose exec api provena status --api-url http://127.0.0.1:8000
docker compose exec api provena init --format shell
```

Use two different generated values for `POSTGRES_PASSWORD` and `BOOTSTRAP_TOKEN` before starting the services. Save the credentials printed by `provena init`; API keys cannot be recovered later.

Add the human key and scope ID to `.env`, then start the console:

```bash
docker compose --profile console up -d console
```

## Local intelligence mode

The optional override adds Ollama and downloads the configured extraction and embedding models:

```bash
docker compose -f compose.yaml -f compose.ollama.yaml up -d postgres ollama ollama-models api
```

The override pins the third-party `alpine/ollama:0.34.2` CPU-only image by digest. It keeps Ollama models in the existing `ollama_data` volume, so changing the image does not require downloading models again when that volume is present. The image does not support GPU acceleration; the default model files still total about 1.26 GB.

## Traces and metrics

`compose.otel.yaml` sends the API's traces and metrics to a local Grafana stack and opens a Provena dashboard: recall latency and method, redactions by kind, and HTTP latency by route. It mounts the dashboard from `observability/`, so run it from the repository's `deploy/` directory rather than from the downloaded release files.

```bash
docker compose -f compose.yaml -f compose.otel.yaml up -d
```

Grafana is at http://127.0.0.1:3001. To trace one recall from the agent's MCP tool call to the SQL it ran, open Explore, choose Tempo, and search service `provena-api`. To use another collector, set `OTEL_EXPORTER_OTLP_ENDPOINT` on the `api` service instead. Telemetry carries IDs, methods, counts and timings. It never carries questions, claims or event text ([ADR 0030](../docs/adr/0030-optional-opentelemetry.md)).

## Upgrades and backups

Pin `PROVENA_VERSION` in `.env`. Before changing it, create a PostgreSQL backup:

```bash
docker compose exec -T postgres pg_dump -U provena -Fc provena > provena.dump
docker compose pull
docker compose up -d
```

Stopping the stack preserves the named PostgreSQL volume:

```bash
docker compose --profile console stop
```

Do not use `down --volumes` unless you intend to destroy the local memory database.
