"""
Tests for the streaming Anthropic Messages API client.

A canned Server-Sent-Events stream is fed through an httpx.MockTransport so the real SSE
parsing, tool_use accumulation, and prompt-cache request shaping are exercised without any
network call or API key.
"""

from __future__ import annotations

import json

import httpx
import pytest

from streaming_llm_client import (
    DEFAULT_CONFIGURATOR_MODEL,
    EVENT_FINAL,
    EVENT_TEXT_DELTA,
    EVENT_TOOL_USE,
    StreamingAnthropicClient,
    build_streaming_client_from_environment,
)

# A representative stream: a two-delta text block followed by a tool_use block whose input
# arrives as two partial-JSON fragments, then a tool_use stop reason.
_SSE_STREAM = """event: content_block_start
data: {"type":"content_block_start","index":0,"content_block":{"type":"text","text":""}}

event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"Hello "}}

event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"there"}}

event: content_block_stop
data: {"type":"content_block_stop","index":0}

event: content_block_start
data: {"type":"content_block_start","index":1,"content_block":{"type":"tool_use","id":"toolu_1","name":"list_workflow_templates","input":{}}}

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"input_json_delta","partial_json":"{\\"cat"}}

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"input_json_delta","partial_json":"egory\\": \\"all\\"}"}}

event: content_block_stop
data: {"type":"content_block_stop","index":1}

event: message_delta
data: {"type":"message_delta","delta":{"stop_reason":"tool_use"}}

event: message_stop
data: {"type":"message_stop"}
"""


def _client_with_canned_stream(captured: dict) -> StreamingAnthropicClient:
    """Build a client whose HTTP transport returns the canned SSE stream and records the request."""

    def handler(request: httpx.Request) -> httpx.Response:
        captured["payload"] = json.loads(request.content.decode("utf-8"))
        captured["headers"] = dict(request.headers)
        return httpx.Response(
            200,
            content=_SSE_STREAM.encode("utf-8"),
            headers={"content-type": "text/event-stream"},
        )

    mock_http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return StreamingAnthropicClient(
        model_name="claude-sonnet-4-6", api_key="test-key", http_client=mock_http_client
    )


@pytest.mark.asyncio
async def test_stream_message_yields_text_deltas_then_assembled_tool_use():
    """GIVEN a streamed text+tool_use turn THEN deltas stream and the final content is assembled."""
    client = _client_with_canned_stream({})
    events = []
    async for event in client.stream_message(
        system_prompt="You are the configurator.",
        tools=[{"name": "list_workflow_templates", "description": "List", "input_schema": {"type": "object", "properties": {}}}],
        messages=[{"role": "user", "content": "show templates"}],
    ):
        events.append(event)

    text_deltas = [event["text"] for event in events if event["type"] == EVENT_TEXT_DELTA]
    assert "".join(text_deltas) == "Hello there"

    tool_use_events = [event for event in events if event["type"] == EVENT_TOOL_USE]
    assert [event["name"] for event in tool_use_events] == ["list_workflow_templates"]

    final_events = [event for event in events if event["type"] == EVENT_FINAL]
    assert len(final_events) == 1
    final = final_events[0]
    assert final["stop_reason"] == "tool_use"
    # The assembled content has the text block and the tool_use block with parsed input.
    text_blocks = [block for block in final["content"] if block["type"] == "text"]
    tool_blocks = [block for block in final["content"] if block["type"] == "tool_use"]
    assert text_blocks[0]["text"] == "Hello there"
    assert tool_blocks[0]["name"] == "list_workflow_templates"
    assert tool_blocks[0]["input"] == {"category": "all"}
    assert tool_blocks[0]["id"] == "toolu_1"


@pytest.mark.asyncio
async def test_request_marks_system_and_tools_for_prompt_caching():
    """GIVEN a streamed request THEN the system block and last tool carry cache_control."""
    captured: dict = {}
    client = _client_with_canned_stream(captured)
    async for _event in client.stream_message(
        system_prompt="frozen system prompt",
        tools=[
            {"name": "get_current_config", "description": "a", "input_schema": {"type": "object", "properties": {}}},
            {"name": "list_workflow_templates", "description": "b", "input_schema": {"type": "object", "properties": {}}},
        ],
        messages=[{"role": "user", "content": "hi"}],
    ):
        pass

    payload = captured["payload"]
    assert payload["stream"] is True
    assert payload["system"][0]["cache_control"] == {"type": "ephemeral"}
    # Only the LAST tool is marked — that caches the whole tools+system prefix.
    assert "cache_control" not in payload["tools"][0]
    assert payload["tools"][-1]["cache_control"] == {"type": "ephemeral"}
    assert captured["headers"]["x-api-key"] == "test-key"


@pytest.mark.asyncio
async def test_stream_message_raises_on_http_error():
    """GIVEN an error status THEN stream_message raises with the response body."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, content=b'{"error":"bad key"}')

    client = StreamingAnthropicClient(
        model_name="claude-sonnet-4-6",
        api_key="bad",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    with pytest.raises(RuntimeError, match="401"):
        async for _event in client.stream_message(system_prompt="s", tools=[], messages=[]):
            pass


def test_non_anthropic_model_falls_back_to_default():
    """GIVEN a non-Claude model id THEN the client uses the Anthropic default."""
    client = StreamingAnthropicClient(model_name="gpt-4.1", api_key="k")
    assert client.model_name == DEFAULT_CONFIGURATOR_MODEL


def test_build_from_environment_requires_anthropic_key(monkeypatch):
    """GIVEN no Anthropic key THEN the factory returns None; WITH a key it returns a client."""
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert build_streaming_client_from_environment() is None

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("MODEL_NAME", "claude-sonnet-4-6")
    client = build_streaming_client_from_environment()
    assert client is not None
    assert client.model_name == "claude-sonnet-4-6"
