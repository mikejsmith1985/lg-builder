"""Pre-execution authorization: does the supplied token grant access to the target repository?

The same token that will clone is the token that proves entitlement, so one cheap REST call refuses
an unauthorized run *before* any code is fetched or any job is spun up (SC-004). Failures are mapped
to a single non-disclosing message so the response never reveals whether a private repo exists
beyond what the token is allowed to know.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

# Status fetcher: given (api_url, token) return the HTTP status code. Injectable so the precheck is
# unit-testable without network and so the transport can be swapped.
StatusFetcher = Callable[[str, str], int]

_GITHUB_API_BASE = "https://api.github.com"


@dataclass(frozen=True)
class EntitlementResult:
    """Outcome of the entitlement precheck."""

    allowed: bool
    reason: str = ""


def _default_status_fetcher(api_url: str, token: str) -> int:
    """Real transport: GET the repo metadata endpoint with the supplied token, return the status."""
    import httpx  # local import so the module imports even if httpx is absent in some contexts

    response = httpx.get(
        api_url,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
        timeout=10.0,
    )
    return response.status_code


def check_entitlement(
    owner: str,
    repo: str,
    token: str,
    status_fetcher: StatusFetcher | None = None,
) -> EntitlementResult:
    """Confirm the token can read ``owner/repo`` before any run is created (FR-002/FR-007/FR-014).

    Returns allowed=True only on an explicit success (200). 401/403/404 → a single non-disclosing
    refusal. A provider/transport error → refusal with a distinct "could not verify" reason, so the
    run is never started on an unverified grant.
    """
    if not token:
        return EntitlementResult(False, "An access token is required to access the repository.")
    fetch = status_fetcher or _default_status_fetcher
    api_url = f"{_GITHUB_API_BASE}/repos/{owner}/{repo}"
    try:
        status = fetch(api_url, token)
    except Exception:
        return EntitlementResult(False, "Could not verify repository access with the provider.")
    if status == 200:
        return EntitlementResult(True)
    if status in (401, 403, 404):
        # Non-disclosing: do not distinguish "no such repo" from "not entitled".
        return EntitlementResult(False, "Repository not found or the supplied token cannot access it.")
    return EntitlementResult(False, f"Could not verify repository access (provider status {status}).")
