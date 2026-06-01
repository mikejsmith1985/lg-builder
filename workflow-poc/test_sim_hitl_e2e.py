# Unit tests for SimHITL end-to-end test-data isolation helpers.

import sim_hitl_e2e as e2e


def test_poll_query_unchanged_outside_sim_hitl_mode():
    base_query = "active=true^ORDERBYDESCsys_created_on"
    assert e2e.build_sim_hitl_poll_query(base_query, is_sim_hitl_mode=False) == base_query


def test_poll_query_scoped_to_correlation_in_sim_hitl_mode():
    base_query = "active=true^ORDERBYDESCsys_created_on"
    scoped = e2e.build_sim_hitl_poll_query(base_query, is_sim_hitl_mode=True)
    # Correlation clause is prepended; the ORDERBY tail is preserved at the end.
    assert scoped == "correlation_idSTARTSWITHDBAI-E2E^active=true^ORDERBYDESCsys_created_on"


def test_poll_query_scoping_is_idempotent():
    base_query = "correlation_idSTARTSWITHDBAI-E2E^active=true"
    assert e2e.build_sim_hitl_poll_query(base_query, is_sim_hitl_mode=True) == base_query


def test_poll_query_scoping_handles_empty_base_query():
    assert e2e.build_sim_hitl_poll_query("", is_sim_hitl_mode=True) == "correlation_idSTARTSWITHDBAI-E2E"


def test_poll_query_respects_custom_correlation_id():
    scoped = e2e.build_sim_hitl_poll_query("active=true", is_sim_hitl_mode=True, correlation_id="RUN-7")
    assert scoped == "correlation_idSTARTSWITHRUN-7^active=true"
