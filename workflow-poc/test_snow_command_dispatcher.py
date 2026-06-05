"""
Unit tests for the SnowCommandDispatcher — the orchestrator that ties polling + creation + reply.

All external dependencies (ChatCommandListener, ServiceNowApiClient) are faked in-process.
Covers: successful creation + reply, API failure → error reply, multi-listener dispatch, empty poll.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest

from chat_command_listener import IncidentCreationRequest


# ── Test doubles ──────────────────────────────────────────────────────────────


def _make_creation_request(
    message_id: str = "msg001",
    short_description: str = "Login broken",
    description: str = "Users cannot sign in",
    priority_code: str = "2",
    category: str = "software",
    requester_display_name: str = "Alice",
) -> IncidentCreationRequest:
    return IncidentCreationRequest(
        message_id=message_id,
        short_description=short_description,
        description=description,
        priority_code=priority_code,
        category=category,
        requester_display_name=requester_display_name,
    )


class FakeCommandListener:
    """
    Fake ChatCommandListener that returns canned creation requests and records replies.
    Proves the dispatcher is platform-agnostic — it never touches Discord directly.
    """

    def __init__(self, creation_requests: list[IncidentCreationRequest] | None = None):
        self._creation_requests = creation_requests or []
        self.posted_replies: list[tuple[str, str]] = []  # (message_id, reply_text)

    def poll_for_create_commands(self) -> list[IncidentCreationRequest]:
        return list(self._creation_requests)

    def post_reply(self, message_id: str, reply_text: str) -> None:
        self.posted_replies.append((message_id, reply_text))


class FakeServiceNowApiClient:
    """Fake ServiceNowApiClient with a controllable create_incident response."""

    def __init__(
        self,
        created_record: dict[str, Any] | None = None,
        should_raise: Exception | None = None,
    ):
        self._created_record = created_record or {
            "sys_id": "abc123",
            "number": "INC0099999",
        }
        self._should_raise = should_raise
        self.instance_base_url = "https://dev275188.service-now.com"
        self.create_incident_calls: list[dict[str, Any]] = []

    def create_incident(
        self,
        short_description: str,
        description: str = "",
        priority_code: str = "3",
        category: str = "software",
    ) -> dict[str, Any]:
        self.create_incident_calls.append(
            {
                "short_description": short_description,
                "description": description,
                "priority_code": priority_code,
                "category": category,
            }
        )
        if self._should_raise is not None:
            raise self._should_raise
        return self._created_record


# ── Tests ─────────────────────────────────────────────────────────────────────


def test_dispatcher_creates_incident_and_posts_success_reply() -> None:
    """GIVEN a pending !snow command WHEN dispatched THEN incident is created and success reply is posted."""
    from snow_command_dispatcher import SnowCommandDispatcher

    fake_listener = FakeCommandListener([_make_creation_request()])
    fake_client = FakeServiceNowApiClient()
    dispatcher = SnowCommandDispatcher(
        command_listeners=[fake_listener],
        snow_api_client=fake_client,
    )

    results = dispatcher.process_pending_commands()

    assert len(results) == 1
    assert results[0].incident_number == "INC0099999"
    assert results[0].incident_sys_id == "abc123"
    assert "dev275188.service-now.com" in results[0].incident_url

    # Verify reply was posted back to the correct message
    assert len(fake_listener.posted_replies) == 1
    reply_message_id, reply_text = fake_listener.posted_replies[0]
    assert reply_message_id == "msg001"
    assert "INC0099999" in reply_text
    assert "dev275188.service-now.com" in reply_text


def test_dispatcher_passes_all_fields_to_snow_client() -> None:
    """GIVEN a creation request with all fields WHEN dispatched THEN client receives exact field values."""
    from snow_command_dispatcher import SnowCommandDispatcher

    creation_request = _make_creation_request(
        short_description="CPU spike on prod-02",
        description="100% CPU for 15 minutes",
        priority_code="1",
        category="Infrastructure",
    )
    fake_listener = FakeCommandListener([creation_request])
    fake_client = FakeServiceNowApiClient()
    dispatcher = SnowCommandDispatcher(
        command_listeners=[fake_listener],
        snow_api_client=fake_client,
    )

    dispatcher.process_pending_commands()

    assert len(fake_client.create_incident_calls) == 1
    call = fake_client.create_incident_calls[0]
    assert call["short_description"] == "CPU spike on prod-02"
    assert call["description"] == "100% CPU for 15 minutes"
    assert call["priority_code"] == "1"
    assert call["category"] == "Infrastructure"


def test_dispatcher_posts_error_reply_when_snow_creation_fails() -> None:
    """GIVEN a ServiceNow API failure WHEN dispatched THEN an error reply is posted (no exception raised)."""
    from snow_command_dispatcher import SnowCommandDispatcher
    from intake_logic import ServiceNowApiError

    fake_listener = FakeCommandListener([_make_creation_request()])
    fake_client = FakeServiceNowApiClient(
        should_raise=ServiceNowApiError("ServiceNow API request failed with status 401.")
    )
    dispatcher = SnowCommandDispatcher(
        command_listeners=[fake_listener],
        snow_api_client=fake_client,
    )

    results = dispatcher.process_pending_commands()

    assert results == []  # No successful results
    assert len(fake_listener.posted_replies) == 1
    _, error_reply = fake_listener.posted_replies[0]
    assert "❌" in error_reply
    assert "401" in error_reply


def test_dispatcher_processes_all_listeners() -> None:
    """GIVEN two listeners each with a pending command WHEN dispatched THEN both incidents are created."""
    from snow_command_dispatcher import SnowCommandDispatcher

    listener_a = FakeCommandListener([_make_creation_request(message_id="msg-a")])
    listener_b = FakeCommandListener([_make_creation_request(message_id="msg-b")])
    fake_client = FakeServiceNowApiClient()
    dispatcher = SnowCommandDispatcher(
        command_listeners=[listener_a, listener_b],
        snow_api_client=fake_client,
    )

    results = dispatcher.process_pending_commands()

    assert len(results) == 2
    assert len(fake_client.create_incident_calls) == 2
    assert len(listener_a.posted_replies) == 1
    assert len(listener_b.posted_replies) == 1


def test_dispatcher_returns_empty_when_no_pending_commands() -> None:
    """GIVEN no pending commands WHEN dispatched THEN empty results and no API calls."""
    from snow_command_dispatcher import SnowCommandDispatcher

    fake_listener = FakeCommandListener([])
    fake_client = FakeServiceNowApiClient()
    dispatcher = SnowCommandDispatcher(
        command_listeners=[fake_listener],
        snow_api_client=fake_client,
    )

    results = dispatcher.process_pending_commands()

    assert results == []
    assert fake_client.create_incident_calls == []
    assert fake_listener.posted_replies == []


def test_dispatcher_result_contains_creation_request() -> None:
    """GIVEN a successful creation WHEN result examined THEN the original request is attached."""
    from snow_command_dispatcher import SnowCommandDispatcher

    creation_request = _make_creation_request(requester_display_name="Bob")
    fake_listener = FakeCommandListener([creation_request])
    dispatcher = SnowCommandDispatcher(
        command_listeners=[fake_listener],
        snow_api_client=FakeServiceNowApiClient(),
    )

    results = dispatcher.process_pending_commands()

    assert results[0].creation_request.requester_display_name == "Bob"
