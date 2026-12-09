"""The typed SDK (provena.client) against the real API and PostgreSQL, sync and async."""

import asyncio
import os
import uuid

import httpx
import pytest

from provena.client import AsyncProvena, Provena, ProvenaAPIError, ProvenaConnectionError, ProvenaError

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="requires TEST_DATABASE_URL")
BOOTSTRAP = "sdk-bootstrap"


@pytest.fixture()
def api():
    from fastapi.testclient import TestClient

    from provena.api import Settings, create_app

    app = create_app(Settings(database_url=os.environ["TEST_DATABASE_URL"], bootstrap_token=BOOTSTRAP, memory_provider="none"))
    with TestClient(app) as http:
        org = http.post("/organizations", headers={"X-Bootstrap-Token": BOOTSTRAP}, json={"name": f"sdk {uuid.uuid4().hex[:8]}"}).json()
        scope = http.post("/projects", headers={"X-API-Key": org["api_key"]}, json={"name": f"sdk {uuid.uuid4().hex[:8]}"}).json()["scope_id"]
        other = http.post("/projects", headers={"X-API-Key": org["api_key"]}, json={"name": f"other {uuid.uuid4().hex[:8]}"}).json()["scope_id"]
        yield app, http, org["api_key"], scope, other


def test_sync_client_remembers_recalls_and_explains(api):
    _, http, key, scope, _ = api
    with Provena("http://testserver", key, scope, http=http) as memory:
        saved = memory.remember("We deploy the storefront with Fly.io", "storefront", "deploys_with", {"platform": "Fly.io"})
        claim = saved["claim"]
        assert claim is not None and claim["status"] == "candidate"
        assert saved["event"]["authority"] == "low"

        recalled = memory.recall("how is the storefront deployed")
        assert [c["id"] for c in recalled["claims"]] == [claim["id"]]
        assert recalled["claims"][0]["sources"][0]["event_id"] == saved["event"]["id"]

        explained = memory.explain(claim["id"])
        assert explained["claim"]["value"] == {"platform": "Fly.io"}
        assert recalled["retrieval_id"] in {r["id"] for r in explained["retrievals"]}

        event = memory.record_event("Maybe the cache TTL is 5 minutes", "hypothesis")
        proposed = memory.propose_claim(event["id"], "cache", "ttl_minutes", {"minutes": 5})
        assert proposed["status"] == "candidate" and proposed["duplicate_of"] == []

        turn = memory.capture_turn("user", "Our API key is sk-ant-api03-" + "x" * 40)
        assert turn["event"]["redactions"] == [{"kind": "anthropic_key", "count": 1}]
        stored = http.get(f"/events/{turn['event']['id']}", headers={"X-API-Key": key}).json()
        assert stored["payload"]["text"] == "Our API key is [REDACTED:anthropic_key]"
        assert turn["extraction"]["status"] == "failed"  # no extraction model configured


def test_async_client_matches_sync(api):
    app, _, key, scope, _ = api

    async def scenario() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport) as http, AsyncProvena("http://testserver", key, scope, http=http) as memory:
            saved = await memory.remember("Payments use Stripe", "payments", "provider", {"name": "Stripe"})
            assert saved["claim"] is not None
            recalled = await memory.recall("which payment provider", limit=3)
            assert recalled["claims"][0]["id"] == saved["claim"]["id"]
            assert (await memory.explain(saved["claim"]["id"]))["claim"]["subject"] == "payments"

    asyncio.run(scenario())


def test_errors_are_typed_and_scope_is_enforced(api):
    _, http, key, scope, other = api
    with Provena("http://testserver", key, other, http=http) as elsewhere:
        foreign = elsewhere.remember("Other team uses MySQL", "db", "engine", {"name": "MySQL"})["claim"]
    assert foreign is not None
    with Provena("http://testserver", key, scope, http=http) as memory:
        with pytest.raises(ProvenaError, match="outside this client's scope"):
            memory.explain(foreign["id"])
        with pytest.raises(ValueError, match="limit"):
            memory.recall("x", limit=0)
        with pytest.raises(ValueError, match="UUID"):
            memory.explain("not-a-uuid")
    with Provena("http://testserver", "wrong-key", scope, http=http) as stranger, pytest.raises(ProvenaAPIError) as raised:
        stranger.recall("anything")
    assert raised.value.status_code == 401


def test_unreachable_service_raises_connection_error():
    with Provena("http://127.0.0.1:9", "key", uuid.uuid4(), timeout=1) as memory, pytest.raises(ProvenaConnectionError, match="not reachable"):
        memory.recall("anything")


def test_from_env_requires_key_and_scope():
    with pytest.raises(ProvenaError, match="PROVENA_API_KEY, PROVENA_SCOPE_ID"):
        Provena.from_env({})
    scope = str(uuid.uuid4())
    with Provena.from_env({"PROVENA_API_URL": "http://example.test/", "PROVENA_API_KEY": "k", "PROVENA_SCOPE_ID": scope}) as memory:
        assert memory.base_url == "http://example.test" and memory.scope_id == scope
