from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from ..core.bootstrap import init_database
from ..core.config import load_dotenv
from .routes.benchmarks import router as benchmarks_router
from .routes.jobs import router as jobs_router
from .routes.projects import router as projects_router


load_dotenv()
init_database()

app = FastAPI(
    title="Requirement Studio Core API",
    description="Core API for project uploads, async analysis, and results retrieval.",
    version="2.0.0",
)

STATIC_DIR = Path(__file__).resolve().parents[1] / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", response_class=FileResponse)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "unified.html")


@app.get("/estimation", response_class=FileResponse)
def estimation() -> FileResponse:
    return FileResponse(STATIC_DIR / "estimation.html")


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}


app.include_router(projects_router)
app.include_router(jobs_router)
app.include_router(benchmarks_router)
