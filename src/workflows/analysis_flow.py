from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ..data import build_historical_estimate_guidance
from ..estimation import (
    attach_feature_estimates,
    build_resource_plan,
    build_scope_summary,
    calibrate_feature_estimates,
    calibrate_module_estimates,
    confidence_score,
    estimate_by_module,
    estimate_requirements,
    identify_risks,
    merge_llm_risks,
    simulate_timeline,
)
from ..extraction import build_user_stories, extract_requirements_with_openai
from ..generation import render_markdown
from ..ingestion import read_supported_file
from ..nlp import enrich_document_with_nlp


def ingest_input(file_path: str) -> dict[str, Any]:
    return enrich_document_with_nlp(read_supported_file(file_path))


def analyze(file_path: str, llm_provider: str | None = None, llm_model: str | None = None) -> dict[str, Any]:
    input_document = ingest_input(file_path)
    return analyze_document(input_document, llm_provider=llm_provider, llm_model=llm_model)


def analyze_document(
    input_document: dict[str, Any],
    llm_provider: str | None = None,
    llm_model: str | None = None,
) -> dict[str, Any]:
    requirements, llm_metadata = extract_requirements_with_openai(
        input_document,
        llm_provider=llm_provider,
        llm_model=llm_model,
    )
    requirements = estimate_requirements(requirements, llm_metadata.get("nlpSummary", input_document.get("nlp", {})))
    user_stories = build_user_stories(requirements)
    base_module_estimates = attach_feature_estimates(estimate_by_module(requirements), requirements)
    historical_guidance = build_historical_estimate_guidance(
        requirements,
        base_module_estimates,
        llm_metadata.get("nlpSummary", input_document.get("nlp", {})),
    )
    module_estimates, calibration = calibrate_module_estimates(
        [dict(item) for item in base_module_estimates],
        requirements,
        llm_metadata.get("nlpSummary", input_document.get("nlp", {})),
        historical_guidance,
    )
    module_estimates = calibrate_feature_estimates(base_module_estimates, module_estimates, historical_guidance)
    timeline = simulate_timeline([dict(item) for item in module_estimates])
    resource_plan = build_resource_plan(module_estimates)
    risks = merge_llm_risks(identify_risks(requirements, module_estimates), llm_metadata)
    score = confidence_score(requirements, risks)

    llm_confidence = llm_metadata.get("confidenceScore")
    if isinstance(llm_confidence, int):
        score = max(0, min(100, llm_confidence))

    analysis = {
        "input": input_document,
        "requirements": requirements,
        "userStories": user_stories,
        "moduleEstimates": module_estimates,
        "baseModuleEstimates": base_module_estimates,
        "estimateCalibration": calibration,
        "timeline": timeline,
        "resourcePlan": resource_plan,
        "risks": risks,
        "confidenceScore": score,
        "analysisProvider": llm_metadata.get("provider", "openai"),
        "historicalEstimateGuidance": historical_guidance,
        "benchmarkMatches": historical_guidance.get("benchmarkMatches", []),
        "llmNotes": {
            "used": llm_metadata.get("used", False),
            "model": llm_metadata.get("model", ""),
            "nlpUsed": llm_metadata.get("nlpUsed", False),
            "nlpSummary": llm_metadata.get("nlpSummary", {}),
            "ambiguities": llm_metadata.get("ambiguities", []),
            "assumptions": llm_metadata.get("assumptions", []),
            "error": llm_metadata.get("error", ""),
        },
    }
    analysis["scopeSummary"] = build_scope_summary(analysis)
    return analysis


def analyze_text(
    raw_text: str,
    title: str = "inline-input.txt",
    source: str = "inline",
    llm_provider: str | None = None,
    llm_model: str | None = None,
) -> dict[str, Any]:
    lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
    normalized_lines = [re.sub(r"^[-*]\s*", "", line) for line in lines]
    input_document = {
        "source": source,
        "sourceType": Path(title).suffix.lower() or ".txt",
        "title": Path(title).name,
        "raw": raw_text,
        "lines": normalized_lines,
    }
    return analyze_document(enrich_document_with_nlp(input_document), llm_provider=llm_provider, llm_model=llm_model)


def write_outputs(file_path: str, analysis: dict[str, Any], output_format: str) -> str:
    input_path = Path(file_path)
    output_dir = (input_path.parent.parent / "output").resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    base_name = input_path.stem
    json_path = output_dir / f"{base_name}.analysis.json"
    json_path.write_text(json.dumps(analysis, indent=2) + "\n", encoding="utf-8")

    if output_format == "json":
        return json.dumps(analysis, indent=2)

    markdown = render_markdown(analysis)
    markdown_path = output_dir / f"{base_name}.scope.md"
    markdown_path.write_text(markdown + "\n", encoding="utf-8")
    return markdown
