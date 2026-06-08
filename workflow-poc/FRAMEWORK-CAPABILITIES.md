# Framework Capabilities — Use These, Don't Rebuild Them

> This is the project ledger read by the **framework-first** skill. Before building any
> infrastructure in `workflow-poc/`, check this list: if a governing framework already provides the
> capability, use it. Build custom only against a documented gap, and record why.
>
> **Why this file exists:** this POC was LangGraph-centric from the start, yet custom checkpointer
> classes were built and shipped (PRs #98–#104) before being retired for LangGraph's native
> checkpointer + interrupt/resume. That rework is the cautionary tale this ledger prevents from
> recurring. Keep it current as the frameworks evolve.

## LangGraph — the orchestration framework (already adopted)

LangGraph owns workflow control flow and state. Reach for these before hand-rolling:

| Capability | Use the native feature | Do NOT rebuild |
|------------|------------------------|----------------|
| State persistence / checkpointing | LangGraph checkpointers (`AsyncSqliteSaver`, `AsyncPostgresSaver`, `InMemorySaver`), wired in `checkpointer_factory.py` | ❌ custom File/SQLite checkpointer classes (already removed — #98–#104) |
| Human-in-the-loop pause/resume | `interrupt()` + `Command(resume=...)` | ❌ flag-based pause polling inside the graph |
| Conditional control flow / routing | `add_conditional_edges` | ❌ hand-rolled if/else dispatch between nodes |
| Workflow state | `StateGraph` + `TypedDict` state (+ reducers if needed) | ❌ a parallel state object outside the graph |
| Tool-calling agent loop | prebuilt `create_react_agent` | ❌ a bespoke ReAct loop (the streaming dock's loop is the one documented exception below) |
| Streaming | LangGraph native streaming | ❌ custom stream plumbing |
| Cross-thread memory | the built-in store | ❌ a side store for the same purpose |

**Serialization note:** the checkpointer uses a `JsonPlusSerializer` with a Pydantic-type allowlist
(`checkpointer_factory.py`). New persisted state types must be added to that allowlist — that is a
configuration of the framework's seam, not a reason to write custom serialization.

## LangChain — adopted for the non-streaming LLM paths

LangChain (`langchain-anthropic` / `langchain-openai` / `langchain-google-genai`) is a dependency and
is the framework for LLM calls. All non-streaming LLM features go through the unified
`chat_model_factory.build_chat_model()` (one `BaseChatModel` per configured provider) — use it; do
not hand-roll new HTTP clients.

| Capability | Use the native feature | Where |
|------------|------------------------|-------|
| Multi-provider LLM calls | `chat_model_factory.build_chat_model()` (wraps `ChatAnthropic`/`ChatOpenAI`/`ChatGoogleGenerativeAI`) | validation, text, planning |
| Schema-enforced model output | `.with_structured_output(PydanticModel)` | `llm_validation_client.py` (`ValidationResult`), `build_agent_services.py` (`ImplementationPlan`) |
| Free-text generation | `chat_model.invoke([...])` | `llm_text_client.py` (`generate_text` contract preserved for callers) |
| Tool definitions & binding | `bind_tools` / `@tool` | (only needed by the streaming dock — see exception) |
| Prompt templating | `ChatPromptTemplate` | not yet needed; current prompts are static |

Provider integration packages are imported **lazily** in `chat_model_factory._load_provider_class`,
so modules import without a given wheel; the import is required only when that provider is selected.

## Deliberate exception — the streaming assistant dock

`streaming_llm_client.py` (+ the `configurator_agent.py` tool loop and `configurator_tools.py`
schema dicts) remains a hand-rolled `httpx` SSE adapter **on purpose**. It needs three things behind
one stable, well-tested canonical event interface (`text_delta` / `tool_use` / `final`): token
streaming for the chat UI, native tool use, and Anthropic **prompt caching** of the large frozen
system prompt + tool list. The LangChain equivalent (`ChatAnthropic.astream()` + `bind_tools`) is
viable, but migrating the live dock would re-shape the persisted chat-history format and the caching
seam across three providers for marginal gain. Reviewed and intentionally kept (2026-06-06). If this
is revisited, the path is `bind_tools` + `astream`; do not add a *new* hand-rolled client beside it.

See `plans/langchain-adoption-scope.md` for the ROI/risk analysis and phased history.

## MCP — external integrations (adopted, MCP-first)

MCP is the integration layer for all external systems (Jira, ServiceNow, and eventually GitHub).
The principle: use a prebuilt or repo-owned MCP server rather than hand-rolling HTTP clients that
we must maintain as APIs change. See `INTEGRATION_ARCHITECTURE.md` for the full decision record.

| Capability | Use the native feature | Do NOT rebuild |
|------------|------------------------|----------------|
| Jira operations | `JiraIntegrationAdapter.create()` → `McpJiraAdapter` (MCP mode) or `RestJiraAdapter` (REST mode) | ❌ `JiraApiClient` instantiated directly outside `integration_adapters.py` |
| ServiceNow operations | `create_service_now_record_client()` → `McpServiceNowRecordClient` or `ServiceNowApiClient` | ❌ `ServiceNowApiClient` instantiated directly in trigger/orchestrator code |
| Adding a new external system | New `mcp_<system>_server.py` + both adapters + factory in `integration_adapters.py` | ❌ a standalone REST client class with no adapter seam |
| Switching integration mode | `INTEGRATION_MODE=mcp` env var | ❌ per-system flags or inline mode checks scattered across files |

**The guard:** `ensure_rest_mode_for_direct_client()` in each REST client constructor raises
`IntegrationModeError` if you attempt to instantiate `JiraApiClient` or `ServiceNowApiClient`
directly while `INTEGRATION_MODE=mcp`. If you see that error, the fix is always to go through
the adapter factory, never to suppress the guard.

**GitHub stays REST — intentionally.** The official GitHub MCP server requires Node.js, which
would be a new runtime dependency in the container image for one narrow read operation. Direct
`urllib` calls in `dod_validator_logic.py` are the explicit justified exception. See
`INTEGRATION_ARCHITECTURE.md §GitHub` for the full rationale. Do not add more hand-rolled GitHub
REST calls; if GitHub coverage expands, build the adapter first.
