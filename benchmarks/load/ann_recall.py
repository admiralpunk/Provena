"""How often HNSW returns the exact top 5, on real text embeddings.

Uses pgvector defaults (m=16, ef_construction=64), the same as migration f3a9c5d7e124.
Random vectors are a worst case for HNSW, so this embeds real conversation turns from
LongMemEval and queries with LongMemEval questions.

    python benchmarks/load/ann_recall.py --database-url postgresql://... \
        --data longmemeval_s_cleaned.json --corpus 50000 --queries 200
"""

import argparse
import json
import random
import time

import psycopg
from fastembed import TextEmbedding


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database-url", required=True, help="libpq URL of a scratch database with pgvector")
    parser.add_argument("--data", required=True)
    parser.add_argument("--corpus", type=int, default=50_000)
    parser.add_argument("--queries", type=int, default=200)
    parser.add_argument("--model", default="BAAI/bge-small-en-v1.5")
    args = parser.parse_args()

    data = json.load(open(args.data))
    seen, turns = set(), []
    for item in data:
        for session in item["haystack_sessions"]:
            for turn in session:
                text = turn["content"].strip()
                if text and text not in seen:
                    seen.add(text)
                    turns.append(text)
    rng = random.Random(3)
    corpus = rng.sample(turns, min(args.corpus, len(turns)))
    questions = rng.sample([item["question"] for item in data], args.queries)

    model = TextEmbedding(args.model)
    started = time.time()
    vectors = [v.tolist() for v in model.embed(corpus, batch_size=64)]
    query_vectors = [v.tolist() for v in model.embed(questions)]
    print(f"embedded {len(corpus)} turns in {time.time() - started:.0f}s", flush=True)

    as_text = lambda v: "[" + ",".join(f"{x:.6f}" for x in v) + "]"  # noqa: E731
    with psycopg.connect(args.database_url, autocommit=True, prepare_threshold=None) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        conn.execute("DROP TABLE IF EXISTS ann_recall")
        conn.execute(f"CREATE TABLE ann_recall (id int PRIMARY KEY, embedding vector({len(vectors[0])}))")
        with conn.cursor().copy("COPY ann_recall (id, embedding) FROM STDIN") as copy:
            for i, v in enumerate(vectors):
                copy.write_row((i, as_text(v)))
        started = time.time()
        conn.execute("CREATE INDEX ON ann_recall USING hnsw (embedding vector_cosine_ops)")
        print(f"built HNSW in {time.time() - started:.0f}s", flush=True)
        conn.execute("ANALYZE ann_recall")
        sql = "SELECT id FROM ann_recall ORDER BY embedding <=> %s::vector LIMIT 5"
        conn.execute("SET enable_indexscan = off")
        exact = [{r[0] for r in conn.execute(sql, (as_text(q),))} for q in query_vectors]
        conn.execute("SET enable_indexscan = on")
        results = []
        for ef in (40, 100, 200):
            conn.execute(f"SET hnsw.ef_search = {ef}")
            plan = " ".join(r[0] for r in conn.execute("EXPLAIN " + sql, (as_text(query_vectors[0]),)))
            assert "Index Scan" in plan, plan
            started = time.perf_counter()
            approx = [{r[0] for r in conn.execute(sql, (as_text(q),))} for q in query_vectors]
            ms = (time.perf_counter() - started) * 1000 / len(query_vectors)
            recall = sum(len(a & e) for a, e in zip(approx, exact)) / (5 * len(exact))
            results.append({"ef_search": ef, "recall_at_5_vs_exact": round(recall, 3), "sql_ms": round(ms, 2)})
            print(json.dumps(results[-1]), flush=True)
        conn.execute("DROP TABLE ann_recall")
    print(json.dumps({"model": args.model, "corpus": len(corpus), "queries": len(questions), "results": results}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
