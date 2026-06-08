"""Tests for the close-the-loop trigger and the Jira<->ServiceNow link registry."""

import asyncio
import os

from close_loop_trigger import (
    JiraDoneCloseTrigger,
    JiraSnowLink,
    SQLiteJiraSnowLinkRegistry,
    _extract_jira_status_name,
)


# ── Link registry ──────────────────────────────────────────────────────────────


def _registry(tmp_path):
    return SQLiteJiraSnowLinkRegistry(database_path=os.path.join(str(tmp_path), "state.sqlite3"))


def test_record_and_read_open_links(tmp_path):
    reg = _registry(tmp_path)
    reg.record_link("SBRO-1", "INC0001", "incident")
    reg.record_link("SBRO-2", "INC0002", "incident")
    keys = {link.jira_issue_key for link in reg.open_links()}
    assert keys == {"SBRO-1", "SBRO-2"}


def test_record_link_is_idempotent(tmp_path):
    reg = _registry(tmp_path)
    reg.record_link("SBRO-1", "INC0001", "incident")
    reg.record_link("SBRO-1", "INC0001", "incident")  # duplicate
    assert len(reg.open_links()) == 1


def test_mark_closed_removes_from_open(tmp_path):
    reg = _registry(tmp_path)
    reg.record_link("SBRO-1", "INC0001", "incident")
    reg.mark_closed("SBRO-1")
    assert reg.open_links() == []


def test_record_link_ignores_blank_keys(tmp_path):
    reg = _registry(tmp_path)
    reg.record_link("", "INC0001", "incident")
    reg.record_link("SBRO-1", "", "incident")
    assert reg.open_links() == []


# ── Status extraction ────────────────────────────────────────────────────────


def test_extract_jira_status_name():
    assert _extract_jira_status_name({"fields": {"status": {"name": "Done"}}}) == "Done"
    assert _extract_jira_status_name({"fields": {}}) == ""
    assert _extract_jira_status_name({}) == ""


# ── Trigger ──────────────────────────────────────────────────────────────────


class _CloseConfig:
    def __init__(self, statuses, state="7", code="Solution provided", comment="closed"):
        self.jira_done_statuses = statuses
        self.snow_close_state = state
        self.snow_close_code = code
        self.close_comment = comment


class _FakeTrigger(JiraDoneCloseTrigger):
    """Trigger with the external clients faked out so run_cycle logic is testable."""

    def __init__(self, *, link_registry, close_config, is_step_present, issue_statuses):
        super().__init__(
            link_registry=link_registry, close_config=close_config, is_step_present=is_step_present,
            jira_base_url="x", jira_username="x", jira_api_token="x",
            snow_instance_url="x", snow_username="x", snow_password="x",
        )
        self._issue_statuses = issue_statuses  # {jira_key: status_name}
        self.closed_tickets = []  # records (snow_id, table)

    def _build_jira_client(self):
        statuses = self._issue_statuses

        class _FakeJira:
            def get_issue(self, key):
                return {"fields": {"status": {"name": statuses.get(key, "To Do")}}}

        return _FakeJira()

    def _close_servicenow_ticket(self, link):
        self.closed_tickets.append((link.snow_ticket_identifier, link.snow_table))


def test_closes_ticket_when_jira_reached_done(tmp_path):
    reg = _registry(tmp_path)
    reg.record_link("SBRO-1", "INC0001", "incident")
    trigger = _FakeTrigger(
        link_registry=reg, close_config=_CloseConfig(["Done", "Released"]),
        is_step_present=True, issue_statuses={"SBRO-1": "Done"},
    )
    closed = asyncio.run(trigger.run_cycle())
    assert closed == ["SBRO-1"]
    assert trigger.closed_tickets == [("INC0001", "incident")]
    assert reg.open_links() == []  # link marked closed


def test_does_not_close_when_not_done(tmp_path):
    reg = _registry(tmp_path)
    reg.record_link("SBRO-1", "INC0001", "incident")
    trigger = _FakeTrigger(
        link_registry=reg, close_config=_CloseConfig(["Done"]),
        is_step_present=True, issue_statuses={"SBRO-1": "In Progress"},
    )
    closed = asyncio.run(trigger.run_cycle())
    assert closed == []
    assert trigger.closed_tickets == []
    assert len(reg.open_links()) == 1  # still open


