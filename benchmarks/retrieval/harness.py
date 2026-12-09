"""Retrieval-quality evaluation for Provena.

A fixed golden set of developer memories (claims) and natural questions is written
through the public REST API into a real PostgreSQL database, embedded with a local
model when one is configured, and queried through ``GET /claims`` exactly as the
agent hooks do. Rankings are scored against the gold claims.

Splits are fixed by position (every case whose index in its scope file is 0 or 1
modulo 5 is ``dev``; the rest are ``test``), so tuning decisions can be made on dev
and reported on test. The golden set was written before any retrieval change.
"""

from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from provena.api import Settings, create_app

DATA = Path(__file__).resolve().parent / "data"
BOOTSTRAP = "retrieval-eval-bootstrap"
K = 5
FETCH = 10


def load_golden() -> list[dict[str, Any]]:
    scopes = []
    for path in sorted(DATA.glob("*.json")):
        scope = json.loads(path.read_text())
        cases = []
        for index, (query, gold, kind) in enumerate(scope["cases"]):
            cases.append({"query": query, "gold": gold, "kind": kind, "split": "dev" if index % 5 in (0, 1) else "test"})
        keys = {claim[0] for claim in scope["claims"]}
        missing = {key for case in cases for key in case["gold"]} - keys
        if missing:
            raise ValueError(f"{path.name}: gold keys without claims: {sorted(missing)}")
        scopes.append({"scope": scope["scope"], "claims": scope["claims"], "cases": cases})
    return scopes


class FastEmbedIntelligence:
    """Embedding-only intelligence backed by a local ONNX model (no extraction)."""

    def __init__(self, model: str):
        from fastembed import TextEmbedding

        self._model = TextEmbedding(model)
        self.extraction_model = "none"
        self.embedding_model = f"fastembed:{model}"

    def extract(self, text: str, source_kind: str) -> list:
        raise RuntimeError("extraction is not used by the retrieval eval")

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [vector.tolist() for vector in self._model.embed(texts)]


class OllamaEmbedIntelligence:
    def __init__(self, model: str, base_url: str = "http://127.0.0.1:11434"):
        from provena.memory.intelligence import OllamaMemoryIntelligence

        self._inner = OllamaMemoryIntelligence(base_url, "none", model)
        self.extraction_model = "none"
        self.embedding_model = self._inner.embedding_model

    def extract(self, text: str, source_kind: str) -> list:
        raise RuntimeError("extraction is not used by the retrieval eval")

    def embed(self, texts: list[str]) -> list[list[float]]:
        return self._inner.embed(texts)


def make_embedder(spec: str | None):
    if spec is None or spec == "none":
        return None
    backend, _, model = spec.partition(":")
    if backend == "fastembed":
        return FastEmbedIntelligence(model)
    if backend == "ollama":
        return OllamaEmbedIntelligence(model)
    raise ValueError(f"unknown embedder {spec!r}; use fastembed:<model> or ollama:<model>")


@dataclass
class Config:
    name: str
    mode: str
    embedder: str | None = None


def _dcg(relevances: list[int]) -> float:
    return sum(rel / math.log2(rank + 2) for rank, rel in enumerate(relevances))


def score(ranked: list[str], gold: list[str]) -> dict[str, float]:
    relevant = set(gold)
    top = ranked[:K]
    hits = [1 if key in relevant else 0 for key in top]
    first = next((rank for rank, key in enumerate(ranked[:FETCH]) if key in relevant), None)
    ideal = _dcg([1] * min(len(relevant), K))
    return {
        "hit@1": float(bool(ranked[:1]) and ranked[0] in relevant),
        "recall@5": sum(hits) / len(relevant),
        "precision@5": sum(hits) / K,
        "mrr@10": 0.0 if first is None else 1.0 / (first + 1),
        "ndcg@5": _dcg(hits) / ideal if ideal else 0.0,
    }


def run(database_url: str, config: Config) -> dict[str, Any]:
    golden = load_golden()
    intelligence = make_embedder(config.embedder)
    settings = Settings(database_url=database_url, bootstrap_token=BOOTSTRAP, memory_provider="none", retrieval_mode=config.mode)
    with TestClient(create_app(settings, intelligence=intelligence)) as client:
        org = client.post("/organizations", headers={"X-Bootstrap-Token": BOOTSTRAP}, json={"name": f"retrieval eval {config.name} {time.time_ns()}"})
        org.raise_for_status()
        agent = {"X-API-Key": org.json()["api_key"]}
        cases_out = []
        latencies = []
        for scope in golden:
            project = client.post("/projects", headers=agent, json={"name": f"{scope['scope']} {time.time_ns()}"})
            project.raise_for_status()
            scope_id = project.json()["scope_id"]
            ids: dict[str, str] = {}
            for key, subject, predicate, value, text in scope["claims"]:
                saved = client.post("/memories", headers=agent, json={"scope_id": scope_id, "source_kind": "user_statement", "text": text, "proposition": {"subject": subject, "predicate": predicate, "value": value}})
                saved.raise_for_status()
                ids[saved.json()["claim"]["id"]] = key
            if intelligence is not None:
                while True:
                    caught = client.post(f"/scopes/{scope_id}/catch-up", headers=agent, params={"limit": 100})
                    caught.raise_for_status()
                    body = caught.json()
                    if body.get("embedding_error"):
                        raise RuntimeError(body["embedding_error"])
                    if not body.get("embedded_claims"):
                        break
            for case in scope["cases"]:
                started = time.perf_counter()
                found = client.get("/claims", headers=agent, params={"scope_id": scope_id, "q": case["query"], "limit": FETCH})
                latencies.append((time.perf_counter() - started) * 1000)
                found.raise_for_status()
                ranked = [ids.get(claim["id"], "?") for claim in found.json()["claims"]]
                cases_out.append({**case, "scope": scope["scope"], "ranked": ranked, "metrics": score(ranked, case["gold"])})
    return {"config": config.__dict__, "cases": cases_out, "summary": summarize(cases_out), "latency_ms": percentiles(latencies)}


def percentiles(values: list[float]) -> dict[str, float]:
    ordered = sorted(values)
    pick = lambda q: ordered[min(len(ordered) - 1, int(q * len(ordered)))]  # noqa: E731
    return {"p50": round(pick(0.50), 2), "p95": round(pick(0.95), 2)}


def summarize(cases: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    groups: dict[str, list[dict[str, Any]]] = {"all": cases}
    for case in cases:
        groups.setdefault(case["split"], []).append(case)
        groups.setdefault(f"{case['split']}:{case['kind']}", []).append(case)
    return {
        name: {"n": len(items), **{metric: round(sum(item["metrics"][metric] for item in items) / len(items), 4) for metric in items[0]["metrics"]}}
        for name, items in sorted(groups.items())
    }
