from __future__ import annotations

import json
import os
import re
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from ...core.config import resolve_model_name
from ...data import cache_get, cache_set
from ..prompts.templates import build_requirement_extraction_prompt


def _clean_json_string(content: str) -> str:
    cleaned = content.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        cleaned = cleaned[start : end + 1]
    return cleaned.strip()


def _message_content_to_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
                continue
            if isinstance(item, dict):
                text_value = item.get("text")
                if isinstance(text_value, str):
                    parts.append(text_value)
        return "".join(parts)
    return str(content or "")


def call_openai_json(
    system_prompt: str,
    user_prompt: str,
    *,
    llm_provider: str | None = None,
    llm_model: str | None = None,
    model_task: str | None = None,
    timeout_seconds: int | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    provider = (llm_provider or os.environ.get("LLM_PROVIDER", "openai")).strip().lower()
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    model_name = resolve_model_name(model_task or "extraction", llm_model)

    if provider and provider != "openai":
        return None, "Only OpenAI is supported. Set LLM_PROVIDER=openai or omit it."
    if not api_key:
        return None, "OpenAI is not enabled. Check OPENAI_API_KEY."

    cache_payload = {
        "provider": provider,
        "model": model_name,
        "system_prompt": system_prompt,
        "user_prompt": user_prompt,
        "timeout_seconds": timeout_seconds,
    }
    cached = cache_get("openai_json", cache_payload)
    if isinstance(cached, dict):
        return cached, None

    llm_kwargs: dict[str, Any] = {
        "model": model_name,
        "temperature": 0.5,
        "api_key": api_key,
    }
    if timeout_seconds is not None:
        llm_kwargs["timeout"] = timeout_seconds

    llm = ChatOpenAI(**llm_kwargs).bind(response_format={"type": "json_object"})

    try:
        response = llm.invoke(
            [
                SystemMessage(content=system_prompt),
                HumanMessage(content=user_prompt),
            ]
        )
    except TimeoutError:
        return None, "Timed out calling OpenAI."
    except Exception as exc:
        return None, f"OpenAI request failed: {exc}"

    try:
        content = _message_content_to_text(response.content)
        parsed = json.loads(_clean_json_string(content))
        cache_set("openai_json", cache_payload, parsed)
        return parsed, None
    except json.JSONDecodeError:
        return None, "OpenAI returned content that was not valid JSON."


def call_openai_requirement_extraction(
    document: dict[str, Any],
    llm_provider: str | None = None,
    llm_model: str | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    system_prompt, user_prompt = build_requirement_extraction_prompt(document)
    return call_openai_json(
        system_prompt,
        user_prompt,
        llm_provider=llm_provider,
        llm_model=llm_model,
        model_task="extraction",
    )
