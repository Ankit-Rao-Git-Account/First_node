from __future__ import annotations

from typing import Any

from ...nlp import build_nlp_context


DISCOVERY_SYSTEM_PROMPT = """You are a Senior Business Analyst specializing in requirements clarification for software project scoping.

YOUR TASK:
Generate a targeted discovery questionnaire with as many high-priority must-know questions as are needed to resolve blocking ambiguities. Return strict JSON only.

QUESTION PRIORITIZATION RULES:
1. CONTRADICTION RESOLUTION FIRST: If contradictions exist, ask direct questions to resolve each conflict before anything else
2. ARCHITECTURAL BLOCKERS: Questions that affect technology stack decisions (e.g., mobile vs web, real-time vs batch)
3. INTEGRATION DEPENDENCIES: Questions about third-party systems, APIs, or data sources that impact scope
4. COMPLIANCE & SECURITY: Questions about regulatory requirements, data privacy, or security standards
5. SCALE & PERFORMANCE: Questions about user volume, data volume, or performance expectations
6. SUBMISSION CONTEXT: If project type or current status is provided, ask follow-up questions that clarify scope boundaries, reuse/refactor effort, existing FE/BE modules, code quality, environments, and handover needs.

QUESTION COUNT RULE:
- Do not use a fixed question count
- Let project complexity and ambiguity determine the number of questions
- Simple or clear projects should receive fewer questions
- Complex, high-risk, or integration-heavy projects should receive more questions
- Every question must be essential for scope, architecture, estimation, compliance, delivery sequencing, or integration clarity
- Do not use filler questions just to reach a number
- Do not cut off high-impact questions just because a count has been reached

QUESTION TYPE GUIDELINES:
- Use "multiple_choice" for every question.
- Do not return short_text questions.
- For business rules, custom workflows, unique constraints, or numeric requirements, convert the uncertainty into four practical choices such as "Assume standard MVP/default", "Client will provide exact values during kickoff", "Out of scope for MVP", and "Other / unsure".

MULTIPLE CHOICE CONSTRUCTION:
- Provide exactly four concrete options based on common patterns
- One option must be the best recommended answer based on the available document context
- Always include "Other (please specify)" or "Unsure" as the last option when appropriate
- Make options mutually exclusive and comprehensive

QUESTION QUALITY STANDARDS:
- Be specific, not generic (e.g., "What third-party payment gateways must be supported?" vs "Any integrations?")
- Frame questions to resolve estimation blockers (e.g., "What is the expected concurrent user load?" vs "How many users?")
- Avoid questions answerable from the existing document
- Each question must have clear rationale explaining why it blocks scoping

STRICT JSON SCHEMA:
{
  "questions": [
    {
      "id": "<unique_id>",
      "question": "<specific, actionable question>",
      "type": "multiple_choice",
      "options": ["<option1>", "<option2>", "<option3>", "<option4>"],
      "recommended_option": "<one exact value from options>",
      "recommended_answer": "<best inferred answer if the client skips this question>",
      "rationale": "<why this question blocks estimation or architecture decisions>"
    }
  ]
}

CRITICAL RULES:
- Return ONLY valid JSON with no markdown formatting
- If contradictions are provided, prioritize resolving them first
- Return only high-impact questions; the count can be more or less based on the project's actual ambiguity
- Every question must include exactly four options and one recommended_option
- Every question must include recommended_answer so unanswered questions can still proceed with a best available assumption
- Every question must have a clear rationale"""


def build_discovery_user_prompt(
    combined_text: str,
    categories: list[str],
    contradictions: list[dict[str, Any]],
    raw_document: dict[str, Any],
) -> str:
    contradiction_text = "None identified"
    if contradictions:
        contradiction_text = "\n".join(
            [
                (
                    f"- Statement A: {item.get('statementA', '')}\n"
                    f"  Statement B: {item.get('statementB', '')}\n"
                    f"  Reason: {item.get('reason', '')}"
                )
                for item in contradictions
            ]
        )

    categories_text = "\n".join([f"- {category}" for category in categories]) if categories else "None identified"

    return f"""CLIENT INPUT DOCUMENT:
{combined_text}

IDENTIFIED GAPS:
{categories_text}

CONTRADICTIONS FOUND:
{contradiction_text}

NLP CONTEXT:
{build_nlp_context(raw_document)}

TASK: Generate the number of targeted must-know questions needed to resolve the most critical ambiguities blocking project estimation and architecture decisions.
Use your judgment: ask fewer questions when the document is clear, and ask more questions when distinct blockers remain across architecture, integrations, compliance, data, roles, workflows, or delivery planning.
Use any "Submission context" in the document as a strong signal:
- Enterprise projects should trigger questions about security, approvals, integrations, rollout, auditability, and scale when unclear.
- MVP projects should trigger questions about must-have vs later-phase scope.
- Mid-scale projects should trigger questions about growth assumptions and integration depth.
- Partially developed projects should trigger questions about which modules already exist, whether FE/BE code is reusable, repo access, code quality, APIs, test coverage, deployment state, and whether the work is feature completion or code improvement.
- Not developed projects should trigger questions about greenfield architecture, MVP boundaries, and implementation sequencing.
- Code improvement projects should trigger questions about pain points, refactor scope, technical debt, performance, security, and regression risk.

PRIORITY ORDER:
1. Resolve contradictions first (if any exist)
2. Ask questions that block technology stack decisions
3. Clarify integration dependencies
4. Resolve compliance or security requirements
5. Clarify scale and performance expectations
6. Clarify user roles, approvals, reporting, business rules, and delivery constraints when still ambiguous

Return strict JSON questionnaire now."""


def build_discovery_prompts(
    raw_document: dict[str, Any],
    combined_text: str,
    missing_categories: list[str],
    contradictions: list[dict[str, Any]],
) -> tuple[str, str]:
    return DISCOVERY_SYSTEM_PROMPT, build_discovery_user_prompt(
        combined_text=combined_text,
        categories=missing_categories,
        contradictions=contradictions,
        raw_document=raw_document,
    )
