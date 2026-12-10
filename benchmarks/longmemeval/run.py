"""LongMemEval session retrieval through Provena's public API.

Every turn of each question's chat history is stored verbatim as a memory (event plus
one claim whose value is the turn text) in its own project, embedded with a local
model, and the question is sent to ``GET /claims`` exactly as an agent hook would.
Retrieved turns are mapped back to their sessions and scored against the dataset's
``answer_session_ids`` with LongMemEval's session-level metrics. The 30 abstention
questions have no evidence sessions and are skipped, as in the official retrieval eval.

This measures Provena's retrieval layer (index, ranking, tenant and scope filters).
It does not use LLM extraction or answer questions, so it is not a QA-accuracy score.

    python benchmarks/longmemeval/run.py --data longmemeval_s_cleaned.json \
        --mode semantic --embedder fastembed:BAAI/bge-small-en-v1.5 --out results.jsonl
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import argparse
import hashlib
import json
import math
import os
import random
import sqlite3
import threading
from array import array
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "retrieval"))

from harness import make_embedder
from provena.api import Settings, create_app

BOOTSTRAP = "longmemeval-bootstrap"
FETCH = 100
KS = (5, 10)


class CachedEmbedder:
    """Reuses vectors for identical text across questions; the vectors themselves are unchanged."""

    def __init__(self, inner, path: Path):
        self._inner = inner
        # The API embeds in worker threads, so the connection is shared behind a lock.
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.execute("CREATE TABLE IF NOT EXISTS vectors (key TEXT PRIMARY KEY, vector BLOB NOT NULL)")
        self._lock = threading.Lock()
        self.extraction_model = inner.extraction_model
        self.embedding_model = inner.embedding_model

    def extract(self, text: str, source_kind: str) -> list:
        return self._inner.extract(text, source_kind)

    def _get(self, key: str) -> list[float] | None:
        with self._lock:
            row = self._db.execute("SELECT vector FROM vectors WHERE key = ?", (key,)).fetchone()
        return array("f", row[0]).tolist() if row else None

    def embed(self, texts: list[str]) -> list[list[float]]:
        keys = [self.embedding_model + ":" + hashlib.sha256(text.encode()).hexdigest() for text in texts]
        found = {key: self._get(key) for key in set(keys)}
        missing = [(key, text) for key, text in zip(keys, texts) if found.get(key) is None]
        if missing:
            unique = dict(missing)
            vectors = self._inner.embed(list(unique.values()))
            with self._lock, self._db:
                for key, vector in zip(unique, vectors, strict=True):
                    found[key] = list(vector)
                    self._db.execute("INSERT OR REPLACE INTO vectors VALUES (?, ?)", (key, array("f", vector).tobytes()))
        return [found[key] for key in keys]


def stratified_sample(questions: list[dict], size: int, seed: int) -> list[dict]:
    """Same share of each question type as the full set, chosen with a fixed seed."""
    rng = random.Random(seed)
    by_type: dict[str, list[dict]] = {}
    for item in questions:
        by_type.setdefault(item["question_type"], []).append(item)
    picked = []
    for kind in sorted(by_type):
        items = by_type[kind]
        picked += rng.sample(items, max(1, round(size * len(items) / len(questions))))
    return sorted(picked, key=lambda item: item["question_id"])


def session_ranking(claim_ids: list[str], session_of: dict[str, str]) -> list[str]:
    ranked: list[str] = []
    for claim_id in claim_ids:
        session = session_of.get(claim_id)
        if session is not None and session not in ranked:
            ranked.append(session)
    return ranked


def metrics(ranked: list[str], gold: set[str]) -> dict[str, float]:
    out = {}
    for k in KS:
        top = ranked[:k]
        hits = [1 if session in gold else 0 for session in top]
        ideal = sum(1 / math.log2(rank + 2) for rank in range(min(len(gold), k)))
        out[f"recall_any@{k}"] = float(any(hits))
        out[f"recall_all@{k}"] = float(gold <= set(top))
        out[f"ndcg@{k}"] = sum(hit / math.log2(rank + 2) for rank, hit in enumerate(hits)) / ideal
    return out


MAX_PIECE_BYTES = 32_000


def split_text(text: str) -> list[str]:
    """Provena rejects memories over 64 KiB; split rare oversized turns into consecutive pieces."""
    data = text.encode()
    if len(data) <= MAX_PIECE_BYTES:
        return [text]
    pieces, start = [], 0
    while start < len(data):
        end = min(start + MAX_PIECE_BYTES, len(data))
        while end < len(data) and (data[end] & 0xC0) == 0x80:  # do not cut a UTF-8 character
            end -= 1
        pieces.append(data[start:end].decode())
        start = end
    return pieces


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--database-url", default=os.getenv("TEST_DATABASE_URL"), required=not os.getenv("TEST_DATABASE_URL"))
    parser.add_argument("--mode", default="semantic", choices=["fulltext", "semantic", "hybrid"])
    parser.add_argument("--embedder", default="fastembed:BAAI/bge-small-en-v1.5")
    parser.add_argument("--limit", type=int, default=None, help="Only the first N non-abstention questions (pilot runs).")
    parser.add_argument("--sample", type=int, default=None, help="Stratified sample of N questions by question type.")
    parser.add_argument("--seed", type=int, default=20261209)
    parser.add_argument("--cache", type=Path, default=None, help="Embedding cache file (shelve), shared across runs.")
    parser.add_argument("--out", type=Path, required=True, help="JSONL of per-question results; existing ids are skipped (resumable).")
    args = parser.parse_args()

    questions = [item for item in json.loads(args.data.read_text()) if not item["question_id"].endswith("_abs")]
    if args.sample:
        questions = stratified_sample(questions, args.sample, args.seed)
    if args.limit:
        questions = questions[: args.limit]
    done = {json.loads(line)["question_id"] for line in args.out.read_text().splitlines()} if args.out.exists() else set()
    embedder = make_embedder(None if args.mode == "fulltext" else args.embedder)
    if embedder is not None and args.cache:
        embedder = CachedEmbedder(embedder, args.cache)
    settings = Settings(database_url=args.database_url, bootstrap_token=BOOTSTRAP, memory_provider="none", retrieval_mode=args.mode)
    with TestClient(create_app(settings, intelligence=embedder)) as client, args.out.open("a") as out:
        org = client.post("/organizations", headers={"X-Bootstrap-Token": BOOTSTRAP}, json={"name": f"longmemeval {args.mode} {time.time_ns()}"})
        org.raise_for_status()
        agent = {"X-API-Key": org.json()["api_key"]}
        for number, item in enumerate(questions, 1):
            if item["question_id"] in done:
                continue
            started = time.perf_counter()
            project = client.post("/projects", headers=agent, json={"name": f"lme {item['question_id']} {time.time_ns()}"})
            project.raise_for_status()
            scope_id = project.json()["scope_id"]
            session_of: dict[str, str] = {}
            split_turns = 0
            # Each turn is valid for one second at the time it was said. Without validity, every
            # turn would be a possible conflict with every earlier turn by the same speaker
            # (same subject and predicate, different value; ADR 0008): about 60,000 relationship
            # rows per question. Validity is not used in ranking, so scores are unaffected.
            said_at = datetime.min.replace(tzinfo=UTC)
            for session_id, session_date, turns in zip(item["haystack_session_ids"], item["haystack_dates"], item["haystack_sessions"], strict=True):
                session_start = datetime.strptime(session_date, "%Y/%m/%d (%a) %H:%M").replace(tzinfo=UTC)
                for turn in turns:
                    if not turn["content"].strip():
                        continue
                    kind = "user_statement" if turn["role"] == "user" else "assistant_inference"
                    pieces = split_text(turn["content"])
                    if len(pieces) > 1:
                        split_turns += 1
                    for piece in pieces:
                        said_at = max(session_start, said_at + timedelta(seconds=1))
                        proposition = {"subject": turn["role"], "predicate": "said", "value": {"text": piece}, "valid_from": said_at.isoformat(), "valid_to": (said_at + timedelta(seconds=1)).isoformat()}
                        saved = client.post("/memories", headers=agent, json={"scope_id": scope_id, "source_kind": kind, "session_external_ref": session_id, "text": piece, "proposition": proposition})
                        saved.raise_for_status()
                        session_of[saved.json()["claim"]["id"]] = session_id
            if embedder is not None:
                while True:
                    caught = client.post(f"/scopes/{scope_id}/catch-up", headers=agent, params={"limit": 100})
                    caught.raise_for_status()
                    body = caught.json()
                    if body.get("embedding_error"):
                        raise RuntimeError(body["embedding_error"])
                    if not body.get("embedded_claims"):
                        break
            ingest_seconds = time.perf_counter() - started
            query_started = time.perf_counter()
            found = client.get("/claims", headers=agent, params={"scope_id": scope_id, "q": item["question"][:2000], "limit": FETCH})
            query_ms = (time.perf_counter() - query_started) * 1000
            found.raise_for_status()
            ranked = session_ranking([claim["id"] for claim in found.json()["claims"]], session_of)
            result = {"question_id": item["question_id"], "question_type": item["question_type"], "turns": len(session_of), "split_turns": split_turns, "ingest_s": round(ingest_seconds, 2), "query_ms": round(query_ms, 1), "ranked_sessions": ranked[:10], "metrics": metrics(ranked, set(item["answer_session_ids"]))}
            out.write(json.dumps(result) + "\n")
            out.flush()
            print(f"[{number}/{len(questions)}] {item['question_id']} {result['metrics']['recall_any@5']:.0f} ingest {ingest_seconds:.0f}s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
