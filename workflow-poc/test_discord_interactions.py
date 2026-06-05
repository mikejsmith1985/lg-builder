"""
Tests for the Discord Interactions webhook core — push-based HITL replies (Phase 3).

Pure logic, no Discord/network: Ed25519 verification (with a generated keypair), the PING/PONG
registration handshake, the button custom_id codec, and dispatch of a button click to an injected
resume coroutine. This is the reply-side replacement for polling — buttons push the decision in.
"""

from __future__ import annotations

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from discord_interactions import (
    RESPONSE_CHANNEL_MESSAGE,
    RESPONSE_PONG,
    build_hitl_custom_id,
    handle_discord_interaction,
    parse_hitl_custom_id,
    verify_discord_signature,
)

# A stable test keypair.
_PRIVATE = Ed25519PrivateKey.generate()
_PUBLIC_HEX = _PRIVATE.public_key().public_bytes_raw().hex()


def _sign(timestamp: str, body: bytes) -> str:
    return _PRIVATE.sign(timestamp.encode() + body).hex()


# ── Ed25519 verification ─────────────────────────────────────────────────────────


def test_valid_signature_passes():
    ts, body = "1700000000", b'{"type":1}'
    assert verify_discord_signature(_PUBLIC_HEX, ts, body, _sign(ts, body)) is True


def test_tampered_body_fails():
    ts, body = "1700000000", b'{"type":1}'
    sig = _sign(ts, body)
    assert verify_discord_signature(_PUBLIC_HEX, ts, b'{"type":2}', sig) is False


def test_wrong_timestamp_fails():
    ts, body = "1700000000", b'{"type":1}'
    sig = _sign(ts, body)
    assert verify_discord_signature(_PUBLIC_HEX, "1700000001", body, sig) is False


def test_missing_pieces_fail_closed():
    assert verify_discord_signature("", "1", b"x", "ab") is False
    assert verify_discord_signature(_PUBLIC_HEX, "", b"x", "ab") is False
    assert verify_discord_signature(_PUBLIC_HEX, "1", b"x", "") is False


def test_malformed_hex_fails():
    assert verify_discord_signature("not-hex", "1", b"x", "zz") is False


# ── custom_id codec ──────────────────────────────────────────────────────────────


def test_custom_id_round_trip():
    cid = build_hitl_custom_id("approve", "build_waiting_pr_review_20260605_120000_002")
    assert parse_hitl_custom_id(cid) == ("approve", "build_waiting_pr_review_20260605_120000_002")


def test_custom_id_under_discord_limit():
    cid = build_hitl_custom_id("reject_requirements", "build_waiting_pr_review_20260605_120000_999")
    assert len(cid) <= 100


def test_parse_rejects_foreign_custom_id():
    assert parse_hitl_custom_id("some_other_button") is None
    assert parse_hitl_custom_id("") is None


# ── End-to-end dispatch ──────────────────────────────────────────────────────────


class _RecordingResume:
    def __init__(self):
        self.calls: list[tuple[str, str]] = []

    async def __call__(self, checkpoint_id: str, decision: str) -> dict:
        self.calls.append((checkpoint_id, decision))
        return {"resolved": True, "message": f"Recorded {decision} for {checkpoint_id}"}


async def _handle(payload, timestamp="1700000000", *, resume, body=None, sign=True):
    import json as _json

    raw = body if body is not None else _json.dumps(payload).encode()
    sig = _sign(timestamp, raw) if sign else "00" * 64
    return await handle_discord_interaction(
        public_key_hex=_PUBLIC_HEX,
        timestamp=timestamp,
        signature_hex=sig,
        raw_body=raw,
        payload=payload,
        resume=resume,
    )


@pytest.mark.asyncio
async def test_ping_returns_pong():
    resume = _RecordingResume()
    result = await _handle({"type": 1}, resume=resume)
    assert result["http_status"] == 200
    assert result["response"] == {"type": RESPONSE_PONG}
    assert resume.calls == []


@pytest.mark.asyncio
async def test_button_click_resumes_the_run():
    resume = _RecordingResume()
    custom_id = build_hitl_custom_id("approve", "build_waiting_pr_review_20260605_120000_002")
    payload = {"type": 3, "data": {"custom_id": custom_id}}
    result = await _handle(payload, resume=resume)
    assert result["http_status"] == 200
    assert result["response"]["type"] == RESPONSE_CHANNEL_MESSAGE
    assert resume.calls == [("build_waiting_pr_review_20260605_120000_002", "approve")]
    assert "approve" in result["response"]["data"]["content"]


@pytest.mark.asyncio
async def test_bad_signature_is_401_and_does_not_resume():
    resume = _RecordingResume()
    result = await _handle({"type": 1}, resume=resume, sign=False)
    assert result["http_status"] == 401
    assert resume.calls == []


@pytest.mark.asyncio
async def test_accepts_request_signed_by_any_configured_app_key():
    """Multiple apps (TestBot + BossBot) target one endpoint; a list of keys accepts any of them."""
    other_key = Ed25519PrivateKey.generate().public_key().public_bytes_raw().hex()
    resume = _RecordingResume()
    custom_id = build_hitl_custom_id("verified", "production_waiting_verify_20260605_120000_003")
    payload = {"type": 3, "data": {"custom_id": custom_id}}
    ts = "1700000000"
    raw = __import__("json").dumps(payload).encode()
    # Signed by the real test key; verified against a list where it's the SECOND key.
    result = await handle_discord_interaction(
        public_key_hex=[other_key, _PUBLIC_HEX],
        timestamp=ts,
        signature_hex=_sign(ts, raw),
        raw_body=raw,
        payload=payload,
        resume=resume,
    )
    assert result["http_status"] == 200
    assert resume.calls == [("production_waiting_verify_20260605_120000_003", "verified")]


@pytest.mark.asyncio
async def test_rejects_when_no_configured_key_matches():
    other_key = Ed25519PrivateKey.generate().public_key().public_bytes_raw().hex()
    resume = _RecordingResume()
    ts, raw = "1700000000", b'{"type":1}'
    result = await handle_discord_interaction(
        public_key_hex=[other_key],
        timestamp=ts,
        signature_hex=_sign(ts, raw),
        raw_body=raw,
        payload={"type": 1},
        resume=resume,
    )
    assert result["http_status"] == 401


@pytest.mark.asyncio
async def test_foreign_component_does_not_resume():
    resume = _RecordingResume()
    payload = {"type": 3, "data": {"custom_id": "not_ours"}}
    result = await _handle(payload, resume=resume)
    assert result["http_status"] == 200
    assert resume.calls == []
