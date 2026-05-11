from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from langgraph.graph import END, StateGraph

from .nodes import (
    apply_requirements_review_node,
    apply_tech_stack_review_node,
    architect_node,
    discovery_node,
    estimation_node,
    extraction_node,
    merge_discovery_answers_node,
    parse_document_node,
    triage_node,
)
from .state import RequirementStudioState

logger = logging.getLogger(__name__)

_NODE_ORDER = {
    "parse_document": 1,
    "triage": 2,
    "discovery": 3,
    "merge_discovery_answers": 4,
    "extraction": 5,
    "apply_requirements_review": 6,
    "apply_tech_stack_review": 7,
    "architect": 8,
    "estimation": 9,
}


_TRACE_ALWAYS_KEYS = {
    "workflow_status",
    "next_action",
    "review_type",
    "routing_reason",
    "triage_track",
}


def _should_trace(state: RequirementStudioState) -> bool:
    if bool(state.get("debug_trace")):
        return True
    env = (os.environ.get("REQUIREMENT_STUDIO_DEBUG_TRACE") or "").strip().lower()
    return env in {"1", "true", "yes", "on"}


def _trace_output_root() -> Path:
    # In docker-compose we mount ./output -> /app/output.
    # Keep this deterministic so devs can find artifacts on the host.
    root = (os.environ.get("REQUIREMENT_STUDIO_TRACE_DIR") or "/app/output/debug_traces").strip() or "/app/output/debug_traces"
    return Path(root)


def _truncate_deep(value: object, *, max_str: int = 20000, max_list: int = 200, max_depth: int = 6, _depth: int = 0) -> object:
    """
    Produce a JSON-serializable, size-limited view of a nested structure.
    This is "detailed" enough to debug while preventing huge logs/files.
    """
    if _depth >= max_depth:
        return {"_truncated": True, "type": type(value).__name__}

    if value is None or isinstance(value, (int, float, bool)):
        return value

    if isinstance(value, str):
        if len(value) <= max_str:
            return value
        return {"type": "str", "len": len(value), "preview": value[:max_str] + "..."}

    if isinstance(value, dict):
        out: dict[str, object] = {}
        for k, v in list(value.items())[:500]:
            out[str(k)] = _truncate_deep(v, max_str=max_str, max_list=max_list, max_depth=max_depth, _depth=_depth + 1)
        if len(value) > 500:
            out["_keys_truncated"] = True
        return out

    if isinstance(value, list):
        items = value[:max_list]
        out_list = [_truncate_deep(v, max_str=max_str, max_list=max_list, max_depth=max_depth, _depth=_depth + 1) for v in items]
        if len(value) > max_list:
            return {"type": "list", "len": len(value), "items": out_list, "_items_truncated": True}
        return out_list

    # Fallback for Pydantic models / datetimes / other objects.
    return {"type": type(value).__name__, "repr": repr(value)[:800]}


def _write_trace_artifact(*, node_name: str, state: RequirementStudioState, out: RequirementStudioState) -> None:
    try:
        project_id = str(state.get("project_id") or "unknown")
        job_id = str(state.get("job_id") or "unknown")
        node_idx = _NODE_ORDER.get(node_name, 99)

        root = _trace_output_root() / project_id / job_id
        root.mkdir(parents=True, exist_ok=True)

        # Write a detailed (but bounded) dump of the node output.
        filename = f"{node_idx:02d}_{node_name}.json"
        payload = {
            "node": node_name,
            "project_id": state.get("project_id"),
            "job_id": state.get("job_id"),
            "timestamp_unix": int(time.time()),
            "output": _truncate_deep(out or {}),
        }
        (root / filename).write_text(json.dumps(payload, ensure_ascii=True, indent=2, default=str), encoding="utf-8")

        # Keep/update an index file for quick browsing.
        index_path = root / "index.json"
        index: dict[str, object] = {}
        if index_path.exists():
            try:
                index = json.loads(index_path.read_text(encoding="utf-8"))
            except Exception:
                index = {}
        index.setdefault("project_id", state.get("project_id"))
        index.setdefault("job_id", state.get("job_id"))
        nodes = index.setdefault("nodes", [])
        if isinstance(nodes, list):
            nodes.append({"node": node_name, "file": filename, "ts": payload["timestamp_unix"]})
        index_path.write_text(json.dumps(index, ensure_ascii=True, indent=2, default=str), encoding="utf-8")
    except Exception:
        # Trace artifacts are best-effort. Never fail the job because the debug writer failed.
        logger.debug("Failed to write trace artifact for node=%s", node_name, exc_info=True)


def _preview_value(key: str, value: object) -> object:
    # Keep logs readable and avoid dumping large blobs.
    if value is None:
        return None

    if isinstance(value, str):
        text = value.replace("\r", "\n")
        if len(text) > 800:
            return {"type": "str", "len": len(text), "preview": text[:800] + "…"}
        return text

    if isinstance(value, (int, float, bool)):
        return value

    if isinstance(value, dict):
        keys = list(value.keys())
        return {"type": "dict", "keys": keys[:40], "key_count": len(keys)}

    if isinstance(value, list):
        return {"type": "list", "len": len(value)}

    # Fallback for anything else (pydantic models, datetimes, etc.)
    return {"type": type(value).__name__, "repr": repr(value)[:400]}


