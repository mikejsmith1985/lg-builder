# LangChain Adoption Scope — Analysis & Phased Recommendation

> **Status (updated 2026-06-06): Tier 1 EXECUTED.** Validation, free-text, and planning now go
> through LangChain via the unified `chat_model_factory.build_chat_model()`
> (`.with_structured_output()` for `ValidationResult` and `ImplementationPlan`; `.invoke()` for text).
> The three raw-HTTP non-streaming clients + markdown-fence/json parsing are removed. The **streaming
> assistant dock** (`streaming_llm_client.py` + the configurator tool loop, the Tier-2 item) is
> **kept as a deliberate, documented exception** — see `workflow-poc/FRAMEWORK-CAPABILITIES.md`
> (streaming + native tools + prompt caching behind a tested canonical interface; migrating it would
> re-shape the persisted chat history + caching across 3 providers for marginal gain). Tier 3
> (prompt templating) remains low-value/deferred.
>
> Original analysis below (captured 2026-06-05) is retained for context.

## Why this exists

The workflow POC already uses **LangGraph** for orchestration (and recently moved off hand-rolled
checkpointers onto LangGraph's native ones — PRs #98–#104). The same "use the framework" principle
applies one layer up, at the **LLM boundary**, where the project still hand-rolls a lot:
three raw-HTTP LLM clients and a hand-written tool-calling loop. This document scopes where
adopting **LangChain** (the broader library: `langchain-core`, `langchain-anthropic`,
`langchain-openai`) would replace fragile custom code or add capability.

LangChain is **not currently a dependency.** Adoption adds a dependency + an abstraction layer, so
it is a deliberate decision — hence this scoping doc rather than an ad-hoc change.

## ROI / risk matrix (grounded in real files)

| Area | Hand-rolled today | LangChain native | Value / Risk | Tier |
|------|-------------------|------------------|--------------|------|
| Multi-provider LLM calls | `llm_text_client.py`, `llm_validation_client.py`, `streaming_llm_client.py` — 3 raw-HTTP clients, per-provider duplication (Anthropic/OpenAI/Gemini) | `init_chat_model` / `ChatAnthropic` | High value / Med risk (must re-verify all 3 providers + current Claude model & caching support) | **1** |
| Structured output | manual `json.loads` + `_strip_json_code_fences` + `JSONDecodeError` handling in `llm_validation_client.py` | `.with_structured_output(PydanticModel)` (schema-enforced, auto-retry) | High value (correctness) / Low risk | **1** |
| Tool-calling loop | hand-rolled ReAct loop in `configurator_agent.py` + manual tool dicts in `configurator_tools.py` | `@tool` / LangGraph `create_react_agent` | Medium value / Med-High risk (touches the working SSE token-streaming UX) | **2** |
| Prompt construction | f-strings / `.format` (`build_system_prompt`, `gap_logic.py`) | `ChatPromptTemplate` | Low value / Low risk | **3** |
| RAG / retrieval | none present | retrievers + vector stores | Net-new capability, not a replacement | separate |

## Phased recommendation

Each tier is its own branch/PR, TDD, and **runtime-verified per provider** (this project's standard
is real end-to-end verification, not just green tests).

- **Tier 1 — strongest case.** Unify LLM calls behind a single LangChain chat-model interface AND
  adopt `.with_structured_output()` for Definition-of-Ready validation. This removes the most
  fragile hand-rolled code (markdown-fence stripping, manual JSON parse) and the per-provider
  triplication.
  **Gate before starting:** confirm `langchain-anthropic` supports the current Claude models and the
  prompt caching the streaming client relies on (check via the `claude-api` skill / current package
  versions).
- **Tier 2 — after Tier 1 proves out.** Migrate the configurator tool loop. Higher risk because the
  token-by-token SSE streaming UX is custom and currently works; only proceed once Tier 1 confirms
  the LangChain streaming path preserves that experience.
- **Tier 3 — optional polish.** `ChatPromptTemplate`. Low ROI; do opportunistically.
- **RAG — separate.** Genuine new capability (e.g. semantic ticket search, few-shot example
  selection). Plan independently when a concrete retrieval use-case exists.

## Honest caveat

The slam-dunk is the Tier 1 structured-output piece — a correctness fix that deletes fragile parsing.
The rest is a judgment call weighed against the cost of a new dependency and abstraction layer. This
is not a mandate to adopt LangChain wholesale.

## Cross-reference

`workflow-poc/FRAMEWORK-CAPABILITIES.md` lists these same hand-rolled spots as "candidate drift" so
the `framework-first` skill surfaces them when related work is touched.
