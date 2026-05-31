"""
Live end-to-end test for ServiceNow incident intake and Discord clarification loop.

This test is intentionally opt-in because it performs real network operations:
1. Creates a real ServiceNow incident
2. Waits for the runner to pause and publish PO questions
3. Verifies the Discord question message is posted
4. Waits for a human Discord reply
5. Verifies the stop event resolves in the admin API
"""

from __future__ import annotations

import base64
import json
import os
import time
from datetime import datetime, timezone
from typing import Any
from urllib import parse, request

import pytest
import requests


DEFAULT_ADMIN_API_BASE_URL = "http://localhost:8000"
DEFAULT_INITIAL_QUESTION_WAIT_SECONDS = 600
DEFAULT_HUMAN_RESPONSE_WAIT_SECONDS = 3600
DEFAULT_POLL_INTERVAL_SECONDS = 10


def _is_live_e2e_enabled() -> bool:
    return os.getenv("LIVE_E2E_SERVICENOW_DISCORD", "").strip().lower() in {"1", "true", "yes"}


def _resolve_service_now_instance_url() -> str:
    configured_instance_url = (
        os.getenv("SERVICE_NOW_INSTANCE_URL")
        or os.getenv("SNOW_DEV_ADMIN_URL")
        or os.getenv("SERVICENOW_DEV_URL")
        or ""
    ).strip()
    if not configured_instance_url:
        raise RuntimeError("ServiceNow instance URL is missing. Set SERVICE_NOW_INSTANCE_URL or SNOW_DEV_ADMIN_URL.")

    if "/login.do" in configured_instance_url:
        parsed_instance_url = parse.urlparse(configured_instance_url)
        return f"{parsed_instance_url.scheme}://{parsed_instance_url.netloc}"
    return configured_instance_url.rstrip("/")


def _resolve_service_now_credentials() -> tuple[str, str]:
    service_now_username = (
        os.getenv("SERVICE_NOW_USERNAME")
        or os.getenv("SNOW_DEV_ADMIN_USERNAME")
        or os.getenv("SERVICENOW_DEV_USERNAME")
        or ""
    ).strip()
    service_now_password = (
        os.getenv("SERVICE_NOW_PASSWORD")
        or os.getenv("SNOW_DEV_ADMIN_PASSWORD")
        or os.getenv("SERVICENOW_DEV_PASSWORD")
        or ""
    ).strip()
    if not service_now_username or not service_now_password:
        raise RuntimeError("ServiceNow credentials are missing. Ensure vault auto-injection is active.")
    return service_now_username, service_now_password


def _create_basic_auth_header(username: str, password: str) -> str:
    encoded_credentials = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
    return f"Basic {encoded_credentials}"


def _create_live_incident_record() -> dict[str, str]:
    service_now_base_url = _resolve_service_now_instance_url()
    service_now_username, service_now_password = _resolve_service_now_credentials()
    incident_suffix = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    unique_short_description = f"DBAI LIVE E2E CLARIFICATION TEST {incident_suffix}"
    intentionally_incomplete_description = (
        "Need this soon. Requirements are incomplete. "
        "Please ask follow-up clarification questions."
    )
    request_body = json.dumps(
        {
            "short_description": unique_short_description,
            "description": intentionally_incomplete_description,
            "category": "software",
            "priority": "3",
            "impact": "2",
            "urgency": "2",
        }
    ).encode("utf-8")
    request_headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Authorization": _create_basic_auth_header(service_now_username, service_now_password),
    }
    create_incident_request = request.Request(
        f"{service_now_base_url}/api/now/table/incident",
        data=request_body,
        headers=request_headers,
        method="POST",
    )
    with request.urlopen(create_incident_request, timeout=30) as create_incident_response:
        create_incident_payload = json.loads(create_incident_response.read().decode("utf-8"))
    incident_result = create_incident_payload.get("result") or {}
    incident_number = str(incident_result.get("number") or "").strip()
    incident_sys_id = str(incident_result.get("sys_id") or "").strip()
    if not incident_number or not incident_sys_id:
        raise RuntimeError("ServiceNow incident creation succeeded but number/sys_id was missing in response.")
    return {
        "incident_number": incident_number,
        "incident_sys_id": incident_sys_id,
        "short_description": unique_short_description,
    }


def _fetch_stop_events(admin_api_base_url: str, status_value: str) -> list[dict[str, Any]]:
    response = requests.get(
        f"{admin_api_base_url}/api/stops",
        params={"status": status_value},
        timeout=20,
    )
    response.raise_for_status()
    return list(response.json())


def _wait_for_pending_stop_event(
    admin_api_base_url: str,
    incident_number: str,
    max_wait_seconds: int,
) -> dict[str, Any]:
    started_at = time.monotonic()
    while time.monotonic() - started_at < max_wait_seconds:
        pending_stop_events = _fetch_stop_events(admin_api_base_url, "pending")
        for pending_stop_event in pending_stop_events:
            workflow_name = str(pending_stop_event.get("workflow_name") or "")
            payload = pending_stop_event.get("payload") or {}
            payload_text = json.dumps(payload, sort_keys=True)
            if workflow_name == incident_number or incident_number in payload_text:
                return pending_stop_event
        time.sleep(DEFAULT_POLL_INTERVAL_SECONDS)
    raise TimeoutError(
        f"No pending stop event was created for incident {incident_number} within {max_wait_seconds} seconds."
    )


