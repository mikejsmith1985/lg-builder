"""
Workflow observability helpers for tracing orchestration events.

This module provides provider-aware trace sinks for logging events in shapes that
align with LangSmith and Application Insights style telemetry.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import logging
import os
from typing import Any, Optional, Protocol


OBSERVABILITY_PROVIDER_ENV_NAME = "WORKFLOW_OBSERVABILITY_PROVIDER"
OBSERVABILITY_PROVIDER_LANGSMITH = "langsmith"
OBSERVABILITY_PROVIDER_APPLICATION_INSIGHTS = "application_insights"
OBSERVABILITY_PROVIDER_BOTH = "both"
OBSERVABILITY_PROVIDER_LOGGING = "logging"

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class WorkflowTraceEvent:
    """Represents one trace event emitted by workflow orchestration."""

    trace_id: str
    event_name: str
    workflow_phase: str
    event_details: dict[str, Any]
    occurred_timestamp: str


class WorkflowTraceSink(Protocol):
    """Protocol for sink implementations that handle workflow trace events."""

    def emit_trace_event(self, workflow_trace_event: WorkflowTraceEvent) -> None:
        """Emit one trace event to the sink destination."""


class LoggingTraceSink:
    """Trace sink that writes structured workflow events to logger output."""

    def emit_trace_event(self, workflow_trace_event: WorkflowTraceEvent) -> None:
        logger.info(
            "Workflow trace event emitted.",
            extra={"workflow_trace_event": asdict(workflow_trace_event)},
        )


class LangSmithTraceSink:
    """Trace sink that formats events using a LangSmith-compatible envelope."""

    def __init__(self, fallback_trace_sink: Optional[WorkflowTraceSink] = None):
        self.fallback_trace_sink = fallback_trace_sink or LoggingTraceSink()

    def emit_trace_event(self, workflow_trace_event: WorkflowTraceEvent) -> None:
        langsmith_payload = {
            "name": workflow_trace_event.event_name,
            "run_type": "chain",
            "inputs": workflow_trace_event.event_details,
            "extra": {
                "metadata": {
                    "trace_id": workflow_trace_event.trace_id,
                    "workflow_phase": workflow_trace_event.workflow_phase,
                    "occurred_timestamp": workflow_trace_event.occurred_timestamp,
                    "provider": OBSERVABILITY_PROVIDER_LANGSMITH,
                }
            },
        }
        logger.info("LangSmith trace envelope prepared.", extra={"langsmith_trace": langsmith_payload})
        self.fallback_trace_sink.emit_trace_event(workflow_trace_event)


class ApplicationInsightsTraceSink:
    """Trace sink that formats events using an Application Insights envelope."""

    def __init__(self, fallback_trace_sink: Optional[WorkflowTraceSink] = None):
        self.fallback_trace_sink = fallback_trace_sink or LoggingTraceSink()

    def emit_trace_event(self, workflow_trace_event: WorkflowTraceEvent) -> None:
        app_insights_envelope = {
            "name": workflow_trace_event.event_name,
            "time": workflow_trace_event.occurred_timestamp,
            "iKey": os.getenv("APPLICATIONINSIGHTS_INSTRUMENTATION_KEY", ""),
            "data": {
                "baseType": "EventData",
                "baseData": {
                    "name": workflow_trace_event.event_name,
                    "properties": {
                        "trace_id": workflow_trace_event.trace_id,
                        "workflow_phase": workflow_trace_event.workflow_phase,
                        "event_details": json.dumps(workflow_trace_event.event_details, ensure_ascii=True),
                        "provider": OBSERVABILITY_PROVIDER_APPLICATION_INSIGHTS,
                    },
                },
            },
        }
        logger.info(
            "Application Insights trace envelope prepared.",
            extra={"application_insights_trace": app_insights_envelope},
        )
        self.fallback_trace_sink.emit_trace_event(workflow_trace_event)


class WorkflowObservabilityTracer:
    """Coordinates trace emission across configured observability sinks."""

    def __init__(self, trace_sinks: Optional[list[WorkflowTraceSink]] = None):
        self.trace_sinks = trace_sinks or [LoggingTraceSink()]

    @classmethod
    def from_environment(cls) -> "WorkflowObservabilityTracer":
        configured_provider = os.getenv(
            OBSERVABILITY_PROVIDER_ENV_NAME,
            OBSERVABILITY_PROVIDER_LOGGING,
        ).strip().lower()

        if configured_provider == OBSERVABILITY_PROVIDER_LANGSMITH:
            return cls(trace_sinks=[LangSmithTraceSink()])
        if configured_provider == OBSERVABILITY_PROVIDER_APPLICATION_INSIGHTS:
            return cls(trace_sinks=[ApplicationInsightsTraceSink()])
        if configured_provider == OBSERVABILITY_PROVIDER_BOTH:
            return cls(trace_sinks=[LangSmithTraceSink(), ApplicationInsightsTraceSink()])
        return cls(trace_sinks=[LoggingTraceSink()])

    def emit_event(
        self,
        trace_id: str,
        event_name: str,
        workflow_phase: str,
        event_details: Optional[dict[str, Any]] = None,
    ) -> None:
        trace_event = WorkflowTraceEvent(
            trace_id=trace_id,
            event_name=event_name,
            workflow_phase=workflow_phase,
            event_details=event_details or {},
            occurred_timestamp=datetime.now(timezone.utc).isoformat(),
        )
        for trace_sink in self.trace_sinks:
            trace_sink.emit_trace_event(trace_event)
