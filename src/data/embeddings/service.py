from __future__ import annotations

import hashlib
import math
import os
import re
from collections import Counter
from typing import Iterable

from langchain_openai import OpenAIEmbeddings

from ..cache import cache_get, cache_set

STOPWORDS = {
    "a", "an", "and", "as", "at", "be", "by", "for", "from", "in", "into", "is", "it", "of", "on", "or", "that", "the", "to", "with",
}

DEFAULT_EMBEDDING_MODEL = "text-embedding-3-small"
DEFAULT_HASH_DIMENSIONS = 192


def tokenize_for_embedding(text: str) -> list[str]:
    return [
        token
        for token in re.findall(r"[a-z0-9][a-z0-9+.#/_-]*", text.lower())
        if token not in STOPWORDS and len(token) > 1
    ]


def _normalize_vector(values: list[float]) -> list[float]:
    magnitude = math.sqrt(sum(value * value for value in values))
    if magnitude <= 0:
        return values
    return [value / magnitude for value in values]


def hashed_text_embedding(text: str, *, dimensions: int = DEFAULT_HASH_DIMENSIONS) -> list[float]:
    tokens = tokenize_for_embedding(text)
    if not tokens:
        return [0.0] * dimensions

    vector = [0.0] * dimensions
    token_counts = Counter(tokens)
    total = max(1, sum(token_counts.values()))

    for token, count in token_counts.items():
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        index = int.from_bytes(digest[:4], "big") % dimensions
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        weight = 1.0 + math.log1p(count / total)
        vector[index] += sign * weight

    return _normalize_vector(vector)


def cosine_similarity(left: Iterable[float], right: Iterable[float]) -> float:
    left_values = list(left)
    right_values = list(right)
    if not left_values or not right_values or len(left_values) != len(right_values):
        return 0.0

    numerator = sum(a * b for a, b in zip(left_values, right_values))
    left_magnitude = math.sqrt(sum(a * a for a in left_values))
    right_magnitude = math.sqrt(sum(b * b for b in right_values))
    if left_magnitude <= 0 or right_magnitude <= 0:
        return 0.0
    return numerator / (left_magnitude * right_magnitude)


def embed_texts(
    texts: list[str],
    *,
    model: str = DEFAULT_EMBEDDING_MODEL,
    prefer_openai: bool = True,
) -> list[list[float]]:
    if not texts:
        return []

    cache_payload = {
        "texts": texts,
        "model": model,
        "prefer_openai": prefer_openai,
    }
    cached = cache_get("embeddings", cache_payload)
    if isinstance(cached, list) and cached:
        return [[float(value) for value in vector] for vector in cached]

    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if prefer_openai and api_key:
        try:
            embedder = OpenAIEmbeddings(model=model, api_key=api_key)
            vectors = embedder.embed_documents(texts)
            normalized = [_normalize_vector([float(value) for value in vector]) for vector in vectors]
            cache_set("embeddings", cache_payload, normalized)
            return normalized
        except Exception:
            pass

    fallback_vectors = [hashed_text_embedding(text) for text in texts]
    cache_set("embeddings", cache_payload, fallback_vectors)
    return fallback_vectors
