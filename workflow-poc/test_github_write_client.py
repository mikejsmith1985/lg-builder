"""
Tests for the GitHub write connector — App-token minting, the REST issue client, and the adapter.

Everything runs offline: a generated RSA key exercises the real JWT signing path, and a recording
fake HTTP session stands in for GitHub so create/comment/label/close are verified without a live App.
"""

from __future__ import annotations

import jwt
import pytest
import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

import github_write_client as gwc
from connector_action_adapters import ActionExecutionError


# ── Test helpers ──────────────────────────────────────────────────────────────


def _generate_rsa_private_key_pem() -> tuple[str, object]:
    """Generate a throwaway RSA keypair; return (private_pem_text, public_key) for verifying JWTs."""
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    return private_pem, private_key.public_key()


class _FakeResponse:
    """Minimal stand-in for a requests.Response."""

    def __init__(self, status_code: int = 200, json_data=None):
        self.status_code = status_code
        self._json_data = json_data if json_data is not None else {}
        self.content = b"{}"

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")

    def json(self):
        return self._json_data


class _RecordingSession:
    """Fake HTTP session that records calls and returns canned GitHub responses by URL shape."""

    def __init__(self):
        self.calls: list[tuple[str, str, dict]] = []
        self.token_response = {"token": "ghs_installtoken", "expires_at": "2099-01-01T00:00:00Z"}

    def post(self, url, **kwargs):
        self.calls.append(("POST", url, kwargs))
        return self._respond("POST", url)

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return self._respond(method, url)

    def _respond(self, method, url):
        if url.endswith("/access_tokens"):
            return _FakeResponse(201, self.token_response)
        if method == "GET":
            return _FakeResponse(200, {"full_name": "acme/repo"})
        if method == "PATCH":
            return _FakeResponse(200, {"number": 42, "state": "closed"})
        if url.endswith("/comments"):
            return _FakeResponse(201, {"id": 99})
        if url.endswith("/labels"):
            return _FakeResponse(200, [{"name": "intake"}])
        if url.endswith("/issues"):
            return _FakeResponse(201, {"number": 42, "html_url": "https://github.com/acme/repo/issues/42"})
        return _FakeResponse(200, {})


# ── App JWT signing ───────────────────────────────────────────────────────────


def test_build_app_jwt_is_verifiable_and_carries_app_id():
    """GIVEN an App id + private key WHEN a JWT is built THEN it verifies and names the app as issuer."""
    private_pem, public_key = _generate_rsa_private_key_pem()

    app_jwt = gwc.build_app_jwt("123456", private_pem, issued_at_epoch=1_000_000.0)

    # The fixed issued-at is in the past, so skip expiry verification — we only assert the claims.
    decoded = jwt.decode(app_jwt, public_key, algorithms=["RS256"], options={"verify_exp": False})
    assert decoded["iss"] == "123456"
    assert decoded["iat"] == 1_000_000 - gwc.APP_JWT_BACKDATED_SECONDS
    assert decoded["exp"] == 1_000_000 + gwc.APP_JWT_LIFETIME_SECONDS


# ── Installation token provider ───────────────────────────────────────────────


def test_token_provider_mints_then_caches_installation_token():
    """GIVEN a provider WHEN get_token is called twice THEN GitHub is hit once and the token is cached."""
    private_pem, _ = _generate_rsa_private_key_pem()
    session = _RecordingSession()
    provider = gwc.GitHubInstallationTokenProvider(
        app_id="123", private_key_pem=private_pem, installation_id="456",
        session=session, clock=lambda: 1_000_000.0,
    )

    first_token = provider.get_token()
    second_token = provider.get_token()

    assert first_token == "ghs_installtoken"
    assert second_token == "ghs_installtoken"
    token_requests = [call for call in session.calls if call[1].endswith("/access_tokens")]
    assert len(token_requests) == 1  # second call served from cache


def test_token_provider_raises_clear_error_when_credentials_incomplete():
    """GIVEN missing installation id WHEN minting THEN a GitHubAuthError explains what is missing."""
    private_pem, _ = _generate_rsa_private_key_pem()
    provider = gwc.GitHubInstallationTokenProvider(
        app_id="123", private_key_pem=private_pem, installation_id="", session=_RecordingSession()
    )
    with pytest.raises(gwc.GitHubAuthError):
        provider.get_token()


# ── Write client ──────────────────────────────────────────────────────────────


class _StaticTokenProvider:
    def get_token(self) -> str:
        return "ghs_static"


def _build_client(session):
    return gwc.GitHubWriteClient("acme/repo", _StaticTokenProvider(), session=session)


def test_create_issue_returns_number_and_url():
    """GIVEN a create call WHEN the API returns an issue THEN number + url are surfaced."""
    session = _RecordingSession()
    result = _build_client(session).create_issue("Title", "Body", labels=["intake"])
    assert result["number"] == 42
    assert result["url"].endswith("/issues/42")
    issue_post = next(call for call in session.calls if call[0] == "POST" and call[1].endswith("/issues"))
    assert issue_post[2]["json"]["labels"] == ["intake"]


