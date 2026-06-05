"""
Tests for the inbound ServiceNow webhook core — the push trigger that replaces intake polling.

Pure logic, no web server / ServiceNow / LLM: HMAC verification, payload parsing, idempotency, and
dispatch to an injected async trigger. This is the event-driven replacement for the poll loop, so
the headline test proves a pushed incident drives the intake trigger exactly once.
"""

from __future__ import annotations

import hashlib
import hmac

import pytest

from servicenow_webhook import (
    extract_incident_identifier,
    handle_servicenow_incident_webhook,
    verify_servicenow_signature,
)

_SECRET = "s3cr3t-webhook-key"


def _sign(body: bytes, secret: str = _SECRET) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


# ── HMAC verification ────────────────────────────────────────────────────────────


def test_valid_signature_passes():
    body = b'{"number":"INC0010092"}'
    assert verify_servicenow_signature(body, _sign(body), _SECRET) is True


def test_signature_accepts_sha256_prefix():
    body = b'{"number":"INC0010092"}'
    assert verify_servicenow_signature(body, "sha256=" + _sign(body), _SECRET) is True


def test_signature_accepts_base64_hmac():
    """ServiceNow's GlideCertificateEncryption.generateMac emits base64, not hex — accept it."""
    import base64 as _b64
    import hashlib as _h
    import hmac as _hm

    body = b'{"number":"INC0010092"}'
    b64_sig = _b64.b64encode(_hm.new(_SECRET.encode(), body, _h.sha256).digest()).decode()
    assert verify_servicenow_signature(body, b64_sig, _SECRET) is True
    assert verify_servicenow_signature(body, "sha256=" + b64_sig, _SECRET) is True


def test_wrong_signature_fails():
    body = b'{"number":"INC0010092"}'
    assert verify_servicenow_signature(body, _sign(body) + "00", _SECRET) is False


def test_empty_secret_fails_closed():
    body = b'{"number":"INC0010092"}'
    assert verify_servicenow_signature(body, _sign(body, ""), "") is False


def test_empty_signature_fails():
    assert verify_servicenow_signature(b"{}", "", _SECRET) is False


# ── Payload parsing ──────────────────────────────────────────────────────────────


def test_extract_number_from_flat_payload():
    assert extract_incident_identifier({"number": "INC0010092", "sys_id": "abc"}) == "INC0010092"


def test_extract_prefers_number_over_sys_id():
    assert extract_incident_identifier({"sys_id": "abc", "number": "INC1"}) == "INC1"


def test_extract_falls_back_to_sys_id():
    assert extract_incident_identifier({"sys_id": "abc123"}) == "abc123"


def test_extract_from_wrapped_record():
    assert extract_incident_identifier({"record": {"number": "INC9"}}) == "INC9"
    assert extract_incident_identifier({"result": {"number": "INC8"}}) == "INC8"


def test_extract_returns_none_when_absent():
    assert extract_incident_identifier({"short_description": "x"}) is None


# ── End-to-end dispatch ──────────────────────────────────────────────────────────


class _RecordingTrigger:
    def __init__(self):
        self.calls: list[str] = []

    async def __call__(self, ticket_id: str) -> dict:
        self.calls.append(ticket_id)
        return {"run_id": f"run_{ticket_id}", "status": "WAITING_PO_INPUT"}


@pytest.mark.asyncio
async def test_pushed_incident_drives_the_intake_trigger_once():
    body = b'{"number":"INC0010092","short_description":"x"}'
    trigger = _RecordingTrigger()
    result = await handle_servicenow_incident_webhook(
        raw_body=body,
        signature=_sign(body),
        secret=_SECRET,
        payload={"number": "INC0010092", "short_description": "x"},
        trigger=trigger,
    )
    assert result["status"] == "accepted"
    assert result["ticket_id"] == "INC0010092"
    assert result["result"]["run_id"] == "run_INC0010092"
    assert trigger.calls == ["INC0010092"]


@pytest.mark.asyncio
async def test_bad_signature_is_unauthorized_and_does_not_trigger():
    body = b'{"number":"INC1"}'
    trigger = _RecordingTrigger()
    result = await handle_servicenow_incident_webhook(
        raw_body=body, signature="deadbeef", secret=_SECRET, payload={"number": "INC1"}, trigger=trigger
    )
    assert result["status"] == "unauthorized"
    assert trigger.calls == []


@pytest.mark.asyncio
async def test_missing_identifier_is_ignored_and_does_not_trigger():
    body = b'{"short_description":"no id"}'
    trigger = _RecordingTrigger()
    result = await handle_servicenow_incident_webhook(
        raw_body=body, signature=_sign(body), secret=_SECRET, payload={"short_description": "no id"}, trigger=trigger
    )
    assert result["status"] == "ignored"
    assert trigger.calls == []


@pytest.mark.asyncio
async def test_duplicate_ticket_is_idempotent_no_op():
    body = b'{"number":"INC1"}'
    trigger = _RecordingTrigger()
    result = await handle_servicenow_incident_webhook(
        raw_body=body,
        signature=_sign(body),
        secret=_SECRET,
        payload={"number": "INC1"},
        trigger=trigger,
        already_processed=lambda tid: tid == "INC1",
    )
    assert result["status"] == "duplicate"
    assert trigger.calls == []
