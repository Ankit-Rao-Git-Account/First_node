from __future__ import annotations

from fastapi import APIRouter

from ...data import benchmark_index_status, index_benchmarks_to_qdrant


router = APIRouter(prefix="/api/benchmarks", tags=["benchmarks"])


@router.get("/status")
def benchmark_status_endpoint() -> dict:
    return benchmark_index_status()


@router.post("/index")
def benchmark_index_endpoint() -> dict:
    return index_benchmarks_to_qdrant()
