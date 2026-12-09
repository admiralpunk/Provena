"""A deterministic stand-in for an embedding model, so load tests measure the database.

Text is hashed into a seeded random unit vector. Identical text gives an identical
vector; the vectors carry no meaning, so this is for latency only, never for quality.
"""

import hashlib

import numpy as np

DIMENSIONS = 384
MODEL = f"load:hash-{DIMENSIONS}"


def vector_for(text: str, dims: int = DIMENSIONS) -> list[float]:
    seed = int.from_bytes(hashlib.sha256(text.encode()).digest()[:8], "little")
    values = np.random.default_rng(seed).standard_normal(dims)
    return (values / np.linalg.norm(values)).tolist()


class HashEmbedder:
    extraction_model = "none"
    embedding_model = MODEL

    def extract(self, text: str, source_kind: str) -> list:
        return []

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [vector_for(text) for text in texts]
