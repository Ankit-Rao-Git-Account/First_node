from __future__ import annotations

from pathlib import Path
from typing import Any

from ..data import DEFAULT_EMBEDDING_MODEL
from ..data.benchmarks import index_benchmarks_to_qdrant


def run_benchmark_indexing(
    sales_directory: str | Path | None = None,
    *,
    embedding_model: str = DEFAULT_EMBEDDING_MODEL,
) -> dict[str, Any]:
    return index_benchmarks_to_qdrant(
        sales_directory=sales_directory,
        model=embedding_model,
    )
