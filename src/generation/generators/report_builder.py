from __future__ import annotations

from typing import Any


def render_markdown(analysis: dict[str, Any]) -> str:
    module_table = "\n".join(
        f"| {item['module']} | {item['storyPoints']} | {item['hours']} | {item['personWeeks']} | {', '.join(item['categories'])} |"
        for item in analysis["moduleEstimates"]
    )

    sprint_entries: list[str] = []
    for sprint in analysis["timeline"]["sprintPlan"]:
        planned_modules = ", ".join(
            f"{module['module']} ({module['allocatedStoryPoints']} pts)"
            for module in sprint["plannedModules"]
        ) or "TBD"
        sprint_entries.append(f"- Sprint {sprint['sprint']}: {sprint['objective']}. Planned modules: {planned_modules}.")

    sprint_lines = "\n".join(sprint_entries)
    resource_lines = "\n".join(f"- {item['role']}: {item['allocation']} for {item['focus']}." for item in analysis["resourcePlan"])
    risk_lines = "\n".join(
        f"- [{risk['severity'].upper()}] {risk['requirementId']}: {risk['risk']} Mitigation: {risk['mitigation']}"
        for risk in analysis["risks"]
    )
    risk_assessment = analysis.get("riskAssessment", {}) or {}
    risk_reserve = risk_assessment.get("risk_reserve", {}) or {}
    top_risks = risk_assessment.get("top_risks", []) or []
    top_risk_lines = "\n".join(
        f"- {item.get('risk_id')}: {item.get('title')} (P={item.get('probability')}, I={item.get('impact')}, Score={item.get('score')})"
        for item in top_risks[:6]
    )
    story_lines = "\n\n".join(
        (
            f"### {story['id']} - {story['title']}\n"
            f"{story['story']}\n\n"
            f"Acceptance criteria:\n" + "\n".join(f"- {criterion}" for criterion in story["acceptanceCriteria"])
        )
        for story in analysis["userStories"]
    )
    requirements_block = "\n".join(
        f"- {requirement['id']} [{requirement['type']}] [{requirement['module']}] {requirement['statement']}"
        for requirement in analysis["requirements"]
    )
    requirement_estimate_table = "\n".join(
        f"| {req['id']} | {req['module']} | {req.get('estimatedStoryPoints', 'n/a')} | {req.get('estimatedHours', 'n/a')} | {req.get('estimatedPersonWeeks', 'n/a')} |"
        for req in analysis["requirements"]
    )

    feature_estimate_rows: list[str] = []
    for module in analysis["moduleEstimates"]:
        for feature in module.get("featureEstimates", []) or []:
            feature_estimate_rows.append(
                f"| {module['module']} | {feature.get('feature', '')} | {feature.get('hours', 'n/a')} | {feature.get('personWeeks', 'n/a')} | {feature.get('notes', '')} |"
            )
    feature_estimate_table = "\n".join(feature_estimate_rows)
    dependency_graph = analysis.get("dependencyGraph", {}) or {}
    dependency_layers = dependency_graph.get("moduleExecutionLayers", []) or []
    critical_path_modules = dependency_graph.get("criticalPathModules", []) or []
    dependency_edges = dependency_graph.get("moduleEdges", []) or []
    dependency_layer_lines = "\n".join(
        f"- Layer {index + 1}: {', '.join(layer)}"
        for index, layer in enumerate(dependency_layers)
        if layer
    ) or "- No explicit module sequencing detected."
    critical_path_line = ", ".join(critical_path_modules) if critical_path_modules else "No critical path identified."
    dependency_edge_lines = "\n".join(
        f"- {edge['from']} -> {edge['to']} ({edge.get('reason', 'dependency')})"
        for edge in dependency_edges[:8]
    ) or "- No explicit dependency edges detected."

    return (
        f"# {analysis['scopeSummary']['projectName']} Scope and Estimate\n\n"
        f"## Executive Summary\n"
        f"- Requirements analyzed: {analysis['scopeSummary']['totalRequirements']}\n"
        f"- User stories generated: {analysis['scopeSummary']['totalUserStories']}\n"
        f"- Estimated effort: {analysis['scopeSummary']['totalEstimatedHours']} hours "
        f"({analysis['scopeSummary']['totalEstimatedPersonWeeks']} person-weeks)\n"
        f"- Forecast duration: {analysis['scopeSummary']['projectedDurationWeeks']} weeks\n"
        f"- Estimate confidence: {analysis['scopeSummary']['confidenceScore']} / 100\n\n"
        f"## Analysis Provider\n"
        f"- Provider: {analysis.get('analysisProvider', 'openai')}\n"
        f"- Model: {analysis.get('llmNotes', {}).get('model', '') or 'n/a'}\n"
        f"- Error: {analysis.get('llmNotes', {}).get('error', '') or 'none'}\n\n"
        f"## Structured Requirements\n"
        f"{requirements_block}\n\n"
        f"## Requirement Estimates\n"
        f"| Requirement | Module | Story Points | Hours | Person-Weeks |\n"
        f"| --- | --- | ---: | ---: | ---: |\n"
        f"{requirement_estimate_table}\n\n"
        f"## Feature Estimates\n"
        f"| Module | Feature | Hours | Person-Weeks | Notes |\n"
        f"| --- | --- | ---: | ---: | --- |\n"
        f"{feature_estimate_table or '| TBD | TBD | TBD | TBD | TBD |'}\n\n"
        f"## Module Estimates\n"
        f"| Module | Story Points | Hours | Person-Weeks | Categories |\n"
        f"| --- | ---: | ---: | ---: | --- |\n"
        f"{module_table}\n\n"
        f"## Historical Estimate Guidance\n"
        f"- Method: {analysis.get('historicalEstimateGuidance', {}).get('estimateMethod', 'rule-based')}\n"
        f"- Benchmark-adjusted hours: {analysis.get('historicalEstimateGuidance', {}).get('benchmarkAdjustedHours', analysis['scopeSummary']['totalEstimatedHours'])}\n"
        f"- Benchmark-adjusted story points: {analysis.get('historicalEstimateGuidance', {}).get('benchmarkAdjustedStoryPoints', sum(item['storyPoints'] for item in analysis['moduleEstimates']))}\n"
        f"- Notes: {analysis.get('historicalEstimateGuidance', {}).get('historicalEstimateNotes', 'No benchmark guidance available.')}\n\n"
        f"## Timeline Plan\n"
        f"{sprint_lines}\n\n"
        f"## Dependency Sequencing\n"
        f"### Module execution layers\n"
        f"{dependency_layer_lines}\n\n"
        f"### Critical path\n"
        f"- {critical_path_line}\n\n"
        f"### Key dependencies\n"
        f"{dependency_edge_lines}\n\n"
        f"## Resource Allocation\n"
        f"{resource_lines}\n\n"
        f"## Risk and Ambiguity Analysis\n"
        f"{risk_lines or '- No major risks were generated for this run.'}\n\n"
        f"## Risk Reserve\n"
        f"- Method: {risk_reserve.get('method', 'n/a')}\n"
        f"- Buffer: {risk_reserve.get('total_buffer_days', 'n/a')} days ({risk_reserve.get('total_buffer_percentage', 'n/a')}%)\n"
        f"- Confidence level: {risk_reserve.get('confidence_level', 'n/a')}\n\n"
        f"### Top Risks\n"
        f"{top_risk_lines or '- No top risks were generated.'}\n\n"
        f"## User Stories\n"
        f"{story_lines}\n"
    )
