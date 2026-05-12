# Requirement Studio Architecture

This codebase is being aligned to a production-oriented architecture with clear
domain boundaries while preserving the current FastAPI + Celery + LangGraph flow.

## Current Package Map

- `src/ingestion/`
  - File parsers, preprocessing helpers, and input validators.
- `src/api/`
  - API gateway layer and route handlers.
- `src/worker/`
  - LangGraph orchestration, state handling, and background task execution.
- `src/extraction/`
  - Requirement extraction, classification, prompt construction, and user-story construction.
- `src/estimation/`
  - Estimators, analyzers, dependency graph logic, simulators, models, and estimation utilities.
- `src/generation/`
  - Generators, exporters, and document-generation services.
- `src/data/`
  - Benchmark loading, embeddings, Redis-backed caching, vector-style retrieval, Qdrant integration, and persistence utilities.
- `src/nlp/`
  - NLP enrichment, signal extraction, and prompt context helpers.
- `src/workflows/`
  - Workflow-facing entrypoints for analysis execution.
- `src/core/`
  - Persistence, storage, schemas, and shared application infrastructure.

## Entry Points

- `src/main.py`
  - Thin CLI entrypoint only.
- `src/workflows/analysis_flow.py`
  - Analysis workflow execution and output writing.
- `src/workflows/requirement_pipeline.py`
  - LangGraph pipeline entrypoint wrapper.
- `src/workflows/benchmark_indexing.py`
  - Dedicated benchmark-to-Qdrant indexing workflow.

## Useful Commands

- `python src/main.py <input-file> [markdown|json]`
  - Run analysis and write outputs.
- `python src/main.py index-benchmarks [sales_benchmarks_dir]`
  - Normalize benchmark proposals, generate embeddings, and index them into Qdrant when available.

## Benchmark Ops

- `GET /api/benchmarks/status`
  - Inspect benchmark record counts, Qdrant reachability, and collection status.
- `POST /api/benchmarks/index`
  - Trigger benchmark normalization and Qdrant indexing from the API.

## Planned Next Steps

1. Promote feature-level estimation into first-class review/export UI output.
2. Introduce benchmark retrieval/vector-backed estimation services with stronger
   structure under `src/data/`.
3. Continue separating worker-only orchestration code from reusable domain services.
4. Promote Redis caching deeper into repeated proposal-writer and estimation-heavy paths.
5. Continue replacing local vector-style ranking with persistent Qdrant-backed search where appropriate.
