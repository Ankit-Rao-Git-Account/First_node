from __future__ import annotations

from typing import Any


def simulate_timeline(
    module_estimates: list[dict[str, Any]],
    dependency_graph: dict[str, Any] | None = None,
) -> dict[str, Any]:
    total_points = sum(item["storyPoints"] for item in module_estimates)
    sprint_velocity = 24
    sprint_count = max(2, (total_points + sprint_velocity - 1) // sprint_velocity)
    dependency_graph = dependency_graph or {}
    dependency_layers = dependency_graph.get("moduleExecutionLayers", []) or []
    layer_index_by_module = {
        module_name: index
        for index, modules in enumerate(dependency_layers)
        for module_name in modules
    }
    backlog = sorted(
        [{**item, "remainingStoryPoints": item["storyPoints"]} for item in module_estimates],
        key=lambda item: (
            layer_index_by_module.get(item["module"], 999),
            -item["storyPoints"],
        ),
    )
    sprints: list[dict[str, Any]] = []

    for sprint_index in range(sprint_count):
        remaining_capacity = sprint_velocity
        planned_modules: list[dict[str, Any]] = []
        for module in backlog:
            if module["remainingStoryPoints"] <= 0:
                continue
            if module["remainingStoryPoints"] <= remaining_capacity or not planned_modules:
                allocation = min(module["remainingStoryPoints"], remaining_capacity)
                planned_modules.append({"module": module["module"], "allocatedStoryPoints": allocation})
                remaining_capacity -= allocation
                module["remainingStoryPoints"] -= allocation

        sprints.append(
            {
                "sprint": sprint_index + 1,
                "objective": (
                    "Foundation, platform setup, and prerequisite delivery"
                    if sprint_index == 0
                    else f"Delivery increment {sprint_index + 1}"
                ),
                "plannedModules": planned_modules,
                "capacityStoryPoints": sprint_velocity,
            }
        )

    return {
        "sprintVelocity": sprint_velocity,
        "projectedDurationWeeks": sprint_count * 2,
        "sprintPlan": sprints,
        "dependencyLayers": dependency_layers,
        "criticalPathModules": dependency_graph.get("criticalPathModules", []),
    }
