"""Create one large scope for load tests: N claims, each with evidence and an embedding.

Rows are bulk-copied for speed, inside transactions, so the database's own triggers still
check evidence, tenant and scope rules. Writes the API key and scope id to --out.

    python benchmarks/load/seed.py --database-url postgresql+psycopg://... --claims 200000 --out load.json
"""

import argparse
import json
import sys
import uuid
from pathlib import Path

import numpy as np
import psycopg
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent))

from embedder import DIMENSIONS, MODEL
from provena.api import Settings, create_app

BOOTSTRAP = "load-test-bootstrap"
WORDS = ["deploy", "staging", "database", "cache", "queue", "worker", "billing", "invoice", "login", "token", "schema", "migration", "index", "replica", "backup", "metrics", "alert", "latency", "budget", "release", "branch", "review", "test", "coverage", "lint", "docker", "cluster", "region", "bucket", "topic", "schedule", "owner", "team", "policy", "secret", "rotate"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--database-url", required=True, help="SQLAlchemy URL (postgresql+psycopg://...)")
    parser.add_argument("--claims", type=int, default=200_000)
    parser.add_argument("--batch", type=int, default=5_000)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    with TestClient(create_app(Settings(database_url=args.database_url, bootstrap_token=BOOTSTRAP, memory_provider="none"))) as client:
        org = client.post("/organizations", headers={"X-Bootstrap-Token": BOOTSTRAP}, json={"name": f"load {uuid.uuid4().hex[:8]}"}).json()
        agent = {"X-API-Key": org["api_key"]}
        scope_id = client.post("/projects", headers=agent, json={"name": f"load {uuid.uuid4().hex[:8]}"}).json()["scope_id"]
        credential_id = client.get("/operator/context", headers=agent).json()["principal"]["id"]

    rng = np.random.default_rng(7)
    dsn = args.database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    with psycopg.connect(dsn) as connection:
        done = 0
        while done < args.claims:
            size = min(args.batch, args.claims - done)
            vectors = rng.standard_normal((size, DIMENSIONS)).astype(np.float32)
            vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
            with connection.transaction(), connection.cursor() as cursor:
                rows = []
                for i in range(size):
                    words = " ".join(rng.choice(WORDS, 4))
                    rows.append((uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), words, vectors[i]))
                with cursor.copy("COPY event (id, organization_id, scope_id, credential_id, source_kind, authority, payload) FROM STDIN") as copy:
                    for event_id, _, _, _, words, _ in rows:
                        copy.write_row((event_id, org["id"], scope_id, credential_id, "user_statement", "low", json.dumps({"text": f"note about {words}"})))
                with cursor.copy("COPY claim (id, organization_id, scope_id, subject, predicate, value, status, status_version) FROM STDIN") as copy:
                    for _, claim_id, _, _, words, _ in rows:
                        copy.write_row((claim_id, org["id"], scope_id, "project", words.split()[0], json.dumps({"note": words}), "candidate", 0))
                with cursor.copy("COPY evidence (id, organization_id, claim_id, event_id) FROM STDIN") as copy:
                    for event_id, claim_id, evidence_id, _, _, _ in rows:
                        copy.write_row((evidence_id, org["id"], claim_id, event_id))
                with cursor.copy("COPY claim_embedding (id, organization_id, claim_id, model, embedding) FROM STDIN") as copy:
                    for _, claim_id, _, embedding_id, _, vector in rows:
                        copy.write_row((embedding_id, org["id"], claim_id, MODEL, "[" + ",".join(f"{x:.6f}" for x in vector) + "]"))
            done += size
            print(f"seeded {done}/{args.claims}", flush=True)
        connection.execute("ANALYZE")
    args.out.write_text(json.dumps({"api_key": org["api_key"], "scope_id": scope_id, "claims": args.claims}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
