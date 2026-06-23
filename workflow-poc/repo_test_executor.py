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

import logging
import subprocess
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable

from repo_run import RepoRunTarget, RunOutcome, TestRunResult

logger = logging.getLogger(__name__)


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


def simulated_outcome(repo: str) -> tuple[str, str]:
    """Deterministic demo outcome from the repo name (so the sim is predictable to click through)."""
    name = (repo or "").lower()
    if "fail" in name:
        return RunOutcome.FAILED.value, "Simulated: 2 passed, 1 failed."
    if "notest" in name or "no-test" in name or "empty" in name:
        return RunOutcome.NO_TESTS.value, "Simulated: no tests found."
    return RunOutcome.PASSED.value, "Simulated: 5 passed."


class SimRepoTestExecutor(RepoTestExecutor):
    """No-Azure executor for local demos and end-to-end UI walkthroughs.

    Instead of starting an ACA Job, it briefly marks the run running, then records a synthesized
    result after a short delay (so the UI shows queued → running → outcome) and frees the slot — so
    the queue, cap, callback-surfacing, and drainer all behave exactly as they would in the cloud,
    with no real (untrusted) code execution. Outcome is derived from the repo name (see
    ``simulated_outcome``). NOT for production — there is no isolation; it fabricates results.
    """

    def __init__(self, database_path: str, delay_seconds: float = 2.0) -> None:
        self._database_path = database_path
        self._delay_seconds = delay_seconds

    def start(
        self,
        target: RepoRunTarget,
        access_token: str,
        callback_url: str,
        callback_token: str,
        timeout_seconds: int,
    ) -> StartedExecution:
        """Schedule a simulated completion; return immediately like a real job start."""
        timer = threading.Timer(
            self._delay_seconds,
            self.record_result,
            args=(target.build_run_id, target.repo_ref, target.repo, callback_token),
        )
        timer.daemon = True
        timer.start()
        return StartedExecution(build_run_id=target.build_run_id, execution_name=f"sim-{target.build_run_id[:8]}")

    def record_result(self, build_run_id: str, repo_ref: str, repo: str, callback_token: str) -> None:
        """Write the simulated outcome and free the slot (callable directly in tests, sync)."""
        from admin_console_store import AdminConsoleStore

        outcome, summary = simulated_outcome(repo)
        store = AdminConsoleStore(database_path=self._database_path)
        store.upsert_build_run_test_result(
            build_run_id,
            TestRunResult(
                outcome=outcome,
                summary=summary,
                repo_ref=repo_ref,
                executor="sim",
                finished_at=datetime.now(timezone.utc).isoformat(),
            ),
        )
        store.consume_callback_grant(build_run_id, callback_token)  # frees the in-flight slot

    def poll_outcome(self, execution: StartedExecution) -> str | None:
        """Sim runs always report via record_result; nothing to resolve here."""
        return None


# ── Real executor via the app's managed identity (no az CLI in the container) ────


def build_job_env(
    target: RepoRunTarget,
    access_token: str,
    callback_url: str,
    callback_token: str,
    timeout_seconds: int,
) -> dict[str, str]:
    """The per-run environment the test-runner container reads (see deploy/aca/job-runner)."""
    return {
        "REPO_URL": target.clone_url,
        "REPO_BRANCH": target.branch,
        "TEST_COMMAND": target.test_command,
        "CALLBACK_URL": callback_url,
        "RUN_TIMEOUT_SECONDS": str(timeout_seconds),
        "ACCESS_TOKEN": access_token,
        "CALLBACK_TOKEN": callback_token,
    }


def build_execution_template(container_name: str, image: str | None, env: dict[str, str]) -> dict:
    """Build the per-execution override passed to ACA ``jobs.begin_start``.

    Azure requires each override container to carry BOTH a matching ``name`` AND an ``image`` — it
    does not inherit the Job's image (omitting it fails with ContainerAppImageRequired). The image is
    normally the Job's own configured image, resolved at runtime.
    """
    container: dict[str, Any] = {
        "name": container_name,
        "env": [{"name": key, "value": value} for key, value in env.items()],
    }
    if image:
        container["image"] = image
    return {"containers": [container]}


class JobControlClient(ABC):
    """The narrow seam over 'start a Job execution' / 'read its status', so the executor is testable
    without Azure. The production implementation uses the Azure SDK + the app's managed identity."""

    @abstractmethod
    def start_job_execution(self, env: dict[str, str]) -> str:
        """Start one execution with the given per-run env override; return its execution name."""

    @abstractmethod
    def get_execution_status(self, execution_name: str) -> str:
        """Return the execution's running state (Running / Succeeded / Failed / ...)."""


