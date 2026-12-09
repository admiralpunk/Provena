# Retrieval-quality eval

Does Provena hand the agent the right memory? This eval answers that with a fixed golden set, real PostgreSQL, and the same `GET /claims` call the agent hooks make.

## The golden set

- **260 claims** across five scopes in [`data/`](data): a TypeScript storefront, a Python data pipeline, a React Native app, a platform team, and one developer's personal preferences. Each scope includes look-alike distractors (staging vs production deploys, two test runners, several owners).
- **250 questions**, phrased the way a developer types a prompt. 150 are *lexical* (they share words with the stored claim) and 100 are *paraphrase* (the answer uses different words, such as "can I eat meat" for a vegetarian preference).
- **Fixed split.** Cases at index 0 or 1 modulo 5 in each file are `dev` (100); the rest are `test` (150). Design decisions use dev; reported numbers are test.
- The set was written before any retrieval change in ADR 0028 and has not been edited to fit results. It is author-written, so it measures this kind of memory, not retrieval in general.

## Metrics

Most questions have exactly one correct claim, so **precision@5 cannot exceed 0.2** and is reported only for completeness. The useful metrics are:

- **recall@5**: share of gold claims in the top 5 (what the context hook injects).
- **MRR@10**: how high the first correct claim ranks.
- **nDCG@5** and **hit@1**.

## Results (test split, n=150)

| Retrieval | Embedding model | recall@5 | MRR@10 | hit@1 |
|---|---|---|---|---|
| Full-text (no model) | none | 0.730 | 0.645 | 0.587 |
| Semantic | bge-small-en-v1.5 | 0.937 | 0.847 | 0.780 |
| Semantic | bge-base-en-v1.5 | 0.950 | 0.872 | 0.807 |
| Semantic | nomic-embed-text-v1.5 | 0.937 | 0.868 | 0.813 |
| Semantic | all-MiniLM-L6-v2 | 0.930 | 0.873 | 0.820 |
| Hybrid (RRF) | bge-small-en-v1.5 | 0.917 | 0.832 | 0.753 |
| Hybrid (RRF) | bge-base-en-v1.5 | 0.923 | 0.840 | 0.760 |
| Hybrid (RRF) | nomic-embed-text-v1.5 | 0.910 | 0.840 | 0.773 |
| Hybrid (RRF) | all-MiniLM-L6-v2 | 0.910 | 0.832 | 0.760 |

Findings:

- Embeddings matter most: semantic retrieval lifts recall@5 from 0.730 to 0.93–0.95 and MRR from 0.645 to 0.85–0.87. On paraphrased questions full-text finds the answer in the top 5 only 52% of the time.
- **Hybrid fusion did not help** with any of the four models; it lowered MRR by 0.015 to 0.04. Full-text matching ORs every query word, so on short claims it adds many weak candidates. Hybrid is therefore opt-in (`RETRIEVAL_MODE=hybrid`), not the default. See [ADR 0028](../../docs/adr/0028-opt-in-hybrid-retrieval.md).
- **Reranking did not help.** Cross-encoders over the semantic top 20 (ms-marco-MiniLM-L-6-v2 and bge-reranker-base) lowered dev-split MRR to 0.898 and 0.901 from 0.922, so no reranker was added.
- OpenAI `text-embedding-3-small` was not run: no API key was available. The harness supports any embedder that implements `embed()`.

Embeddings were computed locally with [fastembed](https://github.com/qdrant/fastembed) (ONNX). `nomic-embed-text-v1.5` is the same model Provena uses through Ollama by default.

## Run it

```bash
pip install -e ".[test,eval]"
alembic upgrade head   # against a disposable database; Provena never deletes evidence
python benchmarks/retrieval/run.py \
  --config fulltext \
  --config semantic:fastembed:BAAI/bge-small-en-v1.5 \
  --config hybrid:fastembed:BAAI/bge-small-en-v1.5
```

CI runs the semantic and full-text configs on every pull request and fails when test-split recall@5 drops below 0.90 or MRR@10 below 0.80.
