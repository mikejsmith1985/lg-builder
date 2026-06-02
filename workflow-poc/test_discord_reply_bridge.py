"""
Tests for the Discord reply bridge that projects chat replies into checkpoint files.
"""

from __future__ import annotations

import json

from admin_console_models import AdminConsoleConfig, RuntimeExperienceConfig
from admin_console_store import AdminConsoleStore
from discord_reply_bridge import DiscordReplyBridge, TeamsReplyBridge, _LLM_CLASSIFY_INTENT_PROMPT


class _FakeDiscordResponse:
    """Minimal response object for Discord REST tests."""

    def __init__(self, payload: list[dict]):
        self.payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> list[dict]:
        return self.payload


class _FakeTeamsResponse:
    """Minimal response object for Teams Graph REST tests."""

    def __init__(self, payload: dict):
        self.payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self.payload


def test_discord_reply_bridge_updates_pending_checkpoint_from_human_message(monkeypatch, tmp_path):
    """GIVEN a checkpoint reply in Discord WHEN the bridge polls THEN the checkpoint file is resolved."""
    checkpoint_id = "checkpoint-456"
    checkpoint_file_path = tmp_path / f"{checkpoint_id}.json"
    checkpoint_file_path.write_text(
        json.dumps(
            {
                "approval_status": "pending",
                "ticket_id": "INC-456",
                "raw_title": "Incident triage",
                "gap_analysis": {"summary": "Need approval", "questions": []},
                "po_questions": ["What is the launch date?"],
            }
        ),
        encoding="utf-8",
    )
    admin_console_store = AdminConsoleStore(database_path=str(tmp_path / "admin.sqlite3"))

    discord_messages = [
        {
            "id": "bot-message",
            "content": f"Checkpoint: `{checkpoint_id}` Questions:\n1. What is the launch date?",
            "author": {"bot": True, "username": "dbai-bot"},
        },
        {
            "id": "human-message",
            "content": f"checkpoint: {checkpoint_id} approve Acceptance criteria: launch on Friday.",
            "author": {"bot": False, "username": "product.owner"},
        },
    ]

    def fake_get(request_url, headers, params, timeout):
        del request_url, headers, params, timeout
        return _FakeDiscordResponse(discord_messages)

    monkeypatch.setattr("discord_reply_bridge.requests.get", fake_get)

    discord_reply_bridge = DiscordReplyBridge(
        bot_token="bot-token",
        channel_id="channel-123",
        admin_console_store=admin_console_store,
    )
    was_resolved = discord_reply_bridge.refresh_checkpoint_resolution(str(tmp_path), checkpoint_id)

    resolved_checkpoint = json.loads(checkpoint_file_path.read_text(encoding="utf-8"))
    stored_stop_event = admin_console_store.get_stop_event(checkpoint_id)

    assert was_resolved is True
    assert resolved_checkpoint["approval_status"] == "approved"
    assert "launch on Friday" in resolved_checkpoint["approval_notes"]
    assert resolved_checkpoint["approval_source"] == "discord"
    assert resolved_checkpoint["approval_responder_name"] == "product.owner"
    assert stored_stop_event is not None
    assert stored_stop_event.workflow_name == "INC-456"
    assert stored_stop_event.payload["po_questions"] == ["What is the launch date?"]
    assert stored_stop_event.payload["approval_source"] == "discord"


