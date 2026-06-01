"""
ACA deployment service for the Hello World POC application.

This service is the agentic "Merge & Deploy" step in the build workflow.  It
drives the Azure Container Apps hello-world service via the Azure CLI so the
workflow can introduce or fix the bug without rebuilding the Docker image —
the INTRODUCE_BUG environment variable on the ACA app is toggled instead.

Two operation modes:

  introduce_bug=False (normal build / bug-fix deployment)
    → az containerapp update ... --set-env-vars INTRODUCE_BUG=false
    → /hello returns 200 {"message": "Hello, World!"}
    → App Insights sees only successful requests → monitoring returns clean

  introduce_bug=True (deliberately buggy deployment for POC demo)
    → az containerapp update ... --set-env-vars INTRODUCE_BUG=true
    → /hello returns 500 with missing-exclamation detail
    → App Insights captures a failed_request → monitoring raises DefectSignal

SIM_BUILD_MODE guard:
  This service calls real Azure CLI commands and modifies live infrastructure.
  SIM_BUILD_MODE=true must be set in the environment before it will run, for
  the same reason as HelloWorldCodeExecutionService — accidental production
  deployment must be impossible.

  In automated tests, mock this service rather than letting it reach Azure.

Required environment variables:
  SIM_BUILD_MODE                  must be "true"
  HELLO_WORLD_ACA_APP_NAME        Container App name (default: dbai-hello-world)
  HELLO_WORLD_ACA_RESOURCE_GROUP  resource group (default: dbai-poc-rg)
  HELLO_WORLD_SERVICE_URL         base URL of the deployed service (for audit log)
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
from dataclasses import dataclass

logger = logging.getLogger(__name__)


def _resolve_azure_cli_executable() -> str:
    """Return the full path to the Azure CLI launcher, or the bare name as a fallback.

    On Windows the CLI ships as 'az.cmd', which CreateProcess (used by subprocess with
    shell=False) cannot launch when invoked as bare 'az' — it only finds 'az.exe', so the
    call fails with FileNotFoundError and the buggy deploy silently never runs. Resolving
    the real launcher path via shutil.which (which honors PATHEXT and finds az.cmd) makes the
    invocation work on Windows while remaining correct on POSIX, where it resolves to 'az'.
    """
    return shutil.which("az") or "az"

# ── Constants ─────────────────────────────────────────────────────────────────

SIM_BUILD_MODE_ENV_KEY = "SIM_BUILD_MODE"
ACA_APP_NAME_ENV_KEY = "HELLO_WORLD_ACA_APP_NAME"
ACA_RESOURCE_GROUP_ENV_KEY = "HELLO_WORLD_ACA_RESOURCE_GROUP"
HELLO_WORLD_SERVICE_URL_ENV_KEY = "HELLO_WORLD_SERVICE_URL"

DEFAULT_ACA_APP_NAME = "dbai-hello-world"
DEFAULT_ACA_RESOURCE_GROUP = "dbai-poc-rg"
DEFAULT_HELLO_WORLD_URL = "https://dbai-hello-world.gentledune-76ebb71e.eastus.azurecontainerapps.io"

# AZ CLI timeout — ACA env-var updates typically complete in 15-30 seconds.
_AZ_CLI_TIMEOUT_SECONDS = 120


@dataclass
class ACADeploymentResult:
    """Outcome of one hello-world ACA deployment operation."""

    success: bool
    app_url: str
    introduce_bug: bool
    error_message: str = ""
    az_cli_output: str = ""


class HelloWorldACADeploymentService:
    """Drive the hello-world ACA app to a buggy or clean state via Azure CLI.

    The Docker image never changes — only the INTRODUCE_BUG environment
    variable is toggled on the running Container App.  ACA propagates the
    change and restarts the container in ~15-30 seconds.

    Callers should inject a mock in tests:
        deployment_service = MagicMock(spec=HelloWorldACADeploymentService)
        deployment_service.deploy.return_value = ACADeploymentResult(
            success=True, app_url="https://...", introduce_bug=False
        )
    """

    def __init__(
        self,
        app_name: str | None = None,
        resource_group: str | None = None,
        app_url: str | None = None,
    ) -> None:
        self._app_name = (
            app_name
            or os.getenv(ACA_APP_NAME_ENV_KEY, DEFAULT_ACA_APP_NAME)
        )
        self._resource_group = (
            resource_group
            or os.getenv(ACA_RESOURCE_GROUP_ENV_KEY, DEFAULT_ACA_RESOURCE_GROUP)
        )
        self._app_url = (
            app_url
            or os.getenv(HELLO_WORLD_SERVICE_URL_ENV_KEY, DEFAULT_HELLO_WORLD_URL)
        )

    def deploy(self, introduce_bug: bool = False) -> ACADeploymentResult:
        """Toggle the INTRODUCE_BUG env var on the running ACA app.

        Args:
            introduce_bug: When True, the deployed app will return HTTP 500
                on /hello — simulating the missing-exclamation defect that
                App Insights will detect.  When False, the app returns 200.

        Returns:
            ACADeploymentResult describing the outcome.

        Raises:
            EnvironmentError: If SIM_BUILD_MODE is not enabled.
        """
        _require_sim_build_mode()

        bug_flag = "true" if introduce_bug else "false"
        logger.info(
            "Deploying hello-world to ACA: app=%s rg=%s INTRODUCE_BUG=%s",
            self._app_name,
            self._resource_group,
            bug_flag,
        )

        az_command = [
            _resolve_azure_cli_executable(), "containerapp", "update",
            "--name", self._app_name,
            "--resource-group", self._resource_group,
            "--set-env-vars", f"INTRODUCE_BUG={bug_flag}",
            "--output", "json",
        ]

        try:
            result = subprocess.run(
                az_command,
                capture_output=True,
                text=True,
                timeout=_AZ_CLI_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired:
            error_message = (
                f"az containerapp update timed out after {_AZ_CLI_TIMEOUT_SECONDS}s."
            )
            logger.error(error_message)
            return ACADeploymentResult(
                success=False,
                app_url=self._app_url,
                introduce_bug=introduce_bug,
                error_message=error_message,
            )
        except FileNotFoundError:
            error_message = (
                "Azure CLI ('az') not found. Install it: "
                "https://learn.microsoft.com/cli/azure/install-azure-cli"
            )
            logger.error(error_message)
            return ACADeploymentResult(
                success=False,
                app_url=self._app_url,
                introduce_bug=introduce_bug,
                error_message=error_message,
            )

        if result.returncode != 0:
            error_detail = (result.stderr or result.stdout or "").strip()
            logger.error(
                "az containerapp update failed (exit %d): %s",
                result.returncode,
                error_detail[:300],
            )
            return ACADeploymentResult(
                success=False,
                app_url=self._app_url,
                introduce_bug=introduce_bug,
                error_message=error_detail[:300],
                az_cli_output=error_detail,
            )

        logger.info(
            "ACA update succeeded: INTRODUCE_BUG=%s on %s — URL: %s/hello",
            bug_flag,
            self._app_name,
            self._app_url,
        )
        return ACADeploymentResult(
            success=True,
            app_url=self._app_url,
            introduce_bug=introduce_bug,
            az_cli_output=(result.stdout or "").strip()[:200],
        )

    def get_app_url(self) -> str:
        """Return the base URL of the deployed hello-world service."""
        return self._app_url


# ── Module-level guard helper ─────────────────────────────────────────────────


def _require_sim_build_mode() -> None:
    """Raise if SIM_BUILD_MODE is not enabled.

    This prevents accidental live Azure deployments from code paths that
    should be mocked in tests or disabled in non-POC environments.
    """
    is_enabled = os.getenv(SIM_BUILD_MODE_ENV_KEY, "").lower() in ("true", "1", "yes")
    if not is_enabled:
        raise EnvironmentError(
            f"{SIM_BUILD_MODE_ENV_KEY} is not set to 'true'.  "
            "The ACA deployment service is POC-only and must be explicitly enabled."
        )
