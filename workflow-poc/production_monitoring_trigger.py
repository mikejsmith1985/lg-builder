"""
Production monitoring watcher — raises a ServiceNow incident when a production defect is detected.

This is the "watch production forever" half of the deterministic-workflow split. The original SDLC
workflow now terminates deterministically at deploy (see build_workflow_runner._finalize_deployed_sdlc_ticket);
ongoing production health is NOT part of that workflow. Instead this first-class WorkflowTrigger polls
the monitoring provider (Azure App Insights, or the simulator) each runner cycle and, on a new defect,
**creates a ServiceNow incident** — so the defect re-enters the EXISTING intake → SDLC workflow as its
own bounded run (Option A: "a production defect is just another intake"). No dedicated defect workflow,
no in-process auto-spawn — the same push path a human-raised incident already takes.

Reuses existing infrastructure: the MonitoringProvider abstraction (monitoring_providers.py) for
detection and ServiceNowApiClient.create_incident (intake_logic.py) to raise the ticket. A small
SQLite registry de-duplicates across cycles so an ongoing defect is raised once, not every poll.
"""

from __future__ import annotations

import hashlib
import logging
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from typing import Any, Optional

logger = logging.getLogger(__name__)

RAISED_DEFECTS_TABLE_NAME = "raised_production_defects"

# Map a defect signal's severity to a ServiceNow incident priority code.
_PRIORITY_BY_SEVERITY = {"critical": "1", "high": "2", "medium": "3", "low": "4"}
_DEFAULT_PRIORITY_CODE = "3"


class SQLiteRaisedDefectRegistry:
    """Persists which defect signatures already produced a ServiceNow incident, for cross-cycle dedup.

    Without this the watcher would raise a fresh incident for the same ongoing defect on every poll
    cycle. Keyed by a stable signature (type + description + environment). Lives in the same
    workflow_state database as the other runner registries so it survives restarts.
    """

    def __init__(self, database_path: str) -> None:
        self._database_path = database_path
        self._ensure_schema()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self._database_path)

    def _ensure_schema(self) -> None:
        with closing(self._connect()) as connection:
            connection.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {RAISED_DEFECTS_TABLE_NAME} (
                    defect_signature TEXT PRIMARY KEY,
                    snow_incident_number TEXT,
                    created_timestamp TEXT
                )
                """
            )
            connection.commit()

    def is_raised(self, defect_signature: str) -> bool:
        """Return True when an incident has already been raised for this defect signature."""
        with closing(self._connect()) as connection:
            row = connection.execute(
                f"SELECT 1 FROM {RAISED_DEFECTS_TABLE_NAME} WHERE defect_signature = ?",
                (defect_signature,),
            ).fetchone()
        return row is not None

    def record_raised(self, defect_signature: str, snow_incident_number: str) -> None:
        """Record that an incident was raised for this signature (idempotent on the signature)."""
        with closing(self._connect()) as connection:
            connection.execute(
                f"INSERT INTO {RAISED_DEFECTS_TABLE_NAME} "
                f"(defect_signature, snow_incident_number, created_timestamp) VALUES (?, ?, ?) "
                f"ON CONFLICT(defect_signature) DO NOTHING",
                (defect_signature, snow_incident_number, datetime.now(timezone.utc).isoformat()),
            )
            connection.commit()


def _defect_signature(signal: Any) -> str:
    """Stable hash of a defect signal so the same recurring defect is de-duplicated across cycles."""
    raw = f"{getattr(signal, 'signal_type', '')}|{getattr(signal, 'description', '')}|{getattr(signal, 'environment', '')}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


class ProductionMonitoringTrigger:
    """Watcher (implements the WorkflowTrigger contract): scan production, raise a ServiceNow
    incident per NEW defect so it re-enters the existing intake → SDLC workflow.

    Each cycle: scan via the monitoring provider; for each defect not already raised, create a
    ServiceNow incident and record its signature. One bad signal never stops the others.
    """

    name = "production_monitoring"

    def __init__(
        self,
        *,
        monitoring_provider: Any,
        raised_defect_registry: SQLiteRaisedDefectRegistry,
        snow_instance_url: Optional[str],
        snow_username: Optional[str],
        snow_password: Optional[str],
        is_active: bool,
        monitored_environment: str = "production",
    ) -> None:
        self._monitoring_provider = monitoring_provider
        self._registry = raised_defect_registry
        self._snow_instance_url = snow_instance_url
        self._snow_username = snow_username
        self._snow_password = snow_password
        self._is_active = is_active
        self._environment = monitored_environment

    def is_enabled(self) -> bool:
        # Only watch when monitoring is genuinely active AND ServiceNow is configured to receive the
        # incident (without a target instance there is nowhere to push the defect).
        return bool(self._is_active and self._snow_instance_url)

    async def run_cycle(self) -> list[str]:
        try:
            scan_result = await self._monitoring_provider.scan(
                "production_watcher", "", self._environment
            )
        except Exception as scan_error:  # noqa: BLE001 — a scan failure must not stop other triggers
            logger.warning("Production monitoring scan failed this cycle: %s", scan_error)
            return []

        if getattr(scan_result, "scan_error", None):
            logger.warning("Production monitoring scan inconclusive: %s", scan_result.scan_error)
            return []
        if not getattr(scan_result, "has_defects", False):
            return []

        raised_incident_numbers: list[str] = []
        for defect_signal in scan_result.defect_signals:
            signature = _defect_signature(defect_signal)
            if self._registry.is_raised(signature):
                continue
            try:
                incident = self._create_incident(defect_signal)
                incident_number = (incident or {}).get("number", "") or ""
                self._registry.record_raised(signature, incident_number)
                raised_incident_numbers.append(incident_number or signature)
                logger.info(
                    "Production watcher: raised ServiceNow incident %s for %s defect '%s' "
                    "— it will re-enter the SDLC intake workflow.",
                    incident_number or "(number unknown)",
                    getattr(defect_signal, "severity", "?"),
                    getattr(defect_signal, "description", ""),
                )
            except Exception as raise_error:  # noqa: BLE001 — one bad signal must not stop the rest
                logger.warning(
                    "Production watcher: failed to raise incident for defect '%s': %s",
                    getattr(defect_signal, "description", ""),
                    raise_error,
                )
        return raised_incident_numbers

    def _create_incident(self, defect_signal: Any) -> dict[str, Any]:
        from intake_logic import ServiceNowApiClient

        client = ServiceNowApiClient(
            instance_url=self._snow_instance_url,
            username=self._snow_username,
            password=self._snow_password,
            table_name="incident",
        )
        description_text = getattr(defect_signal, "description", "") or "(no detail)"
        signal_type = getattr(defect_signal, "signal_type", "defect")
        severity = getattr(defect_signal, "severity", "medium")
        short_description = f"[Auto-detected] {signal_type}: {description_text[:80]}"
        full_description = (
            "Production monitoring detected a defect and raised this incident automatically so it "
            "re-enters the standard intake -> build -> deploy workflow.\n\n"
            f"Signal type: {signal_type}\n"
            f"Severity: {severity}\n"
            f"Environment: {getattr(defect_signal, 'environment', self._environment)}\n"
            f"Detected by: {getattr(defect_signal, 'source_provider', 'monitoring')}\n\n"
            f"Detail: {description_text}"
        )
        priority_code = _PRIORITY_BY_SEVERITY.get(str(severity).lower(), _DEFAULT_PRIORITY_CODE)
        return client.create_incident(
            short_description=short_description,
            description=full_description,
            priority_code=priority_code,
            category="software",
        )
