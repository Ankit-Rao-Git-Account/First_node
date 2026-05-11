from __future__ import annotations

from collections import defaultdict
from typing import Any

import networkx as nx


MODULE_DEPENDENCY_RULES = {
    "Workspace UI": ["Core Platform", "Security & Access"],
    "Integration Hub": ["Core Platform", "Security & Access"],
    "AI Analysis Engine": ["Core Platform", "Integration Hub"],
    "Reporting & Exports": ["Core Platform", "Workspace UI", "Integration Hub"],
    "Performance & Reliability": ["Core Platform"],
}

EXPLICIT_DEPENDENCY_TERMS = (
    "depends on",
    "after",
    "once",
    "when",
    "requires",
    "must use",
    "built on",
)


def _module_anchor_requirements(requirements: list[dict[str, Any]]) -> dict[str, str]:
    anchors: dict[str, str] = {}
    for requirement in requirements:
        module_name = str(requirement.get("module", "")).strip() or "Core Platform"
        anchors.setdefault(module_name, str(requirement.get("id", "")))
    return anchors


def _build_module_graph(requirements: list[dict[str, Any]]) -> nx.DiGraph:
    graph = nx.DiGraph()
    modules = sorted({str(item.get("module", "")).strip() or "Core Platform" for item in requirements})
    graph.add_nodes_from(modules)

    requirement_text = " ".join(str(item.get("statement", "")).lower() for item in requirements)
    for dependent_module, prerequisite_modules in MODULE_DEPENDENCY_RULES.items():
        if dependent_module not in modules:
            continue
        for prerequisite_module in prerequisite_modules:
            if prerequisite_module in modules and prerequisite_module != dependent_module:
                graph.add_edge(prerequisite_module, dependent_module, reason="module-rule")

    if any(term in requirement_text for term in EXPLICIT_DEPENDENCY_TERMS):
        for requirement in requirements:
            dependent_module = str(requirement.get("module", "")).strip() or "Core Platform"
            dependency_hints = requirement.get("dependencyHints", {}) or {}
            hinted_modules = [
                str(item).strip()
                for item in dependency_hints.get("modules", [])
                if str(item).strip()
            ]
            if hinted_modules:
                for prerequisite_module in hinted_modules:
                    if prerequisite_module in modules and prerequisite_module != dependent_module:
                        graph.add_edge(prerequisite_module, dependent_module, reason="statement-hint")
                continue

            dependent_statement = str(requirement.get("statement", "")).lower()
            for source_module in modules:
                source_token = source_module.lower()
                if source_module == dependent_module:
                    continue
                if source_token in dependent_statement:
                    graph.add_edge(source_module, dependent_module, reason="statement-hint")

    return graph


def build_dependency_graph(requirements: list[dict[str, Any]]) -> dict[str, Any]:
    requirement_graph = nx.DiGraph()
    module_graph = _build_module_graph(requirements)
    anchors = _module_anchor_requirements(requirements)

    for requirement in requirements:
        requirement_graph.add_node(
            requirement["id"],
            module=requirement.get("module", "Core Platform"),
            category=requirement.get("category", ""),
            statement=requirement.get("statement", ""),
            dependencyHints=requirement.get("dependencyHints", {}),
        )

    for prerequisite_module, dependent_module, data in module_graph.edges(data=True):
        prerequisite_requirement_id = anchors.get(prerequisite_module)
        if not prerequisite_requirement_id:
            continue
        for requirement in requirements:
            if requirement.get("module") != dependent_module:
                continue
            requirement_graph.add_edge(
                prerequisite_requirement_id,
                requirement["id"],
                reason=data.get("reason", "module-rule"),
            )

    cycles = [cycle for cycle in nx.simple_cycles(module_graph)]
    blocked_by: dict[str, list[str]] = defaultdict(list)
    for source, target in requirement_graph.edges():
        blocked_by[target].append(source)

    module_layers: list[list[str]] = []
    if nx.is_directed_acyclic_graph(module_graph):
        working_graph = module_graph.copy()
        while working_graph.nodes:
            ready_modules = sorted(node for node, indegree in working_graph.in_degree() if indegree == 0)
            if not ready_modules:
                break
            module_layers.append(ready_modules)
            working_graph.remove_nodes_from(ready_modules)
    elif module_graph.nodes:
        module_layers.append(sorted(module_graph.nodes()))

    critical_path_modules = []
    if module_graph.nodes:
        if nx.is_directed_acyclic_graph(module_graph):
            critical_path_modules = nx.dag_longest_path(module_graph)
        else:
            critical_path_modules = sorted(module_graph.nodes())

    return {
        "requirements": [
            {
                "id": node,
                "module": data.get("module", "Core Platform"),
                "category": data.get("category", ""),
                "blockedBy": sorted(blocked_by.get(node, [])),
            }
            for node, data in requirement_graph.nodes(data=True)
        ],
        "edges": [
            {
                "from": source,
                "to": target,
                "reason": data.get("reason", "module-rule"),
            }
            for source, target, data in requirement_graph.edges(data=True)
        ],
        "moduleEdges": [
            {
                "from": source,
                "to": target,
                "reason": data.get("reason", "module-rule"),
            }
            for source, target, data in module_graph.edges(data=True)
        ],
        "moduleExecutionLayers": module_layers,
        "criticalPathModules": critical_path_modules,
        "circularDependencies": cycles,
        "blockedRequirementCount": sum(1 for item in blocked_by.values() if item),
    }