def test_status_match_is_case_insensitive(tmp_path):
    reg = _registry(tmp_path)
    reg.record_link("SBRO-1", "INC0001", "incident")
    trigger = _FakeTrigger(
        link_registry=reg, close_config=_CloseConfig(["done"]),
        is_step_present=True, issue_statuses={"SBRO-1": "DONE"},
    )
    assert asyncio.run(trigger.run_cycle()) == ["SBRO-1"]


def test_is_enabled_reflects_step_presence(tmp_path):
    reg = _registry(tmp_path)
    on = _FakeTrigger(link_registry=reg, close_config=_CloseConfig(["Done"]), is_step_present=True, issue_statuses={})
    off = _FakeTrigger(link_registry=reg, close_config=_CloseConfig(["Done"]), is_step_present=False, issue_statuses={})
    assert on.is_enabled() is True
    assert off.is_enabled() is False


def test_no_open_links_is_a_noop(tmp_path):
    reg = _registry(tmp_path)
    trigger = _FakeTrigger(
        link_registry=reg, close_config=_CloseConfig(["Done"]),
        is_step_present=True, issue_statuses={},
    )
    assert asyncio.run(trigger.run_cycle()) == []


def test_close_payload_includes_state_code_and_notes(monkeypatch, tmp_path):
    """Real _close_servicenow_ticket must send close_code + close_notes with the state —
    ServiceNow data policies reject closing an incident without them (proven live)."""
    import intake_logic

    captured = {}

    class _FakeSnowClient:
        def __init__(self, **kwargs):
            captured["table"] = kwargs.get("table_name")

        def fetch_ticket(self, identifier):
            return {"sys_id": "SYS123", "number": identifier}

        def patch_ticket_record(self, record_id, field_updates):
            captured["record_id"] = record_id
            captured["fields"] = field_updates
            return {}

    monkeypatch.setattr(intake_logic, "ServiceNowApiClient", _FakeSnowClient)

    reg = _registry(tmp_path)
    from close_loop_trigger import JiraDoneCloseTrigger, JiraSnowLink

    trigger = JiraDoneCloseTrigger(
        link_registry=reg,
        close_config=_CloseConfig(["Done"], state="7", code="Solution provided", comment="done notes"),
        is_step_present=True,
        jira_base_url="x", jira_username="x", jira_api_token="x",
        snow_instance_url="x", snow_username="x", snow_password="x",
    )
    trigger._close_servicenow_ticket(JiraSnowLink("SBRO-1", "INC0001", "incident"))

    assert captured["record_id"] == "SYS123"  # resolved from sys_id, not the number
    assert captured["table"] == "incident"
    assert captured["fields"] == {
        "state": "7",
        "close_code": "Solution provided",
        "close_notes": "done notes",
    }


# ── Live-config refresh (cold-start race fix) ──────────────────────────────────


class _FakeBlueprint:
    def __init__(self, steps):
        self.pipeline_steps = steps


class _FakeJiraCfg:
    base_url = "https://jira.example"
    username = "u"
    api_token = "t"


class _FakeSnowCfg:
    instance_url = "https://snow.example"
    username = "u"
    password = "p"


class _FakeActiveConfig:
    def __init__(self, steps):
        self.workflow_blueprint = _FakeBlueprint(steps)
        self.servicenow_close = _CloseConfig(["Done"])
        self.jira = _FakeJiraCfg()
        self.servicenow = _FakeSnowCfg()


class _FakeStore:
    def __init__(self, steps):
        self._steps = steps

    def get_active_config(self):
        return _FakeActiveConfig(self._steps)


def test_is_enabled_reads_live_blueprint_when_store_provided(tmp_path):
    """Regression (cold-start race): a trigger constructed with is_step_present=False (config not yet
    seeded) becomes enabled once the LIVE blueprint carries the close step — read each cycle via the
    store, not captured once at startup."""
    from workflow_step_catalog import WORKFLOW_STEP_SERVICENOW_CLOSE

    reg = _registry(tmp_path)
    trigger = JiraDoneCloseTrigger(
        link_registry=reg, close_config=_CloseConfig(["Done"]), is_step_present=False,
        jira_base_url=None, jira_username=None, jira_api_token=None,
        snow_instance_url=None, snow_username=None, snow_password=None,
        store=_FakeStore([WORKFLOW_STEP_SERVICENOW_CLOSE]),
    )
    # Startup snapshot said False, but the live blueprint has the step → enabled.
    assert trigger.is_enabled() is True


