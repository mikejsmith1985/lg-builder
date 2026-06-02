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
    EVENT_FINAL,
    EVENT_TEXT_DELTA,
    EVENT_TOOL_USE,
    GeminiStreamingClient,
    OpenAIStreamingClient,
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


def test_client_uses_configured_model_as_is_no_guessing():
    """GIVEN any model id THEN the client uses exactly that — no coercion or fallback."""
    assert StreamingAnthropicClient(model_name="claude-haiku-4-5", api_key="k").model_name == "claude-haiku-4-5"
    assert OpenAIStreamingClient(model_name="gpt-4o", api_key="k").model_name == "gpt-4o"
    assert GeminiStreamingClient(model_name="gemini-2.0-flash", api_key="k").model_name == "gemini-2.0-flash"


def _clear_provider_env(monkeypatch):
    for env_var in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "MODEL_NAME"):
        monkeypatch.delenv(env_var, raising=False)


def test_factory_returns_none_without_model_or_key(monkeypatch):
    """GIVEN no model, or a key but no model THEN the factory returns None (never guesses a model)."""
    _clear_provider_env(monkeypatch)
    assert build_streaming_client_from_environment() is None

    # A provider key without a configured model is still None — no model is ever guessed.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    assert build_streaming_client_from_environment() is None


def test_factory_selects_provider_by_key_using_configured_model(monkeypatch):
    """GIVEN a configured model THEN the provider is chosen by key (Anthropic > OpenAI > Gemini)."""
    _clear_provider_env(monkeypatch)
    monkeypatch.setenv("MODEL_NAME", "claude-sonnet-4-6")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-anthropic")
    anthropic_client = build_streaming_client_from_environment()
    assert isinstance(anthropic_client, StreamingAnthropicClient)
    assert anthropic_client.model_name == "claude-sonnet-4-6"

    # No Anthropic key but an OpenAI key + model → OpenAI client.
    _clear_provider_env(monkeypatch)
    monkeypatch.setenv("MODEL_NAME", "gpt-4o")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai")
    assert isinstance(build_streaming_client_from_environment(), OpenAIStreamingClient)

    # Only a Gemini key + model → Gemini client.
    _clear_provider_env(monkeypatch)
    monkeypatch.setenv("MODEL_NAME", "gemini-1.5-flash")
    monkeypatch.setenv("GEMINI_API_KEY", "g-key")
    assert isinstance(build_streaming_client_from_environment(), GeminiStreamingClient)


# ── OpenAI streaming client ────────────────────────────────────────────────────

_OPENAI_SSE = """data: {"choices":[{"delta":{"content":"Here are "}}]}

data: {"choices":[{"delta":{"content":"your templates."}}]}

data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"call_1","function":{"name":"list_workflow_templates","arguments":""}}]}}]}

data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"arguments":"{\\"category\\":\\"all\\"}"}}]}}]}

data: {"choices":[{"delta":{},"finish_reason":"tool_calls"}]}

data: [DONE]
"""


@pytest.mark.asyncio
async def test_openai_client_streams_text_and_assembles_tool_call():
    """GIVEN an OpenAI SSE stream THEN text streams and the split tool_call is reassembled."""
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["payload"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200, content=_OPENAI_SSE.encode("utf-8"))

    client = OpenAIStreamingClient(
        model_name="gpt-4o", api_key="k", http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    events = [
        event
        async for event in client.stream_message(
            system_prompt="You are the configurator.",
            tools=[{"name": "list_workflow_templates", "description": "List", "input_schema": {"type": "object", "properties": {}}}],
            messages=[{"role": "user", "content": "show templates"}],
        )
    ]

    text = "".join(e["text"] for e in events if e["type"] == EVENT_TEXT_DELTA)
    assert text == "Here are your templates."
    assert any(e["type"] == EVENT_TOOL_USE and e["name"] == "list_workflow_templates" for e in events)
    final = next(e for e in events if e["type"] == EVENT_FINAL)
    assert final["stop_reason"] == "tool_use"
    tool_block = next(b for b in final["content"] if b["type"] == "tool_use")
    assert tool_block["name"] == "list_workflow_templates"
    assert tool_block["input"] == {"category": "all"}
    # Request was translated to OpenAI shape: system message + function tools.
    assert captured["payload"]["messages"][0] == {"role": "system", "content": "You are the configurator."}
    assert captured["payload"]["tools"][0]["type"] == "function"


def test_openai_translates_canonical_tool_turns():
    """GIVEN canonical assistant tool_use + user tool_result THEN they map to OpenAI tool messages."""
    messages = [
        {"role": "user", "content": "set up approval"},
        {
            "role": "assistant",
            "content": [
                {"type": "text", "text": "applying"},
                {"type": "tool_use", "id": "call_1", "name": "apply_workflow_template", "input": {"template_id": "bpa_approval"}},
            ],
        },
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "call_1", "content": "{\"saved\": true}"}]},
    ]
    translated = OpenAIStreamingClient._translate_messages("sys", messages)
    assistant_message = next(m for m in translated if m["role"] == "assistant")
    assert assistant_message["tool_calls"][0]["id"] == "call_1"
    assert json.loads(assistant_message["tool_calls"][0]["function"]["arguments"]) == {"template_id": "bpa_approval"}
    tool_message = next(m for m in translated if m["role"] == "tool")
    assert tool_message["tool_call_id"] == "call_1"
    assert tool_message["content"] == '{"saved": true}'


