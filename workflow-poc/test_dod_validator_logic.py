"""Tests for the Definition of Done validator."""

import json
from unittest.mock import MagicMock, patch

import pytest

from dod_validator_logic import (
    DefinitionOfDoneValidator,
    DodResult,
    _parse_llm_json_response,
)


# ── DodResult ─────────────────────────────────────────────────────────────────


def test_dod_result_done_defaults():
    r = DodResult(is_done=True)
    assert r.failing_checks == []
    assert r.comment == ""


def test_dod_result_not_done():
    r = DodResult(is_done=False, failing_checks=["PR not merged"], comment="blocked")
    assert r.is_done is False
    assert r.failing_checks == ["PR not merged"]


# ── _parse_llm_json_response ─────────────────────────────────────────────────


def test_parse_raw_json():
    payload = json.dumps({"criteria_met": True, "unmet_criteria": [], "justification": "OK"})
    result = _parse_llm_json_response(payload)
    assert result is not None
    assert result["criteria_met"] is True


def test_parse_json_in_code_fence():
    payload = '```json\n{"criteria_met": false, "unmet_criteria": ["x"], "justification": "no"}\n```'
    result = _parse_llm_json_response(payload)
    assert result is not None
    assert result["criteria_met"] is False


def test_parse_json_embedded_in_prose():
    payload = 'Here is my verdict: {"criteria_met": true, "unmet_criteria": [], "justification": "all good"}'
    result = _parse_llm_json_response(payload)
    assert result is not None
    assert result["criteria_met"] is True


def test_parse_returns_none_for_garbage():
    assert _parse_llm_json_response("not json at all") is None


# ── DefinitionOfDoneValidator — no checks configured ─────────────────────────


def _cfg(require_pr_merged=True, llm_ac_check_enabled=True, dod_llm_prompt="Check: {schema}"):
    cfg = MagicMock()
    cfg.require_pr_merged = require_pr_merged
    cfg.llm_ac_check_enabled = llm_ac_check_enabled
    cfg.dod_llm_prompt = dod_llm_prompt
    return cfg


def test_passes_when_no_checks_enabled():
    validator = DefinitionOfDoneValidator(
        dod_config=_cfg(require_pr_merged=False, llm_ac_check_enabled=False),
    )
    result = validator.validate(jira_issue_key="SBRO-1")
    assert result.is_done is True


# ── PR merged check ───────────────────────────────────────────────────────────


def _jira_client_with_links(links):
    client = MagicMock()
    client.get_remote_links.return_value = links
    return client


def test_pr_check_passes_when_no_pr_linked():
    # Linked PR is required but none present → fails with a clear message
    jira_client = _jira_client_with_links([])
    validator = DefinitionOfDoneValidator(
        dod_config=_cfg(require_pr_merged=True, llm_ac_check_enabled=False),
        jira_client=jira_client,
    )
    result = validator.validate(jira_issue_key="SBRO-1")
    assert result.is_done is False
    assert any("No merged" in c for c in result.failing_checks)


def test_pr_check_skips_when_no_jira_client():
    validator = DefinitionOfDoneValidator(
        dod_config=_cfg(require_pr_merged=True, llm_ac_check_enabled=False),
        jira_client=None,
    )
    result = validator.validate(jira_issue_key="SBRO-1")
    assert result.is_done is True


def test_pr_check_skips_gracefully_on_jira_error():
    jira_client = MagicMock()
    jira_client.get_remote_links.side_effect = RuntimeError("Jira down")
    validator = DefinitionOfDoneValidator(
        dod_config=_cfg(require_pr_merged=True, llm_ac_check_enabled=False),
        jira_client=jira_client,
    )
    result = validator.validate(jira_issue_key="SBRO-1")
    assert result.is_done is True  # graceful skip, not a hard failure


def test_pr_check_fails_when_pr_not_merged():
    pr_url = "https://github.com/owner/repo/pull/42"
    jira_client = _jira_client_with_links([{"object": {"url": pr_url}}])
    gh_response = json.dumps({"merged": False, "body": "desc"}).encode()
    with patch("dod_validator_logic.urllib_request.urlopen") as mock_urlopen:
        mock_response = MagicMock()
        mock_response.read.return_value = gh_response
        mock_response.__enter__ = lambda s: s
        mock_response.__exit__ = MagicMock(return_value=False)
        mock_urlopen.return_value = mock_response
        validator = DefinitionOfDoneValidator(
            dod_config=_cfg(require_pr_merged=True, llm_ac_check_enabled=False),
            jira_client=jira_client,
        )
        result = validator.validate(jira_issue_key="SBRO-1")
    assert result.is_done is False
    assert any("not yet merged" in c for c in result.failing_checks)