def test_is_enabled_false_when_live_blueprint_lacks_close_step(tmp_path):
    """When the live blueprint does NOT contain the close step, the trigger stays disabled."""
    reg = _registry(tmp_path)
    trigger = JiraDoneCloseTrigger(
        link_registry=reg, close_config=_CloseConfig(["Done"]), is_step_present=True,
        jira_base_url=None, jira_username=None, jira_api_token=None,
        snow_instance_url=None, snow_username=None, snow_password=None,
        store=_FakeStore(["intake", "validation"]),  # no close step
    )
    assert trigger.is_enabled() is False


def test_dod_validator_lazily_built_from_live_config_after_cold_start(monkeypatch, tmp_path):
    """Regression: when the runner starts before startup_configure seeds the blueprint,
    _dod_validator is None at construction. _refresh_from_store must build it lazily
    the first cycle where the live config carries definition_of_done.
    GIVEN a trigger constructed with dod_validator=None
    WHEN _refresh_from_store reads a live config with definition_of_done in the blueprint
    THEN the trigger's _dod_validator is populated (not None) after the refresh."""
    from workflow_step_catalog import WORKFLOW_STEP_DEFINITION_OF_DONE, WORKFLOW_STEP_SERVICENOW_CLOSE

    class _DodCfg:
        require_pr_merged = True
        llm_ac_check_enabled = False
        dod_llm_prompt = ""

    class _FakeActiveConfigWithDod(_FakeActiveConfig):
        def __init__(self, steps):
            super().__init__(steps)
            self.dod = _DodCfg()
            self.github = None

    class _FakeStoreWithDod:
        def __init__(self, steps):
            self._steps = steps

        def get_active_config(self):
            return _FakeActiveConfigWithDod(self._steps)

    built_validators: list = []

    class _StubDodValidator:
        def __init__(self, **kwargs):
            built_validators.append(self)

    monkeypatch.setattr("close_loop_trigger.DefinitionOfDoneValidator", _StubDodValidator, raising=False)

    import close_loop_trigger as clt
    monkeypatch.setattr(clt, "DefinitionOfDoneValidator", _StubDodValidator, raising=False)

    # Patch the import inside the function
    import sys
    import types

    fake_dod_module = types.ModuleType("dod_validator_logic")
    fake_dod_module.DefinitionOfDoneValidator = _StubDodValidator
    monkeypatch.setitem(sys.modules, "dod_validator_logic", fake_dod_module)

    fake_adapters_module = types.ModuleType("integration_adapters")

    class _FakeIntegrationMode:
        REST = "rest"

    fake_adapters_module.IntegrationMode = _FakeIntegrationMode
    fake_adapters_module.resolve_integration_mode = lambda: "rest"
    fake_adapters_module.JiraIntegrationAdapter = type(
        "JIA", (), {"create": staticmethod(lambda **kw: object())}
    )
    monkeypatch.setitem(sys.modules, "integration_adapters", fake_adapters_module)

    fake_jira_module = types.ModuleType("jira_integration")
    fake_jira_module.JiraApiClient = lambda **kw: object()
    monkeypatch.setitem(sys.modules, "jira_integration", fake_jira_module)

    reg = _registry(tmp_path)
    trigger = JiraDoneCloseTrigger(
        link_registry=reg,
        close_config=_CloseConfig(["Done"]),
        is_step_present=False,
        jira_base_url=None, jira_username=None, jira_api_token=None,
        snow_instance_url=None, snow_username=None, snow_password=None,
        store=_FakeStoreWithDod([WORKFLOW_STEP_SERVICENOW_CLOSE, WORKFLOW_STEP_DEFINITION_OF_DONE]),
        dod_validator=None,  # simulates cold-start race
    )

    assert trigger._dod_validator is None  # not set at construction
    trigger.is_enabled()  # triggers _refresh_from_store
    assert trigger._dod_validator is not None  # now lazily built from live config
