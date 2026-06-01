"""
Minimal hello-world code execution service for the build workflow POC.

Writes a hello_world.py source file to a temporary directory, executes it with
the local Python interpreter, and validates the output matches the acceptance
criteria.  This demonstrates the agentic build concept in a self-contained way
that requires no external cloud environment.

POC-ONLY:  In production this module would delegate to a real CI/CD pipeline
or an agent-controlled sandbox.  The SIM_BUILD_MODE=true environment variable
must be set to enable this service so it cannot accidentally run in production.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# ── Source templates ──────────────────────────────────────────────────────────

# Correct implementation — output includes the exclamation mark.
_HELLO_WORLD_SOURCE_CORRECT = 'print("Hello, World!")\n'

# Buggy implementation — missing exclamation mark; used to demonstrate monitoring.
_HELLO_WORLD_SOURCE_WITH_BUG = 'print("Hello, World")\n'

# Bug-fix implementation — restores the exclamation mark.
_HELLO_WORLD_SOURCE_BUG_FIX = 'print("Hello, World!")\n'

HELLO_WORLD_EXPECTED_OUTPUT = "Hello, World!"
HELLO_WORLD_EXPECTED_OUTPUT_BUG = "Hello, World"
HELLO_WORLD_SCRIPT_FILENAME = "hello_world.py"

# Execution timeout in seconds — sufficient for even the slowest dev machine.
_EXECUTION_TIMEOUT_SECONDS = 10

SIM_BUILD_MODE_ENV_KEY = "SIM_BUILD_MODE"


@dataclass
class HelloWorldBuildResult:
    """Encapsulates the outcome of one hello-world build and execution cycle."""

    success: bool
    output: str
    pr_url: str
    is_output_correct: bool
    script_path: str
    error_message: str = ""
    validation_notes: str = ""


class HelloWorldCodeExecutionService:
    """Write, execute, and validate a hello-world Python application.

    Accepts an `introduce_bug` flag so the same service can produce a buggy
    first build (for the defect-detection scenario) and a fixed second build
    (for the bug-fix validation scenario).

    The service writes to a caller-supplied working directory so tests can
    inspect the produced files and the build state is deterministic across
    repeated invocations.
    """

    def __init__(
        self,
        introduce_bug: bool = False,
        working_directory: Optional[str] = None,
    ) -> None:
        """Initialise the service.

        Args:
            introduce_bug: When True, the generated hello_world.py contains
                the known exclamation-mark defect.  Default False (correct build).
            working_directory: Directory where hello_world.py is written.
                Defaults to a fresh temporary directory if not supplied.
        """
        self._introduce_bug = introduce_bug
        self._working_directory = working_directory

    def execute_build(self, run_id: str) -> HelloWorldBuildResult:
        """Write, execute, and validate hello_world.py for the given build run.

        Args:
            run_id: Build run identifier; used as part of the fake PR URL.

        Returns:
            HelloWorldBuildResult describing success/failure and output.
        """
        _require_sim_build_mode()

        resolved_working_directory = self._working_directory or tempfile.mkdtemp(
            prefix=f"hello_world_build_{run_id}_"
        )
        Path(resolved_working_directory).mkdir(parents=True, exist_ok=True)
        script_path = str(Path(resolved_working_directory) / HELLO_WORLD_SCRIPT_FILENAME)

        source_code = (
            _HELLO_WORLD_SOURCE_WITH_BUG if self._introduce_bug else _HELLO_WORLD_SOURCE_CORRECT
        )
        _write_script(script_path, source_code)
        logger.info(
            "Build %s: wrote hello_world.py (introduce_bug=%s) to %s",
            run_id,
            self._introduce_bug,
            script_path,
        )

        execution_output, execution_error = _run_script(script_path)

        if execution_error:
            return HelloWorldBuildResult(
                success=False,
                output="",
                pr_url="",
                is_output_correct=False,
                script_path=script_path,
                error_message=execution_error,
                validation_notes="Script execution raised an error.",
            )

        is_output_correct = execution_output.strip() == HELLO_WORLD_EXPECTED_OUTPUT
        validation_notes = _build_validation_notes(execution_output, is_output_correct, self._introduce_bug)

        # Fake PR URL points at the generated script so reviewers can inspect it.
        pr_url = f"file://{Path(script_path).as_posix()}?run_id={run_id}"

        logger.info(
            "Build %s: execution output=%r, is_output_correct=%s",
            run_id,
            execution_output.strip(),
            is_output_correct,
        )
        return HelloWorldBuildResult(
            success=True,
            output=execution_output,
            pr_url=pr_url,
            is_output_correct=is_output_correct,
            script_path=script_path,
            validation_notes=validation_notes,
        )


class HelloWorldBugFixExecutionService(HelloWorldCodeExecutionService):
    """Execute the corrected hello-world build — a convenience alias for bug-fix runs."""

    def __init__(self, working_directory: Optional[str] = None) -> None:
        super().__init__(introduce_bug=False, working_directory=working_directory)


# ── Module-level helpers ──────────────────────────────────────────────────────


def _require_sim_build_mode() -> None:
    """Guard: raise if SIM_BUILD_MODE is not enabled.

    This prevents the code-execution service from running outside of
    controlled POC environments where sandbox isolation is not guaranteed.
    """
    is_sim_mode_enabled = os.getenv(SIM_BUILD_MODE_ENV_KEY, "").lower() in ("true", "1", "yes")
    if not is_sim_mode_enabled:
        raise EnvironmentError(
            f"{SIM_BUILD_MODE_ENV_KEY} is not set to 'true'.  "
            "The code execution service is POC-only and must be explicitly enabled."
        )


def _write_script(script_path: str, source_code: str) -> None:
    """Write source_code to script_path atomically."""
    Path(script_path).write_text(source_code, encoding="utf-8")


def _run_script(script_path: str) -> tuple[str, str]:
    """Execute script_path with the current Python interpreter.

    Returns:
        A (stdout, stderr_or_error_description) tuple.
        stdout is the script output on success; stderr_or_error_description is
        non-empty only when the script fails or times out.
    """
    try:
        result = subprocess.run(
            [sys.executable, script_path],
            capture_output=True,
            text=True,
            timeout=_EXECUTION_TIMEOUT_SECONDS,
        )
        if result.returncode != 0:
            error_detail = result.stderr.strip() or f"Non-zero exit code: {result.returncode}"
            return "", error_detail
        return result.stdout, ""
    except subprocess.TimeoutExpired:
        return "", f"Script execution timed out after {_EXECUTION_TIMEOUT_SECONDS}s."
    except Exception as execution_error:
        return "", str(execution_error)


def _build_validation_notes(
    execution_output: str,
    is_output_correct: bool,
    had_bug_introduced: bool,
) -> str:
    """Produce a human-readable validation summary for the audit log."""
    stripped_output = execution_output.strip()
    if is_output_correct:
        return (
            f"Output validated: '{stripped_output}' matches expected '{HELLO_WORLD_EXPECTED_OUTPUT}'."
        )
    if had_bug_introduced:
        return (
            f"Expected defect confirmed: output is '{stripped_output}' — "
            f"missing '!' (expected '{HELLO_WORLD_EXPECTED_OUTPUT}')."
        )
    return (
        f"Validation failed: output is '{stripped_output}', "
        f"expected '{HELLO_WORLD_EXPECTED_OUTPUT}'."
    )