def test_pr_check_passes_when_pr_merged():
    pr_url = "https://github.com/owner/repo/pull/42"
    jira_client = _jira_client_with_links([{"object": {"url": pr_url}}])
    gh_response = json.dumps({"merged": True, "body": "some PR body"}).encode()
    with patch("dod_validator_logic.urllib_request.urlopen") as mock_urlopen:
        mock_response = MagicMock()
        mock_response.read.return_value = gh_response
        mock_response.__enter__ = lambda s: s
        mock_response.__exit__ = MagicMock(return_value=False)
        mock_urlopen.return_value = mock_response
        validator = DefinitionOfDoneValidator(
            dod_config=_cfg(require_pr_merged=True, llm_ac_check_enabled=False),
            jira_client=jira_client,
        )
        result = validator.validate(jira_issue_key="SBRO-1")
    assert result.is_done is True


# ── LLM acceptance-criteria check ─────────────────────────────────────────────


def test_llm_check_skips_when_no_client():
    validator = DefinitionOfDoneValidator(
        dod_config=_cfg(require_pr_merged=False, llm_ac_check_enabled=True),
        llm_client=None,
    )
    result = validator.validate(jira_issue_key="SBRO-1")
    assert result.is_done is True


def test_llm_check_passes_when_criteria_met():
    llm_response = json.dumps({"criteria_met": True, "unmet_criteria": [], "justification": "All done"})
    llm_client = MagicMock()
    llm_client.chat.return_value = llm_response
    validator = DefinitionOfDoneValidator(
        dod_config=_cfg(require_pr_merged=False, llm_ac_check_enabled=True),
        llm_client=llm_client,
    )
    result = validator.validate(jira_issue_key="SBRO-1", original_title="Implement X", original_description="AC: ...")
    assert result.is_done is True


def test_llm_check_fails_when_criteria_not_met():
    unmet = ["Acceptance criterion A not satisfied", "Missing error handling for case B"]
    llm_response = json.dumps({"criteria_met": False, "unmet_criteria": unmet, "justification": "Incomplete"})
    llm_client = MagicMock()
    llm_client.chat.return_value = llm_response
    validator = DefinitionOfDoneValidator(
        dod_config=_cfg(require_pr_merged=False, llm_ac_check_enabled=True),
        llm_client=llm_client,
    )
    result = validator.validate(jira_issue_key="SBRO-1", original_title="Implement X", original_description="AC: ...")
    assert result.is_done is False
    assert len(result.failing_checks) == 1
    assert "Acceptance criterion A" in result.failing_checks[0]


def test_llm_check_skips_gracefully_on_error():
    llm_client = MagicMock()
    llm_client.chat.side_effect = RuntimeError("LLM down")
    validator = DefinitionOfDoneValidator(
        dod_config=_cfg(require_pr_merged=False, llm_ac_check_enabled=True),
        llm_client=llm_client,
    )
    result = validator.validate(jira_issue_key="SBRO-1")
    assert result.is_done is True  # graceful skip


def test_llm_check_skipped_when_structural_check_fails():
    # LLM should not be called when the PR check already failed.
    pr_url = "https://github.com/owner/repo/pull/1"
    jira_client = _jira_client_with_links([{"object": {"url": pr_url}}])
    gh_response = json.dumps({"merged": False, "body": ""}).encode()
    llm_client = MagicMock()
    with patch("dod_validator_logic.urllib_request.urlopen") as mock_urlopen:
        mock_response = MagicMock()
        mock_response.read.return_value = gh_response
        mock_response.__enter__ = lambda s: s
        mock_response.__exit__ = MagicMock(return_value=False)
        mock_urlopen.return_value = mock_response
        validator = DefinitionOfDoneValidator(
            dod_config=_cfg(require_pr_merged=True, llm_ac_check_enabled=True),
            jira_client=jira_client,
            llm_client=llm_client,
        )
        result = validator.validate(jira_issue_key="SBRO-1")
    assert result.is_done is False
    llm_client.chat.assert_not_called()


# ── Combined result comment ───────────────────────────────────────────────────


def test_combined_fail_comment_includes_all_failures():
    jira_client = _jira_client_with_links([])  # no PR linked
    validator = DefinitionOfDoneValidator(
        dod_config=_cfg(require_pr_merged=True, llm_ac_check_enabled=False),
        jira_client=jira_client,
    )
    result = validator.validate(jira_issue_key="SBRO-99")
    assert "SBRO-99" in result.comment
    assert result.comment.startswith("Definition of Done gate:")
