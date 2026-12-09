"""ADR 0030: one trace from an MCP tool call to SQL, with no memory text in telemetry.

OpenTelemetry providers are process-global, so the scenario runs in a subprocess.
"""

import json
import os
import subprocess
import sys
import textwrap

import pytest

pytest.importorskip("opentelemetry.sdk")
pytest.importorskip("opentelemetry.instrumentation.fastapi")
pytestmark = pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="requires TEST_DATABASE_URL")

SCENARIO = textwrap.dedent(
    r"""
    import json, os
    from fastapi.testclient import TestClient
    from opentelemetry.sdk.metrics.export import InMemoryMetricReader
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    from provena import observability
    exporter, reader = InMemorySpanExporter(), InMemoryMetricReader()
    assert observability.configure("provena-test", span_exporter=exporter, metric_reader=reader)

    from provena.api import Settings, create_app
    from provena.integrations.mcp_server import ProvenaHTTPClient, traced

    SECRET_QUESTION = "which database does the falcon-quartz-7 team use"
    settings = Settings(database_url=os.environ["TEST_DATABASE_URL"], bootstrap_token="otel", memory_provider="none")
    with TestClient(create_app(settings)) as http:
        org = http.post("/organizations", headers={"X-Bootstrap-Token": "otel"}, json={"name": "otel"}).json()
        agent = {"X-API-Key": org["api_key"]}
        scope = http.post("/projects", headers=agent, json={"name": "otel"}).json()["scope_id"]
        http.post("/memories", headers=agent, json={"scope_id": scope, "source_kind": "user_statement", "text": "falcon-quartz-7 uses PostgreSQL", "proposition": {"subject": "falcon-quartz-7", "predicate": "database", "value": {"name": "PostgreSQL"}}})
        exporter.clear()
        client = ProvenaHTTPClient("http://testserver", org["api_key"], scope, http=http)

        @traced
        def memory_context(query):
            return client.search(query=query, limit=5)

        found = memory_context(SECRET_QUESTION)

    spans = [{"name": s.name, "trace": s.context.trace_id, "id": s.context.span_id, "parent": s.parent.span_id if s.parent else None, "attributes": dict(s.attributes or {})} for s in exporter.get_finished_spans()]
    exported = [m for rm in reader.get_metrics_data().resource_metrics for sm in rm.scope_metrics for m in sm.metrics]
    metrics = [m.name for m in exported]
    metric_attributes = [dict(p.attributes or {}) for m in exported for p in m.data.data_points]
    print(json.dumps({"found": len(found["claims"]), "spans": spans, "metrics": metrics, "metric_attributes": metric_attributes}, default=str))
    """
)


def run_scenario():
    result = subprocess.run([sys.executable, "-c", SCENARIO], capture_output=True, text=True, env=os.environ.copy(), timeout=120)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout.strip().splitlines()[-1])


def test_one_trace_from_mcp_tool_to_sql_without_memory_text():
    data = run_scenario()
    assert data["found"] == 1
    spans = data["spans"]
    by_id = {span["id"]: span for span in spans}
    tool = next(span for span in spans if span["name"] == "mcp.tool")
    retrieval = next(span for span in spans if span["name"] == "provena.retrieval")

    assert tool["attributes"]["mcp.tool.name"] == "memory_context"
    assert retrieval["attributes"]["provena.retrieval.method"] == "fulltext"
    assert retrieval["attributes"]["provena.retrieval.results"] == 1
    # Everything shares the MCP tool's trace, so a slow recall can be followed end to end.
    assert {span["trace"] for span in spans} == {tool["trace"]}
    ancestor = by_id.get(retrieval["parent"])
    while ancestor and ancestor["id"] != tool["id"]:
        ancestor = by_id.get(ancestor["parent"])
    assert ancestor is not None, "retrieval span is not under the MCP tool span"
    sql = [span for span in spans if span["parent"] == retrieval["id"]]
    assert sql, "SQL statements are not traced under the retrieval span"

    flattened = json.dumps([span["attributes"] for span in spans] + data["metric_attributes"])
    for word in ("falcon", "quartz", "which database"):
        assert word not in flattened, f"telemetry leaked memory text: {word!r}"
    assert "provena.retrieval.duration" in data["metrics"]