class ManagedIdentityJobExecutor(RepoTestExecutor):
    """Real executor: starts an ephemeral ACA Job execution per run through an injected
    ``JobControlClient`` (Azure SDK + managed identity in production — no az CLI, no secrets in the
    container). The status poll is the fallback that resolves a crashed/failed job to ``aborted``;
    success defers to the result callback. Fully unit-tested via a fake client.
    """

    def __init__(self, client: JobControlClient) -> None:
        self._client = client

    def start(
        self,
        target: RepoRunTarget,
        access_token: str,
        callback_url: str,
        callback_token: str,
        timeout_seconds: int,
    ) -> StartedExecution:
        """Start a Job execution with the per-run env (incl. the token, passed only to the job)."""
        env = build_job_env(target, access_token, callback_url, callback_token, timeout_seconds)
        execution_name = self._client.start_job_execution(env)
        return StartedExecution(build_run_id=target.build_run_id, execution_name=execution_name)

    def poll_outcome(self, execution: StartedExecution) -> str | None:
        """Failure/crash → aborted; running or succeeded → None (success comes via the callback)."""
        try:
            status = self._client.get_execution_status(execution.execution_name)
        except Exception as status_error:  # transport hiccup — don't resolve yet, retry next poll
            logger.warning("Could not read execution status for %s: %s", execution.execution_name, status_error)
            return None
        if status not in _TERMINAL_STATUSES:
            return None
        return RunOutcome.ABORTED.value if status == EXECUTION_FAILED else None


class AzureSdkJobControlClient(JobControlClient):
    """Production ``JobControlClient`` — starts ACA Job executions with a per-run env override via
    azure-mgmt-appcontainers, authenticated by the app's managed identity (DefaultAzureCredential).

    ``azure`` is imported lazily so this module loads fine without the SDK (e.g. in tests / sim).
    The per-execution override container ``name`` must match the Job's container name (configurable
    via ``container_name``); the image defaults to the Job's own image (resolved at runtime) unless
    pinned via ``image``.
    """

    def __init__(
        self,
        subscription_id: str,
        resource_group: str,
        job_name: str,
        container_name: str | None = None,
        image: str | None = None,
        credential: object | None = None,
    ) -> None:
        self._subscription_id = subscription_id
        self._resource_group = resource_group
        self._job_name = job_name
        self._container_name = container_name or job_name
        self._image = image  # optional pin; otherwise resolved from the Job at runtime
        self._credential = credential
        self._sdk_client = None

    def _client(self):
        """Lazily build the ACA management client with the managed identity."""
        if self._sdk_client is None:
            from azure.identity import DefaultAzureCredential
            from azure.mgmt.appcontainers import ContainerAppsAPIClient

            credential = self._credential or DefaultAzureCredential()
            self._sdk_client = ContainerAppsAPIClient(credential, self._subscription_id)
        return self._sdk_client

    def _resolve_image(self) -> str | None:
        """The image for the override container — an explicit pin, else the Job's own image."""
        if self._image:
            return self._image
        try:
            job = self._client().jobs.get(self._resource_group, self._job_name)
            for container in getattr(job.template, "containers", None) or []:
                image = getattr(container, "image", None)
                if image:
                    self._image = image  # cache so we only fetch once
                    return image
        except Exception as lookup_error:  # fall through; begin_start will surface a clear error
            logger.warning("Could not resolve image for job %s: %s", self._job_name, lookup_error)
        return None

    def start_job_execution(self, env: dict[str, str]) -> str:
        """Begin a Job execution overriding the container env (and image) for this run; return its name."""
        template = build_execution_template(self._container_name, self._resolve_image(), env)
        poller = self._client().jobs.begin_start(self._resource_group, self._job_name, template=template)
        execution = poller.result()
        return getattr(execution, "name", "") or f"{self._job_name}-exec"

    def get_execution_status(self, execution_name: str) -> str:
        """Find the execution by name among the job's executions and return its status."""
        executions = self._client().jobs_executions.list(self._resource_group, self._job_name)
        for execution in executions:
            if getattr(execution, "name", None) == execution_name:
                return getattr(execution, "status", None) or EXECUTION_RUNNING
        return EXECUTION_RUNNING
