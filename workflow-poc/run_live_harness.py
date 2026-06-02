"""One-command launcher for the full live SimHITL end-to-end harness.

This boots the entire backend process set that the idea->build->production->bug-fix
chain needs — the admin API, both SimHITL Discord bots (testbot + bossbot), and all
three workflow runners (intake, build, production) — in dependency order, each
streaming to its own log file under .local-demo/logs/. It mirrors the production
supervisord topology (deploy/aca/supervisord.conf) so the stack you drive locally is
the same stack that runs in Azure Container Apps, with two additions supervisord does
not yet run: the build and production runners (needed to exercise the post-intake
phases the deployed image has never driven live).

The React admin console (Vite dev server on :5173) is intentionally NOT started here —
Playwright owns it via its own webServer config, so `npx playwright test` brings the UI
up on demand.

Secrets are never read or printed by this script. The vault-injected tokens
(DBAI_TESTBOT, DBAI_BOSSBOT, an LLM API key) must already be present in the environment
— inject them with Forge Vault first, then run this launcher from the same shell.

Usage (from workflow-poc/, after sourcing team.env and injecting vault secrets):

    python run_live_harness.py                      # happy path (testbot answers)
    python run_live_harness.py --force-escalation    # testbot stays silent -> SLA -> bossbot
    python run_live_harness.py --sim-build           # deploy the hello-world app in the build phase
    python run_live_harness.py --introduce-defect    # full real-App-Insights drive: initial build
                                                     # ships the buggy app (implies --sim-build) so the
                                                     # monitoring -> defect -> bug-fix loop fires
"""

from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

# ── Constants — all fixed demo values in one place ──────────────────────────────

# Discord channel IDs for the POC server (non-secret). poc-chat carries the primary
# HITL conversation; poc-escalation-chat carries the escalated PO-boss conversation.
DISCORD_POC_CHANNEL_ID = "1509282870194343946"
DISCORD_ESCALATION_CHANNEL_ID = "1510437633455558717"

# The admin API readiness endpoint the launcher polls before starting the runners.
ADMIN_API_HEALTH_PATH = "/api/runtime/status"

# Directory (relative to workflow-poc/) where every process streams its stdout/stderr.
DEFAULT_LOG_DIRECTORY_NAME = ".local-demo/logs"

# How long to wait for the admin API to bind its port before giving up.
ADMIN_API_STARTUP_TIMEOUT_SECONDS = 45.0

# Poll interval while waiting for the admin API health endpoint.
HEALTH_POLL_INTERVAL_SECONDS = 1.5

# Required secrets the operator must inject (via Forge Vault) before launching. The
# bot tokens are mandatory; an LLM key is satisfied by any one supported provider.
MANDATORY_SECRET_NAMES = ("DBAI_TESTBOT", "DBAI_BOSSBOT", "JIRA_API_TOKEN")
SUPPORTED_LLM_KEY_NAMES = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY")


# ── Configuration & process-spec value objects ─────────────────────────────────


@dataclass(frozen=True)
class HarnessConfig:
    """Immutable launch configuration derived from CLI flags and the environment."""

    python_executable: str
    admin_api_port: int = 8000
    # True -> DBAI-TestBot answers in poc-chat (happy path); False -> it stays silent so
    # the response SLA fires and DBAI-BossBot handles the escalation.
    testbot_responds: bool = True
    # True -> wire the hello-world ACA deploy into the build phase (the build "deploys" the
    # demo app via `az containerapp`). Required for the production / App Insights phase.
    sim_build_mode: bool = False
    # True -> the initial feature build genuinely deploys the buggy hello-world (missing '!')
    # so real App Insights records a failed_request and the defect->bug-fix loop fires.
    introduce_demo_defect: bool = False
    # "rest" avoids the local MCP-server dependency; "mcp" routes through it.
    integration_mode: str = "rest"


@dataclass(frozen=True)
class ProcessSpec:
    """A single launchable process: how to start it, its env overlay, and its log file."""

    name: str
    command: list[str]
    environment_overlay: dict[str, str] = field(default_factory=dict)
    log_filename: str = ""


