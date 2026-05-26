"""
Tests for leadership walkthrough demo scenarios and persisted result output.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from demo_leadership_walkthrough import run_leadership_walkthrough, save_leadership_results


@pytest.mark.asyncio
async def test_leadership_walkthrough_runs_both_scenarios():
    """GIVEN leadership walkthrough WHEN executed THEN both scenarios complete with Jira IDs."""
    leadership_summary = await run_leadership_walkthrough()
    scenario_summaries = leadership_summary["scenarios"]

    assert len(scenario_summaries) == 2
    assert scenario_summaries[0]["scenario_name"] == "ready_path"
    assert scenario_summaries[0]["jira_issue_id"] is not None
    assert scenario_summaries[1]["scenario_name"] == "not_ready_then_resume_path"
    assert scenario_summaries[1]["jira_issue_id"] is not None
    assert scenario_summaries[1]["question_count"] > 0


def test_leadership_walkthrough_results_are_persisted(tmp_path: Path):
    """GIVEN walkthrough summary WHEN saved THEN JSON result file is created for demo evidence."""
    output_file_path = tmp_path / "leadership_demo_results.json"
    leadership_summary = {
        "generated_timestamp": "2026-01-01T00:00:00+00:00",
        "scenarios": [{"scenario_name": "ready_path"}],
        "observability_provider": "logging",
    }

    save_leadership_results(leadership_summary=leadership_summary, output_file_path=output_file_path)

    assert output_file_path.exists()
    assert "\"ready_path\"" in output_file_path.read_text(encoding="utf-8")
