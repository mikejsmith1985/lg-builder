"""
Tests for Jira API integration, field mapping, and issue creation behavior.
"""

from __future__ import annotations

import json
import os
from unittest.mock import MagicMock, patch
from urllib import error

import pytest

from integration_adapters import IntegrationModeError
from jira_integration import JiraApiClient, JiraApiError, JiraFieldMapper, JiraIssueCreator


class _FakeHttpResponse:
    """Small HTTP response stub for deterministic Jira API tests."""

    def __init__(self, payload: dict):
        self._payload_bytes = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._payload_bytes

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        del exc_type, exc_value, traceback
        return False


class StubJiraApiClient:
    """Stub Jira client that captures fields and returns a synthetic issue key."""

    def __init__(self):
        self.base_url = "https://example.atlassian.net"
        self.created_issue_fields: dict | None = None

    def create_issue(self, issue_fields: dict) -> dict:
        self.created_issue_fields = issue_fields
        return {"id": "10010", "key": "SDLC-77", "self": "https://example.atlassian.net/rest/api/2/issue/10010"}


def test_field_mapper_assigns_project_and_markdown_description():
    """GIVEN jira content WHEN fields are mapped THEN payload includes project key and markdown body."""
    field_mapper = JiraFieldMapper()
    mapped_fields = field_mapper.map_fields(
        jira_content={
            "summary": "Partner reconciliation reliability",
            "markdown_body": "# Partner reconciliation reliability\n\n## Acceptance Criteria\n1. Retry failures.",
        },
        normalized_ticket={"category": "finance", "priority": "High"},
        project_key="INT",
        issue_type_name="Story",
    )

    assert mapped_fields["project"]["key"] == "INT"
    assert mapped_fields["issuetype"]["name"] == "Story"
    assert mapped_fields["description"].startswith("# Partner reconciliation reliability")
    assert "finance" in mapped_fields["labels"]


def test_jira_issue_creator_returns_issue_identifier_and_url():
    """GIVEN mapped Jira request WHEN issue is created THEN issue key/url are returned for workflow state."""
    stub_jira_api_client = StubJiraApiClient()
    jira_issue_creator = JiraIssueCreator(api_client=stub_jira_api_client, default_project_key="INT")

    creation_result = jira_issue_creator.create_issue_from_workflow(
        jira_content={
            "summary": "Access sync stability",
            "markdown_body": "## User Story\nAs an IAM analyst I want reliable sync retries.",
        },
        normalized_ticket={"category": "security", "priority": "Medium"},
    )

    assert creation_result["jira_issue_id"] == "SDLC-77"
    assert creation_result["jira_issue_url"] == "https://example.atlassian.net/browse/SDLC-77"
    assert stub_jira_api_client.created_issue_fields is not None
    assert stub_jira_api_client.created_issue_fields["project"]["key"] == "INT"


def test_normalizes_unsupported_priority_alias_to_medium():
    """Validates that the priority normalization function maps the 'Planning' alias to the Jira-safe 'Medium' value."""
    from jira_integration import _normalize_jira_priority_name

    assert _normalize_jira_priority_name("Planning") == "Medium"


def test_field_mapper_maps_acceptance_criteria_into_required_custom_field():
    """GIVEN acceptance criteria WHEN fields are mapped THEN customfield_10137 is populated for Jira creation."""
    field_mapper = JiraFieldMapper()

    mapped_fields = field_mapper.map_fields(
        jira_content={
            "summary": "Workflow hardening",
            "markdown_body": "# Workflow hardening",
            "acceptance_criteria": [
                "Retry transient failures within 5 minutes.",
                "Emit audit events for every state transition.",
            ],
        },
        normalized_ticket={"category": "platform", "priority": "High"},
        project_key="SBRO",
        issue_type_name="Story",
    )

    assert "customfield_10137" in mapped_fields
    assert "Retry transient failures within 5 minutes." in mapped_fields["customfield_10137"]
    assert "Emit audit events for every state transition." in mapped_fields["customfield_10137"]


def test_jira_api_client_raises_error_when_jira_request_fails(monkeypatch):
    """GIVEN Jira network failure WHEN create_issue is called THEN JiraApiError is raised."""
    jira_api_client = JiraApiClient(
        base_url="https://example.atlassian.net",
        username="integration-user",
        api_token="integration-token",
    )

    def _raise_url_error(*args, **kwargs):
        del args, kwargs
        raise error.URLError("connection reset")

    monkeypatch.setattr("jira_integration.request.urlopen", _raise_url_error)

    with pytest.raises(JiraApiError, match="Jira API connection failed"):
        jira_api_client.create_issue({"summary": "x"})


