"""
Test that the ServiceNow webhook secret is seeded from the environment on cold start.

The push trigger (POST /api/webhooks/servicenow) authenticates with the ServiceNow
`webhook_secret`. On the ephemeral-DB deployment that value must come from the environment, or
scale-to-zero loses it on every restart and the webhook returns 503. This guards that seeding.
"""

from __future__ import annotations

import os
import tempfile

from admin_console_api import _seed_servicenow_config_from_environment
from admin_console_store import AdminConsoleStore


def test_webhook_secret_is_seeded_from_environment(monkeypatch):
    with tempfile.TemporaryDirectory() as tmp:
        store = AdminConsoleStore(database_path=os.path.join(tmp, "a.sqlite3"))
        monkeypatch.setenv("SNOW_DEV_ADMIN_URL", "https://dev.service-now.com")
        monkeypatch.setenv("SNOW_DEV_ADMIN_USERNAME", "admin")
        monkeypatch.setenv("SNOW_DEV_ADMIN_PASSWORD", "pw")
        monkeypatch.setenv("SERVICE_NOW_WEBHOOK_SECRET", "abc123secret")

        _seed_servicenow_config_from_environment(store)

        config = store.get_active_config()
        assert config is not None and config.servicenow is not None
        assert config.servicenow.webhook_secret == "abc123secret"


def test_seed_without_webhook_secret_leaves_it_empty(monkeypatch):
    with tempfile.TemporaryDirectory() as tmp:
        store = AdminConsoleStore(database_path=os.path.join(tmp, "b.sqlite3"))
        monkeypatch.setenv("SNOW_DEV_ADMIN_URL", "https://dev.service-now.com")
        monkeypatch.setenv("SNOW_DEV_ADMIN_USERNAME", "admin")
        monkeypatch.setenv("SNOW_DEV_ADMIN_PASSWORD", "pw")
        monkeypatch.delenv("SERVICE_NOW_WEBHOOK_SECRET", raising=False)

        _seed_servicenow_config_from_environment(store)

        config = store.get_active_config()
        assert config is not None and config.servicenow is not None
        assert config.servicenow.webhook_secret == ""
