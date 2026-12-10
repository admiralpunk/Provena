# ADR 0028: Opt-in hybrid retrieval, chosen by measurement

- Status: Accepted
- Date: 2026-12-09
- Extends: ADR 0012 (semantic retrieval), ADR 0017 (operator queries), ADR 0025 (full-text fallback)
- Preserves: retrieval audit, tenant and scope filters, provisional labelling

## Context

Agent retrieval used one method per query: pgvector cosine distance when an embedding was available, otherwise PostgreSQL full-text search. Hybrid retrieval (fusing a keyword ranking with a vector ranking) is a common recommendation, but Provena had no evaluation to show whether it helps on agent memory.

## Decision

1. Add `RETRIEVAL_MODE` with `auto` (default, unchanged behaviour), `semantic`, `fulltext` and `hybrid`.
2. `hybrid` takes the top 50 claims from each method under the same tenant, scope, status and predicate filters, and fuses them with reciprocal-rank fusion: each list adds `1 / (60 + rank)`. k=60 is the published default and was not tuned.
3. Hybrid retrievals are audited with their own method, `hybrid`, added to the `retrieval_method` check constraint.
4. An explicitly requested `semantic` or `hybrid` mode with no embedding available returns 503 instead of silently falling back, so evaluations cannot mislabel what they measured. `auto` keeps the ADR 0025 fallback.
5. `auto` stays semantic-first. It does not switch to hybrid, because the measurement below shows hybrid lowering ranking quality on Provena's golden set.
6. A cross-encoder rerank step is not added. Two rerankers lowered dev-split MRR (see below).

## Evidence

`benchmarks/retrieval` holds a 250-question golden set over 260 claims in five scopes, written before any retrieval change and split by position into dev (100) and test (150). Decisions were made on dev; numbers are reported on test.

| Test split (n=150) | recall@5 | MRR@10 |
|---|---|---|
| Full-text | 0.730 | 0.645 |
| Semantic, bge-small-en-v1.5 | 0.937 | 0.847 |
| Hybrid, bge-small-en-v1.5 | 0.917 | 0.832 |

Hybrid was below semantic for all four embedding models measured (bge-small, bge-base, nomic-embed-text-v1.5, all-MiniLM-L6-v2). Full-text matching ORs every query term, so on short memory claims it contributes many weak candidates that the fusion promotes. On dev, MiniLM and bge-reranker-base rerankers over the semantic top 20 gave MRR 0.898 and 0.901 against 0.922 without reranking.

## Consequences

- Operators can enable hybrid where exact identifiers matter more than in the golden set, and the audit trail records it.
- The golden set is author-written. It shows Provena's retrieval is not improved by hybrid on this kind of memory; it is not a general claim about hybrid search.
- LongMemEval, the third-party check, disagrees (`benchmarks/longmemeval`, added 2026-12-10). On 100 stratified questions with verbatim conversation turns, hybrid ranked *above* semantic: nDCG@5 0.959 against 0.920, a paired difference of +0.039 with a 95% interval of 0.016 to 0.065. Long conversational turns with names, dates and specific nouns give keyword matching real signal; short paraphrased facts do not. The default is unchanged, because one benchmark favours each method. Deployments that store raw conversation more than extracted facts should consider `RETRIEVAL_MODE=hybrid`. Choosing the mode from the stored content is future work.