# ── Gemini streaming client ────────────────────────────────────────────────────

_GEMINI_SSE = """data: {"candidates":[{"content":{"role":"model","parts":[{"text":"Listing "}]}}]}

data: {"candidates":[{"content":{"role":"model","parts":[{"text":"templates."}]}}]}

data: {"candidates":[{"content":{"role":"model","parts":[{"functionCall":{"name":"list_workflow_templates","args":{"category":"all"}}}]},"finishReason":"STOP"}]}
"""


@pytest.mark.asyncio
async def test_gemini_client_streams_text_and_function_call():
    """GIVEN a Gemini SSE stream THEN text streams and the functionCall becomes a tool_use block."""
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["payload"] = json.loads(request.content.decode("utf-8"))
        captured["url"] = str(request.url)
        return httpx.Response(200, content=_GEMINI_SSE.encode("utf-8"))

    client = GeminiStreamingClient(
        model_name="gemini-1.5-flash",
        api_key="g",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    events = [
        event
        async for event in client.stream_message(
            system_prompt="You are the configurator.",
            tools=[{"name": "list_workflow_templates", "description": "List", "input_schema": {"type": "object", "properties": {}}}],
            messages=[{"role": "user", "content": "show templates"}],
        )
    ]

    text = "".join(e["text"] for e in events if e["type"] == EVENT_TEXT_DELTA)
    assert text == "Listing templates."
    final = next(e for e in events if e["type"] == EVENT_FINAL)
    assert final["stop_reason"] == "tool_use"
    tool_block = next(b for b in final["content"] if b["type"] == "tool_use")
    assert tool_block["name"] == "list_workflow_templates"
    assert tool_block["input"] == {"category": "all"}
    # Request was translated to Gemini shape: systemInstruction + functionDeclarations + streaming URL.
    assert captured["payload"]["systemInstruction"]["parts"][0]["text"] == "You are the configurator."
    assert captured["payload"]["tools"][0]["functionDeclarations"][0]["name"] == "list_workflow_templates"
    assert "streamGenerateContent" in captured["url"]


def test_gemini_translates_tool_result_with_function_name():
    """GIVEN a canonical tool_result THEN Gemini names the function (looked up from the tool_use id)."""
    messages = [
        {
            "role": "assistant",
            "content": [{"type": "tool_use", "id": "toolu_1", "name": "apply_workflow_template", "input": {"template_id": "x"}}],
        },
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_1", "content": "ok"}]},
    ]
    client = GeminiStreamingClient(model_name="gemini-1.5-flash", api_key="g")
    contents = client._translate_contents(messages)
    model_turn = next(c for c in contents if c["role"] == "model")
    assert model_turn["parts"][0]["functionCall"]["name"] == "apply_workflow_template"
    function_response_turn = contents[-1]
    assert function_response_turn["parts"][0]["functionResponse"]["name"] == "apply_workflow_template"
    assert function_response_turn["parts"][0]["functionResponse"]["response"] == {"result": "ok"}
