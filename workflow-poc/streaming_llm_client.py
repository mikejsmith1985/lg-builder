"""
Streaming Anthropic Messages API client with native tool use and prompt caching.

The conversational workflow configurator needs three things the existing single-shot
text client (llm_text_client.py) cannot provide:

  1. Token streaming — so the chat UI shows the assistant's answer as it is written.
  2. Native tool use — so the assistant can read and change the workflow configuration
     through typed function calls rather than free-text parsing.
  3. Prompt caching — so the large, frozen system prompt (role + the full user manual)
     and the deterministic tool list are cached and not re-billed on every turn.

This client speaks the Anthropic Messages API directly over an async HTTP stream
(httpx), mirroring the raw-HTTP approach the rest of this codebase uses for LLM calls.
``stream_message`` is an async generator that yields incremental text deltas as they
arrive and, finally, the fully assembled assistant message (including any ``tool_use``
blocks) so the caller can run the tool loop.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any, AsyncGenerator, Optional

import httpx

logger = logging.getLogger(__name__)

# Shared env-var names — the configurator reuses the operator's single configured AI key,
# selecting the provider exactly like llm_text_client (Anthropic, then OpenAI, then Gemini).
MODEL_NAME_ENV_VAR = "MODEL_NAME"
ANTHROPIC_API_KEY_ENV_VAR = "ANTHROPIC_API_KEY"
OPENAI_API_KEY_ENV_VAR = "OPENAI_API_KEY"
GEMINI_API_KEY_ENV_VAR = "GEMINI_API_KEY"

ANTHROPIC_MESSAGES_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION_HEADER = "2023-06-01"
OPENAI_CHAT_COMPLETIONS_URL = "https://api.openai.com/v1/chat/completions"
GEMINI_STREAM_URL_TEMPLATE = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent?alt=sse"
)
# Prompt-caching beta is GA on current models; the ephemeral cache_control marker needs no
# beta header. There is deliberately NO hardcoded fallback model list — the operator selects a
# model on the Runtime page (which fetches the live list from the provider), and the configurator
# uses exactly that configured MODEL_NAME. If none is configured the chat asks them to set one up.
# Chat answers are a few paragraphs at most; this caps cost while leaving room for tool
# planning. Streaming means there is no HTTP-timeout concern at this size.
DEFAULT_MAX_OUTPUT_TOKENS = 4096
STREAM_REQUEST_TIMEOUT_SECONDS = 120.0

# ── Stream event type constants ───────────────────────────────────────────────
# stream_message yields dicts tagged with one of these "type" values.
EVENT_TEXT_DELTA = "text_delta"      # {"type": "text_delta", "text": "..."}  incremental assistant text
EVENT_TOOL_USE = "tool_use"          # {"type": "tool_use", "name": "..."}    the model decided to call a tool
EVENT_FINAL = "final"                # {"type": "final", "stop_reason": str, "content": list}


class StreamingAnthropicClient:
    """Stream assistant text and tool calls from the Anthropic Messages API."""

    def __init__(
        self,
        model_name: str,
        api_key: str,
        max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
        http_client: Optional[httpx.AsyncClient] = None,
    ):
        # Use exactly the operator-selected model — no coercion or guessing.
        self.model_name = (model_name or "").strip()
        self._api_key = api_key
        self._max_output_tokens = max_output_tokens
        # Injectable so tests can supply an httpx.MockTransport-backed client; the default
        # owns its connection and is closed by aclose().
        self._http_client = http_client or httpx.AsyncClient(timeout=STREAM_REQUEST_TIMEOUT_SECONDS)
        self._owns_http_client = http_client is None

    async def aclose(self) -> None:
        """Close the underlying HTTP client when this instance created it."""
        if self._owns_http_client:
            await self._http_client.aclose()

    def _build_request_payload(
        self,
        system_prompt: str,
        tools: list[dict[str, Any]],
        messages: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Assemble the Messages API request body with caching on the frozen prefix.

        Caching is a prefix match in render order tools -> system -> messages. Marking the
        last tool and the system block with cache_control caches the entire frozen prefix
        (tools + system), so only the per-turn conversation tail is billed at full price.
        """
        cached_tools: list[dict[str, Any]] = [dict(tool) for tool in tools]
        if cached_tools:
            cached_tools[-1] = {**cached_tools[-1], "cache_control": {"type": "ephemeral"}}
        return {
            "model": self.model_name,
            "max_tokens": self._max_output_tokens,
            "stream": True,
            "system": [
                {
                    "type": "text",
                    "text": system_prompt,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            "tools": cached_tools,
            "messages": messages,
        }

    async def stream_message(
        self,
        *,
        system_prompt: str,
        tools: list[dict[str, Any]],
        messages: list[dict[str, Any]],
    ) -> AsyncGenerator[dict[str, Any], None]:
        """Stream one assistant turn, yielding text deltas and a final assembled message.

        Yields, in order:
          - zero or more {"type": "text_delta", "text": str} as assistant text arrives,
          - {"type": "tool_use", "name": str} when a tool call block opens,
          - exactly one terminal {"type": "final", "stop_reason": str, "content": [...]} whose
            ``content`` is the assistant message content (text + tool_use blocks) ready to be
            appended to the conversation and inspected for the tool loop.
        """
        payload = self._build_request_payload(system_prompt, tools, messages)
        headers = {
            "content-type": "application/json",
            "x-api-key": self._api_key,
            "anthropic-version": ANTHROPIC_VERSION_HEADER,
        }

        # Accumulators rebuilt as the stream arrives. Anthropic streams one content block at a
        # time; each block is opened (content_block_start), filled (content_block_delta), and
        # closed (content_block_stop). We assemble the final content array from these.
        assembled_content: list[dict[str, Any]] = []
        current_block: Optional[dict[str, Any]] = None
        current_tool_json_fragments: list[str] = []
        current_text_fragments: list[str] = []
        stop_reason: str = "end_turn"

        async with self._http_client.stream(
            "POST", ANTHROPIC_MESSAGES_URL, json=payload, headers=headers
        ) as response:
            if response.status_code >= 400:
                error_body = (await response.aread()).decode("utf-8", errors="replace")
                raise RuntimeError(
                    f"Anthropic streaming request failed with status {response.status_code}: {error_body}"
                )
            async for line in response.aiter_lines():
                if not line or not line.startswith("data:"):
                    # SSE comprises "event:" and "data:" lines plus blank separators; the data
                    # line carries the JSON we need and is self-describing via its "type" field.
                    continue
                event_payload = json.loads(line[len("data:"):].strip())
                event_type = event_payload.get("type")

                if event_type == "content_block_start":
                    current_block = event_payload.get("content_block") or {}
                    current_tool_json_fragments = []
                    current_text_fragments = []
                    if current_block.get("type") == "tool_use":
                        yield {"type": EVENT_TOOL_USE, "name": current_block.get("name", "")}

                elif event_type == "content_block_delta":
                    delta = event_payload.get("delta") or {}
                    delta_type = delta.get("type")
                    if delta_type == "text_delta":
                        text_piece = delta.get("text", "")
                        if text_piece:
                            current_text_fragments.append(text_piece)
                            yield {"type": EVENT_TEXT_DELTA, "text": text_piece}
                    elif delta_type == "input_json_delta":
                        # tool_use input is streamed as partial JSON fragments to be concatenated.
                        current_tool_json_fragments.append(delta.get("partial_json", ""))

                elif event_type == "content_block_stop":
                    if current_block is not None:
                        assembled_content.append(
                            self._finalize_block(
                                current_block, current_tool_json_fragments, current_text_fragments
                            )
                        )
                    current_block = None
                    current_tool_json_fragments = []
                    current_text_fragments = []

                elif event_type == "message_delta":
                    stop_reason = (event_payload.get("delta") or {}).get("stop_reason") or stop_reason

        yield {"type": EVENT_FINAL, "stop_reason": stop_reason, "content": assembled_content}

    @staticmethod
    def _finalize_block(
        block: dict[str, Any],
        tool_json_fragments: list[str],
        text_fragments: list[str],
    ) -> dict[str, Any]:
        """Convert an accumulated streaming block into a complete content block.

        Text blocks collect their streamed deltas into the full text; tool_use blocks get
        their concatenated partial-JSON input parsed into the structured ``input`` object
        the tool executor expects.
        """
        if block.get("type") == "tool_use":
            raw_input_json = "".join(tool_json_fragments).strip()
            parsed_input: dict[str, Any] = {}
            if raw_input_json:
                try:
                    parsed_input = json.loads(raw_input_json)
                except json.JSONDecodeError:
                    logger.warning("Could not parse tool_use input JSON: %s", raw_input_json)
            return {
                "type": "tool_use",
                "id": block.get("id", ""),
                "name": block.get("name", ""),
                "input": parsed_input,
            }
        return {"type": "text", "text": "".join(text_fragments)}


class OpenAIStreamingClient:
    """Stream assistant text and tool calls from the OpenAI Chat Completions API.

    Exposes the same canonical interface as StreamingAnthropicClient (Anthropic-shaped
    tools, messages, and emitted events) and translates to/from OpenAI's wire format, so
    the configurator agent works unchanged regardless of which provider is configured.
    """

    def __init__(
        self,
        model_name: str,
        api_key: str,
        max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
        http_client: Optional[httpx.AsyncClient] = None,
    ):
        self.model_name = (model_name or "").strip()
        self._api_key = api_key
        self._max_output_tokens = max_output_tokens
        self._http_client = http_client or httpx.AsyncClient(timeout=STREAM_REQUEST_TIMEOUT_SECONDS)
        self._owns_http_client = http_client is None

    async def aclose(self) -> None:
        if self._owns_http_client:
            await self._http_client.aclose()

    @staticmethod
    def _translate_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Map canonical {name, description, input_schema} tools to OpenAI function tools."""
        return [
            {
                "type": "function",
                "function": {
                    "name": tool["name"],
                    "description": tool.get("description", ""),
                    "parameters": tool.get("input_schema", {"type": "object", "properties": {}}),
                },
            }
            for tool in tools
        ]

    @staticmethod
    def _translate_messages(system_prompt: str, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Map the canonical conversation into OpenAI chat messages.

        Assistant tool_use blocks become assistant tool_calls; tool_result blocks become
        separate role:"tool" messages keyed by the tool_call id.
        """
        openai_messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        for message in messages:
            role = message["role"]
            content = message["content"]
            if isinstance(content, str):
                openai_messages.append({"role": role, "content": content})
                continue
            if role == "assistant":
                text_parts: list[str] = []
                tool_calls: list[dict[str, Any]] = []
                for block in content:
                    if block.get("type") == "text":
                        text_parts.append(block.get("text", ""))
                    elif block.get("type") == "tool_use":
                        tool_calls.append(
                            {
                                "id": block.get("id", ""),
                                "type": "function",
                                "function": {
                                    "name": block.get("name", ""),
                                    "arguments": json.dumps(block.get("input", {})),
                                },
                            }
                        )
                assistant_message: dict[str, Any] = {"role": "assistant", "content": "".join(text_parts) or None}
                if tool_calls:
                    assistant_message["tool_calls"] = tool_calls
                openai_messages.append(assistant_message)
            else:  # user turn — may carry tool_result blocks and/or plain text
                user_text_parts: list[str] = []
                for block in content:
                    if block.get("type") == "tool_result":
                        result_content = block.get("content", "")
                        openai_messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": block.get("tool_use_id", ""),
                                "content": result_content
                                if isinstance(result_content, str)
                                else json.dumps(result_content),
                            }
                        )
                    elif block.get("type") == "text":
                        user_text_parts.append(block.get("text", ""))
                if user_text_parts:
                    openai_messages.append({"role": "user", "content": "".join(user_text_parts)})
        return openai_messages

    async def stream_message(
        self, *, system_prompt: str, tools: list[dict[str, Any]], messages: list[dict[str, Any]]
    ) -> AsyncGenerator[dict[str, Any], None]:
        """Stream one assistant turn from OpenAI, emitting canonical events (see Anthropic client)."""
        payload = {
            "model": self.model_name,
            "max_tokens": self._max_output_tokens,
            "stream": True,
            "messages": self._translate_messages(system_prompt, messages),
            "tools": self._translate_tools(tools),
        }
        headers = {"content-type": "application/json", "authorization": f"Bearer {self._api_key}"}

        text_fragments: list[str] = []
        # OpenAI streams tool calls split across chunks, keyed by their position ("index").
        tool_calls_by_index: dict[int, dict[str, Any]] = {}
        announced_tool_indexes: set[int] = set()

        async with self._http_client.stream(
            "POST", OPENAI_CHAT_COMPLETIONS_URL, json=payload, headers=headers
        ) as response:
            if response.status_code >= 400:
                error_body = (await response.aread()).decode("utf-8", errors="replace")
                raise RuntimeError(
                    f"OpenAI streaming request failed with status {response.status_code}: {error_body}"
                )
            async for line in response.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                data = line[len("data:"):].strip()
                if data == "[DONE]":
                    break
                choices = (json.loads(data).get("choices") or [])
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                text_piece = delta.get("content")
                if text_piece:
                    text_fragments.append(text_piece)
                    yield {"type": EVENT_TEXT_DELTA, "text": text_piece}
                for tool_call_delta in delta.get("tool_calls") or []:
                    index = tool_call_delta.get("index", 0)
                    slot = tool_calls_by_index.setdefault(index, {"id": "", "name": "", "arguments": []})
                    if tool_call_delta.get("id"):
                        slot["id"] = tool_call_delta["id"]
                    function_delta = tool_call_delta.get("function") or {}
                    if function_delta.get("name"):
                        slot["name"] = function_delta["name"]
                    if function_delta.get("arguments"):
                        slot["arguments"].append(function_delta["arguments"])
                    if slot["name"] and index not in announced_tool_indexes:
                        announced_tool_indexes.add(index)
                        yield {"type": EVENT_TOOL_USE, "name": slot["name"]}

        yield {"type": EVENT_FINAL, **_assemble_final(text_fragments, tool_calls_by_index)}


