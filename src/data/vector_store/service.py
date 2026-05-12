from __future__ import annotations

from typing import Any

from ..embeddings import DEFAULT_EMBEDDING_MODEL, cosine_similarity, embed_texts
from .qdrant_store import search_qdrant, upsert_records_to_qdrant


def rank_records_by_semantic_similarity(
    query_text: str,
    records: list[dict[str, Any]],
    *,
    text_key: str = "embeddingText",
    vector_key: str = "embeddingVector",
    model: str = DEFAULT_EMBEDDING_MODEL,
) -> list[dict[str, Any]]:
    if not query_text or not records:
        return []

    query_vector = embed_texts([query_text], model=model)[0]
    prepared_records: list[dict[str, Any]] = []
    for record in records:
        record_text = str(record.get(text_key, "")).strip()
        if not record_text:
            continue
        record_vector = record.get(vector_key)
        if not isinstance(record_vector, list) or not record_vector:
            record_vector = embed_texts([record_text], model=model)[0]
        prepared_records.append(
            {
                **record,
                vector_key: record_vector,
            }
        )

    qdrant_ranked = search_qdrant(query_vector, limit=len(prepared_records))
    if qdrant_ranked:
        for item in qdrant_ranked:
            item["retrievalSource"] = "qdrant"
        return qdrant_ranked

    upsert_records_to_qdrant(prepared_records, vector_key=vector_key)
    ranked: list[dict[str, Any]] = []

    for record in prepared_records:
        record_vector = record.get(vector_key)
        similarity = cosine_similarity(query_vector, record_vector)
        ranked.append(
            {
                **record,
                "semanticSimilarity": round(float(similarity), 4),
                "retrievalSource": "local_fallback",
            }
        )

    ranked.sort(key=lambda item: item.get("semanticSimilarity", 0.0), reverse=True)
    return ranked
