"""Unit tests for per-run repository targeting (normalization + owner-key). Fully pure (<10ms)."""

from __future__ import annotations

import pytest

from repo_target import compute_owner_key, normalize_repository


@pytest.mark.parametrize(
    "identifier,expected",
    [
        ("octocat/Hello-World", ("github.com", "octocat", "Hello-World")),
        ("https://github.com/octocat/Hello-World", ("github.com", "octocat", "Hello-World")),
        ("https://github.com/octocat/Hello-World.git", ("github.com", "octocat", "Hello-World")),
        ("https://GitHub.com/OctoCat/Hello-World/", ("github.com", "octocat", "Hello-World")),
        ("git@github.com:octocat/Hello-World.git", ("github.com", "octocat", "Hello-World")),
    ],
)
def test_normalize_accepts_and_canonicalizes(identifier, expected):
    assert normalize_repository(identifier) == expected


@pytest.mark.parametrize(
    "identifier",
    ["", "   ", "not-a-repo", "too/many/parts/here", "https://gitlab.com/owner/repo", "owner/"],
)
def test_normalize_rejects_malformed_or_unsupported(identifier):
    with pytest.raises(ValueError):
        normalize_repository(identifier)


def test_owner_key_is_stable_and_non_reversible():
    key_a1 = compute_owner_key("ghp_secret_AAA")
    key_a2 = compute_owner_key("ghp_secret_AAA")
    key_b = compute_owner_key("ghp_secret_BBB")
    assert key_a1 == key_a2  # same token → same owner key (groups a member's runs)
    assert key_a1 != key_b  # different tokens → different owners
    assert "ghp_secret_AAA" not in key_a1  # the token never appears in its hash
    assert len(key_a1) == 64  # sha-256 hex


def test_owner_key_requires_a_token():
    with pytest.raises(ValueError):
        compute_owner_key("")
