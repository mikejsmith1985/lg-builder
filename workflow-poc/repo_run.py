"""Domain models for a member-targeted test run: the repository target and the test result.

A ``RepoRunTarget`` is the per-run choice of which repository to operate on, keyed 1:1 to a build
run id (mirroring the existing per-run tables). It never stores the raw access token — only the
salted ``owner_key`` derived from it (see ``repo_target.compute_owner_key``). A ``TestRunResult`` is
the definitive outcome of executing that repository's own tests.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class RunOutcome(str, Enum):
    """The exhaustive set of terminal outcomes for a run — no run may end in any other state."""

    PASSED = "passed"
    FAILED = "failed"
    NO_TESTS = "no_tests"
    ABORTED = "aborted"


@dataclass
class RepoRunTarget:
    """The repository a single run targets, plus the run's owner identity. Never holds the token."""

    build_run_id: str
    host: str
    owner: str
    repo: str
    owner_key: str
    branch: str = ""  # empty → the repository's default branch (FR-001a)
    test_command: str = ""  # empty → auto-detect (Python + Node) in the runner (FR-003a)
    created_at: str = ""

    @property
    def repo_ref(self) -> str:
        """The stable ``owner/repo`` reference used for attribution (FR-004)."""
        return f"{self.owner}/{self.repo}"

    @property
    def clone_url(self) -> str:
        """The canonical clone URL for the resolved provider host."""
        return f"https://{self.host}/{self.owner}/{self.repo}.git"

    def to_dict(self) -> dict[str, Any]:
        """Serialize to JSON-friendly data (no token — it is never persisted)."""
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "RepoRunTarget":
        """Rehydrate a target from its persisted dict, tolerating missing optional keys."""
        return cls(
            build_run_id=str(payload["build_run_id"]),
            host=str(payload.get("host", "github.com")),
            owner=str(payload["owner"]),
            repo=str(payload["repo"]),
            owner_key=str(payload["owner_key"]),
            branch=str(payload.get("branch", "")),
            test_command=str(payload.get("test_command", "")),
            created_at=str(payload.get("created_at", "")),
        )


@dataclass
class TestRunResult:
    """The outcome of running a repository's tests, attributed to a repository and run (FR-004)."""

    outcome: str = RunOutcome.ABORTED.value
    summary: str = ""
    detail_ref: str = ""
    repo_ref: str = ""
    executor: str = "aca-job"
    started_at: str = ""
    finished_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize to JSON-friendly data."""
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "TestRunResult":
        """Rehydrate a result from its persisted dict."""
        return cls(
            outcome=str(payload.get("outcome", RunOutcome.ABORTED.value)),
            summary=str(payload.get("summary", "")),
            detail_ref=str(payload.get("detail_ref", "")),
            repo_ref=str(payload.get("repo_ref", "")),
            executor=str(payload.get("executor", "aca-job")),
            started_at=str(payload.get("started_at", "")),
            finished_at=str(payload.get("finished_at", "")),
        )
