"""
Tests for the connector-action contract (ActionResult, the adapter Protocol, error types).

These lock down the small but load-bearing seam every connector plugs into: the result shape the
orchestrator folds back into ticket state, the supported action/connector vocabularies the model and
API validate against, and the typed errors that distinguish "the external system failed" from "no
adapter is wired for this pair".
"""

from __future__ import annotations

import connector_action_adapters as cca


def test_action_result_defaults_to_minimal_success_shape():
    """GIVEN only the success flag WHEN an ActionResult is built THEN refs/detail default empty."""
    result = cca.ActionResult(is_success=True)
    assert result.is_success is True
    assert result.ref_key is None
    assert result.ref_url is None
    assert result.error_message is None
    assert result.detail == {}
    assert result.summary == ""


def test_action_result_carries_created_artifact_reference():
    """GIVEN a Create result WHEN it carries ref_key/url THEN they are exposed for created_refs."""
    result = cca.ActionResult(
        is_success=True,
        summary="Created GH issue #7",
        ref_key="7",
        ref_url="https://github.com/acme/repo/issues/7",
        detail={"raw": {"number": 7}},
    )
    assert result.ref_key == "7"
    assert result.ref_url.endswith("/issues/7")
    assert result.detail["raw"]["number"] == 7


def test_supported_vocabularies_are_exactly_the_documented_values():
    """The opinionated palette must stay small and explicit — guard against accidental drift."""
    assert cca.SUPPORTED_ACTION_KINDS == frozenset({"create", "writeback", "close"})
    assert cca.SUPPORTED_ACTION_CONNECTORS == frozenset({"jira", "github", "servicenow"})
    assert cca.ACTION_KIND_CREATE == "create"
    assert cca.ACTION_CONNECTOR_GITHUB == "github"


def test_unsupported_pair_error_is_an_action_execution_error():
    """UnsupportedConnectorActionError must be catchable as the general action error."""
    assert issubclass(cca.UnsupportedConnectorActionError, cca.ActionExecutionError)
    assert issubclass(cca.ActionExecutionError, RuntimeError)


def test_protocol_accepts_a_conforming_adapter_at_runtime():
    """A class implementing create/writeback/close satisfies the runtime-checkable Protocol."""

    class ConformingAdapter:
        connector = "github"

        async def create(self, ticket_state, config):
            return cca.ActionResult(is_success=True)

        async def writeback(self, ticket_state, config):
            return cca.ActionResult(is_success=True)

        async def close(self, ticket_state, config):
            return cca.ActionResult(is_success=True)

    assert isinstance(ConformingAdapter(), cca.ConnectorActionAdapter)
