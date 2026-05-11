from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def _split_stack(value: str) -> list[str]:
    text = str(value or "").strip()
    if not text:
        return []
    parts: list[str] = []
    for chunk in text.replace("|", ",").replace("/", ",").split(","):
        cleaned = chunk.strip()
        if cleaned:
            parts.append(cleaned)
    # de-dupe while preserving order
    seen: set[str] = set()
    unique: list[str] = []
    for item in parts:
        key = item.lower()
        if key not in seen:
            unique.append(item)
            seen.add(key)
    return unique


def _pick_default_frontend(frontend: str) -> list[str]:
    lower = frontend.lower()
    if "react" in lower:
        return ["React 18", "Redux Toolkit", "Material-UI"]
    if "vue" in lower:
        return ["Vue.js", "Pinia", "Vuetify"]
    if "angular" in lower:
        return ["Angular", "RxJS", "Angular Material"]
    if "svelte" in lower:
        return ["SvelteKit", "Svelte Stores", "Tailwind CSS"]
    return [frontend] if frontend else []


def _pick_default_backend(backend: str) -> list[str]:
    lower = backend.lower()
    if "nest" in lower:
        return ["Node.js", "NestJS", "Prisma"]
    if "fastapi" in lower:
        return ["Python", "FastAPI", "SQLAlchemy"]
    if "django" in lower:
        return ["Python", "Django", "Django ORM"]
    if "spring" in lower:
        return ["Java", "Spring Boot"]
    return [backend] if backend else []


def _pick_default_database(database: str) -> list[str]:
    lower = database.lower()
    items: list[str] = []
    if "postgres" in lower:
        items.append("PostgreSQL 15")
    elif database:
        items.append(database)
    if "redis" in lower:
        items.append("Redis 7")
    return items


def _pick_default_infra(infrastructure: str) -> list[str]:
    lower = infrastructure.lower()
    if "aws" in lower:
        return ["AWS", "ECS Fargate", "RDS", "S3"]
    if "azure" in lower:
        return ["Azure", "App Service", "Azure Database", "Blob Storage"]
    if "gcp" in lower or "google" in lower:
        return ["GCP", "Cloud Run", "Cloud SQL", "Cloud Storage"]
    if "kubernetes" in lower:
        return ["Kubernetes", "Docker", "Ingress", "Managed Database"]
    if "docker" in lower:
        return ["Docker", "Managed Database", "Object Storage"]
    return [infrastructure] if infrastructure else []


def _infer_integrations(input_collection: dict[str, Any], requirements: list[dict[str, Any]]) -> int:
    technical = input_collection.get("technicalContext", {}) or {}
    integration_lines = technical.get("integration_requirements", []) or []
    integrations = [str(item).strip() for item in integration_lines if str(item).strip()]
    if integrations:
        return min(20, len(integrations))

    count = 0
    for req in requirements:
        text = str(req.get("statement", "")).lower()
        if any(token in text for token in ("integration", "api", "webhook", "third-party", "sync")):
            count += 1
    return min(20, max(0, count))


def _infer_security_controls(input_collection: dict[str, Any]) -> dict[str, Any]:
    technical = input_collection.get("technicalContext", {}) or {}
    compliance = [str(item).strip() for item in technical.get("compliance_requirements", []) or [] if str(item).strip()]
    security_lines = " ".join(str(item).lower() for item in (technical.get("security_requirements", []) or []))
    authentication = "JWT + MFA"
    if "sso" in security_lines and "mfa" in security_lines:
        authentication = "SSO + JWT + MFA"
    elif "sso" in security_lines:
        authentication = "SSO + JWT"
    authorization = "RBAC"
    encryption = "TLS 1.3 + AES-256"
    return {
        "authentication": authentication,
        "authorization": authorization,
        "encryption": encryption,
        "compliance": compliance,
    }


def _infer_performance_targets(input_collection: dict[str, Any]) -> dict[str, Any]:
    technical = input_collection.get("technicalContext", {}) or {}
    perf_text = " ".join(str(item).lower() for item in (technical.get("performance_requirements", []) or []))
    api_p95 = "200ms"
    page_p95 = "2s"
    db_p95 = "50ms"
    if any(token in perf_text for token in ("real-time", "websocket", "high performance", "low latency")):
        api_p95 = "150ms"
        page_p95 = "1.8s"
        db_p95 = "40ms"
    return {
        "api_response_p95": api_p95,
        "page_load_p95": page_p95,
        "database_query_p95": db_p95,
    }