def test_jira_api_client_returns_issue_key_from_authenticated_api_call(monkeypatch):
    """GIVEN valid Jira API response WHEN create_issue is called THEN key/id are parsed correctly."""
    jira_api_client = JiraApiClient(
        base_url="https://example.atlassian.net",
        username="integration-user",
        api_token="integration-token",
    )

    def _fake_urlopen(http_request, timeout):
        del timeout
        assert http_request.get_method() == "POST"
        assert http_request.headers.get("Authorization", "").startswith("Basic ")
        return _FakeHttpResponse({"id": "10012", "key": "INT-12", "self": "https://example.atlassian.net/rest/api/2/issue/10012"})

    monkeypatch.setattr("jira_integration.request.urlopen", _fake_urlopen)
    created_issue = jira_api_client.create_issue({"summary": "Integration test story"})

    assert created_issue["id"] == "10012"
    assert created_issue["key"] == "INT-12"


def test_jira_api_client_rejects_mcp_mode(monkeypatch):
    """GIVEN INTEGRATION_MODE=mcp WHEN REST Jira client is created THEN IntegrationModeError is raised."""
    monkeypatch.setenv("INTEGRATION_MODE", "mcp")

    with pytest.raises(IntegrationModeError, match="JiraApiClient uses direct REST calls"):
        JiraApiClient(
            base_url="https://example.atlassian.net",
            username="jira-user",
            api_token="jira-token",
        )


# ── SNow ↔ Jira bidirectional cross-reference ──────────────────────────────────

def _make_mapper() -> JiraFieldMapper:
    return JiraFieldMapper()


def _base_jira_content() -> dict:
    return {
        "title": "Enable Slack approval flow",
        "description": "Business context.\nUser story.\nAcceptance criteria.",
        "acceptance_criteria": ["AC1", "AC2"],
    }


def _base_normalized_ticket(source_ticket_number: str | None = None) -> dict:
    metadata: dict = {}
    if source_ticket_number:
        metadata["source_ticket_number"] = source_ticket_number
    return {
        "title": "Enable Slack approval flow",
        "description": "Business context.",
        "category": "automation",
        "priority": "medium",
        "additional_metadata": metadata,
    }


def test_jira_field_mapper_appends_snow_ref_label_when_source_ticket_number_present(monkeypatch):
    """GIVEN a ticket with a SNow source number WHEN Jira fields are mapped
    THEN a snow-ref:<number> label is included in the labels list."""
    monkeypatch.delenv("JIRA_SNOW_TICKET_FIELD_KEY", raising=False)
    mapper = _make_mapper()

    fields = mapper.map_fields(
        jira_content=_base_jira_content(),
        normalized_ticket=_base_normalized_ticket(source_ticket_number="INC0012345"),
        project_key="SDLC",
    )

    assert "snow-ref:INC0012345" in fields["labels"]


def test_jira_field_mapper_no_snow_ref_label_when_no_source_ticket(monkeypatch):
    """GIVEN a ticket with no SNow source ticket number WHEN mapping THEN no snow-ref label is added."""
    monkeypatch.delenv("JIRA_SNOW_TICKET_FIELD_KEY", raising=False)
    mapper = _make_mapper()

    fields = mapper.map_fields(
        jira_content=_base_jira_content(),
        normalized_ticket=_base_normalized_ticket(),
        project_key="SDLC",
    )

    snow_labels = [lbl for lbl in fields.get("labels", []) if lbl.startswith("snow-ref:")]
    assert snow_labels == []


def test_jira_field_mapper_writes_custom_field_when_env_var_set(monkeypatch):
    """GIVEN JIRA_SNOW_TICKET_FIELD_KEY set WHEN mapping THEN the custom field carries the SNow number."""
    monkeypatch.setenv("JIRA_SNOW_TICKET_FIELD_KEY", "customfield_10200")
    mapper = _make_mapper()

    fields = mapper.map_fields(
        jira_content=_base_jira_content(),
        normalized_ticket=_base_normalized_ticket(source_ticket_number="INC0099999"),
        project_key="SDLC",
    )

    assert fields.get("customfield_10200") == "INC0099999"
    assert "snow-ref:INC0099999" in fields["labels"]


