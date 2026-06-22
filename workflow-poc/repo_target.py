"""Per-run repository targeting: identifier normalization + token-derived owner identity.

This is the self-contained core of "point the pipeline at any repo": a member supplies a
repository identifier and an access token at trigger time. This module normalizes the identifier
to a canonical (host, owner, repo) — constraining it to the integrated provider so a run can't be
pointed at an unexpected host — and derives a stable, non-reversible *owner key* from the supplied
token so runs can be isolated and attributed to "whoever holds that token" without ever storing the
token itself (the token is the member's secret; only its salted hash is persisted).
"""

from __future__ import annotations

import hashlib
import re

# The only repository provider the platform integrates with today. Pointing a run at any other host
# is rejected rather than silently attempted (prevents SSRF-style targeting; matches Out of Scope).
SUPPORTED_HOST = "github.com"

# A fixed application salt so the owner key is not a bare SHA-256 of the token (rainbow-resistant).
# It is NOT a secret — it only de-trivializes the hash; the token never leaves memory regardless.
_OWNER_KEY_SALT = "dbai-point-to-any-repo-owner-key-v1"

_OWNER_REPO_RE = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")


def normalize_repository(identifier: str) -> tuple[str, str, str]:
    """Normalize a repository identifier to canonical (host, owner, repo).

    Accepts ``owner/repo`` shorthand or a full ``https://github.com/owner/repo(.git)`` URL, with or
    without a trailing ``.git`` and regardless of host casing. Raises ``ValueError`` for anything
    malformed or hosted on an unsupported provider, so an invalid target is refused before any run
    is created.
    """
    raw = (identifier or "").strip()
    if not raw:
        raise ValueError("A repository identifier is required.")

    host = SUPPORTED_HOST
    path = raw
    if "://" in raw or raw.lower().startswith("git@"):
        # Full URL (https://host/owner/repo[.git]) or scp-style git@host:owner/repo.
        if raw.lower().startswith("git@"):
            host_part, _, path = raw[4:].partition(":")
            host = host_part.lower()
        else:
            without_scheme = raw.split("://", 1)[1]
            host_part, _, path = without_scheme.partition("/")
            host = host_part.lower()
        if host != SUPPORTED_HOST:
            raise ValueError(f"Unsupported repository host '{host}'. Only {SUPPORTED_HOST} is supported.")

    path = path.strip("/")
    if path.endswith(".git"):
        path = path[: -len(".git")]

    if not _OWNER_REPO_RE.match(path):
        raise ValueError(
            f"Repository '{identifier}' is not a valid owner/repo or {SUPPORTED_HOST} URL."
        )
    owner, repo = path.split("/", 1)
    return (host, owner.lower(), repo)


def canonical_repo_ref(host: str, owner: str, repo: str) -> str:
    """The stable ``owner/repo`` reference used to attribute results to a repository (FR-004)."""
    return f"{owner}/{repo}"


def compute_owner_key(access_token: str) -> str:
    """Derive a stable, non-reversible owner key from a supplied access token (FR-013).

    Same token → same key (so a member's runs group together), but the key reveals nothing about
    the token. The raw token is never persisted; only this hash is stored on a run.
    """
    if not access_token:
        raise ValueError("An access token is required to identify the run owner.")
    digest = hashlib.sha256(f"{_OWNER_KEY_SALT}:{access_token}".encode("utf-8"))
    return digest.hexdigest()
