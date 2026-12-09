"""Sequential recall latency against a running server: one client, no concurrency.

    python benchmarks/load/latency.py --url http://127.0.0.1:8123 --load load.json --requests 300
"""

import argparse
import json
import random
import statistics
import time
from pathlib import Path

import httpx

WORDS = "deploy staging database cache queue worker billing invoice login token schema migration index replica backup metrics alert latency budget release branch review test coverage lint docker cluster region bucket topic schedule owner team policy secret rotate".split()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--load", type=Path, required=True, help="JSON written by seed.py")
    parser.add_argument("--requests", type=int, default=300)
    parser.add_argument("--warmup", type=int, default=20)
    args = parser.parse_args()
    load = json.loads(args.load.read_text())
    rng = random.Random(11)
    timings = []
    with httpx.Client(base_url=args.url, headers={"X-API-Key": load["api_key"]}, timeout=60) as client:
        for i in range(args.warmup + args.requests):
            q = f"how do we handle {rng.choice(WORDS)} {rng.choice(WORDS)} for the {rng.choice(WORDS)}"
            started = time.perf_counter()
            response = client.get("/claims", params={"scope_id": load["scope_id"], "q": q, "limit": 5})
            elapsed = (time.perf_counter() - started) * 1000
            response.raise_for_status()
            body = response.json()
            assert len(body["claims"]) == 5, body
            if i >= args.warmup:
                timings.append(elapsed)
    timings.sort()
    pct = lambda p: timings[min(len(timings) - 1, int(p * len(timings)))]  # noqa: E731
    print(json.dumps({"requests": len(timings), "median_ms": round(statistics.median(timings), 1), "p95_ms": round(pct(0.95), 1), "p99_ms": round(pct(0.99), 1)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