def test_close_issue_patches_state_closed():
    """GIVEN a close call WHEN executed THEN a PATCH sets state=closed on the issue."""
    session = _RecordingSession()
    _build_client(session).close_issue(42)
    patch_call = next(call for call in session.calls if call[0] == "PATCH")
    assert patch_call[2]["json"] == {"state": "closed"}


def test_test_connection_reports_success_against_reachable_repo():
    """GIVEN a reachable repo WHEN testing the connection THEN it reports success with the repo name."""
    ok, message = _build_client(_RecordingSession()).test_connection()
    assert ok is True
    assert "acme/repo" in message


def test_request_failure_raises_action_execution_error():
    """GIVEN GitHub returning 404 WHEN a call runs THEN an ActionExecutionError is raised."""
    class _NotFoundSession(_RecordingSession):
        def request(self, method, url, **kwargs):
            self.calls.append((method, url, kwargs))
            return _FakeResponse(404, {"message": "Not Found"})

    with pytest.raises(ActionExecutionError):
        _build_client(_NotFoundSession()).close_issue(7)


# ── Action adapter ────────────────────────────────────────────────────────────


class _FakeWriteClient:
    """Records adapter→client calls and returns canned results, without any HTTP."""

    _repo = "acme/repo"

    def __init__(self):
        self.created: list[dict] = []
        self.comments: list[tuple] = []
        self.labels: list[tuple] = []
        self.closed: list = []

    def create_issue(self, title, body="", labels=None):
        self.created.append({"title": title, "body": body, "labels": labels})
        return {"number": 42, "url": "https://github.com/acme/repo/issues/42", "raw": {}}

    def comment_issue(self, issue_number, body):
        self.comments.append((issue_number, body))
        return {}

    def add_labels(self, issue_number, labels):
        self.labels.append((issue_number, labels))
        return {}

    def close_issue(self, issue_number):
        self.closed.append(issue_number)
        return {}


class _FakeTicketState:
    def __init__(self, *, created_refs=None, title="Add audit logging", jira_issue_id="SBRO-7"):
        self.created_refs = created_refs if created_refs is not None else {}
        self.raw_title = title
        self.raw_description = "Please add audit logging."
        self.normalized_data = None
        self.ticket_id = "INC900"
        self.jira_issue_id = jira_issue_id


@pytest.mark.asyncio
async def test_adapter_create_records_issue_and_returns_ref():
    """GIVEN a Create→GitHub action WHEN run THEN it creates an issue and returns its number/url."""
    fake_client = _FakeWriteClient()
    adapter = gwc.GitHubActionAdapter(fake_client, default_labels=["intake"])
    ticket_state = _FakeTicketState()

    result = await adapter.create(ticket_state, {})

    assert result.is_success is True
    assert result.ref_key == "42"
    assert result.ref_url.endswith("/issues/42")
    assert fake_client.created[0]["labels"] == ["intake"]


@pytest.mark.asyncio
async def test_adapter_writeback_uses_created_ref_and_comments():
    """GIVEN an earlier Create recorded a github ref WHEN Writeback runs THEN it comments on that issue."""
    fake_client = _FakeWriteClient()
    adapter = gwc.GitHubActionAdapter(fake_client)
    ticket_state = _FakeTicketState(created_refs={"github": {"key": "42", "url": "u"}})

    result = await adapter.writeback(ticket_state, {"comment": "Heads up", "labels": ["triaged"]})

    assert result.is_success is True
    assert fake_client.comments == [("42", "Heads up")]
    assert fake_client.labels == [("42", ["triaged"])]


@pytest.mark.asyncio
async def test_adapter_writeback_without_prior_create_raises():
    """GIVEN no github ref WHEN Writeback runs THEN a clear ActionExecutionError is raised."""
    adapter = gwc.GitHubActionAdapter(_FakeWriteClient())
    with pytest.raises(ActionExecutionError):
        await adapter.writeback(_FakeTicketState(created_refs={}), {})


@pytest.mark.asyncio
async def test_adapter_close_closes_recorded_issue():
    """GIVEN a recorded github ref WHEN Close runs THEN that issue is closed."""
    fake_client = _FakeWriteClient()
    adapter = gwc.GitHubActionAdapter(fake_client)
    ticket_state = _FakeTicketState(created_refs={"github": {"key": "42", "url": "u"}})

    result = await adapter.close(ticket_state, {})

    assert result.is_success is True
    assert fake_client.closed == ["42"]


def test_build_adapter_returns_none_when_unconfigured():
    """GIVEN incomplete GitHub config WHEN building an adapter THEN None is returned (no GitHub offered)."""
    from admin_console_models import GitHubConnectionConfig

    assert gwc.build_github_action_adapter(GitHubConnectionConfig()) is None
    assert gwc.build_github_action_adapter(None) is None