def test_discord_reply_bridge_latest_response_policy_accepts_newer_message(monkeypatch, tmp_path):
    """GIVEN latest-response policy WHEN a newer reply arrives THEN checkpoint resolution is overwritten."""
    checkpoint_id = "checkpoint-latest-policy"
    checkpoint_file_path = tmp_path / f"{checkpoint_id}.json"
    checkpoint_file_path.write_text(
        json.dumps(
            {
                "approval_status": "approved",
                "approval_source": "discord",
                "approval_message_id": "discord-old-message",
                "approval_updated_at": "2026-05-28T08:00:00+00:00",
                "ticket_id": "INC-999",
            }
        ),
        encoding="utf-8",
    )
    admin_console_store = AdminConsoleStore(database_path=str(tmp_path / "admin_latest.sqlite3"))
    updated_runtime = RuntimeExperienceConfig().to_dict()
    updated_runtime["is_enabled"] = True
    updated_runtime["conversation_policy"]["primary_channel_platform"] = "discord"
    updated_runtime["conversation_policy"]["multi_response_policy"] = "latest_response_wins"
    admin_console_store.upsert_full_config(
        AdminConsoleConfig(
            config_id="default",
            config_name="Default Runtime",
            runtime=RuntimeExperienceConfig.from_dict(updated_runtime),
        )
    )

    discord_messages = [
        {
            "id": "discord-new-message",
            "content": f"checkpoint: {checkpoint_id} reject Missing security sign-off.",
            "timestamp": "2026-05-28T08:30:00+00:00",
            "author": {"bot": False, "username": "architect.user"},
        },
    ]

    def fake_get(request_url, headers, params, timeout):
        del request_url, headers, params, timeout
        return _FakeDiscordResponse(discord_messages)

    monkeypatch.setattr("discord_reply_bridge.requests.get", fake_get)
    discord_reply_bridge = DiscordReplyBridge(
        bot_token="bot-token",
        channel_id="channel-123",
        admin_console_store=admin_console_store,
    )

    was_resolved = discord_reply_bridge.refresh_checkpoint_resolution(str(tmp_path), checkpoint_id)
    resolved_checkpoint = json.loads(checkpoint_file_path.read_text(encoding="utf-8"))

    assert was_resolved is True
    assert resolved_checkpoint["approval_status"] == "rejected"
    assert resolved_checkpoint["approval_message_id"] == "discord-new-message"


def test_teams_reply_bridge_resolves_checkpoint_from_graph_message(monkeypatch, tmp_path):
    """GIVEN Teams channel reply WHEN bridge polls Graph THEN checkpoint file is resolved."""
    checkpoint_id = "checkpoint-teams-123"
    checkpoint_file_path = tmp_path / f"{checkpoint_id}.json"
    checkpoint_file_path.write_text(
        json.dumps({"approval_status": "pending", "ticket_id": "INC-321"}),
        encoding="utf-8",
    )

    teams_messages = {
        "value": [
            {
                "id": "teams-human-message",
                "createdDateTime": "2026-05-28T09:15:00+00:00",
                "body": {"content": f"<p>checkpoint: {checkpoint_id} approve Ready for delivery</p>"},
                "from": {"user": {"displayName": "Teams Product Owner"}},
            }
        ]
    }

    def fake_get(request_url, headers, params, timeout):
        del request_url, headers, params, timeout
        return _FakeTeamsResponse(teams_messages)

    monkeypatch.setattr("discord_reply_bridge.requests.get", fake_get)
    teams_reply_bridge = TeamsReplyBridge(
        access_token="graph-token",
        team_id="team-id",
        channel_id="channel-id",
    )

    was_resolved = teams_reply_bridge.refresh_checkpoint_resolution(str(tmp_path), checkpoint_id)
    resolved_checkpoint = json.loads(checkpoint_file_path.read_text(encoding="utf-8"))

    assert was_resolved is True
    assert resolved_checkpoint["approval_status"] == "approved"
    assert resolved_checkpoint["approval_source"] == "teams"


def test_unrecognized_discord_reply_is_not_auto_approved():
    """GIVEN a reply that contains no approve/modify/reject keyword WHEN status is derived THEN it is 'pending', not 'approved'."""
    bridge = DiscordReplyBridge(bot_token="tok", channel_id="ch")
    assert bridge._derive_approval_status("Can you reword this question I don't understand what you need?") == "pending"
    assert bridge._derive_approval_status("What does acceptance criteria mean here?") == "pending"
    assert bridge._derive_approval_status("") == "pending"


