# Load and index benchmarks

Tools for measuring recall latency and HNSW accuracy at scale. The results and their interpretation are in [ADR 0031](../../docs/adr/0031-hnsw-per-dimension.md).

| File | What it does |
|---|---|
| `seed.py` | Bulk-loads N claims, each with evidence and a 384-dimension embedding, into one scope. Uses COPY inside transactions, so the database's evidence, tenant and scope triggers still apply. 200,000 claims take about 75 s. |
| `server.py`, `embedder.py` | Runs the real API with a hash embedder: the same text always gets the same random unit vector. Use it for latency only; the vectors carry no meaning. |
| `latency.py` | Sequential recall latency from one client (median, p95, p99). |
| `recall.js` | k6 load test of `GET /claims`. By default it runs closed-loop users (`VUS`, `DURATION`). Set `RATE` for a fixed number of recalls per second. |
| `ann_recall.py` | HNSW accuracy on real text: embeds LongMemEval turns and compares each HNSW top 5 with an exact scan, at several `ef_search` values. |

```bash
DB=postgresql+psycopg://provena@localhost/provena_load   # disposable, migrated database
python benchmarks/load/seed.py --database-url "$DB" --claims 200000 --out load.json
(cd benchmarks/load && PROVENA_DATABASE_URL="$DB" uvicorn server:app --port 8123 --workers 4) &
python benchmarks/load/latency.py --url http://127.0.0.1:8123 --load load.json
export PROVENA_URL=http://127.0.0.1:8123 \
  PROVENA_API_KEY=$(jq -r .api_key load.json) PROVENA_SCOPE_ID=$(jq -r .scope_id load.json)
RATE=50 k6 run benchmarks/load/recall.js
```

Results from one 4-core laptop, with the database on SSD and 200,000 claims (ADR 0031):

- Recall latency with one client, median: 351 ms with an exact scan, about 110 ms with HNSW.
- Under k6 at 50 recalls per second: median 33 ms, p95 69 ms, no errors. Throughput tops out at about 128 recalls per second.
- HNSW at `ef_search` 100 returns 99.2% of the exact top 5 on 50,000 real conversation turns.

Treat these as one machine's numbers, not a capacity guarantee. k6, the API and PostgreSQL shared the same four cores.
