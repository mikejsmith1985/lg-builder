"""
Orchestrates ServiceNow incident creation from chat command listeners.

Polls all configured chat platforms for !snow incident commands, creates the incidents
in ServiceNow through ServiceNowApiClient, and posts reply messages with incident URLs.
Adding a new chat platform requires only a new ChatCommandListener implementation —
this dispatcher and the ServiceNow client are never modified.
"""

from __future__ import annotations

from typing import Optional

from chat_command_listener import ChatCommandListener, IncidentCreationRequest, IncidentCreationResult
from intake_logic import ServiceNowApiClient


INCIDENT_URL_TEMPLATE = "{instance_base_url}/nav_to.do?uri=incident.do?number={incident_number}"
REPLY_SUCCESS_TEMPLATE = "✅ Created {incident_number}\n{incident_url}"
REPLY_FAILURE_TEMPLATE = "❌ Failed to create incident: {error_message}"


class SnowCommandDispatcher:
    """
    Polls chat platforms for !snow incident commands and creates ServiceNow incidents.

    Platform-agnostic: depends only on ChatCommandListener protocol, not on
    Discord/Teams/Slack/Webex SDKs directly. To add a platform, implement
    ChatCommandListener and pass an instance to the constructor.
    """

    def __init__(
        self,
        command_listeners: list[ChatCommandListener],
        snow_api_client: Optional[ServiceNowApiClient] = None,
    ):
        self._command_listeners = command_listeners
        self._snow_api_client = snow_api_client or ServiceNowApiClient()

    def process_pending_commands(self) -> list[IncidentCreationResult]:
        """
        Poll all registered listeners, create incidents for new commands, and post replies.

        Returns successfully created results for audit logging. Commands that fail to
        create an incident still receive an error reply — the exception is not re-raised.
        """
        all_results: list[IncidentCreationResult] = []

        for command_listener in self._command_listeners:
            for creation_request in command_listener.poll_for_create_commands():
                result = self._create_and_reply(command_listener, creation_request)
                if result is not None:
                    all_results.append(result)

        return all_results

    def _create_and_reply(
        self,
        command_listener: ChatCommandListener,
        creation_request: IncidentCreationRequest,
    ) -> Optional[IncidentCreationResult]:
        try:
            created_record = self._snow_api_client.create_incident(
                short_description=creation_request.short_description,
                description=creation_request.description,
                priority_code=creation_request.priority_code,
                category=creation_request.category,
            )
            incident_number = created_record.get("number", "")
            incident_sys_id = created_record.get("sys_id", "")
            incident_url = INCIDENT_URL_TEMPLATE.format(
                instance_base_url=self._snow_api_client.instance_base_url,
                incident_number=incident_number,
            )
            command_listener.post_reply(
                creation_request.message_id,
                REPLY_SUCCESS_TEMPLATE.format(
                    incident_number=incident_number,
                    incident_url=incident_url,
                ),
            )
            return IncidentCreationResult(
                incident_number=incident_number,
                incident_sys_id=incident_sys_id,
                incident_url=incident_url,
                creation_request=creation_request,
            )
        except Exception as creation_error:
            command_listener.post_reply(
                creation_request.message_id,
                REPLY_FAILURE_TEMPLATE.format(error_message=str(creation_error)),
            )
            return None


def build_snow_command_dispatcher_from_environment() -> Optional[SnowCommandDispatcher]:
    """
    Assembles a SnowCommandDispatcher from whichever chat platforms are configured.

    Returns None when no platform credentials are present, so callers can skip the
    dispatcher in environments where the feature is not deployed.
    """
    from discord_command_listener import build_discord_command_listener_from_environment

    active_listeners: list[ChatCommandListener] = []

    discord_listener = build_discord_command_listener_from_environment()
    if discord_listener is not None:
        active_listeners.append(discord_listener)

    if not active_listeners:
        return None

    return SnowCommandDispatcher(command_listeners=active_listeners)
