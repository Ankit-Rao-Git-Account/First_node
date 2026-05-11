from __future__ import annotations

import re
from typing import Any


def actor_from_text(text: str) -> str:
    lower = text.lower()
    if "administrator" in lower or "admin" in lower:
        return "administrator"
    if "manager" in lower:
        return "manager"
    if "customer" in lower or "client" in lower:
        return "customer"
    if "analyst" in lower:
        return "analyst"
    if "operations" in lower:
        return "operations user"
    if "stakeholder" in lower:
        return "stakeholder"
    if "consultant" in lower:
        return "consultant"
    if "project manager" in lower:
        return "project manager"
    return "project team"


def normalize_story_verb(statement: str) -> str:
    cleaned = re.sub(r"[.]+$", "", statement)
    lowered = cleaned[:1].lower() + cleaned[1:]
    replacements = [
        (r"^the system must ", ""),
        (r"^the platform must ", ""),
        (r"^the solution must ", ""),
        (r"^the system should ", ""),
        (r"^the tool must ", ""),
        (r"^the product should ", ""),
        (r"^users need ", "receive "),
        (r"^delivery managers need ", "get "),
        (r"^enterprise customers require ", "have "),
        (r"^estimation should recommend ", "receive estimated "),
        (r"^performance should support ", "support "),
    ]
    result = lowered
    for pattern, replacement in replacements:
        result = re.sub(pattern, replacement, result)
    return result


def build_acceptance_criteria(requirement: dict[str, Any]) -> list[str]:
    explicit = requirement.get("acceptanceCriteria")
    if isinstance(explicit, list) and explicit:
        return [str(item) for item in explicit]

    action = normalize_story_verb(requirement["statement"])
    return [
        f"Given a valid user is in the relevant workflow, when they {action}, then the system completes the requested action with clear validation and status feedback.",
        f"The outcome is recorded under {requirement['module']} for traceability and downstream planning.",
        "The requirement can be reviewed, clarified, and approved before final estimation export.",
    ]


def build_user_stories(requirements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    stories: list[dict[str, Any]] = []
    for index, requirement in enumerate(requirements, start=1):
        role = (
            requirement.get("role")
            or requirement.get("primaryActor")
            or actor_from_text(requirement["statement"])
        )
        title = str(requirement.get("title") or requirement["statement"]).strip()
        story_text = requirement.get("userStory")
        if not story_text:
            story_text = (
                f"As a {role}, I want to "
                f"{normalize_story_verb(requirement['statement'])} so that the workflow is reliable, traceable, and ready for estimation."
            )
        stories.append(
            {
                "id": f"US-{index:03d}",
                "requirementId": requirement["id"],
                "title": title,
                "category": requirement["category"],
                "story": story_text,
                "acceptanceCriteria": build_acceptance_criteria(requirement),
            }
        )
    return stories
