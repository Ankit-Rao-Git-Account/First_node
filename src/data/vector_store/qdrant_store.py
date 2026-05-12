from __future__ import annotations

from typing import Any

from ...core.config import QDRANT_COLLECTION_BENCHMARKS, QDRANT_URL

DEFAULT_QDRANT_COLLECTION = QDRANT_COLLECTION_BENCHMARKS


def _qdrant_configured() -> bool:
    return bool(QDRANT_URL.strip())


def qdrant_status() -> dict[str, Any]:
    status = {
        "configured": _qdrant_configured(),
        "url": QDRANT_URL,
        "clientAvailable": False,
        "reachable": False,
        "error": "",
    }

    if not status["configured"]:
        status["error"] = "QDRANT_URL is empty."
        return status

    try:
        from qdrant_client import QdrantClient
    except Exception as exc:
        status["error"] = f"qdrant-client import failed: {exc}"
        return status

    status["clientAvailable"] = True

    try:
        client = QdrantClient(url=QDRANT_URL)
        client.get_collections()
        status["reachable"] = True
    except Exception as exc:
        status["error"] = f"Qdrant connection failed: {exc}"

    return status


def qdrant_collection_status(
    collection_name: str = DEFAULT_QDRANT_COLLECTION,
) -> dict[str, Any]:
    status = {
        "collectionName": collection_name,
        "exists": False,
        "pointsCount": 0,
        "error": "",
    }

    base_status = qdrant_status()
    if not base_status.get("reachable"):
        status["error"] = base_status.get("error", "Qdrant is not reachable.")
        return status

    try:
        from qdrant_client import QdrantClient

        client = QdrantClient(url=QDRANT_URL)
        collection_names = {item.name for item in client.get_collections().collections}
        if collection_name not in collection_names:
            return status

        info = client.get_collection(collection_name)
        status["exists"] = True
        status["pointsCount"] = int(getattr(info, "points_count", 0) or 0)
        return status
    except Exception as exc:
        status["error"] = f"Qdrant collection inspection failed: {exc}"
        return status


def upsert_records_to_qdrant(
    records: list[dict[str, Any]],
    *,
    collection_name: str = DEFAULT_QDRANT_COLLECTION,
    vector_key: str = "embeddingVector",
) -> bool:
    return upsert_records_to_qdrant_with_status(
        records,
        collection_name=collection_name,
        vector_key=vector_key,
    )["ok"]


def upsert_records_to_qdrant_with_status(
    records: list[dict[str, Any]],
    *,
    collection_name: str = DEFAULT_QDRANT_COLLECTION,
    vector_key: str = "embeddingVector",
) -> dict[str, Any]:
    result = {
        "ok": False,
        "indexedCount": 0,
        "error": "",
        "collectionName": collection_name,
    }

    if not records or not _qdrant_configured():
        result["error"] = "Qdrant is not configured or there are no records to index."
        return result

    try:
        from qdrant_client import QdrantClient
        from qdrant_client.http.models import Distance, PointStruct, VectorParams
    except Exception as exc:
        result["error"] = f"qdrant-client import failed: {exc}"
        return result

    try:
        client = QdrantClient(url=QDRANT_URL)
        sample_vector = next(
            (record.get(vector_key) for record in records if isinstance(record.get(vector_key), list) and record.get(vector_key)),
            None,
        )
        if not isinstance(sample_vector, list) or not sample_vector:
            result["error"] = "No valid embedding vectors were found on the records."
            return result

        collection_names = {item.name for item in client.get_collections().collections}
        if collection_name not in collection_names:
            client.create_collection(
                collection_name=collection_name,
                vectors_config=VectorParams(size=len(sample_vector), distance=Distance.COSINE),
            )

        points: list[PointStruct] = []
        for index, record in enumerate(records):
            vector = record.get(vector_key)
            if not isinstance(vector, list) or not vector:
                continue
            payload = {key: value for key, value in record.items() if key != vector_key}
            point_id = int(record.get("qdrantId") or index + 1)
            points.append(PointStruct(id=point_id, vector=vector, payload=payload))

        if not points:
            result["error"] = "No valid Qdrant points were generated from the benchmark records."
            return result

        client.upsert(collection_name=collection_name, points=points)
        result["ok"] = True
        result["indexedCount"] = len(points)
        return result
    except Exception as exc:
        result["error"] = f"Qdrant upsert failed: {exc}"
        return result


def search_qdrant(
    query_vector: list[float],
    *,
    limit: int,
    collection_name: str = DEFAULT_QDRANT_COLLECTION,
) -> list[dict[str, Any]]:
    if not query_vector or not _qdrant_configured():
        return []

    try:
        from qdrant_client import QdrantClient
    except Exception:
        return []

    try:
        client = QdrantClient(url=QDRANT_URL)
        results = client.search(
            collection_name=collection_name,
            query_vector=query_vector,
            limit=limit,
            with_payload=True,
        )
        ranked: list[dict[str, Any]] = []
        for item in results:
            payload = dict(item.payload or {})
            payload["semanticSimilarity"] = round(float(item.score), 4)
            ranked.append(payload)
        return ranked
    except Exception:
        return []