def _infer_scalability_targets(input_collection: dict[str, Any], triage: dict[str, Any]) -> dict[str, Any]:
    total = int((triage.get("complexity_score", {}) or {}).get("total") or 0)
    max_users = 1000
    rps = 200
    if total >= 60:
        max_users = 10000
        rps = 1000
    elif total >= 40:
        max_users = 5000
        rps = 500
    return {
        "max_concurrent_users": max_users,
        "max_requests_per_second": rps,
        "auto_scaling_configured": True,
    }


def _architecture_style(recommended_tech_stack: dict[str, Any], triage: dict[str, Any], integration_count: int) -> str:
    total = int((triage.get("complexity_score", {}) or {}).get("total") or 0)
    backend = str(recommended_tech_stack.get("backend", "")).strip()
    if total >= 65 or integration_count >= 6:
        return "Microservices with API Gateway"
    if backend:
        return "Modular monolith with API Gateway"
    return "Monolith with REST API"


def _deployment_summary(recommended_tech_stack: dict[str, Any]) -> str:
    infra = str(recommended_tech_stack.get("infrastructure", "")).strip().lower()
    if "aws" in infra:
        return "AWS ECS Fargate"
    if "azure" in infra:
        return "Azure container platform"
    if "gcp" in infra or "google" in infra:
        return "GCP container platform"
    if "kubernetes" in infra:
        return "Kubernetes"
    if "docker" in infra:
        return "Docker"
    return str(recommended_tech_stack.get("infrastructure", "")).strip() or "Cloud container platform"


def _database_summary(recommended_tech_stack: dict[str, Any]) -> str:
    database = str(recommended_tech_stack.get("database", "")).strip()
    if not database:
        return "PostgreSQL + Redis"
    if "redis" in database.lower():
        return database
    return f"{database} + Redis"


def _frontend_summary(recommended_tech_stack: dict[str, Any], input_collection: dict[str, Any]) -> str:
    frontend = str(recommended_tech_stack.get("frontend", "")).strip()
    target_users = (input_collection.get("businessContext", {}) or {}).get("target_users_or_audience", []) or []
    has_mobile_signal = any("mobile" in str(u).lower() for u in target_users)
    if not frontend:
        frontend = "React SPA"
    if has_mobile_signal:
        return f"{frontend} + Mobile (React Native)"
    return frontend


def build_architecture_document(
    *,
    project_id: str,
    recommended_tech_stack: dict[str, Any],
    requirements: list[dict[str, Any]],
    input_collection: dict[str, Any],
    triage: dict[str, Any],
) -> dict[str, Any]:
    integration_count = _infer_integrations(input_collection, requirements)
    style = _architecture_style(recommended_tech_stack, triage, integration_count)
    deployment = _deployment_summary(recommended_tech_stack)
    database = _database_summary(recommended_tech_stack)
    frontend_summary = _frontend_summary(recommended_tech_stack, input_collection)

    frontend = str(recommended_tech_stack.get("frontend", "")).strip()
    backend = str(recommended_tech_stack.get("backend", "")).strip()
    db = str(recommended_tech_stack.get("database", "")).strip()
    infra = str(recommended_tech_stack.get("infrastructure", "")).strip()

    tech_stack = {
        "frontend": _pick_default_frontend(frontend),
        "backend": _pick_default_backend(backend),
        "database": _pick_default_database(db),
        "infrastructure": _pick_default_infra(infra),
    }
    if not tech_stack["database"]:
        tech_stack["database"] = ["PostgreSQL 15", "Redis 7"]

    # Components are coarse counts derived from scope/integrations.
    services = max(4, min(12, len({str(r.get("module", "")).strip() for r in requirements if str(r.get("module", "")).strip()}) or 6))
    databases = 2 if any("redis" in item.lower() for item in tech_stack["database"]) else 1
    queues = 3 if integration_count >= 6 else 2 if integration_count >= 3 else 1

    now = datetime.now(timezone.utc).date().isoformat()
    adrs_created = max(5, min(12, 5 + (integration_count // 2)))

    return {
        "project_id": project_id,
        "architecture_date": now,
        "architecture_summary": {
            "style": style,
            "deployment": deployment,
            "database": database,
            "frontend": frontend_summary,
            "integrations": integration_count,
            "adrs_created": adrs_created,
        },
        "components": {
            "services": services,
            "databases": databases,
            "message_queues": queues,
            "external_apis": integration_count,
        },
        "technology_stack": tech_stack,
        "scalability_targets": _infer_scalability_targets(input_collection, triage),
        "security_controls": _infer_security_controls(input_collection),
        "performance_targets": _infer_performance_targets(input_collection),
        "ready_for_estimation": True,
    }