def _assemble_final(
    text_fragments: list[str], tool_calls_by_index: dict[int, dict[str, Any]]
) -> dict[str, Any]:
    """Build the canonical final event (stop_reason + content) from accumulated OpenAI output."""
    content: list[dict[str, Any]] = []
    joined_text = "".join(text_fragments)
    if joined_text:
        content.append({"type": "text", "text": joined_text})
    for index in sorted(tool_calls_by_index):
        slot = tool_calls_by_index[index]
        raw_arguments = "".join(slot["arguments"]).strip() or "{}"
        try:
            parsed_input = json.loads(raw_arguments)
        except json.JSONDecodeError:
            parsed_input = {}
        content.append(
            {
                "type": "tool_use",
                "id": slot["id"] or f"call_{index}",
                "name": slot["name"],
                "input": parsed_input,
            }
        )
    stop_reason = "tool_use" if tool_calls_by_index else "end_turn"
    return {"stop_reason": stop_reason, "content": content}


class GeminiStreamingClient:
    """Stream assistant text and tool calls from the Google Gemini API.

    Same canonical interface as the other clients; translates to/from Gemini's
    ``streamGenerateContent`` shape (systemInstruction, contents, functionDeclarations).
    """

    def __init__(
        self,
        model_name: str,
        api_key: str,
        max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
        http_client: Optional[httpx.AsyncClient] = None,
    ):
        self.model_name = (model_name or "").strip()
        self._api_key = api_key
        self._max_output_tokens = max_output_tokens
        self._http_client = http_client or httpx.AsyncClient(timeout=STREAM_REQUEST_TIMEOUT_SECONDS)
        self._owns_http_client = http_client is None

    async def aclose(self) -> None:
        if self._owns_http_client:
            await self._http_client.aclose()

    @staticmethod
    def _translate_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Map canonical tools into a single Gemini functionDeclarations tool entry."""
        if not tools:
            return []
        return [
            {
                "functionDeclarations": [
                    {
                        "name": tool["name"],
                        "description": tool.get("description", ""),
                        "parameters": tool.get("input_schema", {"type": "object", "properties": {}}),
                    }
                    for tool in tools
                ]
            }
        ]

    @staticmethod
    def _build_tool_use_id_to_name(messages: list[dict[str, Any]]) -> dict[str, str]:
        """Map each tool_use id to its tool name so tool_result turns can name the function."""
        id_to_name: dict[str, str] = {}
        for message in messages:
            if message["role"] == "assistant" and isinstance(message["content"], list):
                for block in message["content"]:
                    if block.get("type") == "tool_use":
                        id_to_name[block.get("id", "")] = block.get("name", "")
        return id_to_name

    def _translate_contents(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Map the canonical conversation into Gemini ``contents`` (user/model turns)."""
        id_to_name = self._build_tool_use_id_to_name(messages)
        contents: list[dict[str, Any]] = []
        for message in messages:
            gemini_role = "model" if message["role"] == "assistant" else "user"
            content = message["content"]
            if isinstance(content, str):
                contents.append({"role": gemini_role, "parts": [{"text": content}]})
                continue
            parts: list[dict[str, Any]] = []
            for block in content:
                block_type = block.get("type")
                if block_type == "text":
                    parts.append({"text": block.get("text", "")})
                elif block_type == "tool_use":
                    parts.append({"functionCall": {"name": block.get("name", ""), "args": block.get("input", {})}})
                elif block_type == "tool_result":
                    tool_name = id_to_name.get(block.get("tool_use_id", ""), "tool")
                    parts.append(
                        {"functionResponse": {"name": tool_name, "response": {"result": block.get("content", "")}}}
                    )
            if parts:
                contents.append({"role": gemini_role, "parts": parts})
        return contents

    async def stream_message(
        self, *, system_prompt: str, tools: list[dict[str, Any]], messages: list[dict[str, Any]]
    ) -> AsyncGenerator[dict[str, Any], None]:
        """Stream one assistant turn from Gemini, emitting canonical events (see Anthropic client)."""
        payload: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": self._translate_contents(messages),
            "generationConfig": {"maxOutputTokens": self._max_output_tokens},
        }
        translated_tools = self._translate_tools(tools)
        if translated_tools:
            payload["tools"] = translated_tools
        request_url = GEMINI_STREAM_URL_TEMPLATE.format(model=self.model_name)
        headers = {"content-type": "application/json", "x-goog-api-key": self._api_key}

        text_fragments: list[str] = []
        tool_calls: list[dict[str, Any]] = []

        async with self._http_client.stream("POST", request_url, json=payload, headers=headers) as response:
            if response.status_code >= 400:
                error_body = (await response.aread()).decode("utf-8", errors="replace")
                raise RuntimeError(
                    f"Gemini streaming request failed with status {response.status_code}: {error_body}"
                )
            async for line in response.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                candidates = (json.loads(line[len("data:"):].strip()).get("candidates") or [])
                if not candidates:
                    continue
                parts = (candidates[0].get("content") or {}).get("parts") or []
                for part in parts:
                    if part.get("text"):
                        text_fragments.append(part["text"])
                        yield {"type": EVENT_TEXT_DELTA, "text": part["text"]}
                    elif "functionCall" in part:
                        function_call = part["functionCall"]
                        tool_calls.append(
                            {"name": function_call.get("name", ""), "input": function_call.get("args", {})}
                        )
                        yield {"type": EVENT_TOOL_USE, "name": function_call.get("name", "")}

        content: list[dict[str, Any]] = []
        joined_text = "".join(text_fragments)
        if joined_text:
            content.append({"type": "text", "text": joined_text})
        for tool_index, tool_call in enumerate(tool_calls):
            content.append(
                {
                    "type": "tool_use",
                    "id": f"toolu_gemini_{tool_index}",
                    "name": tool_call["name"],
                    "input": tool_call["input"],
                }
            )
        stop_reason = "tool_use" if tool_calls else "end_turn"
        yield {"type": EVENT_FINAL, "stop_reason": stop_reason, "content": content}