def test_jira_field_mapper_no_custom_field_when_env_var_absent(monkeypatch):
    """GIVEN JIRA_SNOW_TICKET_FIELD_KEY not set WHEN mapping THEN no custom field key is added."""
    monkeypatch.delenv("JIRA_SNOW_TICKET_FIELD_KEY", raising=False)
    mapper = _make_mapper()

    fields = mapper.map_fields(
        jira_content=_base_jira_content(),
        normalized_ticket=_base_normalized_ticket(source_ticket_number="INC0012345"),
        project_key="SDLC",
    )

    custom_keys = [k for k in fields if k.startswith("customfield_") and k != "customfield_10137"]
    assert custom_keys == []


# ── Priority field guard — JIRA_PRIORITY_ENABLED flag ──────────────────────────


class TestJiraPriorityFieldGuard:
    """Guards that the priority field is omitted by default for team-managed projects."""

    def _call_map_fields(self) -> dict:
        mapper = JiraFieldMapper()
        return mapper.map_fields(
            jira_content={
                "summary": "Shipment reliability hardening",
                "markdown_body": "# Shipment reliability hardening",
            },
            normalized_ticket={"category": "logistics", "priority": "High"},
            project_key="SBRO",
            issue_type_name="Story",
        )

    @patch.dict(os.environ, {}, clear=True)
    def test_omits_priority_field_by_default(self):
        """Validates that team-managed projects like SBRO do not receive a priority field by default, preventing HTTP 400."""
        mapped_fields = self._call_map_fields()
        assert "priority" not in mapped_fields

    @patch.dict(os.environ, {"JIRA_PRIORITY_ENABLED": "false"}, clear=False)
    def test_omits_priority_field_when_explicitly_disabled(self):
        """Explicit false is equivalent to default-off; guards are consistent."""
        mapped_fields = self._call_map_fields()
        assert "priority" not in mapped_fields

    @patch.dict(os.environ, {"JIRA_PRIORITY_ENABLED": "true"}, clear=False)
    def test_includes_priority_field_when_enabled(self):
        """Opt-in env var re-enables priority for classic Jira projects that require it."""
        mapped_fields = self._call_map_fields()
        assert "priority" in mapped_fields
        assert "name" in mapped_fields["priority"]


# ── JQL search endpoint version guard ─────────────────────────────────────────


class TestJiraJqlSearchEndpoint:
    """Guards that JQL searches target the v3 endpoint, never the deprecated v2."""

    def _make_client(self) -> JiraApiClient:
        return JiraApiClient(
            base_url="https://example.atlassian.net",
            username="integration-user",
            api_token="integration-token",
        )

    def _fake_response_for(self, issues: list) -> MagicMock:
        fake_response = MagicMock()
        fake_response.read.return_value = json.dumps({"issues": issues}).encode("utf-8")
        fake_response.__enter__ = lambda s: s
        fake_response.__exit__ = MagicMock(return_value=False)
        return fake_response

    def test_jql_search_uses_v3_endpoint(self, monkeypatch):
        """Jira v2 /search endpoint returns HTTP 410 Gone; all searches must use the v3 path."""
        captured_urls: list[str] = []

        def _fake_urlopen(http_request, timeout):
            del timeout
            captured_urls.append(http_request.full_url)
            return self._fake_response_for([])

        monkeypatch.setattr("jira_integration.request.urlopen", _fake_urlopen)
        client = self._make_client()
        client.search_issues("project = SBRO ORDER BY created DESC")

        assert len(captured_urls) == 1
        assert "/rest/api/3/search/jql" in captured_urls[0]

    def test_jql_search_does_not_use_v2_endpoint(self, monkeypatch):
        """Regression guard: the deprecated v2 search endpoint is permanently decommissioned."""
        captured_urls: list[str] = []

        def _fake_urlopen(http_request, timeout):
            del timeout
            captured_urls.append(http_request.full_url)
            return self._fake_response_for([])

        monkeypatch.setattr("jira_integration.request.urlopen", _fake_urlopen)
        client = self._make_client()
        client.search_issues("project = SBRO ORDER BY created DESC")

        assert len(captured_urls) == 1
        assert "/rest/api/2/search" not in captured_urls[0]