# ── team.env parsing ───────────────────────────────────────────────────────────


def parse_env_file(file_contents: str) -> dict[str, str]:
    """Parse a dotenv-style file body into a dict, ignoring comments and blank lines.

    Only the first '=' delimits key from value, so secret values that themselves
    contain '=' (webhook query strings, base64 padding) survive intact. Surrounding
    whitespace and a single pair of wrapping quotes are stripped from each value.
    """
    parsed_environment: dict[str, str] = {}
    for raw_line in file_contents.splitlines():
        stripped_line = raw_line.strip()
        if not stripped_line or stripped_line.startswith("#"):
            continue
        if "=" not in stripped_line:
            continue
        key_part, _, value_part = stripped_line.partition("=")
        variable_name = key_part.strip()
        variable_value = value_part.strip()
        if len(variable_value) >= 2 and variable_value[0] == variable_value[-1] and variable_value[0] in ("'", '"'):
            variable_value = variable_value[1:-1]
        parsed_environment[variable_name] = variable_value
    return parsed_environment


def load_team_env_file(team_env_path: Path) -> dict[str, str]:
    """Read the repository's team.env file, returning an empty dict when it is absent."""
    if not team_env_path.is_file():
        return {}
    return parse_env_file(team_env_path.read_text(encoding="utf-8"))


# ── Environment assembly ───────────────────────────────────────────────────────


def assemble_demo_environment(base_environment: dict[str, str], config: HarnessConfig) -> dict[str, str]:
    """Layer the SimHITL demo configuration on top of the caller's environment.

    The base environment (process env + team.env + vault-injected secrets) is copied
    and never overwritten where a meaningful value already exists — the launcher only
    *adds* the non-secret demo wiring (channel IDs, SimHITL toggles, build flags). This
    is the same contract scripts/local-demo-env.ps1 encodes, expressed in Python so the
    runners inherit an identical environment on every platform.
    """
    assembled_environment = dict(base_environment)

    # Non-secret channel wiring — always pinned to the POC server's two channels.
    assembled_environment["DISCORD_CHANNEL_ID"] = DISCORD_POC_CHANNEL_ID
    assembled_environment["DISCORD_ESCALATION_CHANNEL_ID"] = DISCORD_ESCALATION_CHANNEL_ID

    # SimHITL controls — the bots hard-exit unless SIM_HITL_MODE is true, and the
    # Discord bridge must accept replies that come from bot accounts.
    assembled_environment["SIM_HITL_MODE"] = "true"
    assembled_environment["SIM_HITL_TESTBOT_RESPONDS"] = "true" if config.testbot_responds else "false"
    assembled_environment["DISCORD_TEST_ALLOW_BOT_REPLIES"] = "true"
    # In SimHITL mode the reply bridge reads poc-chat AS DBAI-TestBot and the SimHITL testbot
    # posts AS DBAI-TestBot (one bot per channel by design), so they share an identity. The
    # bridge must therefore accept replies from its own identity, or the testbot's answers are
    # dropped by the self-reply guard. This is safe: the bridge never posts the checkpoint
    # question (the webhook does), so there is no self-reply loop.
    assembled_environment["DISCORD_ALLOW_SELF_REPLY"] = "true"

    # Build/production controls.
    assembled_environment["SIM_BUILD_MODE"] = "true" if config.sim_build_mode else "false"
    assembled_environment["DEMO_INTRODUCE_BUG"] = "true" if config.introduce_demo_defect else "false"
    assembled_environment["INTEGRATION_MODE"] = config.integration_mode

    # An escalation webhook the caller already provided (the SmithBrosWorkflow2 vault
    # entry) is preserved; we never blank it.
    assembled_environment.setdefault("DISCORD_ESCALATION_WEBHOOK_URL", base_environment.get("DISCORD_ESCALATION_WEBHOOK_URL", ""))

    return assembled_environment


