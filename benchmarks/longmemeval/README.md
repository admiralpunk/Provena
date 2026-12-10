# LongMemEval: session retrieval

[LongMemEval](https://github.com/xiaowu0162/LongMemEval) (Wu et al., ICLR 2025) asks questions about long chat histories. In the `S` setting, each question comes with about 50 past sessions (roughly 500 turns), and the benchmark names the sessions that hold the answer.

This run tests **Provena's retrieval layer only**. It does not generate answers and reports no QA accuracy. Comparing these numbers with published end-to-end QA scores would be misleading.

## Method

- For each question, every turn of its history is stored through `POST /memories` as a candidate claim in a fresh scope: the verbatim text, the speaker as subject, `said` as predicate, the session as `session_external_ref`, and the time it was said as a one-second validity interval. Nothing is extracted or summarised. Secrets and personal data are redacted as in production (ADR 0029).
- The question is sent to `GET /claims` (limit 100), exactly as an agent's context hook would send it. The claims are mapped to their sessions in rank order.
- Metrics, per question, then averaged:
  - `recall_any@k`: at least one answer session is in the top k.
  - `recall_all@k`: every answer session is in the top k.
  - `ndcg@k`: rank-weighted.
- The 30 abstention questions (`_abs`) have no answer session and are skipped, leaving 470.
- Full-text ran on all 470 questions. Semantic and hybrid ran on a 100-question sample stratified by question type (`--sample 100 --seed 20261209`), because embedding about 500 turns per question on a 4-core CPU takes about 2 minutes. Embeddings are bge-small-en-v1.5 through fastembed.
- Three turns longer than Provena's 64 KiB memory limit were split into consecutive pieces in the same session.

## Results

All methods on the same 100 questions, with 95% bootstrap intervals:

| Method | recall_any@5 | recall_all@5 | nDCG@5 | nDCG@10 |
|---|---|---|---|---|
| Full-text | 0.940 (0.89–0.98) | 0.800 (0.72–0.88) | 0.825 (0.77–0.88) | 0.862 (0.82–0.91) |
| Semantic | 1.000 | 0.920 (0.86–0.97) | 0.920 (0.88–0.95) | 0.933 (0.90–0.96) |
| Hybrid (RRF) | 1.000 | 0.940 (0.89–0.98) | **0.959** (0.93–0.98) | **0.963** (0.94–0.98) |

Full-text on all 470 questions: recall_any@5 0.945, recall_all@5 0.802, nDCG@5 0.828, nDCG@10 0.854.

Paired differences on the same 100 questions:

- Hybrid minus semantic, nDCG@5: +0.039, 95% interval 0.016 to 0.065. Hybrid ranked better on 16 questions and worse on 2.
- Semantic minus full-text, nDCG@5: +0.094, 95% interval 0.038 to 0.153.

By question type, full-text loses most on single-session preferences (0.50 recall_any@5 on the sample, 0.67 on all 470). Those questions are phrased differently from the turn that answers them. Semantic and hybrid find at least one answer session in the top 5 for every sampled question.

Median query time per question, retrieval of 100 claims through the API: full-text 149 ms, semantic 96 ms, hybrid 140 ms.

## How this compares with the golden set

On Provena's own golden set of short developer facts, hybrid ranked *below* semantic ([ADR 0028](../../docs/adr/0028-opt-in-hybrid-retrieval.md)). Here, with long conversational turns full of names, dates and specific nouns, it ranks above. The two results disagree, so the default stays semantic-first and the decision is recorded in ADR 0028. The best mode depends on what is stored.

## Reproduce

```bash
pip install -e ".[server,test,eval]"
curl -LO https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned/resolve/main/longmemeval_s_cleaned.json
DB=postgresql+psycopg://provena@localhost/provena_lme   # disposable, migrated database
python benchmarks/longmemeval/run.py --data longmemeval_s_cleaned.json --database-url "$DB" --mode fulltext --out fulltext_all.jsonl
python benchmarks/longmemeval/run.py --data longmemeval_s_cleaned.json --database-url "$DB" --mode semantic --sample 100 --cache emb.sqlite --out semantic_s100.jsonl
python benchmarks/longmemeval/run.py --data longmemeval_s_cleaned.json --database-url "$DB" --mode hybrid --sample 100 --cache emb.sqlite --out hybrid_s100.jsonl
python benchmarks/longmemeval/summarize.py fulltext=fulltext_all.jsonl semantic=semantic_s100.jsonl hybrid=hybrid_s100.jsonl
```

Runs resume from their output file. The per-question results behind the tables are in [`results/`](results). The ingest timings recorded in them are not a speed benchmark: they were taken with `synchronous_commit=off` on the benchmark database, and the first 333 full-text questions ran under an earlier benchmark version that triggered heavy conflict detection. Retrieval results were checked to be identical between the two versions.
