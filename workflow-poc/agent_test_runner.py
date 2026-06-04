"""
Offline "test an agent on a sample input" support for the Agent Builder.

Phase 5 lets an operator run a registry agent against a sample input and see its output. Running the
*live* services needs connectors and credentials, so this runner deliberately covers only what is
safe to run anywhere: the two analytical workers that have a deterministic, rule-based path
(Definition-of-Ready validation and gap-question generation). Everything else returns a clear "not
offline-testable" result rather than pretending — connector-backed and (later) generated agents
become testable when their live execution lands.
"""

from __future__ import annotations

from typing import Any

from agent_registry import AGENT_ID_GAP, AGENT_ID_VALIDATOR


def _text_inputs(sample_input: dict[str, Any]) -> tuple[str, str]:
    """Pull a title + description out of the sample input, tolerating a few common key names."""
    title = str(sample_input.get("title") or sample_input.get("raw_title") or "").strip()
    description = str(
        sample_input.get("description") or sample_input.get("raw_description") or ""
    ).strip()
    return title, description


def run_agent_offline(agent_id: str, sample_input: dict[str, Any]) -> dict[str, Any]:
    """Run a built-in worker against a sample input where it is safe to do so, with no credentials.

    Returns ``{ran, summary, output, reason}``. ``ran`` is False (with a ``reason``) when the agent
    has no offline path — the caller surfaces that honestly rather than failing.
    """
    if agent_id == AGENT_ID_VALIDATOR:
        from validator_logic import RuleBasedRequirementsValidator

        title, description = _text_inputs(sample_input)
        if not title and not description:
            return {"ran": False, "summary": "", "output": None,
                    "reason": "Provide a 'title' and/or 'description' to validate."}
        result = RuleBasedRequirementsValidator().evaluate_ticket(title, description)
        return {
            "ran": True,
            "summary": f"Definition of Ready: {'READY' if result.is_ready else 'NOT READY'}.",
            "output": result.model_dump(),
            "reason": None,
        }

    if agent_id == AGENT_ID_GAP:
        from gap_logic import RequirementsGapQuestionGenerator

        title, description = _text_inputs(sample_input)
        missing_criteria = [str(item) for item in (sample_input.get("missing_criteria") or [])]
        if not missing_criteria:
            # With nothing flagged missing, derive it from a validation pass so the test is still useful.
            from validator_logic import RuleBasedRequirementsValidator

            validation = RuleBasedRequirementsValidator().evaluate_ticket(title, description)
            missing_criteria = list(validation.missing_requirements)
        questions = RequirementsGapQuestionGenerator().generate_questions(
            title, description, missing_criteria
        )
        return {
            "ran": True,
            "summary": f"Generated {len(questions)} clarification question(s).",
            "output": {"missing_criteria": missing_criteria, "questions": questions},
            "reason": None,
        }

    return {
        "ran": False,
        "summary": "",
        "output": None,
        "reason": (
            "This agent runs against live connectors or a generated implementation, so an offline "
            "test isn't available yet. Offline testing currently covers the Definition-of-Ready "
            "validator and the gap-question generator."
        ),
    }