def find_missing_required_secrets(environment: dict[str, str]) -> list[str]:
    """Return the names of required secrets that are absent or blank.

    The two bot tokens and the Jira token are individually mandatory. The LLM key is
    satisfied by any one of the supported providers, so its absence is reported once as
    a single synthetic "LLM_API_KEY" entry rather than three separate names.
    """

    def _is_blank(secret_name: str) -> bool:
        return not (environment.get(secret_name) or "").strip()

    missing_secret_names = [name for name in MANDATORY_SECRET_NAMES if _is_blank(name)]

    has_any_llm_key = any(not _is_blank(name) for name in SUPPORTED_LLM_KEY_NAMES)
    if not has_any_llm_key:
        missing_secret_names.append("LLM_API_KEY (one of ANTHROPIC_API_KEY / OPENAI_API_KEY / GEMINI_API_KEY)")

    return missing_secret_names


# ── Process specs ──────────────────────────────────────────────────────────────


def build_process_specs(config: HarnessConfig) -> list[ProcessSpec]:
    """Return the ordered list of processes the harness launches.

    Order matters: the admin API is first because every other process talks to its
    SQLite store and its readiness endpoint gates the rest. The two bots and the three
    runners follow and may start concurrently once the API is healthy.
    """
    python_executable = config.python_executable
    return [
        ProcessSpec(
            name="admin-api",
            command=[python_executable, "-m", "uvicorn", "admin_console_api:app", "--port", str(config.admin_api_port)],
            log_filename="admin-api.log",
        ),
        ProcessSpec(
            name="simhitl-testbot",
            command=[python_executable, "discord_hitl_bot.py"],
            environment_overlay={"SIM_HITL_BOT_ROLE": "testbot"},
            log_filename="simhitl-testbot.log",
        ),
        ProcessSpec(
            name="simhitl-bossbot",
            command=[python_executable, "discord_hitl_bot.py"],
            environment_overlay={"SIM_HITL_BOT_ROLE": "bossbot"},
            log_filename="simhitl-bossbot.log",
        ),
        ProcessSpec(
            name="intake-runner",
            command=[python_executable, "continuous_live_runner.py"],
            log_filename="intake-runner.log",
        ),
        ProcessSpec(
            name="build-runner",
            command=[python_executable, "build_workflow_runner.py"],
            log_filename="build-runner.log",
        ),
        ProcessSpec(
            name="production-runner",
            command=[python_executable, "production_workflow_runner.py"],
            log_filename="production-runner.log",
        ),
    ]


# ── Health polling ─────────────────────────────────────────────────────────────


def _default_http_get(url: str) -> int:
    """Perform a GET and return the HTTP status code (used by wait_for_http_ok)."""
    with urllib.request.urlopen(url, timeout=5) as response:  # noqa: S310 - localhost only
        return response.getcode()


