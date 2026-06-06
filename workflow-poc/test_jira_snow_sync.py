"""Tests for the Jira<->ServiceNow status sync trigger.

Covers the pure helpers (URLs, status comments) and the trigger's two behaviours: one-time creation
linking (set the incident Jira Key field, reciprocal Jira web-link, linking comments) and per-change
status mirroring (progress comment + best-effort state), with no-op when nothing changed.
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest

import jira_snow_sync
from jira_snow_sync import (
    JiraSnowSyncTrigger,
    _comment_for_status,
    _jira_issue_url,
    _servicenow_record_url,
)


# ── pure helpers ──────────────────────────────────────────────────────────────


def test_comment_for_known_status_is_friendly():
    assert "In Progress" in _comment_for_status("SBRO-1", "In Progress")
    assert "SBRO-1" in _comment_for_status("SBRO-1", "In Progress")


def test_comment_for_unknown_status_is_generic_but_specific():
    note = _comment_for_status("SBRO-1", "Blocked")
    assert "SBRO-1" in note and "Blocked" in note


def test_jira_and_snow_url_builders():
    assert _jira_issue_url("https://x.atlassian.net/", "SBRO-1") == "https://x.atlassian.net/browse/SBRO-1"
    assert _servicenow_record_url("https://dev.service-now.com", "incident", "abc") == (
        "https://dev.service-now.com/nav_to.do?uri=incident.do?sys_id=abc"
    )


# ── fakes ─────────────────────────────────────────────────────────────────────


@dataclass
class _Link:
    jira_issue_key: str
    snow_ticket_identifier: str
    snow_table: str = "incident"


class _FakeRegistry:
    def __init__(self, links, statuses=None):
        self._links = links
        self._statuses = statuses or {}

    def open_links(self):
        return self._links

    def get_last_synced_status(self, key):
        return self._statuses.get(key, "")

    def set_last_synced_status(self, key, status):
        self._statuses[key] = status


class _FakeJira:
    def __init__(self, status_name):
        self._status_name = status_name
        self.comments = []
        self.remote_links = []

    def get_issue(self, key):
        return {"fields": {"status": {"name": self._status_name}}}

    def add_comment(self, key, body):
        self.comments.append((key, body))

    def add_remote_link(self, key, url, title):
        self.remote_links.append((key, url, title))


class _FakeSnow:
    def __init__(self):
        self.patches = []
        self.comments = []

    def fetch_ticket(self, identifier):
        return {"sys_id": "sysid-" + identifier, "number": identifier}

    def patch_ticket_record(self, record_id, fields):
        self.patches.append((record_id, fields))
        return {}

    def add_comment(self, record_id, text):
        self.comments.append((record_id, text))


def _wire(trigger, jira, snow):
    trigger._build_jira_client = lambda: jira
    trigger._build_snow_client = lambda table: snow


def _make_trigger(registry):
    return JiraSnowSyncTrigger(
        link_registry=registry,
        jira_base_url="https://x.atlassian.net",
        jira_username="u",
        jira_api_token="t",
        snow_instance_url="https://dev.service-now.com",
        snow_username="admin",
        snow_password="pw",
    )


# ── creation linking (first sight) ────────────────────────────────────────────


@pytest.mark.asyncio
async def test_first_sync_establishes_two_way_link():
    registry = _FakeRegistry([_Link("SBRO-1", "INC001")])  # no prior status → creation linking
    jira, snow = _FakeJira("To Do"), _FakeSnow()
    trigger = _make_trigger(registry)
    _wire(trigger, jira, snow)

    synced = await trigger.run_cycle()

    assert synced == ["SBRO-1"]
    # ServiceNow: Jira Key field set to the Jira URL + a linking comment.
    assert any(fields.get("u_jira_key") == "https://x.atlassian.net/browse/SBRO-1" for _, fields in snow.patches)
    assert any("Jira issue SBRO-1" in text for _, text in snow.comments)
    # Jira: reciprocal web link back to the incident + a linking comment.
    assert jira.remote_links and "INC001" in jira.remote_links[0][2]
    assert any(("INC001" in body and "ServiceNow" in body) for _, body in jira.comments)
    # Status recorded so the next cycle does not re-link.
    assert registry.get_last_synced_status("SBRO-1") == "To Do"


# ── status mirroring (subsequent changes) ─────────────────────────────────────


@pytest.mark.asyncio
async def test_status_change_posts_snow_comment_and_mirrors_state():
    registry = _FakeRegistry([_Link("SBRO-1", "INC001")], statuses={"SBRO-1": "To Do"})
    jira, snow = _FakeJira("In Progress"), _FakeSnow()
    trigger = _make_trigger(registry)
    _wire(trigger, jira, snow)

    synced = await trigger.run_cycle()

    assert synced == ["SBRO-1"]
    assert any("In Progress" in text for _, text in snow.comments)
    assert any(fields.get("state") == "2" for _, fields in snow.patches)
    assert registry.get_last_synced_status("SBRO-1") == "In Progress"


@pytest.mark.asyncio
async def test_unchanged_status_is_a_noop():
    registry = _FakeRegistry([_Link("SBRO-1", "INC001")], statuses={"SBRO-1": "In Progress"})
    jira, snow = _FakeJira("In Progress"), _FakeSnow()
    trigger = _make_trigger(registry)
    _wire(trigger, jira, snow)

    synced = await trigger.run_cycle()

    assert synced == []
    assert snow.comments == [] and snow.patches == []


@pytest.mark.asyncio
async def test_one_bad_link_does_not_stop_the_others():
    registry = _FakeRegistry(
        [_Link("BAD-1", "INC-BAD"), _Link("SBRO-2", "INC002")],
        statuses={"BAD-1": "To Do", "SBRO-2": "To Do"},
    )
    jira, snow = _FakeJira("In Progress"), _FakeSnow()

    # Make the first link's ServiceNow fetch blow up; the second must still sync.
    original_fetch = snow.fetch_ticket
    def _flaky_fetch(identifier):
        if identifier == "INC-BAD":
            raise RuntimeError("snow down")
        return original_fetch(identifier)
    snow.fetch_ticket = _flaky_fetch

    trigger = _make_trigger(registry)
    _wire(trigger, jira, snow)

    synced = await trigger.run_cycle()
    assert "SBRO-2" in synced and "BAD-1" not in synced
