"""Isolated, ephemeral test execution for member-targeted runs.

A member points the pipeline at a repository; that repository's (untrusted) code must run somewhere
isolated and bounded. The framework-native primitive is an Azure Container Apps **Job**: one
throwaway container per run, started on demand, torn down on completion. This module starts a job
execution per run and polls its status as a *fallback* — the authoritative result comes from the
job POSTing back to the result callback; the status poll only catches a job that crashed, was
image-pull-failed, or timed out without calling back, so every run still reaches a definitive
outcome (no false green).

The ``az`` invocation is injected (``command_runner``) so the executor is unit-testable without
Azure and the transport can be swapped. The executor never sees a result it didn't either receive
via callback or derive from a terminal job status.
"""

from __future__ import annotations

import subprocess
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable

from repo_run import RepoRunTarget, RunOutcome


@dataclass(frozen=True)
class CommandResult:
    """The outcome of running an external command (the injectable ``az`` boundary)."""

    returncode: int
    stdout: str = ""
    stderr: str = ""


CommandRunner = Callable[[list[str]], CommandResult]


class AtCapacityError(RuntimeError):
    """Raised when the global concurrency cap is reached — the caller should queue and retry.

    Surfacing this (rather than starting an unbounded number of jobs) is how the runner enforces the
    cap with queuing: the run stays ASSIGNED and is retried on the next poll when capacity frees.
    """


# ACA execution status strings (as returned by `az containerapp job execution show`).
EXECUTION_RUNNING = "Running"
EXECUTION_SUCCEEDED = "Succeeded"
EXECUTION_FAILED = "Failed"
_TERMINAL_STATUSES = frozenset({EXECUTION_SUCCEEDED, EXECUTION_FAILED})


@dataclass(frozen=True)
class StartedExecution:
    """A handle to a started job execution, used to poll its status."""

    build_run_id: str
    execution_name: str


class RepoTestExecutor(ABC):
    """The seam: start a per-run isolated test execution and poll its status.

    A concrete executor decides *where* the tests run. The default is an ACA Job; tests inject a
    fake. Kept narrow so the runner depends on the capability, not the platform.
    """

    @abstractmethod
    def start(
        self,
        target: RepoRunTarget,
        access_token: str,
        callback_url: str,
        callback_token: str,
        timeout_seconds: int,
    ) -> StartedExecution:
        """Start one isolated execution for a run. Raises AtCapacityError when the cap is reached."""

    @abstractmethod
    def poll_outcome(self, execution: StartedExecution) -> str | None:
        """Return a terminal RunOutcome for a *failed/crashed* execution, else None while running.

        A succeeded execution returns None — its real pass/fail outcome arrives via the callback;
        this poll only resolves the failure/timeout path to ``aborted`` so a run never hangs.
        """


def _default_command_runner(args: list[str]) -> CommandResult:
    """Run an `az` command, capturing output. Bounded so a hung CLI can't block the runner forever."""
    completed = subprocess.run(args, capture_output=True, text=True, timeout=120)
    return CommandResult(completed.returncode, completed.stdout, completed.stderr)


class AcaJobRepoTestExecutor(RepoTestExecutor):
    """Runs each run's tests in an ephemeral Azure Container Apps Job execution."""

    def __init__(
        self,
        job_name: str,
        resource_group: str,
        command_runner: CommandRunner | None = None,
        max_concurrency: int = 5,
    ) -> None:
        """Args: the ACA Job name + resource group, an injectable command runner, and the cap."""
        self._job_name = job_name
        self._resource_group = resource_group
        self._run_command = command_runner or _default_command_runner
        self._max_concurrency = max_concurrency
        self._active: set[str] = set()  # execution names currently believed to be running

    @property
    def active_count(self) -> int:
        """How many executions this executor currently considers in-flight (cap accounting)."""
        return len(self._active)

    def _build_start_command(
        self,
        target: RepoRunTarget,
        access_token: str,
        callback_url: str,
        callback_token: str,
        timeout_seconds: int,
    ) -> list[str]:
        """Construct the `az containerapp job start` command, passing per-run inputs as env vars.

        Job lifecycle is referenced by NAME, never a wildcard (Constitution Article II). REPO_URL/
        branch/command/callback are plain env; ACCESS_TOKEN and CALLBACK_TOKEN are secrets the
        ephemeral container holds only for its own run.
        """
        env_pairs = [
            f"REPO_URL={target.clone_url}",
            f"REPO_BRANCH={target.branch}",
            f"TEST_COMMAND={target.test_command}",
            f"CALLBACK_URL={callback_url}",
            f"RUN_TIMEOUT_SECONDS={timeout_seconds}",
        ]
        secret_pairs = [
            f"ACCESS_TOKEN={access_token}",
            f"CALLBACK_TOKEN={callback_token}",
        ]
        return [
            "az", "containerapp", "job", "start",
            "--name", self._job_name,
            "--resource-group", self._resource_group,
            "--env-vars", *env_pairs, *secret_pairs,
            "--output", "json",
        ]

    def start(
        self,
        target: RepoRunTarget,
        access_token: str,
        callback_url: str,
        callback_token: str,
        timeout_seconds: int,
    ) -> StartedExecution:
        """Start an execution, enforcing the concurrency cap (raises AtCapacityError when full)."""
        if len(self._active) >= self._max_concurrency:
            raise AtCapacityError(
                f"At capacity ({self._max_concurrency} concurrent runs). Queue and retry."
            )
        command = self._build_start_command(
            target, access_token, callback_url, callback_token, timeout_seconds
        )
        result = self._run_command(command)
        if result.returncode != 0:
            # Image-pull failure / quota / bad job → surface as aborted, never a silent success.
            raise RuntimeError(f"Failed to start test-runner job: {result.stderr.strip() or 'unknown error'}")
        execution_name = _parse_execution_name(result.stdout) or f"{self._job_name}-{target.build_run_id[:8]}"
        self._active.add(execution_name)
        return StartedExecution(build_run_id=target.build_run_id, execution_name=execution_name)

    def poll_outcome(self, execution: StartedExecution) -> str | None:
        """Poll the execution; return ``aborted`` on failure, None while running or on success."""
        command = [
            "az", "containerapp", "job", "execution", "show",
            "--name", self._job_name,
            "--resource-group", self._resource_group,
            "--job-execution-name", execution.execution_name,
            "--output", "json",
        ]
        result = self._run_command(command)
        status = _parse_execution_status(result.stdout) if result.returncode == 0 else EXECUTION_FAILED
        if status not in _TERMINAL_STATUSES:
            return None  # still running — leave the outcome to the callback or a later poll
        self._active.discard(execution.execution_name)
        if status == EXECUTION_FAILED:
            return RunOutcome.ABORTED.value
        return None  # succeeded → the callback carries the real passed/failed/no_tests outcome


def _parse_execution_name(stdout: str) -> str | None:
    """Extract the execution name from `az ... job start` JSON output (best-effort)."""
    import json

    try:
        payload = json.loads(stdout or "{}")
    except (ValueError, TypeError):
        return None
    if isinstance(payload, dict):
        return payload.get("name") or (payload.get("properties") or {}).get("executionName")
    return None


def _parse_execution_status(stdout: str) -> str:
    """Extract the running-state from `az ... job execution show` JSON output."""
    import json

    try:
        payload = json.loads(stdout or "{}")
    except (ValueError, TypeError):
        return EXECUTION_FAILED
    properties = payload.get("properties") if isinstance(payload, dict) else None
    status = (properties or {}).get("status") if isinstance(properties, dict) else None
    return status or EXECUTION_RUNNING