def wait_for_http_ok(
    url: str,
    timeout_seconds: float,
    http_get: Callable[[str], int] = _default_http_get,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> bool:
    """Poll an HTTP endpoint until it returns 200 or the timeout elapses.

    Connection errors (the port not yet bound) are swallowed and retried. The http_get,
    sleep, and clock callables are injectable so the retry/timeout logic is unit-tested
    without real sockets or wall-clock waits. Returns True on the first 200, else False.
    """
    deadline = clock() + timeout_seconds
    while clock() < deadline:
        try:
            if http_get(url) == 200:
                return True
        except Exception:
            # Any failure (connection refused, HTTP error, DNS) means "not ready yet".
            pass
        sleep(HEALTH_POLL_INTERVAL_SECONDS)
    # One final attempt so a service that came up exactly at the deadline still counts.
    try:
        return http_get(url) == 200
    except Exception:
        return False


# ── Live launch orchestration (thin integration shell) ─────────────────────────


def _start_process(spec: ProcessSpec, working_directory: Path, environment: dict[str, str], log_directory: Path) -> subprocess.Popen:
    """Spawn one process spec, redirecting stdout+stderr to its dedicated log file."""
    process_environment = dict(environment)
    process_environment.update(spec.environment_overlay)
    log_file_path = log_directory / spec.log_filename
    log_file_handle = open(log_file_path, "w", encoding="utf-8", buffering=1)  # noqa: SIM115 - closed at teardown
    started_process = subprocess.Popen(
        spec.command,
        cwd=str(working_directory),
        env=process_environment,
        stdout=log_file_handle,
        stderr=subprocess.STDOUT,
    )
    return started_process


def launch_harness(config: HarnessConfig, workflow_poc_directory: Path, repository_root: Path) -> int:
    """Boot the full process set and block until interrupted (Ctrl+C).

    Returns a process exit code: 0 on a clean operator-initiated shutdown, non-zero when
    a precondition (missing secret, API never became healthy) prevented launch.
    """
    # Assemble the environment the children inherit: process env + team.env + demo wiring.
    base_environment = dict(os.environ)
    team_environment = load_team_env_file(repository_root / "team.env")
    for variable_name, variable_value in team_environment.items():
        base_environment.setdefault(variable_name, variable_value)
    child_environment = assemble_demo_environment(base_environment, config)

    missing_secret_names = find_missing_required_secrets(child_environment)
    if missing_secret_names:
        print("ERROR: required secrets are missing from the environment:", file=sys.stderr)
        for secret_name in missing_secret_names:
            print(f"  - {secret_name}", file=sys.stderr)
        print("Inject them with Forge Vault (and source team.env) before launching.", file=sys.stderr)
        return 2

    log_directory = workflow_poc_directory / DEFAULT_LOG_DIRECTORY_NAME
    log_directory.mkdir(parents=True, exist_ok=True)

    specs = build_process_specs(config)
    admin_api_spec = specs[0]
    dependent_specs = specs[1:]

    running_processes: list[tuple[str, subprocess.Popen]] = []

    def _shutdown_all(_signum=None, _frame=None) -> None:
        print("\nShutting down harness — terminating all child processes ...")
        for process_name, process_handle in reversed(running_processes):
            if process_handle.poll() is None:
                process_handle.terminate()
        for _process_name, process_handle in running_processes:
            try:
                process_handle.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process_handle.kill()

    signal.signal(signal.SIGINT, _shutdown_all)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _shutdown_all)

    print(f"Starting {admin_api_spec.name} ...")
    running_processes.append((admin_api_spec.name, _start_process(admin_api_spec, workflow_poc_directory, child_environment, log_directory)))

    health_url = f"http://localhost:{config.admin_api_port}{ADMIN_API_HEALTH_PATH}"
    print(f"Waiting for admin API at {health_url} ...")
    if not wait_for_http_ok(health_url, ADMIN_API_STARTUP_TIMEOUT_SECONDS):
        print(f"ERROR: admin API did not become healthy within {ADMIN_API_STARTUP_TIMEOUT_SECONDS:.0f}s.", file=sys.stderr)
        print(f"Check {log_directory / admin_api_spec.log_filename} for details.", file=sys.stderr)
        _shutdown_all()
        return 3
    print("Admin API is healthy.")

    for spec in dependent_specs:
        print(f"Starting {spec.name} ...")
        running_processes.append((spec.name, _start_process(spec, workflow_poc_directory, child_environment, log_directory)))

    print("\nHarness is up. Process logs:")
    for spec in specs:
        print(f"  {spec.name:<18} -> {log_directory / spec.log_filename}")
    print("\nDrive the chain with:  npx playwright test tests/live-e2e-drive.spec.ts --headed  (from admin-console-ui/)")
    print("Press Ctrl+C to stop everything.\n")

    # Block until interrupted; surface a child that dies unexpectedly so the operator
    # is not left believing the stack is healthy when it is not.
    try:
        while True:
            for process_name, process_handle in running_processes:
                exit_code = process_handle.poll()
                if exit_code is not None and exit_code != 0:
                    print(f"WARNING: process '{process_name}' exited with code {exit_code}. See its log.", file=sys.stderr)
            time.sleep(2.0)
    except KeyboardInterrupt:
        _shutdown_all()
    return 0


