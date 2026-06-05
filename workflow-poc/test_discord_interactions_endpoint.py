"""
Tests for POST /api/webhooks/discord-interactions and the button-resume wiring (Phase 3b).

The route is thin glue over the unit-tested core (test_discord_interactions.py). Here we verify it
reads the Ed25519 headers, pulls DISCORD_APP_PUBLIC_KEY from env, answers the PING handshake, and on
a button click resolves the checkpoint. The resume is exercised both mocked (route mapping) and for
real (a build run at WAITING_PR_REVIEW resolved via the shared resolver).
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from admin_console_store import AdminConsoleStore
from discord_interactions import build_hitl_custom_id
from schemas import BuildState, WorkflowStatus

_PRIVATE = Ed25519PrivateKey.generate()
_PUBLIC_HEX = _PRIVATE.public_key().public_bytes_raw().hex()


def _headers(body: bytes, ts: str = "1700000000", *, sign: bool = True):
    sig = _PRIVATE.sign(ts.encode() + body).hex() if sign else "00" * 64
    return {"X-Signature-Timestamp": ts, "X-Signature-Ed25519": sig, "Content-Type": "application/json"}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("DISCORD_APP_PUBLIC_KEY", _PUBLIC_HEX)
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "a.sqlite3")
        store = AdminConsoleStore(database_path=db)
        os.environ["ADMIN_CONSOLE_DB_PATH"] = db
        from admin_console_api import _get_console_store, app

        original = dict(app.dependency_overrides)
        app.dependency_overrides[_get_console_store] = lambda: store
        with TestClient(app) as c:
            yield c
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original)
        del os.environ["ADMIN_CONSOLE_DB_PATH"]


def test_ping_handshake_returns_pong(client):
    body = json.dumps({"type": 1}).encode()
    resp = client.post("/api/webhooks/discord-interactions", content=body, headers=_headers(body))
    assert resp.status_code == 200
    assert resp.json() == {"type": 1}


def test_bad_signature_returns_401(client):
    body = json.dumps({"type": 1}).encode()
    resp = client.post("/api/webhooks/discord-interactions", content=body, headers=_headers(body, sign=False))
    assert resp.status_code == 401


def test_button_click_invokes_resume(client, monkeypatch):
    calls = []

    async def fake_resume(checkpoint_id, decision):
        calls.append((checkpoint_id, decision))
        return {"resolved": True, "message": "ok"}

    import discord_interactions_resume
    monkeypatch.setattr(discord_interactions_resume, "resume_checkpoint_from_button", fake_resume)

    cid = build_hitl_custom_id("approve", "build_waiting_pr_review_20260605_120000_002")
    body = json.dumps({"type": 3, "data": {"custom_id": cid}}).encode()
    resp = client.post("/api/webhooks/discord-interactions", content=body, headers=_headers(body))
    assert resp.status_code == 200
    assert resp.json()["type"] == 4
    assert calls == [("build_waiting_pr_review_20260605_120000_002", "approve")]


def test_no_public_key_configured_rejects(monkeypatch):
    monkeypatch.delenv("DISCORD_APP_PUBLIC_KEY", raising=False)
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "b.sqlite3")
        os.environ["ADMIN_CONSOLE_DB_PATH"] = db
        from admin_console_api import app

        with TestClient(app) as c:
            body = json.dumps({"type": 1}).encode()
            resp = c.post("/api/webhooks/discord-interactions", content=body, headers=_headers(body))
        del os.environ["ADMIN_CONSOLE_DB_PATH"]
    assert resp.status_code == 401  # fail-closed without a key


# ── resume_checkpoint_from_button (real resolver) ────────────────────────────────


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@pytest.mark.asyncio
async def test_resume_resolves_a_waiting_pr_review(monkeypatch):
    from discord_interactions_resume import resume_checkpoint_from_button

    checkpoint_id = "build_waiting_pr_review_20260605_120000_777"
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "c.sqlite3")
        os.environ["ADMIN_CONSOLE_DB_PATH"] = db
        store = AdminConsoleStore(database_path=db)
        store.upsert_build_run(
            BuildState(
                build_run_id="build_777",
                intake_ticket_id="SNow-7",
                jira_issue_id="SBRO-7",
                workflow_status=WorkflowStatus.WAITING_PR_REVIEW,
                assigned_developer="dev@example.com",
                created_timestamp=_now(),
                updated_timestamp=_now(),
                audit_log=[{"event": "WAITING_PR_REVIEW", "details": f"Checkpoint: {checkpoint_id}"}],
            )
        )
        # AdminConsoleStore() inside resume uses ADMIN_CONSOLE_DB_PATH → same DB.
        result = await resume_checkpoint_from_button(checkpoint_id, "approve")
        assert result["resolved"] is True
        context, value = store.get_build_resume_pending("build_777")
        assert context == "pr_review_decision"
        assert value == "approve"
        del os.environ["ADMIN_CONSOLE_DB_PATH"]