def test_unrecognized_discord_reply_without_llm_stays_pending_and_posts_hint(monkeypatch, tmp_path):
    """GIVEN an unrecognized reply and no LLM WHEN the bridge polls THEN the checkpoint stays pending and a hint is posted."""
    checkpoint_id = "chk-unrecog-999"
    checkpoint_file_path = tmp_path / f"{checkpoint_id}.json"
    checkpoint_file_path.write_text(
        json.dumps({
            "approval_status": "pending",
            "ticket_id": "INC-999",
            "gap_analysis": {"questions": [{"question_text": "What business impact will this deliver?"}], "summary": "x"},
        }),
        encoding="utf-8",
    )

    discord_messages = [
        {
            "id": "msg-unclear",
            "timestamp": "2026-05-30T10:00:00+00:00",
            "content": f"Can you reword this question {checkpoint_id} I don't understand",
            "author": {"bot": False, "username": "product_owner"},
        }
    ]
    posted_messages: list[str] = []

    def fake_get(request_url, headers, params, timeout):
        return _FakeDiscordResponse(discord_messages)

    def fake_post(request_url, headers, data, timeout):
        posted_messages.append(json.loads(data.decode())["content"])
        return _FakeDiscordResponse([])

    monkeypatch.setattr("discord_reply_bridge.requests.get", fake_get)
    monkeypatch.setattr("discord_reply_bridge.requests.post", fake_post)

    bridge = DiscordReplyBridge(bot_token="tok", channel_id="ch", llm_text_client=None)
    was_resolved = bridge.refresh_checkpoint_resolution(str(tmp_path), checkpoint_id)

    checkpoint_after = json.loads(checkpoint_file_path.read_text(encoding="utf-8"))
    assert was_resolved is False
    assert checkpoint_after["approval_status"] == "pending"
    assert len(posted_messages) == 1
    assert "approve" in posted_messages[0].lower()


def test_clarification_reply_with_llm_rephrases_question_and_stays_pending(monkeypatch, tmp_path):
    """GIVEN a 'can you reword' reply and an LLM WHEN the bridge polls THEN a rephrased question is posted and the checkpoint stays pending."""
    checkpoint_id = "chk-clarify-007"
    checkpoint_file_path = tmp_path / f"{checkpoint_id}.json"
    checkpoint_file_path.write_text(
        json.dumps({
            "approval_status": "pending",
            "ticket_id": "INC-007",
            "gap_analysis": {
                "questions": [{"question_text": "What specific business impact should this change deliver?"}],
                "summary": "Need more info",
            },
        }),
        encoding="utf-8",
    )

    discord_messages = [
        {
            "id": "msg-clarify-007",
            "timestamp": "2026-05-30T11:00:00+00:00",
            "content": f"{checkpoint_id} Can you reword this question I don't understand what you need?",
            "author": {"bot": False, "username": "stakeholder"},
        }
    ]
    posted_messages: list[str] = []
    llm_call_log: list[str] = []

    class FakeLlmTextClient:
        def generate_text(self, prompt: str) -> str:
            llm_call_log.append(prompt)
            if "Classify the intent" in prompt:
                return "CLARIFY"
            return "In plain terms: what measurable improvement will this change create for the business?"

    def fake_get(request_url, headers, params, timeout):
        return _FakeDiscordResponse(discord_messages)

    def fake_post(request_url, headers, data, timeout):
        posted_messages.append(json.loads(data.decode())["content"])
        return _FakeDiscordResponse([])

    monkeypatch.setattr("discord_reply_bridge.requests.get", fake_get)
    monkeypatch.setattr("discord_reply_bridge.requests.post", fake_post)

    bridge = DiscordReplyBridge(bot_token="tok", channel_id="ch", llm_text_client=FakeLlmTextClient())
    was_resolved = bridge.refresh_checkpoint_resolution(str(tmp_path), checkpoint_id)

    checkpoint_after = json.loads(checkpoint_file_path.read_text(encoding="utf-8"))
    assert was_resolved is False
    assert checkpoint_after["approval_status"] == "pending"
    assert len(posted_messages) == 1
    assert "plain terms" in posted_messages[0] or "rephrase" in posted_messages[0].lower()
    assert len(llm_call_log) == 2  # classify call + rephrase call


