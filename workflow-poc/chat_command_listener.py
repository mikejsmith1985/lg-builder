"""
Platform-agnostic protocol for receiving ServiceNow incident-creation commands from chat.

Decouples the SnowCommandDispatcher from any specific chat platform so Discord, Teams,
Slack, and Webex all slot in without touching the dispatch logic.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable


@dataclass
class IncidentCreationRequest:
    """A parsed !snow incident command received from a chat message."""

    message_id: str
    short_description: str
    description: str
    # ServiceNow priority field code: "1"=Critical "2"=High "3"=Medium "4"=Low
    priority_code: str
    category: str
    requester_display_name: str


@dataclass
class IncidentCreationResult:
    """Result of a successful ServiceNow incident creation, used to compose the chat reply."""

    incident_number: str
    incident_sys_id: str
    incident_url: str
    creation_request: IncidentCreationRequest


@runtime_checkable
class ChatCommandListener(Protocol):
    """
    Platform-agnostic seam for receiving !snow incident commands and posting results.

    Every chat platform (Discord, Teams, Slack, Webex) implements this two-method interface.
    The SnowCommandDispatcher depends only on this protocol — never on a specific platform SDK.
    """

    def poll_for_create_commands(self) -> list[IncidentCreationRequest]:
        """
        Return unprocessed !snow incident commands from the configured channel.

        Implementations must track processed message IDs to prevent reprocessing the same
        command on successive polls. Returns an empty list when no new commands are present.
        """
        ...

    def post_reply(self, message_id: str, reply_text: str) -> None:
        """
        Post a reply to the originating chat message so the requester sees the incident URL.

        Platforms that support thread-linked replies (Discord reply, Teams reply) should use
        them so the response is contextually linked to the command.
        """
        ...
