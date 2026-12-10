"""ADR 0032: possible-conflict and duplicate links per new claim are bounded and counted."""

import os
import random
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from provena.web.policies import overlap

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="requires TEST_DATABASE_URL")
BOOTSTRAP = "fanout-bootstrap"


@pytest.fixture()
def api():
    from fastapi.testclient import TestClient

    from provena.api import Settings, create_app

    app = create_app(Settings(database_url=os.environ["TEST_DATABASE_URL"], bootstrap_token=BOOTSTRAP, memory_provider="none"))
    with TestClient(app) as http:
        org = http.post("/organizations", headers={"X-Bootstrap-Token": BOOTSTRAP}, json={"name": f"fanout {uuid.uuid4().hex[:8]}"}).json()
        headers = {"X-API-Key": org["api_key"]}
        scope = http.post("/projects", headers=headers, json={"name": f"fanout {uuid.uuid4().hex[:8]}"}).json()["scope_id"]

        def remember(value, valid_from=None, valid_to=None, subject="deploy target"):
            proposition = {"subject": subject, "predicate": "is", "value": value, "valid_from": valid_from, "valid_to": valid_to}
            response = http.post("/memories", headers=headers, json={"scope_id": scope, "source_kind": "user_statement", "text": f"{subject} is {value}", "proposition": {k: v for k, v in proposition.items() if v is not None}})
            assert response.status_code == 201, response.text
            return response.json()["claim"]

        yield http, headers, remember


def test_new_claim_links_only_the_five_most_recent_conflicts_and_counts_the_rest(api):
    http, headers, remember = api
    claims = [remember({"host": f"host-{i}"}) for i in range(12)]
    latest = claims[-1]
    assert latest["possible_conflicts_total"] == 11
    assert latest["possible_conflicts"] == [c["id"] for c in reversed(claims[6:11])]  # newest first

    explained = http.get(f"/claims/{latest['id']}/explain", headers=headers).json()
    linked = [r for r in explained["relationships"] if r["from_claim_id"] == latest["id"] and r["kind"] == "related_to"]
    assert len(linked) == 5
    summary = [a for a in explained["actions"] if a["action"] == "possible_conflict" and "older claims" in (a["reason"] or "")]
    assert len(summary) == 1 and summary[0]["reason"].startswith("6 older claims")

    # Older claims stay connected through their own cases: claim 6 links to claims 1..5.
    sixth = http.get(f"/claims/{claims[6]['id']}/explain", headers=headers).json()
    assert {r["to_claim_id"] for r in sixth["relationships"] if r["from_claim_id"] == claims[6]["id"]} == {c["id"] for c in claims[1:6]}


def test_duplicates_are_bounded_too(api):
    _, _, remember = api
    for _ in range(8):
        last = remember({"host": "same"}, subject="cache")
    assert last["duplicates_total"] == 7 and len(last["duplicate_of"]) == 5
    assert last["possible_conflicts"] == [] and last["possible_conflicts_total"] == 0


def test_sql_overlap_matches_the_policy_function(api):
    _, _, remember = api
    rng = random.Random(42)
    base = datetime(2026, 1, 1, tzinfo=UTC)

    def interval():
        start = None if rng.random() < 0.3 else base + timedelta(days=rng.randint(0, 20))
        end = None if rng.random() < 0.3 else (start or base) + timedelta(days=rng.randint(1, 10))
        return start, end

    stored = []
    for i in range(40):
        start, end = interval()
        claim = remember({"v": i}, start and start.isoformat(), end and end.isoformat(), subject="feature flag")
        expected = sum(overlap(SimpleNamespace(valid_from=s, valid_to=e), SimpleNamespace(valid_from=start, valid_to=end)) for s, e in stored)
        assert claim["possible_conflicts_total"] == expected, (i, start, end)
        stored.append((start, end))