def _parse_command_line_arguments(argument_list: Optional[list[str]] = None) -> argparse.Namespace:
    """Parse the launcher's CLI flags."""
    argument_parser = argparse.ArgumentParser(description="Launch the full live SimHITL end-to-end harness.")
    argument_parser.add_argument(
        "--force-escalation",
        action="store_true",
        help="Make DBAI-TestBot stay silent so the response SLA fires and DBAI-BossBot handles the escalation.",
    )
    argument_parser.add_argument(
        "--sim-build",
        action="store_true",
        help="Wire the hello-world ACA deploy into the build phase (required for the production / App Insights phase).",
    )
    argument_parser.add_argument(
        "--introduce-defect",
        action="store_true",
        help="Make the initial build genuinely deploy the buggy hello-world (missing '!') so real App Insights detects the defect. Implies --sim-build.",
    )
    argument_parser.add_argument(
        "--reset",
        action="store_true",
        help="Reset to a clean baseline (clear local run state + close this harness's test incidents) and exit, without launching.",
    )
    argument_parser.add_argument("--admin-api-port", type=int, default=8000, help="Port for the admin API (default 8000).")
    return argument_parser.parse_args(argument_list)


def perform_reset(workflow_poc_directory: Path, repository_root: Path) -> int:
    """Reset the harness to a clean baseline so the next drive starts from known-clean state.

    Clears the local DB run state + pending checkpoints, then closes the ServiceNow incidents this
    harness created (by correlation tag). Foreign/real incidents are never touched.
    """
    import harness_reset
    from admin_console_store import AdminConsoleStore

    base_environment = dict(os.environ)
    for variable_name, variable_value in load_team_env_file(repository_root / "team.env").items():
        base_environment.setdefault(variable_name, variable_value)

    store = AdminConsoleStore()
    checkpoint_directory = base_environment.get("HITL_CHECKPOINTS_DIR") or str(workflow_poc_directory / ".hitl_checkpoints")
    local_summary = harness_reset.clear_local_run_state(store, checkpoint_directory)
    print("Local run state cleared:")
    for summary_key, summary_value in local_summary.items():
        print(f"  {summary_key}: {summary_value}")

    # Prefer the stored admin-config ServiceNow creds (the ones the API authenticates with)
    # over raw env vars — the latter caused the reset's 401s.
    stored_servicenow_config = None
    try:
        active_config = store.get_active_config()
        if active_config is not None:
            stored_servicenow_config = active_config.servicenow
    except Exception as config_error:
        print(f"WARNING: could not load stored ServiceNow config: {config_error}", file=sys.stderr)
    instance_url, username, password = harness_reset.resolve_servicenow_credentials(
        stored_servicenow_config, base_environment
    )
    if instance_url and username and password:
        try:
            snow_summary = harness_reset.close_tagged_servicenow_incidents(instance_url, username, password)
            print(
                f"ServiceNow test incidents: matched={snow_summary['matched']} "
                f"closed={len(snow_summary['closed'])} failed={len(snow_summary['failed'])}"
            )
            if snow_summary["closed"]:
                print(f"  closed: {', '.join(snow_summary['closed'])}")
        except Exception as snow_error:
            print(f"WARNING: could not close ServiceNow test incidents: {snow_error}", file=sys.stderr)
    else:
        print("ServiceNow credentials not found in env/team.env — skipped incident close.", file=sys.stderr)
    return 0


def main(argument_list: Optional[list[str]] = None) -> int:
    """Entry point: build config from CLI flags and launch the harness."""
    parsed_arguments = _parse_command_line_arguments(argument_list)
    workflow_poc_directory = Path(__file__).resolve().parent
    repository_root = workflow_poc_directory.parent
    if parsed_arguments.reset:
        return perform_reset(workflow_poc_directory, repository_root)
    # --introduce-defect implies --sim-build: there is no buggy deploy to detect unless the
    # build phase actually deploys the hello-world app.
    is_sim_build_enabled = parsed_arguments.sim_build or parsed_arguments.introduce_defect
    config = HarnessConfig(
        python_executable=sys.executable,
        admin_api_port=parsed_arguments.admin_api_port,
        testbot_responds=not parsed_arguments.force_escalation,
        sim_build_mode=is_sim_build_enabled,
        introduce_demo_defect=parsed_arguments.introduce_defect,
    )
    return launch_harness(config, workflow_poc_directory, repository_root)


if __name__ == "__main__":
    raise SystemExit(main())