def _fetch_discord_messages() -> list[dict[str, Any]]:
    discord_bot_token = (os.getenv("DISCORD_BOT_TOKEN") or "").strip()
    discord_channel_id = (os.getenv("DISCORD_CHANNEL_ID") or "").strip()
    if not discord_bot_token or not discord_channel_id:
        raise RuntimeError("Discord bot token/channel id are missing for live E2E verification.")
    response = requests.get(
        f"https://discord.com/api/v10/channels/{discord_channel_id}/messages",
        headers={"Authorization": f"Bot {discord_bot_token}"},
        params={"limit": 100},
        timeout=20,
    )
    response.raise_for_status()
    return list(response.json())


def _wait_for_discord_question_message(checkpoint_id: str, max_wait_seconds: int) -> dict[str, Any]:
    started_at = time.monotonic()
    while time.monotonic() - started_at < max_wait_seconds:
        for discord_message in _fetch_discord_messages():
            message_content = str(discord_message.get("content") or "")
            if checkpoint_id in message_content and "Questions:" in message_content:
                return discord_message
        time.sleep(DEFAULT_POLL_INTERVAL_SECONDS)
    raise TimeoutError(f"No Discord question message found for checkpoint {checkpoint_id}.")


def _wait_for_resolved_stop_event(
    admin_api_base_url: str,
    stop_event_id: str,
    max_wait_seconds: int,
) -> dict[str, Any]:
    started_at = time.monotonic()
    while time.monotonic() - started_at < max_wait_seconds:
        resolved_stop_events = _fetch_stop_events(admin_api_base_url, "resolved")
        for resolved_stop_event in resolved_stop_events:
            if str(resolved_stop_event.get("stop_event_id")) == stop_event_id:
                return resolved_stop_event
        time.sleep(DEFAULT_POLL_INTERVAL_SECONDS)
    raise TimeoutError(
        f"Checkpoint {stop_event_id} was never resolved in admin API within {max_wait_seconds} seconds."
    )


def _require_live_runner_readiness(admin_api_base_url: str) -> None:
    response = requests.get(f"{admin_api_base_url}/api/config", timeout=20)
    response.raise_for_status()


def test_live_servicenow_to_discord_clarification_flow():
    """
    GIVEN a live runner with ServiceNow + Discord configured
    WHEN a real incomplete incident is created
    THEN the workflow posts clarification questions to Discord and resolves after human reply.
    """
    if not _is_live_e2e_enabled():
        pytest.skip("Set LIVE_E2E_SERVICENOW_DISCORD=1 to run this real integration test.")

    admin_api_base_url = os.getenv("LIVE_E2E_ADMIN_API_BASE_URL", DEFAULT_ADMIN_API_BASE_URL).rstrip("/")
    initial_question_wait_seconds = int(
        os.getenv("LIVE_E2E_INITIAL_WAIT_SECONDS", str(DEFAULT_INITIAL_QUESTION_WAIT_SECONDS))
    )
    human_response_wait_seconds = int(
        os.getenv("LIVE_E2E_HUMAN_RESPONSE_WAIT_SECONDS", str(DEFAULT_HUMAN_RESPONSE_WAIT_SECONDS))
    )

    _require_live_runner_readiness(admin_api_base_url)
    created_incident = _create_live_incident_record()
    incident_number = created_incident["incident_number"]

    pending_stop_event = _wait_for_pending_stop_event(
        admin_api_base_url=admin_api_base_url,
        incident_number=incident_number,
        max_wait_seconds=initial_question_wait_seconds,
    )
    checkpoint_identifier = str(
        pending_stop_event.get("checkpoint_id") or pending_stop_event.get("stop_event_id") or ""
    )
    assert checkpoint_identifier, "Pending stop event did not include a checkpoint identifier."

    question_message = _wait_for_discord_question_message(
        checkpoint_id=checkpoint_identifier,
        max_wait_seconds=initial_question_wait_seconds,
    )
    assert "Questions:" in str(question_message.get("content") or "")

    print(
        f"[LIVE-E2E] Incident {incident_number} created and checkpoint {checkpoint_identifier} posted to Discord. "
        f"Reply in Discord with: checkpoint: {checkpoint_identifier} approve <your notes>"
    )

    resolved_stop_event = _wait_for_resolved_stop_event(
        admin_api_base_url=admin_api_base_url,
        stop_event_id=str(pending_stop_event["stop_event_id"]),
        max_wait_seconds=human_response_wait_seconds,
    )
    resolved_action = str(resolved_stop_event.get("resolved_action") or "").strip().lower()
    assert resolved_action in {"approve", "approved", "modify", "modified", "reject", "rejected"}
