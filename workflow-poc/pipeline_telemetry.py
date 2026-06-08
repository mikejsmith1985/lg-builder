"""
Thin telemetry abstraction for the DBAI pipeline.

telemetry.emit(event_name, attributes) always writes a structured log line.
When OTEL_EXPORTER_OTLP_ENDPOINT is set the same event is exported to any
OpenTelemetry backend (Datadog, Grafana, Honeycomb, Splunk, etc.) via both
traces and metrics — zero additional configuration required.

Enterprise setup: set OTEL_EXPORTER_OTLP_ENDPOINT=https://your-collector:4318
and import a pre-built dashboard JSON from docs/otel-dashboards/.

Metric names (Prometheus-compatible, exposed when OTEL backend is configured):
  dbai_pipeline_trigger_cycles_total   labels: trigger, ok
  dbai_pipeline_snow_tickets_closed_total
  dbai_pipeline_dod_gate_checks_total  labels: result (passed|blocked)
  dbai_pipeline_intake_tickets_total   labels: outcome (completed|pending|rejected)
  dbai_pipeline_stage_transitions_total labels: stage
"""

from __future__ import annotations

import logging
import os
from typing import Any

logger = logging.getLogger(__name__)

# ── Pipeline event name constants ─────────────────────────────────────────────

EVT_INTAKE_STARTED = "pipeline.intake.started"
EVT_INTAKE_DOR_PASSED = "pipeline.intake.dor_passed"
EVT_INTAKE_DOR_FAILED = "pipeline.intake.dor_failed"
EVT_INTAKE_HITL_PAUSED = "pipeline.intake.hitl_paused"
EVT_INTAKE_HITL_RESUMED = "pipeline.intake.hitl_resumed"
EVT_INTAKE_COMPLETED = "pipeline.intake.completed"
EVT_JIRA_ISSUE_CREATED = "pipeline.jira.issue_created"
EVT_JIRA_SNOW_LINKED = "pipeline.jira.snow_linked"
EVT_JIRA_STATUS_CHANGED = "pipeline.jira.status_changed"
EVT_BUILD_STARTED = "pipeline.build.started"
EVT_BUILD_PR_SUBMITTED = "pipeline.build.pr_submitted"
EVT_BUILD_COMPLETED = "pipeline.build.completed"
EVT_DEPLOY_STARTED = "pipeline.deploy.started"
EVT_DEPLOY_COMPLETED = "pipeline.deploy.completed"
EVT_PRODUCTION_DEFECT_DETECTED = "pipeline.production.defect_detected"
EVT_SNOW_TICKET_CLOSED = "pipeline.snow.ticket_closed"
EVT_DOD_GATE_PASSED = "pipeline.dod.gate_passed"
EVT_DOD_GATE_BLOCKED = "pipeline.dod.gate_blocked"
EVT_TRIGGER_CYCLE_COMPLETED = "pipeline.trigger.cycle_completed"
EVT_TRIGGER_ERROR = "pipeline.trigger.error"


