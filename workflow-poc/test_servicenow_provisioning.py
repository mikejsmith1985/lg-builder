"""
Unit tests for ServiceNow push self-provisioning (servicenow_provisioning.py).

The HTTP layer (_servicenow_request) is monkeypatched so these run without a live ServiceNow
instance, verifying the generated Business Rule script, idempotent create-vs-update by name, and the
admin-rights message on 401/403.
"""

from __future__ import annotations

import urllib.error

import servicenow_provisioning as prov


def test_script_embeds_url_secret_signature_and_hmac():
    script = prov.build_business_rule_script(
        "https://app.example.com/api/webhooks/servicenow", "sk-lf-secret-123"
    )
    assert "https://app.example.com/api/webhooks/servicenow" in script
    assert "sk-lf-secret-123" in script
    assert prov.SIGNATURE_HEADER in script
    assert "generateMac" in script  # native HMAC the receiver verifies
    # Must use GlideStringUtil.base64Encode for the key — gs.base64Encode produced a different
    # encoding the receiver rejected with 401 (verified live). Regression guard.
    assert "GlideStringUtil.base64Encode" in script
    assert "gs.base64Encode" not in script
    assert "executeAsync" in script  # fire-and-forget so the insert isn't blocked


def test_provision_creates_business_rule_when_absent(monkeypatch):
    calls: list[tuple[str, str]] = []

    def fake_request(url, method, auth_header, body=None):
        calls.append((method, url))
        if method == "GET":
            return {"result": []}  # none found → create
        return {}

    monkeypatch.setattr(prov, "_servicenow_request", fake_request)
    is_ok, message = prov.provision_push_business_rule(
        instance_url="https://dev.service-now.com",
        username="admin",
        password="pw",
        webhook_url="https://app.example.com/api/webhooks/servicenow",
        webhook_secret="s3cret",
    )
    assert is_ok is True
    assert [m for m, _ in calls] == ["GET", "POST"]
    assert "Created" in message


def test_provision_updates_existing_business_rule(monkeypatch):
    calls: list[tuple[str, str]] = []

    def fake_request(url, method, auth_header, body=None):
        calls.append((method, url))
        if method == "GET":
            return {"result": [{"sys_id": "abc123"}]}  # found → update
        return {}

    monkeypatch.setattr(prov, "_servicenow_request", fake_request)
    is_ok, message = prov.provision_push_business_rule(
        instance_url="https://dev.service-now.com/",
        username="admin",
        password="pw",
        webhook_url="https://app.example.com/api/webhooks/servicenow",
        webhook_secret="s3cret",
    )
    assert is_ok is True
    assert [m for m, _ in calls] == ["GET", "PATCH"]
    assert "abc123" in calls[1][1]  # PATCH targets the found sys_id
    assert "Updated" in message


def test_provision_reports_admin_needed_on_forbidden(monkeypatch):
    def fake_request(url, method, auth_header, body=None):
        raise urllib.error.HTTPError(url, 403, "Forbidden", {}, None)

    monkeypatch.setattr(prov, "_servicenow_request", fake_request)
    is_ok, message = prov.provision_push_business_rule(
        instance_url="https://dev.service-now.com",
        username="reader",
        password="pw",
        webhook_url="https://app.example.com/api/webhooks/servicenow",
        webhook_secret="s3cret",
    )
    assert is_ok is False
    assert "ADMIN" in message


def test_provision_reports_failure_on_unreachable(monkeypatch):
    def fake_request(url, method, auth_header, body=None):
        raise urllib.error.URLError("name resolution failed")

    monkeypatch.setattr(prov, "_servicenow_request", fake_request)
    is_ok, message = prov.provision_push_business_rule(
        instance_url="https://nope.invalid",
        username="admin",
        password="pw",
        webhook_url="https://app.example.com/api/webhooks/servicenow",
        webhook_secret="s3cret",
    )
    assert is_ok is False
    assert "Could not reach ServiceNow" in message