def test_clarification_hint_is_only_posted_once_per_message(monkeypatch, tmp_path):
    """GIVEN repeated polls for the same unrecognized message WHEN the bridge polls twice THEN the hint is only posted once."""
    checkpoint_id = "chk-once-111"
    checkpoint_file_path = tmp_path / f"{checkpoint_id}.json"
    checkpoint_file_path.write_text(
        json.dumps({"approval_status": "pending", "ticket_id": "INC-111", "gap_analysis": {"questions": [], "summary": "x"}}),
        encoding="utf-8",
    )

    discord_messages = [
        {
            "id": "msg-same-111",
            "timestamp": "2026-05-30T12:00:00+00:00",
            "content": f"what does this mean {checkpoint_id}",
            "author": {"bot": False, "username": "user"},
        }
    ]
    posted_messages: list[str] = []

    def fake_get(request_url, headers, params, timeout):
        return _FakeDiscordResponse(discord_messages)

    def fake_post(request_url, headers, data, timeout):
        posted_messages.append(json.loads(data.decode())["content"])
        return _FakeDiscordResponse([])

    monkeypatch.setattr("discord_reply_bridge.requests.get", fake_get)
    monkeypatch.setattr("discord_reply_bridge.requests.post", fake_post)

    bridge = DiscordReplyBridge(bot_token="tok", channel_id="ch", llm_text_client=None)
    bridge.refresh_checkpoint_resolution(str(tmp_path), checkpoint_id)
    bridge.refresh_checkpoint_resolution(str(tmp_path), checkpoint_id)

    assert len(posted_messages) == 1


# ── _answer_embedded_questions ────────────────────────────────────────────────

def test_answer_embedded_questions_posts_answers_when_llm_detects_questions(monkeypatch, tmp_path):
    """GIVEN a MODIFY reply that contains a back-question WHEN processed THEN the LLM answers it inline."""
    checkpoint_id = "chk-embed-001"
    checkpoint_file_path = tmp_path / f"{checkpoint_id}.json"
    checkpoint_payload = {
        "approval_status": "pending",
        "ticket_id": "INC-001",
        "raw_title": "Enable Slack expense approvals",
        "raw_description": "Route Workday expense approvals to Slack for North America managers.",
        "gap_analysis": {
            "questions": [{"question_text": "What authentication method should be used?"}],
            "summary": "Need auth details",
        },
    }
    checkpoint_file_path.write_text(json.dumps(checkpoint_payload), encoding="utf-8")

    po_reply = (
        f"{checkpoint_id} Modify — the approval limit is $500. "
        "Can you explain the pros and cons of OAuth vs a service account for this integration?"
    )
    discord_messages = [
        {
            "id": "msg-modify-embed",
            "timestamp": "2026-05-30T15:00:00+00:00",
            "content": po_reply,
            "author": {"bot": False, "username": "po_user"},
        }
    ]
    posted_payloads: list[dict] = []
    llm_call_prompts: list[str] = []

    class FakeLlmClient:
        def generate_text(self, prompt: str) -> str:
            llm_call_prompts.append(prompt)
            if "Classify the intent" in prompt:
                return "MODIFY"
            if "Does their response contain any questions" in prompt:
                return (
                    "Q: What are the pros and cons of OAuth vs a service account?\n"
                    "A: For this Workday-to-Slack integration, a service account is simpler to "
                    "maintain long-term since individual manager OAuth tokens expire and require "
                    "re-auth, while a service account provides stable access across all managers."
                )
            return "NONE"

    def fake_get(url, headers, params, timeout):
        return _FakeDiscordResponse(discord_messages)

    def fake_post(url, headers, data, timeout):
        posted_payloads.append(json.loads(data.decode()))
        return _FakeDiscordResponse([])

    monkeypatch.setattr("discord_reply_bridge.requests.get", fake_get)
    monkeypatch.setattr("discord_reply_bridge.requests.post", fake_post)

    bridge = DiscordReplyBridge(bot_token="tok", channel_id="ch", llm_text_client=FakeLlmClient())
    was_resolved = bridge.refresh_checkpoint_resolution(str(tmp_path), checkpoint_id)

    assert was_resolved is True
    # Two posts expected: one answering the embedded question, one acknowledgment reply
    assert len(posted_payloads) == 2
    combined_content = " ".join(p["content"] for p in posted_payloads)
    assert "service account" in combined_content or "OAuth" in combined_content
    # LLM was called for intent classification AND embedded question answering
    assert any("Classify the intent" in p for p in llm_call_prompts)
    assert any("Does their response contain any questions" in p for p in llm_call_prompts)


