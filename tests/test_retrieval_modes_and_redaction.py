"""ADR 0028 hybrid retrieval and ADR 0029 redaction, end to end on real PostgreSQL."""

import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from provena.api import Settings, create_app

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="requires TEST_DATABASE_URL")

BOOTSTRAP = "test-bootstrap-secret"
# Unique per run, so the leak check below cannot see rows that other tests stored on purpose.
TOKEN = "ghp_" + (uuid.uuid4().hex + uuid.uuid4().hex)[:36]


class KeywordEmbedder:
    """Deterministic 3-d embeddings: 'database' words point one way, everything else another."""

    extraction_model = "none"
    embedding_model = "keyword-embedder-v1"

    def extract(self, source, source_kind):
        return []

    def embed(self, texts):
        return [[1.0, 0.0, 0.0] if any(word in t.lower() for word in ("postgres", "database", "sql")) else [0.0, 1.0, 0.0] for t in texts]


def _client(mode="auto", redaction="secrets_and_pii", intelligence=None):
    settings = Settings(database_url=os.environ["TEST_DATABASE_URL"], bootstrap_token=BOOTSTRAP, memory_provider="none", retrieval_mode=mode, redaction=redaction)
    return TestClient(create_app(settings, intelligence=intelligence))


def _workspace(client):
    organization = client.post("/organizations", headers={"X-Bootstrap-Token": BOOTSTRAP}, json={"name": "modes"})
    assert organization.status_code == 201, organization.text
    agent = {"X-API-Key": organization.json()["api_key"]}
    scope = client.post("/projects", headers=agent, json={"name": "modes"}).json()["scope_id"]
    return agent, scope


def _remember(client, agent, scope, text, subject, predicate, value):
    saved = client.post("/memories", headers=agent, json={"scope_id": scope, "source_kind": "user_statement", "text": text, "proposition": {"subject": subject, "predicate": predicate, "value": value}})
    assert saved.status_code == 201, saved.text
    return saved.json()


def _embed_all(client, agent, scope):
    caught = client.post(f"/scopes/{scope}/catch-up", headers=agent)
    assert caught.status_code == 200, caught.text


def _method(client, agent, retrieval_id):
    return client.get(f"/operator/retrievals/{retrieval_id}", headers=agent).json()["retrieval"]["method"]


def test_hybrid_fuses_both_rankings_and_is_audited_as_hybrid():
    with _client("hybrid", intelligence=KeywordEmbedder()) as client:
        agent, scope = _workspace(client)
        both = _remember(client, agent, scope, "We use PostgreSQL.", "project", "database", {"name": "PostgreSQL"})
        semantic_only = _remember(client, agent, scope, "Reports run raw SQL.", "project", "reporting", {"style": "raw SQL"})
        keyword_only = _remember(client, agent, scope, "The cluster is named database-east.", "project", "cluster_name", {"name": "east"})
        _embed_all(client, agent, scope)

        found = client.get("/claims", headers=agent, params={"scope_id": scope, "q": "postgres database"})

        assert found.status_code == 200, found.text
        ids = [claim["id"] for claim in found.json()["claims"]]
        # Found by both methods, so it ranks first; the others still appear from one list each.
        assert ids[0] == both["claim"]["id"]
        assert {semantic_only["claim"]["id"], keyword_only["claim"]["id"]} <= set(ids)
        assert _method(client, agent, found.json()["retrieval_id"]) == "hybrid"


def test_explicit_semantic_or_hybrid_mode_without_embeddings_is_an_error_not_a_silent_fallback():
    for mode in ("semantic", "hybrid"):
        with _client(mode) as client:
            agent, scope = _workspace(client)
            found = client.get("/claims", headers=agent, params={"scope_id": scope, "q": "anything"})
            assert found.status_code == 503
            assert mode in found.json()["detail"]


def test_fulltext_mode_ignores_available_embeddings():
    with _client("fulltext", intelligence=KeywordEmbedder()) as client:
        agent, scope = _workspace(client)
        _remember(client, agent, scope, "We use PostgreSQL.", "project", "database", {"name": "PostgreSQL"})
        found = client.get("/claims", headers=agent, params={"scope_id": scope, "q": "postgresql"})
        assert _method(client, agent, found.json()["retrieval_id"]) == "fulltext"


def test_secrets_and_email_never_reach_the_database():
    with _client() as client:
        agent, scope = _workspace(client)
        saved = _remember(client, agent, scope, f"CI token is {TOKEN}, owner ana@example.com", "project", "ci_token", {"token": TOKEN, "owner": "ana@example.com", "rotate_days": 90})

        claim = saved["claim"]
        assert claim["value"] == {"token": "[REDACTED:github_token]", "owner": "[REDACTED:email]", "rotate_days": 90}
        assert claim["redactions"] == [{"kind": "email", "count": 1}, {"kind": "github_token", "count": 1}]
        event = client.get(f"/events/{saved['event']['id']}", headers=agent).json()
        assert event["payload"]["text"] == "CI token is [REDACTED:github_token], owner [REDACTED:email]"
        assert event["redactions"] == [{"kind": "email", "count": 1}, {"kind": "github_token", "count": 1}]

        found = client.get("/claims", headers=agent, params={"scope_id": scope, "q": f"what is {TOKEN} for"})
        assert found.status_code == 200
        query_text = client.get(f"/operator/retrievals/{found.json()['retrieval_id']}", headers=agent).json()["retrieval"]["query_text"]
        assert TOKEN not in query_text and "[REDACTED:github_token]" in query_text

    engine = create_engine(os.environ["TEST_DATABASE_URL"])
    with engine.connect() as connection:
        for table, column in (("event", "payload::text"), ("claim", "value::text"), ("retrieval_event", "query_text")):
            leaked = connection.execute(text(f"SELECT count(*) FROM {table} WHERE {column} LIKE :needle"), {"needle": f"%{TOKEN}%"}).scalar()
            assert leaked == 0, f"{table} stored the raw token"
    engine.dispose()


def test_secrets_level_keeps_email_and_off_stores_verbatim():
    with _client(redaction="secrets") as client:
        agent, scope = _workspace(client)
        claim = _remember(client, agent, scope, "owner ana@example.com", "project", "owner", {"email": "ana@example.com"})["claim"]
        assert claim["value"] == {"email": "ana@example.com"} and claim["redactions"] == []
    with _client(redaction="off") as client:
        agent, scope = _workspace(client)
        verbatim = "ghp_" + (uuid.uuid4().hex + uuid.uuid4().hex)[:36]
        claim = _remember(client, agent, scope, "pasted key", "project", "key", {"token": verbatim})["claim"]
        assert claim["value"] == {"token": verbatim}