def _summarize_state(update: RequirementStudioState) -> dict[str, object]:
    summary: dict[str, object] = {}

    for key, value in (update or {}).items():
        if key in {"raw_document"} and isinstance(value, dict):
            raw = str(value.get("raw") or "")
            summary[key] = {
                "type": "raw_document",
                "title": str(value.get("title") or ""),
                "raw_len": len(raw),
                "raw_preview": (raw[:500] + "…") if len(raw) > 500 else raw,
            }
            continue
        if key in {"combined_text"}:
            text = str(value or "")
            summary[key] = {"type": "combined_text", "len": len(text), "preview": (text[:500] + "…") if len(text) > 500 else text}
            continue
        if key in {"requirements", "user_stories", "approved_requirements", "approved_user_stories", "discovery_questions"} and isinstance(value, list):
            summary[key] = {"type": "list", "len": len(value)}
            continue
        if key in {"analysis"} and isinstance(value, dict):
            summary[key] = {"type": "analysis", "keys": list(value.keys())[:50]}
            continue

        if key in _TRACE_ALWAYS_KEYS:
            summary[key] = _preview_value(key, value)

    # Also include a compact list of keys present (helps spot missing fields fast).
    summary["_keys"] = sorted(list((update or {}).keys()))[:80]
    if len((update or {}).keys()) > 80:
        summary["_keys_truncated"] = True
    return summary


def _wrap_node(node_name: str, fn):
    def _wrapped(state: RequirementStudioState):
        trace = _should_trace(state)
        start = time.time()
        if trace:
            logger.info("[trace] node=%s start keys=%s", node_name, sorted(list(state.keys()))[:50])
        try:
            out = fn(state)
        except Exception:
            if trace:
                logger.exception("[trace] node=%s error", node_name)
            raise
        finally:
            duration_ms = int((time.time() - start) * 1000)

        if trace:
            summary = _summarize_state(out or {})
            # Emit summary + a compact JSON line for quick scanning.
            logger.info("[trace] node=%s done duration_ms=%s summary=%s", node_name, duration_ms, json.dumps(summary, default=str)[:8000])
            _write_trace_artifact(node_name=node_name, state=state, out=out or {})
        return out

    return _wrapped


def _route_entry(state: RequirementStudioState) -> str:
    review_type = state.get("review_type")
    if review_type == "discovery":
        return "merge_discovery_answers"
    if review_type == "requirements":
        return "apply_requirements_review"
    if review_type == "tech_stack":
        return "apply_tech_stack_review"
    return "parse_document"


def _route_after_triage(state: RequirementStudioState) -> str:
    if state.get("contradictions") and not state.get("question_answers"):
        return "discovery"
    if int((state.get("triage") or {}).get("llmClarityScore", 0) or 0) < 7 and not state.get("question_answers"):
        return "discovery"
    if state.get("triage_track") and state.get("triage_track") != "QUICK TRACK" and not state.get("question_answers"):
        return "discovery"
    return "extraction"


def _route_after_extraction(_: RequirementStudioState) -> str:
    return "requirements_review"


def build_graph():
    graph = StateGraph(RequirementStudioState)
    graph.add_node("entry", lambda state: state)
    graph.add_node("parse_document", _wrap_node("parse_document", parse_document_node))
    graph.add_node("triage", _wrap_node("triage", triage_node))
    graph.add_node("discovery", _wrap_node("discovery", discovery_node))
    graph.add_node("merge_discovery_answers", _wrap_node("merge_discovery_answers", merge_discovery_answers_node))
    graph.add_node("extraction", _wrap_node("extraction", extraction_node))
    graph.add_node("apply_requirements_review", _wrap_node("apply_requirements_review", apply_requirements_review_node))
    graph.add_node("apply_tech_stack_review", _wrap_node("apply_tech_stack_review", apply_tech_stack_review_node))
    graph.add_node("architect", _wrap_node("architect", architect_node))
    graph.add_node("estimation", _wrap_node("estimation", estimation_node))

    graph.set_entry_point("entry")
    graph.add_conditional_edges(
        "entry",
        _route_entry,
        {
            "parse_document": "parse_document",
            "merge_discovery_answers": "merge_discovery_answers",
            "apply_requirements_review": "apply_requirements_review",
            "apply_tech_stack_review": "apply_tech_stack_review",
        },
    )
    graph.add_edge("parse_document", "triage")
    graph.add_conditional_edges("triage", _route_after_triage, {"discovery": "discovery", "extraction": "extraction"})
    graph.add_edge("discovery", END)
    graph.add_conditional_edges(
        "extraction",
        _route_after_extraction,
        {"requirements_review": END},
    )
    graph.add_edge("merge_discovery_answers", "extraction")
    graph.add_conditional_edges(
        "apply_requirements_review",
        lambda state: END if state.get("next_action") == "awaiting_review" else "architect",
        {END: END, "architect": "architect"},
    )
    graph.add_edge("apply_tech_stack_review", "architect")
    graph.add_edge("architect", "estimation")
    graph.add_edge("estimation", END)
    return graph.compile()


def run_graph(state: RequirementStudioState) -> RequirementStudioState:
    graph = build_graph()
    return graph.invoke(state)
