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

# Shared env-var names — the configurator reuses the operator's single configured AI key.
MODEL_NAME_ENV_VAR = "MODEL_NAME"
ANTHROPIC_API_KEY_ENV_VAR = "ANTHROPIC_API_KEY"

ANTHROPIC_MESSAGES_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION_HEADER = "2023-06-01"
# Prompt-caching beta is GA on current models; the ephemeral cache_control marker needs
# no beta header. Default to a fast, capable interactive model when none is configured.
DEFAULT_CONFIGURATOR_MODEL = "claude-sonnet-4-6"
# Chat answers are a few paragraphs at most; this caps cost while leaving room for tool
# planning. Streaming means there is no HTTP-timeout concern at this size.
DEFAULT_MAX_OUTPUT_TOKENS = 4096
STREAM_REQUEST_TIMEOUT_SECONDS = 120.0

# ── Stream event type constants ───────────────────────────────────────────────
# stream_message yields dicts tagged with one of these "type" values.
EVENT_TEXT_DELTA = "text_delta"      # {"type": "text_delta", "text": "..."}  incremental assistant text
EVENT_TOOL_USE = "tool_use"          # {"type": "tool_use", "name": "..."}    the model decided to call a tool
EVENT_FINAL = "final"                # {"type": "final", "stop_reason": str, "content": list}


def _only_anthropic_model(model_name: str) -> str:
    """Return a usable Anthropic model id, falling back to the default for blank/non-Anthropic names."""
    normalized = (model_name or "").strip()
    # Operator config may hold an OpenAI/Gemini id (or a dotted alias the API rejects); this
    # client is Anthropic-native, so use the configured value only when it looks like a Claude id.
    if normalized.startswith("claude"):
        return normalized
    return DEFAULT_CONFIGURATOR_MODEL


class StreamingAnthropicClient:
    """Stream assistant text and tool calls from the Anthropic Messages API."""

    def __init__(
        self,
        model_name: str,
        api_key: str,
        max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
        http_client: Optional[httpx.AsyncClient] = None,
    ):
        self.model_name = _only_anthropic_model(model_name)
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


def build_streaming_client_from_environment() -> Optional[StreamingAnthropicClient]:
    """Build a streaming configurator client from env config, or None when not configured.

    Returns None (so the chat endpoint can report a clear "configure your AI key" message
    rather than crash) when no Anthropic API key is present. The configurator is
    Anthropic-native by design, so only the Anthropic key is consulted here.
    """
    anthropic_api_key = (os.getenv(ANTHROPIC_API_KEY_ENV_VAR) or "").strip()
    if not anthropic_api_key:
        return None
    configured_model_name = (os.getenv(MODEL_NAME_ENV_VAR) or "").strip()
    return StreamingAnthropicClient(
        model_name=configured_model_name or DEFAULT_CONFIGURATOR_MODEL,
        api_key=anthropic_api_key,
    )
