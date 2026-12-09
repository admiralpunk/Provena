# ADR 0031: One partial HNSW index per common embedding size

- Status: Accepted
- Date: 2026-12-09
- Revisits: migration f6c42d8e0a73 (variable embedding dimensions), which dropped the HNSW index
- Preserves: models of any size can coexist; tenant, scope and status filters; exact ordering of returned results

## Context

`claim_embedding.embedding` has no fixed dimension, so claims embedded by different models can coexist. pgvector can index only fixed-dimension vectors, so the original HNSW index was dropped and every semantic recall became an exact scan of all embeddings in the scope. With 200,000 claims in one scope, a recall took 448 ms at the median (p95 634 ms), measured end to end through `GET /claims`.

## Decision

1. Migration f3a9c5d7e124 creates one partial expression index for each of the common sizes 384, 768, 1024 and 1536: `USING hnsw ((embedding::vector(N)) vector_cosine_ops) WHERE dimensions = N`, with pgvector's default build settings (m=16, ef_construction=64).
2. Semantic retrieval casts the column to `vector(N)` when the query's size has an index, so the planner can match the expression. Any other size still works, with an exact scan.
3. Each semantic recall sets `hnsw.ef_search = 100` and `hnsw.iterative_scan = strict_order` for its transaction (pgvector 0.8+). Without it, an index scan stops after `ef_search` candidates, *before* the tenant, scope and status filters. A small scope inside a large table could then return fewer claims than it has. `strict_order` keeps the returned rows in exact distance order. Older pgvector rejects the setting; the error is caught in a savepoint, and the query behaves as before.
4. The indexes are built with `CREATE INDEX CONCURRENTLY` outside a transaction. On a large table the build takes minutes (for 200,000 rows at 384 dimensions on a 4-core laptop: 9.5 minutes with the default 64 MB `maintenance_work_mem` and other work running, 1 minute 47 seconds with 512 MB on an idle machine), and it must not block memory capture while it runs.
5. Autogenerate ignores these indexes (`alembic/env.py`), because expression indexes cannot be declared on the model.

## Measurements

The latency figures were measured with `benchmarks/load`: 200,000 claims, each with evidence and a 384-dimension embedding, in one scope, on a 4-core laptop. Queries ran end to end through `GET /claims` (ranking, audit writes, commit and response), one client at a time. Synthetic vectors were used because latency depends on the index, not on what the vectors mean. The test was run twice: once with the database in RAM (tmpfs), and once on the laptop's SATA SSD, where every recall's audit commit waits about 10 ms for the disk.

| Database storage | Exact scan, median | HNSW, median | HNSW, p95 |
|---|---|---|---|
| RAM (tmpfs), `ef_search` 40 | 448 ms | 58 ms | 61 ms |
| SSD, `ef_search` 100 | 351 ms | 106–120 ms | 125 ms in the quietest run |

On the SSD, single-client tail latency varied a lot between runs (p99 from 135 to 800 ms) while a desktop session used the same machine, so only medians are compared. The index removes the ranking cost. The audit commit and the framework overhead remain, so the speedup on disk is about 3×.

Under concurrent load (k6, the same database on SSD, the API with 4 workers on the same 4 cores as PostgreSQL and k6), every request succeeded:

| Load | median | p95 | p99 |
|---|---|---|---|
| 25 recalls/s | 44 ms | 88 ms | 629 ms |
| 50 recalls/s | 33 ms | 69 ms | 315 ms |
| 100 recalls/s | 48 ms | 716 ms | 1.29 s |
| 100 users with no pause (closed loop) | 640 ms | 1.75 s | 2.18 s |

The closed-loop run saturated at about 128 recalls per second, the throughput ceiling of this machine. Beyond about 50 recalls per second, requests queue. A fair p95 target for one 4-core machine is therefore "under 100 ms at 50 recalls per second", not at 100 concurrent users.

HNSW is approximate, so speed costs some recall. Random vectors are close to worst case for HNSW: on them, the index returned only a small share of the exact top 5. Recall therefore had to be measured on real text embeddings. `benchmarks/load/ann_recall.py` embedded 50,000 distinct LongMemEval conversation turns with bge-small-en-v1.5. It queried with 200 LongMemEval questions and compared each HNSW top 5 with an exact scan:

| `hnsw.ef_search` | share of the exact top 5 returned | SQL time per query |
|---|---|---|
| 40 (pgvector default) | 96.8% | 1.24 ms |
| **100 (Provena)** | **99.2%** | 1.25 ms |
| 200 | 99.9% | 1.92 ms |

100 recovers almost all of the missed recall at no measurable cost, so Provena sets it per recall.

The golden-set eval (`benchmarks/retrieval`) scores the same with the indexes present: recall@5 0.937, MRR@10 0.847 on the test split. Its scopes are small, so the planner uses exact scans there.

## Consequences

- Recall in large scopes is about 3× faster at the median with the database on SSD, and about 8× faster in RAM. In exchange, results are approximate: 99.2% of the exact top 5 on real embeddings.
- Upgrading a large deployment takes minutes, but writes are not blocked. The Helm chart's migration Job allows 30 minutes; the Terraform module raises `maintenance_work_mem`.
- A new common embedding size needs a new migration that adds its index.