def test_answer_embedded_questions_skips_post_when_llm_returns_none(monkeypatch, tmp_path):
    """GIVEN a MODIFY reply with no back-questions WHEN processed THEN no extra message is posted."""
    checkpoint_id = "chk-no-embed-002"
    checkpoint_file_path = tmp_path / f"{checkpoint_id}.json"
    checkpoint_file_path.write_text(
        json.dumps({
            "approval_status": "pending",
            "ticket_id": "INC-002",
            "raw_title": "Expense approval",
            "raw_description": "Route approvals to Slack.",
            "gap_analysis": {"questions": [{"question_text": "What is the approval limit?"}], "summary": "x"},
        }),
        encoding="utf-8",
    )

    discord_messages = [
        {
            "id": "msg-clean-modify",
            "timestamp": "2026-05-30T15:01:00+00:00",
            "content": f"{checkpoint_id} Modify — the approval limit is $500 and escalation is 3 days.",
            "author": {"bot": False, "username": "po_user"},
        }
    ]
    posted_payloads: list[dict] = []

    class FakeLlmClient:
        def generate_text(self, prompt: str) -> str:
            if "Classify the intent" in prompt:
                return "MODIFY"
            return "NONE"  # No embedded questions

    monkeypatch.setattr("discord_reply_bridge.requests.get", lambda *a, **kw: _FakeDiscordResponse(discord_messages))
    monkeypatch.setattr("discord_reply_bridge.requests.post", lambda url, headers, data, timeout: (
        posted_payloads.append(json.loads(data.decode())) or _FakeDiscordResponse([])
    ))

    bridge = DiscordReplyBridge(bot_token="tok", channel_id="ch", llm_text_client=FakeLlmClient())
    was_resolved = bridge.refresh_checkpoint_resolution(str(tmp_path), checkpoint_id)

    assert was_resolved is True
    # Only the acknowledgment reply — no embedded question answer
    assert len(posted_payloads) == 1
    assert "processing" in posted_payloads[0]["content"].lower() or "got it" in posted_payloads[0]["content"].lower()


def test_post_bot_message_includes_message_reference_when_reply_to_id_given(monkeypatch):
    """GIVEN a reply_to_message_id WHEN posting THEN Discord payload includes message_reference."""
    posted_payload: list[dict] = []

    def fake_post(url, headers, data, timeout):
        posted_payload.append(json.loads(data.decode()))
        return _FakeDiscordResponse([])

    monkeypatch.setattr("discord_reply_bridge.requests.post", fake_post)

    bridge = DiscordReplyBridge(bot_token="tok", channel_id="ch")
    bridge.post_bot_message("Got it!", reply_to_message_id="discord-msg-id-999")

    assert len(posted_payload) == 1
    assert posted_payload[0]["message_reference"]["message_id"] == "discord-msg-id-999"
    assert posted_payload[0]["content"] == "Got it!"


def test_resolve_checkpoint_posts_acknowledgment_via_workflow_webhook_not_po_identity(monkeypatch, tmp_path):
    """GIVEN a configured workflow webhook WHEN a checkpoint resolves THEN the system acknowledgment
    is posted via the webhook (workflow identity) — NOT via the PO bot token — so the Product Owner
    never appears to speak the system's line."""
    system_webhook_url = "https://discord.test/api/webhooks/workflow/abc123"
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", system_webhook_url)

    checkpoint_id = "chk-ack-003"
    checkpoint_file_path = tmp_path / f"{checkpoint_id}.json"
    checkpoint_file_path.write_text(
        json.dumps({
            "approval_status": "pending",
            "ticket_id": "INC-003",
            "gap_analysis": {"questions": [], "summary": "x"},
        }),
        encoding="utf-8",
    )

    discord_messages = [
        {
            "id": "user-msg-ack-id",
            "timestamp": "2026-05-30T15:02:00+00:00",
            "content": f"approve looks good {checkpoint_id}",
            "author": {"bot": False, "username": "po_user"},
        }
    ]
    posted_calls: list[dict] = []

    monkeypatch.setattr("discord_reply_bridge.requests.get", lambda *a, **kw: _FakeDiscordResponse(discord_messages))
    monkeypatch.setattr("discord_reply_bridge.requests.post", lambda url, headers, data, timeout: (
        posted_calls.append({"url": url, "payload": json.loads(data.decode()), "headers": headers}) or _FakeDiscordResponse([])
    ))

    bridge = DiscordReplyBridge(bot_token="tok", channel_id="ch", llm_text_client=None)
    was_resolved = bridge.refresh_checkpoint_resolution(str(tmp_path), checkpoint_id)

    assert was_resolved is True
    assert len(posted_calls) == 1
    acknowledgment_call = posted_calls[0]
    # The acknowledgment goes to the workflow webhook, not the PO bot's channel endpoint.
    assert acknowledgment_call["url"] == system_webhook_url
    assert "/channels/" not in acknowledgment_call["url"]
    # Webhook posts carry no bot Authorization header and no PO-thread message_reference.
    assert "Authorization" not in acknowledgment_call["headers"]
    assert "message_reference" not in acknowledgment_call["payload"]
    assert "processing" in acknowledgment_call["payload"]["content"].lower()


