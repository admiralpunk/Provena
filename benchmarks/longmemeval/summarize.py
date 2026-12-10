"""Summarize LongMemEval session-retrieval results written by run.py.

    python benchmarks/longmemeval/summarize.py fulltext=fulltext_all.jsonl semantic=semantic_s100.jsonl hybrid=hybrid_s100.jsonl

Reports each run overall and by question type, with 95% bootstrap intervals. Every run is
also scored on the questions shared by all runs, so methods are compared on the same questions.
"""

import json
import random
import sys
from collections import defaultdict

METRICS = ("recall_any@5", "recall_all@5", "ndcg@5", "recall_any@10", "ndcg@10")


def load(path):
    return {row["question_id"]: row for row in map(json.loads, open(path))}


def mean_ci(values, rounds=2000, seed=7):
    rng = random.Random(seed)
    mean = sum(values) / len(values)
    samples = sorted(sum(rng.choices(values, k=len(values))) / len(values) for _ in range(rounds))
    return mean, samples[int(0.025 * rounds)], samples[int(0.975 * rounds)]


def table(title, runs, ids):
    print(f"\n### {title} (n={len(ids)})\n")
    print("| Method | " + " | ".join(METRICS) + " |")
    print("|---|" + "---|" * len(METRICS))
    for name, rows in runs.items():
        cells = []
        for metric in METRICS:
            mean, low, high = mean_ci([rows[i]["metrics"][metric] for i in ids])
            cells.append(f"{mean:.3f} ({low:.2f}–{high:.2f})")
        print(f"| {name} | " + " | ".join(cells) + " |")


def by_type(runs, ids, metric="recall_any@5"):
    types = defaultdict(list)
    first = next(iter(runs.values()))
    for i in ids:
        types[first[i]["question_type"]].append(i)
    print(f"\n### {metric} by question type\n")
    print("| Question type | n | " + " | ".join(runs) + " |")
    print("|---|---|" + "---|" * len(runs))
    for kind in sorted(types):
        cells = [f"{sum(rows[i]['metrics'][metric] for i in types[kind]) / len(types[kind]):.3f}" for rows in runs.values()]
        print(f"| {kind} | {len(types[kind])} | " + " | ".join(cells) + " |")


def main():
    runs = {name: load(path) for name, path in (arg.split("=", 1) for arg in sys.argv[1:])}
    for name, rows in runs.items():
        table(f"{name}, all questions in its run", {name: rows}, sorted(rows))
        by_type({name: rows}, sorted(rows))
    shared = sorted(set.intersection(*(set(rows) for rows in runs.values())))
    if len(runs) > 1:
        table("All methods on the same questions", runs, shared)
        by_type(runs, shared)
    split = sum(row.get("split_turns", 0) for rows in runs.values() for row in rows.values())
    timing = {name: sorted(row["query_ms"] for row in rows.values()) for name, rows in runs.items()}
    print("\nQuery time per question, median ms: " + ", ".join(f"{n} {t[len(t) // 2]:.0f}" for n, t in timing.items()))
    print(f"Turns split because they exceeded the 64 KiB memory limit (recorded runs only): {split}")


if __name__ == "__main__":
    main()
