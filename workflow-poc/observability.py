"""
Workflow observability helpers for tracing orchestration events.

This module provides provider-aware trace sinks for logging events in shapes that
align with LangSmith and Application Insights style telemetry.  It also exposes
helpers that LLM clients use to emit Langfuse generation spans without needing a
direct reference to the Langfuse client at call time.
"""

from __future__ import annotations

import contextvars
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import logging
import os
from typing import Any, Optional, Protocol


# Holds the active workflow run ID across the call stack so LLM clients can link
# their generation spans to the parent trace without requiring a method-signature change.
_current_workflow_trace_id: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "current_workflow_trace_id", default=None
)


def set_current_workflow_trace_id(trace_id: str) -> None:
    """Record the workflow run ID at the start of each run so generation spans can reference it."""
    _current_workflow_trace_id.set(trace_id)


def get_current_workflow_trace_id() -> Optional[str]:
    """Return the run ID set for the current context, or None when called outside a workflow run."""
    return _current_workflow_trace_id.get()


class _NoOpGenerationSpan:
    """Stand-in returned when Langfuse is not configured — .end() is always a safe no-op."""

    def end(self, **kwargs: Any) -> None:
        pass


def start_langfuse_generation(
    langfuse_client: Any,
    generation_name: str,
    model_name: str,
    model_parameters: dict,
    input_messages: list,
) -> Any:
    """Open a Langfuse generation span linked to the current workflow trace.

    Returns a no-op span when Langfuse is not configured or when span creation fails,
    so callers never need to guard against None and telemetry never breaks real calls.
    The caller must call .end(output=..., usage=...) after the LLM responds.
    """
    if langfuse_client is None:
        return _NoOpGenerationSpan()
    try:
        return langfuse_client.generation(
            trace_id=get_current_workflow_trace_id(),
            name=generation_name,
            model=model_name,
            model_parameters=model_parameters,
            input=input_messages,
        )
    except Exception:
        return _NoOpGenerationSpan()


OBSERVABILITY_PROVIDER_ENV_NAME = "WORKFLOW_OBSERVABILITY_PROVIDER"
OBSERVABILITY_PROVIDER_LANGSMITH = "langsmith"
OBSERVABILITY_PROVIDER_LANGFUSE = "langfuse"
OBSERVABILITY_PROVIDER_APPLICATION_INSIGHTS = "application_insights"
OBSERVABILITY_PROVIDER_BOTH = "both"
OBSERVABILITY_PROVIDER_LOGGING = "logging"

LANGFUSE_PUBLIC_KEY_ENV_NAME = "LANGFUSE_PUBLIC_KEY"
LANGFUSE_SECRET_KEY_ENV_NAME = "LANGFUSE_SECRET_KEY"
LANGFUSE_HOST_ENV_NAME = "LANGFUSE_HOST"
LANGFUSE_DEFAULT_HOST = "https://cloud.langfuse.com"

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


class LangfuseTraceSink:
    """Trace sink that sends workflow events to Langfuse as traces.

    Langfuse captures every workflow run as a named trace with metadata so you
    can filter by ticket, phase, or outcome in the Langfuse dashboard. Each LLM
    call inside the workflow should additionally use langfuse.generation() for
    token-level cost and latency visibility.

    Falls back silently to logging when the langfuse package is not installed
    or when credentials are missing, so the workflow never fails due to telemetry.
    """

    def __init__(
        self,
        public_key: str,
        secret_key: str,
        host: str = LANGFUSE_DEFAULT_HOST,
        fallback_trace_sink: Optional[WorkflowTraceSink] = None,
    ):
        self.fallback_trace_sink = fallback_trace_sink or LoggingTraceSink()
        self._client: Any = None
        try:
            from langfuse import Langfuse  # type: ignore[import]
            self._client = Langfuse(public_key=public_key, secret_key=secret_key, host=host)
            logger.info("Langfuse tracing enabled (host=%s).", host)
        except ImportError:
            logger.warning(
                "langfuse package not installed — install it with: pip install langfuse. "
                "Falling back to logging sink."
            )
        except Exception as client_error:
            logger.warning("Langfuse client initialisation failed: %s. Falling back to logging.", client_error)

    def emit_trace_event(self, workflow_trace_event: WorkflowTraceEvent) -> None:
        if self._client is not None:
            try:
                self._client.trace(
                    id=workflow_trace_event.trace_id,
                    name=workflow_trace_event.event_name,
                    metadata={
                        "workflow_phase": workflow_trace_event.workflow_phase,
                        "occurred_timestamp": workflow_trace_event.occurred_timestamp,
                        **workflow_trace_event.event_details,
                    },
                )
                return
            except Exception as emit_error:
                logger.debug("Langfuse trace emission failed: %s", emit_error)
        self.fallback_trace_sink.emit_trace_event(workflow_trace_event)

    @classmethod
    def from_environment(cls) -> "LangfuseTraceSink":
        """Build from LANGFUSE_* env vars, falling back to a logging sink if unconfigured."""
        public_key = (os.getenv(LANGFUSE_PUBLIC_KEY_ENV_NAME) or "").strip()
        secret_key = (os.getenv(LANGFUSE_SECRET_KEY_ENV_NAME) or "").strip()
        host = (os.getenv(LANGFUSE_HOST_ENV_NAME) or LANGFUSE_DEFAULT_HOST).strip()
        return cls(public_key=public_key, secret_key=secret_key, host=host)

    def flush(self) -> None:
        """Flush any buffered events before process exit."""
        if self._client is not None:
            try:
                self._client.flush()
            except Exception:
                pass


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

        if configured_provider == OBSERVABILITY_PROVIDER_LANGFUSE:
            return cls(trace_sinks=[LangfuseTraceSink.from_environment()])
        if configured_provider == OBSERVABILITY_PROVIDER_LANGSMITH:
            return cls(trace_sinks=[LangSmithTraceSink()])
        if configured_provider == OBSERVABILITY_PROVIDER_APPLICATION_INSIGHTS:
            return cls(trace_sinks=[ApplicationInsightsTraceSink()])
        if configured_provider == OBSERVABILITY_PROVIDER_BOTH:
            return cls(trace_sinks=[LangSmithTraceSink(), ApplicationInsightsTraceSink()])
        return cls(trace_sinks=[LoggingTraceSink()])

    def get_langfuse_client(self) -> Optional[Any]:
        """Return the underlying Langfuse SDK client if a Langfuse sink is active, else None."""
        for trace_sink in self.trace_sinks:
            if isinstance(trace_sink, LangfuseTraceSink) and trace_sink._client is not None:
                return trace_sink._client
        return None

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