def test_workflow_system_message_falls_back_to_bot_token_when_no_webhook(monkeypatch):
    """GIVEN no workflow webhook configured WHEN posting a system message THEN it falls back to the
    bot-token channel post (correct for real deployments where the bridge bot is a system identity)."""
    monkeypatch.delenv("DISCORD_WEBHOOK_URL", raising=False)
    posted_calls: list[dict] = []
    monkeypatch.setattr("discord_reply_bridge.requests.post", lambda url, headers, data, timeout: (
        posted_calls.append({"url": url, "headers": headers, "payload": json.loads(data.decode())}) or _FakeDiscordResponse([])
    ))

    bridge = DiscordReplyBridge(bot_token="tok", channel_id="ch")
    bridge.post_workflow_system_message("system note")

    assert len(posted_calls) == 1
    assert "/channels/ch/messages" in posted_calls[0]["url"]
    assert posted_calls[0]["headers"]["Authorization"] == "Bot tok"
    assert posted_calls[0]["payload"]["content"] == "system note"


# ── Multi-cycle po_responses accumulation ────────────────────────────────────

import pytest
import tempfile
from langgraph_orchestrator import LangGraphWorkflowOrchestrator, FileStateCheckpointer


def _build_minimal_jira_content_for_bridge(ticket_id: str) -> dict:
    return {
        "title": ticket_id,
        "description": "Generated Jira story",
        "story_points": 3,
        "acceptance_criteria": ["Criterion 1"],
        "technical_notes": "None",
        "labels": [],
        "epic_link": None,
        "priority": "Medium",
    }


