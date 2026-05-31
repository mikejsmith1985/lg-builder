"""
Command-line admin console for the workflow control plane.

This entrypoint lets an operator seed defaults, inspect rules, manage routes, and
record stop/resume actions without editing the POC source code.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Iterable

from admin_console_models import (
    WorkflowDefinition,
    WorkflowNotificationRouteDefinition,
    WorkflowResponseAction,
    WorkflowStopEvent,
    WorkflowWatcherDefinition,
)
from admin_console_notifications import ConsoleNotifier, DiscordWebhookNotifier, NotificationDispatcher, build_stop_response
from admin_console_store import AdminConsoleStore


class AdminConsoleApplication:
    """Wrap the store and notification adapters behind operator-friendly commands."""

    def __init__(self, store: AdminConsoleStore, dispatcher: NotificationDispatcher | None = None):
        self.store = store
        self.dispatcher = dispatcher or NotificationDispatcher(ConsoleNotifier())

    def seed_defaults(self) -> WorkflowDefinition:
        """Seed the store with the current POC workflow defaults."""
        return self.store.seed_default_configuration()

    def export_configuration(self, output_path: Path) -> None:
        """Export the active workflow configuration as JSON."""
        workflow_definition = self.store.get_workflow_definition()
        if workflow_definition is None:
            workflow_definition = self.seed_defaults()
        output_path.write_text(json.dumps(workflow_definition.to_dict(), indent=2), encoding="utf-8")

    def import_configuration(self, input_path: Path) -> WorkflowDefinition:
        """Import a workflow configuration JSON document into SQLite."""
        workflow_definition = WorkflowDefinition.from_dict(json.loads(input_path.read_text(encoding="utf-8")))
        self.store.upsert_workflow_definition(workflow_definition)
        return workflow_definition

    def list_watchers(self) -> list[WorkflowWatcherDefinition]:
        """Return the configured watchers."""
        return self.store.list_watchers()

    def add_watcher(
        self,
        watcher_name: str,
        source_system: str,
        trigger_mode: str,
        trigger_query: str,
        is_enabled: bool,
        poll_interval_seconds: float,
    ) -> WorkflowWatcherDefinition:
        """Create or update a watcher definition."""
        watcher_definition = WorkflowWatcherDefinition(
            watcher_name=watcher_name,
            source_system=source_system,
            trigger_mode=trigger_mode,
            trigger_query=trigger_query,
            is_enabled=is_enabled,
            poll_interval_seconds=poll_interval_seconds,
        )
        self.store.upsert_watcher(watcher_definition)
        return watcher_definition

    def add_discord_route(self, route_name: str, webhook_url: str, is_enabled: bool) -> WorkflowNotificationRouteDefinition:
        """Create or update a Discord notification route."""
        route_definition = WorkflowNotificationRouteDefinition(
            route_name=route_name,
            channel_type="discord_webhook",
            destination=webhook_url,
            is_enabled=is_enabled,
        )
        self.store.upsert_notification_route(route_definition)
        return route_definition

    def emit_stop_event(
        self,
        workflow_name: str,
        stop_reason: str,
        stop_summary: str,
        checkpoint_id: str | None,
        route_name: str | None,
    ) -> WorkflowStopEvent:
        """Record a stop event and optionally notify a human-facing route."""
        stop_event = WorkflowStopEvent(
            workflow_name=workflow_name,
            stop_reason=stop_reason,
            stop_summary=stop_summary,
            checkpoint_id=checkpoint_id,
        )
        self.store.record_stop_event(stop_event)
        if route_name:
            route_definition = self._get_route_definition(route_name)
            if route_definition is not None:
                active_dispatcher = self._create_dispatcher_for_route(route_definition)
                active_dispatcher.dispatch_stop_event(stop_event, route_definition)
        return stop_event

    def record_response(
        self,
        stop_event_id: str,
        responder_name: str,
        action: WorkflowResponseAction,
        notes: str,
    ) -> None:
        """Store a human response to a stop event."""
        stop_response = build_stop_response(stop_event_id, responder_name, action, notes)
        self.store.record_stop_response(stop_response)

    def _get_route_definition(self, route_name: str) -> WorkflowNotificationRouteDefinition | None:
        route_definitions = self.store.list_notification_routes()
        for route_definition in route_definitions:
            if route_definition.route_name == route_name:
                return route_definition
        return None

    def _create_dispatcher_for_route(
        self,
        route_definition: WorkflowNotificationRouteDefinition,
    ) -> NotificationDispatcher:
        if route_definition.channel_type == "discord_webhook":
            return NotificationDispatcher(DiscordWebhookNotifier(route_definition.destination))
        return self.dispatcher


def create_argument_parser() -> argparse.ArgumentParser:
    """Build the admin console command-line parser."""
    parser = argparse.ArgumentParser(description="Workflow admin console")
    parser.add_argument(
        "--database-path",
        default=None,
        help="Path to the SQLite database used by the admin console",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("seed-defaults", help="Seed the current POC defaults")
    export_parser = subparsers.add_parser("export-config", help="Export the active config to JSON")
    export_parser.add_argument("--output", required=True, help="Output file path")

    import_parser = subparsers.add_parser("import-config", help="Import config from JSON")
    import_parser.add_argument("--input", required=True, help="Input file path")

    subparsers.add_parser("list-watchers", help="List configured watchers")
    subparsers.add_parser("list-routes", help="List configured notification routes")

    add_watcher_parser = subparsers.add_parser("add-watcher", help="Add or update a watcher")
    add_watcher_parser.add_argument("--name", required=True)
    add_watcher_parser.add_argument("--source-system", required=True)
    add_watcher_parser.add_argument("--trigger-mode", required=True)
    add_watcher_parser.add_argument("--trigger-query", required=True)
    add_watcher_parser.add_argument("--poll-interval-seconds", type=float, default=15.0)
    add_watcher_parser.add_argument("--disabled", action="store_true", default=False)

    add_route_parser = subparsers.add_parser("add-discord-route", help="Add or update a Discord webhook route")
    add_route_parser.add_argument("--name", required=True)
    add_route_parser.add_argument("--webhook-url", required=True)
    add_route_parser.add_argument("--disabled", action="store_true", default=False)

    stop_parser = subparsers.add_parser("emit-stop", help="Record a stop event and optionally notify a route")
    stop_parser.add_argument("--workflow-name", required=True)
    stop_parser.add_argument("--stop-reason", required=True)
    stop_parser.add_argument("--stop-summary", required=True)
    stop_parser.add_argument("--checkpoint-id")
    stop_parser.add_argument("--route-name")

    response_parser = subparsers.add_parser("record-response", help="Record a response to a stop event")
    response_parser.add_argument("--stop-event-id", required=True)
    response_parser.add_argument("--responder-name", required=True)
    response_parser.add_argument("--action", required=True, choices=[action.value for action in WorkflowResponseAction])
    response_parser.add_argument("--notes", default="")

    return parser


def _format_workflow_definition(workflow_definition: WorkflowDefinition) -> str:
    return json.dumps(workflow_definition.to_dict(), indent=2)


def _format_watchers(watcher_definitions: Iterable[WorkflowWatcherDefinition]) -> str:
    return "\n".join(json.dumps(watcher_definition.to_dict(), indent=2) for watcher_definition in watcher_definitions)


def _format_routes(route_definitions: Iterable[WorkflowNotificationRouteDefinition]) -> str:
    return "\n".join(json.dumps(route_definition.to_dict(), indent=2) for route_definition in route_definitions)


def run_admin_console(arguments: list[str] | None = None) -> int:
    """Execute a single admin-console command."""
    argument_parser = create_argument_parser()
    parsed_arguments = argument_parser.parse_args(arguments)
    store = AdminConsoleStore(database_path=parsed_arguments.database_path)
    application = AdminConsoleApplication(store=store)

    if parsed_arguments.command == "seed-defaults":
        workflow_definition = application.seed_defaults()
        print(_format_workflow_definition(workflow_definition))
        return 0

    if parsed_arguments.command == "export-config":
        application.export_configuration(Path(parsed_arguments.output))
        return 0

    if parsed_arguments.command == "import-config":
        workflow_definition = application.import_configuration(Path(parsed_arguments.input))
        print(_format_workflow_definition(workflow_definition))
        return 0

    if parsed_arguments.command == "list-watchers":
        print(_format_watchers(application.list_watchers()))
        return 0

    if parsed_arguments.command == "list-routes":
        print(_format_routes(store.list_notification_routes()))
        return 0

    if parsed_arguments.command == "add-watcher":
        watcher_definition = application.add_watcher(
            watcher_name=parsed_arguments.name,
            source_system=parsed_arguments.source_system,
            trigger_mode=parsed_arguments.trigger_mode,
            trigger_query=parsed_arguments.trigger_query,
            is_enabled=not parsed_arguments.disabled,
            poll_interval_seconds=parsed_arguments.poll_interval_seconds,
        )
        print(json.dumps(watcher_definition.to_dict(), indent=2))
        return 0

    if parsed_arguments.command == "add-discord-route":
        route_definition = application.add_discord_route(
            route_name=parsed_arguments.name,
            webhook_url=parsed_arguments.webhook_url,
            is_enabled=not parsed_arguments.disabled,
        )
        print(json.dumps(route_definition.to_dict(), indent=2))
        return 0

    if parsed_arguments.command == "emit-stop":
        stop_event = application.emit_stop_event(
            workflow_name=parsed_arguments.workflow_name,
            stop_reason=parsed_arguments.stop_reason,
            stop_summary=parsed_arguments.stop_summary,
            checkpoint_id=parsed_arguments.checkpoint_id,
            route_name=parsed_arguments.route_name,
        )
        print(json.dumps(stop_event.to_dict(), indent=2))
        return 0

    if parsed_arguments.command == "record-response":
        application.record_response(
            stop_event_id=parsed_arguments.stop_event_id,
            responder_name=parsed_arguments.responder_name,
            action=WorkflowResponseAction(parsed_arguments.action),
            notes=parsed_arguments.notes,
        )
        return 0

    return 1


def main() -> None:
    """CLI entrypoint for the admin console."""
    raise SystemExit(run_admin_console())


if __name__ == "__main__":
    main()
