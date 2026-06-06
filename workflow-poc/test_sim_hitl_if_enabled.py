"""Tests for run_sim_hitl_if_enabled — the toggle-gated in-process SimHITL pass for build/production.

This is what lets a simulated workflow resolve its build and production HITL gates without a live
Discord gateway bot. It must do nothing when the operator has SimHITL switched off (so real
human-in-the-loop testing is unaffected) and run both the primary and escalation passes when it is on.
"""

from __future__ import annotations

import discord_hitl_bot
import sim_hitl


def test_returns_zero_counts_when_toggle_off(monkeypatch):
    """Toggle off → no passes run, zero counts returned."""
    monkeypatch.setattr(discord_hitl_bot, "is_sim_hitl_response_enabled", lambda _store: False)

    called = {"primary": 0, "escalation": 0}
    monkeypatch.setattr(
        sim_hitl, "run_sim_hitl_primary_pass", lambda *a, **k: called.__setitem__("primary", called["primary"] + 1) or {}
    )
    monkeypatch.setattr(
        sim_hitl, "run_sim_hitl_escalation_pass", lambda *a, **k: called.__setitem__("escalation", called["escalation"] + 1) or {}
    )

    result = sim_hitl.run_sim_hitl_if_enabled(store=object(), checkpoint_directory="/tmp/x")

    assert result == {"build_auto_responded": 0, "production_auto_responded": 0}
    assert called == {"primary": 0, "escalation": 0}


def test_runs_both_passes_and_sums_counts_when_toggle_on(monkeypatch):
    """Toggle on → primary + escalation run, and their counts are summed."""
    monkeypatch.setattr(discord_hitl_bot, "is_sim_hitl_response_enabled", lambda _store: True)
    monkeypatch.setattr(
        sim_hitl,
        "run_sim_hitl_primary_pass",
        lambda *a, **k: {"build_auto_responded": 1, "production_auto_responded": 0},
    )
    monkeypatch.setattr(
        sim_hitl,
        "run_sim_hitl_escalation_pass",
        lambda *a, **k: {"build_auto_responded": 0, "production_auto_responded": 2},
    )

    result = sim_hitl.run_sim_hitl_if_enabled(store=object(), checkpoint_directory="/tmp/x")

    assert result == {"build_auto_responded": 1, "production_auto_responded": 2}


def test_fails_safe_to_zero_on_error(monkeypatch):
    """Any error inside the pass degrades to zero counts (never crashes the runner loop)."""
    monkeypatch.setattr(discord_hitl_bot, "is_sim_hitl_response_enabled", lambda _store: True)
    monkeypatch.setattr(
        sim_hitl,
        "run_sim_hitl_primary_pass",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")),
    )

    result = sim_hitl.run_sim_hitl_if_enabled(store=object(), checkpoint_directory="/tmp/x")

    assert result == {"build_auto_responded": 0, "production_auto_responded": 0}


# ── _resolve_pending_stop_events_for_run (stop-event accuracy) ─────────────────


class _StopEvent:
    def __init__(self, stop_event_id, checkpoint_id, build_run_id):
        self.stop_event_id = stop_event_id
        self.checkpoint_id = checkpoint_id
        self.payload = {"build_run_id": build_run_id}


class _FakeStore:
    def __init__(self, events):
        self._events = events
        self.resolved = []

    def list_pending_stop_events(self):
        return self._events

    def resolve_stop_event(self, stop_event_id):
        self.resolved.append(stop_event_id)
        return True


def test_resolver_marks_matching_run_and_prefix():
    """Only stop events matching BOTH the run id and the checkpoint-id prefix are resolved."""
    store = _FakeStore([
        _StopEvent("build_waiting_dev_1", "build_waiting_dev_1", "RUN-A"),
        _StopEvent("build_waiting_pr_review_1", "build_waiting_pr_review_1", "RUN-A"),
        _StopEvent("production_waiting_verify_1", "production_waiting_verify_1", "RUN-A"),  # wrong prefix
        _StopEvent("build_waiting_dev_2", "build_waiting_dev_2", "RUN-B"),                  # wrong run
    ])
    sim_hitl._resolve_pending_stop_events_for_run(store, "RUN-A", "build_")
    assert set(store.resolved) == {"build_waiting_dev_1", "build_waiting_pr_review_1"}


def test_resolver_noop_without_run_id():
    store = _FakeStore([_StopEvent("x", "build_x", "RUN-A")])
    sim_hitl._resolve_pending_stop_events_for_run(store, None, "build_")
    assert store.resolved == []


def test_resolver_fails_safe(monkeypatch):
    class _BoomStore:
        def list_pending_stop_events(self):
            raise RuntimeError("db down")
    # Must not raise — the runner loop keeps going even if stop-event cleanup fails.
    sim_hitl._resolve_pending_stop_events_for_run(_BoomStore(), "RUN-A", "build_")