@pytest.mark.asyncio
async def test_po_responses_accumulate_across_multiple_hitl_cycles():
    """GIVEN two consecutive resume calls WHEN po_responses is set THEN both responses are preserved."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        not_ready_validation = {
            "success": True,
            "validation_result": {
                "is_ready": False,
                "business_value_found": False,
                "user_persona_identified": False,
                "acceptance_criteria_explicit": False,
                "system_constraints_identified": True,
                "missing_criteria": ["Business Value", "User Persona"],
                "justification": "Ticket not ready.",
                "criteria_details": [],
            },
        }
        ready_validation = {
            "success": True,
            "validation_result": {
                "is_ready": True,
                "business_value_found": True,
                "user_persona_identified": True,
                "acceptance_criteria_explicit": True,
                "system_constraints_identified": True,
                "missing_criteria": [],
                "justification": "All criteria met.",
                "criteria_details": [],
            },
        }

        class _CycleAwareValidatorService:
            """Returns not_ready on first call, ready on subsequent calls."""
            def __init__(self):
                self._call_count = 0

            async def process_request(self, request_data: dict) -> dict:
                self._call_count += 1
                if self._call_count == 1:
                    return not_ready_validation
                return ready_validation

        from test_langgraph_orchestrator import StaticAsyncService, _build_minimal_jira_content

        validator = _CycleAwareValidatorService()
        orchestrator = LangGraphWorkflowOrchestrator(
            intake_service=StaticAsyncService([{
                "success": True,
                "normalized_data": {
                    "title": "Slack expense approvals",
                    "description": "Route approvals to Slack.",
                    "priority": "Medium",
                    "category": "workflow",
                    "requester_name": "Test User",
                    "requester_role": "Product Owner",
                    "additional_metadata": {},
                },
                "ticket_id": "INC-ACCUM-001",
            }]),
            validator_service=validator,
            gap_service=StaticAsyncService([{
                "success": True,
                "gap_analysis": {
                    "has_gaps": True,
                    "questions": [{"question_text": "What is the business value?", "related_criterion": "Business Value", "priority": 1}],
                    "questions_json_array": ["What is the business value?"],
                    "summary": "Needs business value",
                },
            }]),
            jira_service=StaticAsyncService([{"success": True, "jira_content": _build_minimal_jira_content("INC-ACCUM-001")}]),
            state_checkpointer=FileStateCheckpointer(checkpoint_directory=tmp_dir),
        )

        first_run = await orchestrator.run_workflow(ticket_identifier="INC-ACCUM-001")
        assert first_run.is_interrupted is True

        # Cycle 1 resume
        resumed_once = await orchestrator.resume_workflow(
            run_id=first_run.run_id,
            product_owner_response_text="The business value is a 20% reduction in approval time.",
        )
        # At this point ticket should complete since validator returns ready on 2nd call
        assert resumed_once.route_name == "ready_path"

        # Verify po_responses was set correctly on the ticket state
        persisted_state = orchestrator.state_checkpointer.load_state(first_run.run_id)
        assert persisted_state is not None
        po_responses = persisted_state.get("po_responses") or ""
        assert "20% reduction in approval time" in po_responses


@pytest.mark.asyncio
async def test_po_responses_append_separator_on_second_cycle():
    """GIVEN two resume calls WHEN both complete THEN po_responses contains both with separator."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        call_count = {"n": 0}

        class _TwoCycleValidator:
            async def process_request(self, request_data: dict) -> dict:
                call_count["n"] += 1
                is_ready = call_count["n"] >= 3  # Not ready for first 2 validation calls
                return {
                    "success": True,
                    "validation_result": {
                        "is_ready": is_ready,
                        "business_value_found": is_ready,
                        "user_persona_identified": is_ready,
                        "acceptance_criteria_explicit": is_ready,
                        "system_constraints_identified": True,
                        "missing_criteria": [] if is_ready else ["Business Value"],
                        "justification": "All met." if is_ready else "Missing business value.",
                        "criteria_details": [],
                    },
                }

        from test_langgraph_orchestrator import StaticAsyncService, _build_minimal_jira_content

        orchestrator = LangGraphWorkflowOrchestrator(
            intake_service=StaticAsyncService([{
                "success": True,
                "normalized_data": {
                    "title": "Two-cycle ticket",
                    "description": "Needs two rounds.",
                    "priority": "Medium",
                    "category": "workflow",
                    "requester_name": "Tester",
                    "requester_role": "PO",
                    "additional_metadata": {},
                },
                "ticket_id": "INC-2CYCLE",
            }]),
            validator_service=_TwoCycleValidator(),
            gap_service=StaticAsyncService([
                {
                    "success": True,
                    "gap_analysis": {
                        "has_gaps": True,
                        "questions": [{"question_text": "Q1?", "related_criterion": "Business Value", "priority": 1}],
                        "questions_json_array": ["Q1?"],
                        "summary": "Need value",
                    },
                },
                {
                    "success": True,
                    "gap_analysis": {
                        "has_gaps": True,
                        "questions": [{"question_text": "Q2?", "related_criterion": "Business Value", "priority": 1}],
                        "questions_json_array": ["Q2?"],
                        "summary": "Still need value",
                    },
                },
            ]),
            jira_service=StaticAsyncService([{"success": True, "jira_content": _build_minimal_jira_content("INC-2CYCLE")}]),
            state_checkpointer=FileStateCheckpointer(checkpoint_directory=tmp_dir),
        )

        first_run = await orchestrator.run_workflow(ticket_identifier="INC-2CYCLE")
        assert first_run.is_interrupted is True

        second_run = await orchestrator.resume_workflow(
            run_id=first_run.run_id,
            product_owner_response_text="Cycle 1 answer: saves 20 hours per week.",
        )
        assert second_run.is_interrupted is True

        third_run = await orchestrator.resume_workflow(
            run_id=first_run.run_id,
            product_owner_response_text="Cycle 2 answer: target is the finance team.",
        )
        assert third_run.route_name == "ready_path"

        # Both responses must be preserved in po_responses with the separator
        persisted = orchestrator.state_checkpointer.load_state(first_run.run_id)
        po_responses = persisted.get("po_responses") or ""
        assert "Cycle 1 answer" in po_responses
        assert "Cycle 2 answer" in po_responses
        assert "---" in po_responses
