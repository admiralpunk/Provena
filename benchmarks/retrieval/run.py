"""Run the retrieval-quality eval against a migrated, disposable PostgreSQL database.

    python benchmarks/retrieval/run.py --config fulltext --config semantic:fastembed:BAAI/bge-small-en-v1.5 \
        --json benchmarks/retrieval/results.json --markdown benchmarks/retrieval/RESULTS.md

Each --config is MODE or MODE:EMBEDDER, where MODE is auto, fulltext, semantic or hybrid
and EMBEDDER is fastembed:<model> or ollama:<model>. --gate METRIC=VALUE fails the run
when the first config's test split falls below VALUE (used by CI).
"""

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from harness import Config, run  # noqa: E402

METRICS = ["recall@5", "mrr@10", "ndcg@5", "hit@1", "precision@5"]


def parse(spec: str) -> Config:
    mode, _, embedder = spec.partition(":")
    return Config(name=spec, mode=mode, embedder=embedder or None)


def table(results: list[dict]) -> str:
    lines = ["| Config | Split | n | " + " | ".join(METRICS) + " | p50 ms | p95 ms |", "|---" * (len(METRICS) + 5) + "|"]
    for result in results:
        for split in ("test", "dev", "test:lexical", "test:paraphrase"):
            row = result["summary"].get(split)
            if row:
                latency = result["latency_ms"]
                lines.append(f"| {result['config']['name']} | {split} | {row['n']} | " + " | ".join(f"{row[m]:.3f}" for m in METRICS) + f" | {latency['p50']} | {latency['p95']} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--database-url", default=os.getenv("TEST_DATABASE_URL"), required=not os.getenv("TEST_DATABASE_URL"))
    parser.add_argument("--config", action="append", required=True)
    parser.add_argument("--json", type=Path)
    parser.add_argument("--markdown", type=Path)
    parser.add_argument("--gate", action="append", default=[], help="METRIC=MIN on the first config's test split")
    args = parser.parse_args()
    results = [run(args.database_url, parse(spec)) for spec in args.config]
    summary = table(results)
    print(summary)
    if args.json:
        args.json.write_text(json.dumps(results, indent=2) + "\n")
    if args.markdown:
        args.markdown.write_text(summary)
    failed = False
    for gate in args.gate:
        metric, _, minimum = gate.partition("=")
        observed = results[0]["summary"]["test"][metric]
        ok = observed >= float(minimum)
        print(f"gate {metric} >= {minimum}: observed {observed:.4f} {'PASS' if ok else 'FAIL'}")
        failed |= not ok
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
