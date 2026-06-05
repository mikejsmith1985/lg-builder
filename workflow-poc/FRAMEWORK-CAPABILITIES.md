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
| Tool-calling agent loop | prebuilt `create_react_agent` | ❌ a bespoke ReAct loop (see candidate drift below) |
| Streaming | LangGraph native streaming | ❌ custom stream plumbing |
| Cross-thread memory | the built-in store | ❌ a side store for the same purpose |

**Serialization note:** the checkpointer uses a `JsonPlusSerializer` with a Pydantic-type allowlist
(`checkpointer_factory.py`). New persisted state types must be added to that allowlist — that is a
configuration of the framework's seam, not a reason to write custom serialization.

## LangChain — available if/when adopted (NOT yet a dependency)

LangChain is **not currently installed**. It is recorded here so that if/when it is adopted, these
capabilities are reached for instead of being hand-rolled. Adoption is a deliberate, separately
planned decision (see `plans/langchain-adoption-scope.md`) — do not add it ad hoc.

| Capability | LangChain feature |
|------------|-------------------|
| Multi-provider LLM calls | `init_chat_model` / `ChatAnthropic` / `ChatOpenAI` |
| Schema-enforced model output | `.with_structured_output(PydanticModel)` |
| Tool definitions & binding | `@tool` decorator |
| Prompt templating | `ChatPromptTemplate` |
| Retrieval / RAG | retrievers + vector stores (net-new capability) |

## Candidate drift in this repo today (visible, not hidden)

These are hand-rolled today and are the kind of thing the framework-first gate exists to scrutinize.
They are flagged for awareness; replacing them is the subject of the LangChain adoption analysis,
not an automatic action:

- **Three raw-HTTP LLM clients** — `llm_text_client.py` (`urllib`), `llm_validation_client.py`
  (raw HTTP + manual JSON / markdown-fence parsing), `streaming_llm_client.py` (raw `httpx` SSE +
  hand-assembled tool-use). Candidate for `init_chat_model` + `.with_structured_output()`.
- **Hand-rolled tool-calling loop** — `configurator_agent.py` (the `respond` ReAct loop) +
  `configurator_tools.py` (manual tool-schema dicts). Candidate for `@tool` / `create_react_agent`.

See `plans/langchain-adoption-scope.md` for the ROI/risk analysis and phased recommendation.
