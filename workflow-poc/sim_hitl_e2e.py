"""Shared helpers for SimHITL end-to-end test-data isolation.

A SimHITL test run tags every ServiceNow incident it creates with a correlation marker.
In SimHITL mode the runner restricts its ServiceNow poll to only incidents carrying that
marker, so the harness is immune to whatever unrelated/ambient incidents happen to exist in
the shared ServiceNow instance — no pre-run cleanup of foreign tickets required. The same
marker lets the harness reset identify exactly which incidents it owns and may close.
"""

from __future__ import annotations

# The correlation_id value stamped on every harness-created incident. A prefix (not an exact
# value) so each run could later carry a unique suffix while staying matchable by STARTSWITH.
SIM_HITL_E2E_CORRELATION_ID = "DBAI-E2E"


def build_sim_hitl_poll_query(
    base_query: str,
    is_sim_hitl_mode: bool,
    correlation_id: str = SIM_HITL_E2E_CORRELATION_ID,
) -> str:
    """Return the ServiceNow poll query, scoped to test-tagged incidents in SimHITL mode.

    Outside SimHITL mode the base query is returned unchanged (real deployments poll all
    active incidents). In SimHITL mode a `correlation_idSTARTSWITH<marker>` clause is prepended
    so the runner only ever picks up the incidents this harness created. The clause is added at
    most once (idempotent) and placed first so any trailing `^ORDERBY...` stays at the end.
    """
    if not is_sim_hitl_mode:
        return base_query
    correlation_clause = f"correlation_idSTARTSWITH{correlation_id}"
    if correlation_clause in (base_query or ""):
        return base_query
    if not base_query:
        return correlation_clause
    return f"{correlation_clause}^{base_query}"
