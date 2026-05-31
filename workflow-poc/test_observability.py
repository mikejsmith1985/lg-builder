"""
Tests for workflow observability tracer and provider-specific sink configuration.
"""

from __future__ import annotations

import logging
from unittest.mock import MagicMock

from observability import (
    OBSERVABILITY_PROVIDER_ENV_NAME,
    ApplicationInsightsTraceSink,
    LangSmithTraceSink,
    LangfuseTraceSink,
    LoggingTraceSink,
    WorkflowObservabilityTracer,
    _NoOpGenerationSpan,
    get_current_workflow_trace_id,
    set_current_workflow_trace_id,
    start_langfuse_generation,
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


def test_tracer_get_langfuse_client_returns_none_when_no_langfuse_sink():
    """GIVEN a tracer with only a logging sink WHEN get_langfuse_client called THEN None is returned."""
    tracer = WorkflowObservabilityTracer(trace_sinks=[LoggingTraceSink()])
    assert tracer.get_langfuse_client() is None


def test_tracer_get_langfuse_client_returns_client_when_langfuse_sink_active():
    """GIVEN a LangfuseTraceSink with a mock client WHEN get_langfuse_client called THEN client is returned."""
    fake_sdk_client = MagicMock()
    sink = LangfuseTraceSink.__new__(LangfuseTraceSink)
    sink._client = fake_sdk_client
    sink.fallback_trace_sink = LoggingTraceSink()
    tracer = WorkflowObservabilityTracer(trace_sinks=[sink])
    assert tracer.get_langfuse_client() is fake_sdk_client


def test_set_and_get_current_workflow_trace_id():
    """GIVEN a trace ID set via set_current_workflow_trace_id WHEN get called THEN same ID is returned."""
    set_current_workflow_trace_id("run-abc-123")
    assert get_current_workflow_trace_id() == "run-abc-123"


def test_start_langfuse_generation_returns_noop_when_client_is_none():
    """GIVEN langfuse_client=None WHEN start_langfuse_generation called THEN a no-op span is returned."""
    span = start_langfuse_generation(None, "test", "model-x", {}, [])
    assert isinstance(span, _NoOpGenerationSpan)
    span.end(output="done", usage={"input": 10, "output": 5})  # must not raise


def test_start_langfuse_generation_calls_client_generation():
    """GIVEN a mock Langfuse client WHEN start_langfuse_generation called THEN client.generation is invoked."""
    fake_client = MagicMock()
    set_current_workflow_trace_id("run-xyz-456")
    start_langfuse_generation(
        fake_client,
        generation_name="dor-validation",
        model_name="claude-haiku",
        model_parameters={"max_tokens": 1024},
        input_messages=[{"role": "user", "content": "hello"}],
    )
    fake_client.generation.assert_called_once()
    call_kwargs = fake_client.generation.call_args.kwargs
    assert call_kwargs["trace_id"] == "run-xyz-456"
    assert call_kwargs["name"] == "dor-validation"
    assert call_kwargs["model"] == "claude-haiku"


def test_start_langfuse_generation_returns_noop_when_client_raises():
    """GIVEN a Langfuse client that throws WHEN start_langfuse_generation called THEN no-op span is returned."""
    broken_client = MagicMock()
    broken_client.generation.side_effect = RuntimeError("connection refused")
    span = start_langfuse_generation(broken_client, "test", "model-x", {}, [])
    assert isinstance(span, _NoOpGenerationSpan)
