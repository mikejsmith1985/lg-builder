"""
Conversational workflow configurator agent.

The ConfiguratorAgent turns a plain-English operator request into workflow configuration
changes. It streams the assistant's answer token by token and runs a tool loop: when the
model decides to read or change the configuration it emits a tool_use block, the agent
executes the corresponding store operation (see configurator_tools.py), feeds the result
back, and continues until the model produces a final answer.

The agent is transport-agnostic — ``respond`` yields Server-Sent-Events strings that the
FastAPI endpoint streams straight to the browser. The Anthropic streaming client is
injected so the agent can be tested end to end without a live API key.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any, AsyncGenerator, Optional

from admin_console_store import AdminConsoleStore
from configurator_tools import execute_configurator_tool, get_configurator_tools
from streaming_llm_client import EVENT_FINAL, EVENT_TEXT_DELTA, EVENT_TOOL_USE

logger = logging.getLogger(__name__)

MODULE_DIRECTORY_PATH = os.path.dirname(os.path.abspath(__file__))
GUIDE_PATH_ENV_VAR = "CONFIGURATOR_GUIDE_PATH"
# Candidate locations for the user manual, in priority order: explicit override, a copy
# bundled into the backend image at build time, then the repo's frontend source (dev).
_GUIDE_CANDIDATE_PATHS = (
    os.path.join(MODULE_DIRECTORY_PATH, "admin_console_guide.md"),
    os.path.join(
        MODULE_DIRECTORY_PATH, "..", "admin-console-ui", "src", "content", "admin-console-guide.md"
    ),
)
# Used only when the manual file cannot be found, so the assistant still works (with the
# tools and a short brief) rather than failing to start.
_FALLBACK_GUIDE = (
    "The DBAI workflow runs three phases: intake (ServiceNow ticket -> Definition-of-Ready "
    "validation -> optional gap analysis and Product Owner HITL -> Jira creation), build, and "
    "production monitoring. Operators configure the pipeline of steps and which sources connect."
)

# Bound the tool loop so a confused model can't spin forever; well above what any real
# configuration request needs.
_MAX_TOOL_ROUNDS = 6


def load_user_guide() -> str:
    """Load the admin console user manual text from the first available candidate path."""
    override_path = (os.getenv(GUIDE_PATH_ENV_VAR) or "").strip()
    candidate_paths = ([override_path] if override_path else []) + list(_GUIDE_CANDIDATE_PATHS)
    for candidate_path in candidate_paths:
        try:
            with open(candidate_path, "r", encoding="utf-8") as guide_file:
                return guide_file.read()
        except OSError:
            continue
    logger.warning("User guide not found in any candidate path; using the short fallback brief.")
    return _FALLBACK_GUIDE


# Authoring capabilities (create agents, author workflows, build from a spec). These are appended
# to the system prompt ONLY when Dev Mode is on. With Dev Mode off the assistant is never told it
# can create anything, so it won't offer or attempt to — and this capability is intentionally NOT
# described in the user guide either, so it stays invisible during a normal demo.
_AUTHORING_CAPABILITIES_PROMPT = (
    "- Help the operator manage the agent workforce: create_agent adds a new custom agent to the "
    "library from a plain-English description. Confirm the name, kind, and 'use me when…' description "
    "before creating. When an agent is meant to fit an existing flow, read that flow first "
    "(list_workflows) and shape the new agent's inputs/outputs and description to match where the "
    "workflow invokes it. A new agent joins the library (visible on the Agents page); wiring it into a "
    "flow is separate.\n"
    "- Author workflows (gated flows) from English: draft_workflow previews a flow as an ordered list "
    "of worker agents (use list_agents to pick real worker ids) WITHOUT saving it; show the draft's "
    "steps and trigger to the operator and get their explicit approval, then save_workflow commits it "
    "to the library. If a flow you're describing needs an agent that doesn't exist yet, draft_workflow "
    "returns the missing ids — tell the operator and offer to create that agent inline with "
    "create_agent, then draft again (authoring a workflow discovers the agents it needs). There is no "
    "stored workflow-to-agent link; at runtime the supervisor routes to agents by their description. "
    "Never call save_workflow before the operator approves — that human approval is the gate on "
    "creating a workflow.\n"
    "- Build a whole workflow from a spec the operator pastes or attaches: they may give you a "
    "Mermaid diagram OR a plain-language description of the flow. Decompose it into steps, REUSE "
    "existing catalog agents wherever one fits (check list_agents first), create_agent only for the "
    "genuinely missing ones, then draft_workflow the ordered flow and get approval before "
    "save_workflow. Generated workflows are LINEAR today: if the spec has branches or parallel "
    "paths, build the best linear approximation and tell the operator plainly what couldn't be "
    "expressed yet.\n"
)


def build_system_prompt(guide_text: str, dev_mode_enabled: bool = False) -> str:
    """Assemble the frozen system prompt: role, the user manual, and tool-usage guidance.

    Kept byte-stable across turns for a given Dev Mode state (no timestamps or per-request values)
    so it caches. When ``dev_mode_enabled`` is False the agent/workflow authoring capabilities are
    omitted entirely, so the model neither offers nor attempts them.
    """
    authoring_block = _AUTHORING_CAPABILITIES_PROMPT if dev_mode_enabled else ""
    return (
        "You are the assistant built into the DBAI admin console. You help "
        "operators with every part of the app — you answer questions about any feature, explain how "
        "things work, and help them get things done in plain English so they never have to hunt "
        "through forms. Be concise, warm, and practical.\n\n"
        "What you can do:\n"
        "- Answer questions about ANY feature of the app (the pipeline, HITL review queue, sources, "
        "routes, runtime, observability, deployment, and the workflow itself) using the user manual "
        "below as your source of truth. When something is configured on a specific page, point the "
        "operator to it by name.\n"
        "- Read the current workflow setup for them with get_current_config, and apply a pre-built "
        "template (list_workflow_templates, apply_workflow_template) when one fits. The built-in SDLC "
        "flow ('Workflow #1') is fixed and should not be modified.\n"
        "- Show the operator the registered workforce and flows with list_agents and list_workflows "
        "(read-only context).\n"
        f"{authoring_block}"
        "- For changes outside the workflow (credentials, notification routes, runtime settings), you "
        "can't edit them directly — explain what to do and which page to do it on.\n\n"
        "How to work:\n"
        "- Read the current configuration with get_current_config before suggesting workflow changes.\n"
        "- ALWAYS confirm with the operator before calling apply_workflow_template. Describe what will "
        "change first, then make the change once they agree.\n"
        "- The operator's connection credentials (ServiceNow, Jira, GitHub) are always preserved.\n\n"
        "Use the user manual below as your source of truth for how the app behaves:\n\n"
        "===== DBAI ADMIN CONSOLE USER MANUAL =====\n"
        f"{guide_text}\n"
        "===== END USER MANUAL ====="
    )


def _sse(event_type: str, payload: Optional[dict[str, Any]] = None) -> str:
    """Format one Server-Sent-Event data frame for the chat stream.

    ensure_ascii=False keeps real UTF-8 (em-dashes, emoji) on the wire; the stream is served
    as text/event-stream with a UTF-8 charset and the browser's JSON.parse handles it.
    """
    body = {"type": event_type, **(payload or {})}
    return f"data: {json.dumps(body, ensure_ascii=False)}\n\n"


class ConfiguratorAgent:
    """Stream a configurator turn, running the tool loop against the admin console store."""

    def __init__(self, streaming_client: Any, guide_text: Optional[str] = None, dev_mode_enabled: bool = False):
        # streaming_client implements ``stream_message`` (StreamingAnthropicClient or a fake).
        self._streaming_client = streaming_client
        self._dev_mode_enabled = dev_mode_enabled
        self._system_prompt = build_system_prompt(
            guide_text if guide_text is not None else load_user_guide(),
            dev_mode_enabled=dev_mode_enabled,
        )
        # Withhold the authoring tools entirely when Dev Mode is off (nothing to refuse).
        self._tools = get_configurator_tools(dev_mode_enabled)

    async def respond(
        self,
        messages: list[dict[str, Any]],
        user_message: str,
        store: AdminConsoleStore,
    ) -> AsyncGenerator[str, None]:
        """Stream the assistant's reply to ``user_message`` as SSE frames.

        ``messages`` is the running conversation (prior turns); it is mutated in place to
        include the new user message, the assistant reply, and any tool exchanges, so the
        caller can persist the updated history after the stream completes.

        Yields SSE frames: ``token`` (assistant text), ``tool`` (a tool was called), a final
        ``done`` frame, or an ``error`` frame if the model call fails.
        """
        messages.append({"role": "user", "content": user_message})

        try:
            for _tool_round in range(_MAX_TOOL_ROUNDS):
                final_event: Optional[dict[str, Any]] = None
                async for stream_event in self._streaming_client.stream_message(
                    system_prompt=self._system_prompt,
                    tools=self._tools,
                    messages=messages,
                ):
                    if stream_event["type"] == EVENT_TEXT_DELTA:
                        yield _sse("token", {"text": stream_event["text"]})
                    elif stream_event["type"] == EVENT_TOOL_USE:
                        yield _sse("tool", {"name": stream_event["name"]})
                    elif stream_event["type"] == EVENT_FINAL:
                        final_event = stream_event

                if final_event is None:
                    # Stream ended without a terminal frame — treat as a completed empty turn.
                    break

                messages.append({"role": "assistant", "content": final_event["content"]})

                if final_event["stop_reason"] != "tool_use":
                    break

                # Execute every tool the model requested and feed the results back as one user turn.
                tool_result_blocks: list[dict[str, Any]] = []
                for content_block in final_event["content"]:
                    if content_block.get("type") == "tool_use":
                        tool_output = execute_configurator_tool(
                            content_block["name"], content_block.get("input", {}), store,
                            dev_mode_enabled=self._dev_mode_enabled,
                        )
                        # Surface the tool's result to the UI as well as to the model. The
                        # authoring split-view listens for this so a drafted workflow/agent
                        # appears live in the right-pane preview ("describe → see it → approve")
                        # — the operator no longer has to re-type what Flowbot just composed.
                        yield _sse("tool_result", {"name": content_block["name"], "result": tool_output})
                        tool_result_blocks.append(
                            {
                                "type": "tool_result",
                                "tool_use_id": content_block["id"],
                                "content": tool_output,
                            }
                        )
                messages.append({"role": "user", "content": tool_result_blocks})
        except Exception as stream_error:  # noqa: BLE001 - report any failure to the UI as an error frame
            logger.exception("Configurator stream failed.")
            yield _sse("error", {"message": str(stream_error)})
            return

        yield _sse("done")
