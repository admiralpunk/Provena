# ADR 0030: Optional OpenTelemetry without memory text

- Status: Accepted
- Date: 2026-12-09
- Extends: ADR 0029 (redaction before storage)
- Preserves: one service and PostgreSQL; no telemetry dependency in the core package

## Context

Operators could see a slow or empty recall only through the operator API, one retrieval at a time. They had no latency distribution, no view of how often retrieval fell back to full-text, and no trace connecting an agent's MCP tool call to the SQL it caused.

Memory is sensitive. Generic HTTP and database instrumentation records URLs, query strings and sometimes statement parameters. In Provena those carry the agent's question and the stored claims, so default instrumentation would copy memory into a second system with different access controls and retention.

## Decision

1. Telemetry is an optional extra, `provena-agent-memory[otel]`. It turns on only when that extra is installed and `OTEL_EXPORTER_OTLP_ENDPOINT` (or the traces-specific variable) is set. Without both, every helper is a no-op and the core package imports nothing from OpenTelemetry. The server image installs the extra, so turning telemetry on needs only the environment variable.
2. Export uses OTLP over HTTP and the standard `OTEL_*` variables, so any collector works. `deploy/compose.otel.yaml` adds Grafana's single-container LGTM stack and a provisioned dashboard for local use.
3. Traces cover:
   - every HTTP route except `/health` and `/ready`;
   - one `provena.retrieval` span per recall, with the scope ID, limit, method and result count;
   - one span per SQL statement;
   - one `mcp.tool` span per MCP tool call, with the tool name. The MCP client sends W3C trace context, so a recall is one trace from the tool call to the SQL.
4. Metrics: `provena.retrieval.duration` and `provena.retrieval.results` by method, `provena.redactions` by kind, and the standard HTTP server metrics, labelled by route template.
5. Telemetry never carries memory text:
   - URL query strings are removed from span attributes, both when a span starts and again after the ASGI middleware sets them;
   - SQL spans record the statement text, which uses bound parameters, and never the parameters;
   - MCP tool spans record the tool name, never the arguments;
   - redaction metrics count kinds, never values.
6. SQL spans come from SQLAlchemy engine events, not `SQLAlchemyInstrumentor`. That instrumentor is a process-wide singleton that instruments only the first engine it sees, and importing `provena.api` already creates an app, so later engines would silently get no statement spans.

## Consequences

- A test runs one MCP tool call against real PostgreSQL with in-memory exporters. It checks that the tool span, the HTTP span, the retrieval span and the SQL spans share one trace, and that no span or metric attribute contains words from the question or the stored claim. This test found the query string in `http.url` before release.
- The dashboard's metric names and labels were checked against the metrics the API exports. The dashboard was not rendered in Grafana during development, because no container runtime was available.
- Statement text is exported. It contains table and column names but no values. Operators who treat schema details as sensitive should filter SQL spans at their collector.