# A streaming client is any object exposing stream_message + aclose; the three providers qualify.
StreamingClient = Any


def build_streaming_client_from_environment() -> Optional[StreamingClient]:
    """Build a streaming configurator client from env config, or None when not configured.

    Mirrors llm_text_client exactly, so the assistant uses the same AI configuration as the
    rest of the system: it requires a configured MODEL_NAME (the operator picks one from the
    live, provider-fetched list on the Runtime page — no model is ever guessed here) and then
    selects the provider by which API key is present — Anthropic, then OpenAI, then Gemini.

    Returns None when no model OR no provider key is configured, so the chat endpoint can show a
    clear "set up a provider and model first" message rather than calling with a bad/blank model.
    """
    configured_model_name = (os.getenv(MODEL_NAME_ENV_VAR) or "").strip()
    if not configured_model_name:
        return None

    anthropic_api_key = (os.getenv(ANTHROPIC_API_KEY_ENV_VAR) or "").strip()
    if anthropic_api_key:
        return StreamingAnthropicClient(model_name=configured_model_name, api_key=anthropic_api_key)

    openai_api_key = (os.getenv(OPENAI_API_KEY_ENV_VAR) or "").strip()
    if openai_api_key:
        return OpenAIStreamingClient(model_name=configured_model_name, api_key=openai_api_key)

    gemini_api_key = (os.getenv(GEMINI_API_KEY_ENV_VAR) or "").strip()
    if gemini_api_key:
        return GeminiStreamingClient(model_name=configured_model_name, api_key=gemini_api_key)

    return None