class _PipelineTelemetry:
    """Emit structured telemetry events to logs and optionally to an OTEL backend.

    Traces and metrics share a single lazy initialisation pass so the endpoint
    env var is only read once per process lifetime.
    """

    def __init__(self) -> None:
        self._tracer: Any = None
        self._otel_checked = False

        # Metric instruments — created once alongside the meter.
        self._trigger_cycles_counter: Any = None
        self._snow_closed_counter: Any = None
        self._dod_checks_counter: Any = None
        self._intake_tickets_counter: Any = None
        self._stage_transitions_counter: Any = None

    def _init_otel(self) -> None:
        """Lazily initialise both trace and metric providers on first emit."""
        if self._otel_checked:
            return
        self._otel_checked = True
        endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
        if not endpoint:
            return
        service_name = os.getenv("OTEL_SERVICE_NAME", "dbai-pipeline")
        try:
            from opentelemetry.sdk.resources import SERVICE_NAME, Resource

            resource = Resource(attributes={SERVICE_NAME: service_name})
            self._init_traces(endpoint, resource)
            self._init_metrics(endpoint, resource)
            logger.info("OTEL telemetry enabled (traces + metrics) — exporting to %s", endpoint)
        except ImportError:
            logger.warning(
                "OTEL_EXPORTER_OTLP_ENDPOINT is set but opentelemetry-sdk is not installed. "
                "Run: pip install opentelemetry-sdk opentelemetry-exporter-otlp-proto-http"
            )
        except Exception as init_error:
            logger.warning("Could not initialise OTEL providers: %s", init_error)

    def _init_traces(self, endpoint: str, resource: Any) -> None:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        provider = TracerProvider(resource=resource)
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint + "/v1/traces")))
        trace.set_tracer_provider(provider)
        self._tracer = trace.get_tracer("dbai.pipeline")

    def _init_metrics(self, endpoint: str, resource: Any) -> None:
        from opentelemetry import metrics
        from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
        from opentelemetry.sdk.metrics import MeterProvider
        from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader

        reader = PeriodicExportingMetricReader(
            OTLPMetricExporter(endpoint=endpoint + "/v1/metrics"),
            export_interval_millis=30_000,
        )
        provider = MeterProvider(resource=resource, metric_readers=[reader])
        metrics.set_meter_provider(provider)
        meter = metrics.get_meter("dbai.pipeline")

        self._trigger_cycles_counter = meter.create_counter(
            "dbai_pipeline_trigger_cycles_total",
            description="Total trigger poll cycles (labels: trigger, ok)",
        )
        self._snow_closed_counter = meter.create_counter(
            "dbai_pipeline_snow_tickets_closed_total",
            description="ServiceNow tickets closed by the close-the-loop trigger",
        )
        self._dod_checks_counter = meter.create_counter(
            "dbai_pipeline_dod_gate_checks_total",
            description="Definition of Done gate checks (labels: result=passed|blocked)",
        )
        self._intake_tickets_counter = meter.create_counter(
            "dbai_pipeline_intake_tickets_total",
            description="Intake tickets processed (labels: outcome=completed|pending|rejected)",
        )
        self._stage_transitions_counter = meter.create_counter(
            "dbai_pipeline_stage_transitions_total",
            description="Pipeline stage transitions (labels: stage)",
        )

    def _increment_metric(self, event_name: str, attributes: dict[str, Any]) -> None:
        """Map a pipeline event to its corresponding metric counter increment."""
        if event_name == EVT_TRIGGER_CYCLE_COMPLETED and self._trigger_cycles_counter is not None:
            self._trigger_cycles_counter.add(
                1,
                {"trigger": attributes.get("trigger", "unknown"), "ok": "true"},
            )
        elif event_name == EVT_TRIGGER_ERROR and self._trigger_cycles_counter is not None:
            self._trigger_cycles_counter.add(
                1,
                {"trigger": attributes.get("trigger", "unknown"), "ok": "false"},
            )
        elif event_name == EVT_SNOW_TICKET_CLOSED and self._snow_closed_counter is not None:
            self._snow_closed_counter.add(1)
        elif event_name == EVT_DOD_GATE_PASSED and self._dod_checks_counter is not None:
            self._dod_checks_counter.add(1, {"result": "passed"})
        elif event_name == EVT_DOD_GATE_BLOCKED and self._dod_checks_counter is not None:
            self._dod_checks_counter.add(1, {"result": "blocked"})
        elif event_name == EVT_INTAKE_COMPLETED and self._intake_tickets_counter is not None:
            self._intake_tickets_counter.add(1, {"outcome": "completed"})
        elif event_name == EVT_INTAKE_HITL_PAUSED and self._intake_tickets_counter is not None:
            self._intake_tickets_counter.add(1, {"outcome": "pending"})
        elif event_name in (EVT_BUILD_STARTED, EVT_BUILD_COMPLETED, EVT_DEPLOY_STARTED, EVT_DEPLOY_COMPLETED):
            if self._stage_transitions_counter is not None:
                stage = event_name.split(".")[-1]  # "started" / "completed"
                section = event_name.split(".")[1]  # "build" / "deploy"
                self._stage_transitions_counter.add(1, {"stage": f"{section}.{stage}"})

    def emit(self, event_name: str, attributes: dict[str, Any] | None = None) -> None:
        """Record a pipeline event as a structured log line and optionally export to OTEL."""
        attrs = attributes or {}
        logger.info("pipeline_event event=%s %s", event_name, " ".join(f"{k}={v}" for k, v in attrs.items()))

        self._init_otel()
        self._increment_metric(event_name, attrs)

        if self._tracer is None:
            return
        try:
            with self._tracer.start_as_current_span(event_name) as span:
                for key, value in attrs.items():
                    span.set_attribute(key, str(value))
        except Exception as export_error:
            logger.debug("OTEL trace export failed for %s: %s", event_name, export_error)


# Module-level singleton — import and call telemetry.emit() from anywhere.
telemetry = _PipelineTelemetry()
