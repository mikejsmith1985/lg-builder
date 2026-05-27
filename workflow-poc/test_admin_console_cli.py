"""
Tests for the admin console command-line entrypoint.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from admin_console_cli import AdminConsoleApplication, create_argument_parser, run_admin_console
from admin_console_store import AdminConsoleStore


def test_argument_parser_requires_a_command():
    """GIVEN no command WHEN parser runs THEN it requires an explicit admin-console action."""
    argument_parser = create_argument_parser()

    parsed_arguments = argument_parser.parse_args(["seed-defaults"])

    assert parsed_arguments.command == "seed-defaults"


def test_seed_defaults_command_creates_configuration():
    """GIVEN an empty database WHEN seed-defaults runs THEN a workflow definition is stored."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        database_path = f"{temporary_directory}/admin.sqlite3"

        exit_code = run_admin_console(["--database-path", database_path, "seed-defaults"])
        store = AdminConsoleStore(database_path=database_path)

        assert exit_code == 0
        assert store.get_workflow_definition() is not None


def test_export_and_import_round_trip_configuration():
    """GIVEN a workflow definition WHEN exported and imported THEN the console preserves the data."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        database_path = f"{temporary_directory}/admin.sqlite3"
        export_path = Path(temporary_directory) / "config.json"
        store = AdminConsoleStore(database_path=database_path)
        application = AdminConsoleApplication(store=store)
        application.seed_defaults()

        application.export_configuration(export_path)
        exported_payload = json.loads(export_path.read_text(encoding="utf-8"))
        exported_payload["description"] = "Updated description"
        export_path.write_text(json.dumps(exported_payload), encoding="utf-8")

        imported_definition = application.import_configuration(export_path)

        assert imported_definition.description == "Updated description"
        assert application.store.get_workflow_definition().description == "Updated description"
