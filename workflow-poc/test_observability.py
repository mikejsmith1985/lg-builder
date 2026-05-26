"""
Tests for workflow observability tracer and provider-specific sink configuration.
"""

from __future__ import annotations

import logging

from observability import (
    OBSERVABILITY_PROVIDER_ENV_NAME,
    ApplicationInsightsTraceSink,
    LangSmithTraceSink,
    LoggingTraceSink,
    WorkflowObservabilityTracer,
)


def test_tracer_defaults_to_logging_sink(monkeypatch):
    """GIVEN provider env unset WHEN tracer created THEN logging sink is configured."""
    monkeypatch.delenv(OBSERVABILITY_PROVIDER_ENV_NAME, raising=False)
    workflow_tracer = WorkflowObservabilityTracer.from_environment()

    assert len(workflow_tracer.trace_sinks) == 1
    assert isinstance(workflow_tracer.trace_sinks[0], LoggingTraceSink)


def test_tracer_configures_langsmith_and_application_insights(monkeypatch):
    """GIVEN provider is both WHEN tracer created THEN both provider sinks are active."""
    monkeypatch.setenv(OBSERVABILITY_PROVIDER_ENV_NAME, "both")
    workflow_tracer = WorkflowObservabilityTracer.from_environment()

    sink_type_names = {type(trace_sink).__name__ for trace_sink in workflow_tracer.trace_sinks}
    assert "LangSmithTraceSink" in sink_type_names
    assert "ApplicationInsightsTraceSink" in sink_type_names


def test_tracer_emits_structured_events_to_caplog(caplog):
    """GIVEN trace event WHEN emitted THEN structured log entries include provider envelopes."""
    workflow_tracer = WorkflowObservabilityTracer(
        trace_sinks=[LangSmithTraceSink(), ApplicationInsightsTraceSink()]
    )

    with caplog.at_level(logging.INFO):
        workflow_tracer.emit_event(
            trace_id="run-123",
            event_name="VALIDATION_COMPLETE",
            workflow_phase="VALIDATION",
            event_details={"is_ready": True},
        )

    assert "LangSmith trace envelope prepared." in caplog.text
    assert "Application Insights trace envelope prepared." in caplog.text
