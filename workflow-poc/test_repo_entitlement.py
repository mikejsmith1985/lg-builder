"""Unit tests for the repository entitlement precheck (mocked fetcher — no network, <10ms)."""

from __future__ import annotations

from repo_entitlement import check_entitlement


def test_allows_on_200():
    result = check_entitlement("octocat", "hello-world", "ghp_ok", status_fetcher=lambda url, token: 200)
    assert result.allowed is True


def test_refuses_unauthorized_without_disclosing_existence():
    for status in (401, 403, 404):
        result = check_entitlement("octocat", "private", "ghp_bad", status_fetcher=lambda url, token: status)
        assert result.allowed is False
        # Same message for not-found and not-entitled — no information leak.
        assert "not found or" in result.reason.lower()


def test_requires_a_token():
    assert check_entitlement("o", "r", "", status_fetcher=lambda url, token: 200).allowed is False


def test_transport_error_refuses_rather_than_assuming_access():
    def boom(url: str, token: str) -> int:
        raise RuntimeError("network down")

    result = check_entitlement("o", "r", "ghp_x", status_fetcher=boom)
    assert result.allowed is False
    assert "could not verify" in result.reason.lower()


def test_calls_the_github_repo_endpoint_with_owner_and_repo():
    captured = {}

    def capture(url: str, token: str) -> int:
        captured["url"] = url
        return 200

    check_entitlement("octocat", "hello-world", "ghp_ok", status_fetcher=capture)
    assert captured["url"] == "https://api.github.com/repos/octocat/hello-world"
