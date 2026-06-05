# LangChain / LangGraph Ecosystem — Decision Cheat Sheet

> **How to use this document:** The diagram (`.mermaid` file) gives the 30-second layout of the ecosystem. Each section below is tagged with a **`[NODE_ID]`** that matches a node in the diagram. When you're discussing a specific layer in a meeting, jump directly to that section for the detailed context you need.

---

## Quick Decision Matrix

| Scenario | Reach For |
|---|---|
| Simple prompt → response pipeline | **[LC]** LangChain |
| RAG (Retrieval-Augmented Generation) | **[LC]** LangChain |
| Multi-step agent with memory/loops | **[LG]** LangGraph |
| Agent that needs human approval steps | **[LG]** LangGraph |
| Debugging why an agent made a wrong decision | **[LS]** LangSmith |
| Evaluating output quality across test cases | **[LS]** LangSmith |
| Shipping a production agent (managed cloud) | **[LSD]** LangSmith Deployment |
| Shipping a small/prototype agent (self-hosted API) | **[LSV]** LangServe |
| Architect wants to see the graph visually | **[STU]** LangGraph Studio |
| Non-dev stakeholder needs to prototype a flow | **[LF]** LangFlow |
| Single one-shot call, zero orchestration needed | **[BFS]** Build from Scratch |
| Hard latency constraint, framework overhead unacceptable | **[BFS]** Build from Scratch |

---

## `[LC]` LangChain — The Foundation

**What it is:** The original framework (launched Oct 2022). A modular, composable toolkit for building LLM-powered applications. Think of it as the "LEGO bricks" layer — it provides standardized interfaces for prompts, models, memory, tools, and retrieval, so you're not re-inventing glue code every time.

**Core abstractions:**
- **Prompts** — Templates with dynamic data injection
- **Models** — Unified interface for 35+ LLM providers (OpenAI, Claude, Gemini, Bedrock, Ollama, etc.)
- **Memory** — Conversation history, contextual state across turns
- **Retrievers / Vector Stores** — The backbone of RAG pipelines (pull relevant docs, feed to LLM)
- **Tools** — Functions an agent can call (web search, DB queries, APIs)
- **LCEL (LangChain Expression Language)** — Declarative pipe-operator syntax for composing chains cleanly

**When to use LangChain (and *not* LangGraph):**
- The workflow is linear: input → process → output
- You're building a RAG chatbot, document summarizer, or simple Q&A app
- You need to prototype quickly and connect to an LLM with minimal setup
- The "agent" has a fixed decision structure (no dynamic loops)

**When LangChain starts to feel limiting:**
- Your workflow needs to loop back on itself (e.g., retry if confidence is low)
- You have conditional branches based on intermediate results
- You need to pause the workflow and wait for human input mid-execution
- Multiple agents need to collaborate and hand off state

> **→ That's the signal to graduate to `[LG]` LangGraph.**

**Licensing:** Open source (MIT). Free to use.

---

## `[LG]` LangGraph — The Orchestrator

**What it is:** A low-level orchestration framework (launched Jan 2024, v1.0 alpha Sept 2025) that models agent workflows as explicit **state machines / directed graphs**. Nodes = functions or LLM calls. Edges = transitions (deterministic or LLM-chosen). State = a schema passed and mutated between nodes.

**Mental model:** If LangChain is a chain of dominoes, LangGraph is a flowchart with loops, decision diamonds, and pause points. It gives you full control over how an agent thinks.

**Core concepts:**
- **State** — A typed schema (Python `TypedDict` or Pydantic model) that flows through the graph and accumulates data
- **Nodes** — Individual units of work (LLM call, tool call, custom function, sub-graph)
- **Edges** — Wiring between nodes; can be deterministic (`always go to B after A`) or conditional (`route to B or C based on state`)
- **Checkpointers** — Persistence layer; lets the graph pause, survive restarts, and resume
- **Human-in-the-Loop** — Built-in interrupt mechanism to pause the graph and await external input (approvals, corrections)
- **Sub-graphs** — Graphs nested inside graphs for modular agent design
- **Multi-agent** — Multiple specialized graphs collaborating, handing off state via a supervisor

**When LangGraph is the right call:**
- The agent needs to reason iteratively (loop until a condition is met)
- Workflow has conditional branches that change based on accumulated state
- Long-running tasks that may need to pause, resume, or survive failures
- Human approval steps are required mid-workflow
- Multiple agents need to coordinate (supervisor → specialist pattern)
- You need precise observability of every decision step

**LangGraph does NOT require LangChain** — it's standalone. But LangChain components (models, tools, memory) integrate seamlessly and are commonly used together.

**Real-world production users:** Uber (dev-QA bot), LinkedIn (AI Hiring Agent), JP Morgan, Klarna, Elastic (threat-intel ingest)

**Licensing:** Open source (MIT). Free to use.

---

## `[LS]` LangSmith — The Observer

**What it is:** A developer platform for debugging, testing, evaluating, and monitoring LLM applications. Framework-agnostic (works with or without LangChain/LangGraph, but deeply integrated with both). Think of it as your LLMOps observability layer — equivalent to what Datadog is for microservices.

**Core capabilities:**
- **Tracing** — Full step-by-step trace of every node execution, tool call, prompt, and LLM response. Captures latency, token usage, and cost per step.
- **Evaluation** — Define test datasets and run evaluations to score output quality. Supports human feedback and LLM-as-judge.
- **Prompt Hub** — Version-controlled prompt management; pull prompts into code, iterate without redeploys.
- **Datasets & Regression Testing** — Build golden datasets; run regression tests when you change prompts or models.
- **Production Monitoring** — Live dashboards, alerting, and anomaly detection in deployed agents.

**When to use LangSmith:**
- Any time you're building something that will go to production
- When you can't explain *why* an agent made a wrong decision
- When you need to compare two versions of a prompt or model
- When a stakeholder asks "how do we know the AI is doing the right thing?"
- When you need to track cost per run for budget planning

**Gotcha:** LangSmith is a **paid SaaS product** (with a generous free tier). It's separate from the open-source LangGraph/LangChain. The Developer plan is free for limited usage; Plus/Enterprise plans add managed deployment.

---

## `[LSD]` LangSmith Deployment — The Production Platform

**What it is:** The managed deployment infrastructure for LangGraph agents (formerly called *LangGraph Platform*, renamed Oct 2025). Takes a LangGraph application and runs it at scale with production-grade infrastructure.

**Core capabilities:**
- **One-click deploy** from GitHub
- **Autoscaling** — Horizontally scales task queues as load increases
- **Built-in persistence** — Checkpointing and state storage included
- **Integrated observability** — LangSmith tracing baked in
- **LangGraph Studio integration** — Visual debugging against live deployments

**Deployment options:**
| Option | Description | Best For |
|---|---|---|
| **Cloud (SaaS)** | Fully managed, hosted by LangChain | Fastest start; Plus/Enterprise plans |
| **Hybrid** | SaaS control plane + self-hosted data plane | Sensitive data with managed ops |
| **Fully Self-Hosted** | Entire stack in your VPC | Maximum data control; Thrivent-style regulated environments |

**When to use this vs. LangServe:**
- Use **LangSmith Deployment** when you need autoscaling, managed infra, CI/CD, and production SLAs
- Use **LangServe** when you're in prototype mode, have a small deployment, or want full DIY infrastructure control

---

## `[LSV]` LangServe — The Lightweight Wrapper

**What it is:** An open-source tool that wraps a LangGraph agent (or LangChain chain) in a **FastAPI server** with a few lines of code. Generates REST endpoints for invoke, stream, and batch, plus a built-in playground UI for testing.

**When to reach for LangServe:**
- Prototyping and you need a shareable API endpoint fast
- Small deployment where you manage your own infrastructure
- Team wants full control over the server (no managed platform)
- Internal tooling with predictable, low load

**When to graduate away from LangServe:**
- You need autoscaling
- You need persistent state across requests
- You're running in a production environment with reliability SLAs

> LangChain now recommends `[LSD]` LangSmith Deployment over LangServe for production at scale.

**Licensing:** Open source. Free.

---

## `[STU]` LangGraph Studio — The Visual Debugger

**What it is:** A purpose-built IDE and visual debugger for LangGraph agents (launched Aug 2024). The first developer tool specifically designed for agent development — not just a generic code editor.

**Core capabilities:**
- **Graph visualization** — See the entire state machine rendered as an interactive diagram
- **Step-through execution** — Walk through each node/edge transition with state visible at every step
- **Live editing** — Modify state mid-execution and re-run from any checkpoint
- **Interrupt inspection** — Review human-in-the-loop pause points visually
- **Connect to deployed agents** — Debug against LangSmith Deployment, not just local

**When to use LangGraph Studio:**
- Before any code review or architecture review meeting — generate the graph view for the room
- When a bug is hard to trace in logs but obvious when you see the graph
- Onboarding a new developer or architect to understand a complex agent
- Validating that the graph structure matches the intended design
- Catching missing edges or unintended loops early

**Licensing:** Free with LangSmith account. Desktop app (macOS/Windows).

---

## `[LF]` LangFlow — The Visual Builder

**What it is:** A **drag-and-drop, no-code/low-code visual builder** for LangChain and LangGraph flows (acquired by DataStax, now open source). Lets non-developers prototype AI workflows by connecting components visually, then export them to Python code.

**When to use LangFlow:**
- Rapid prototyping when you want to test a flow concept before writing code
- Collaboration with non-developers (product owners, BAs, architects) who need to participate in design
- Workshops or demos where you need to show a flow concept in real-time
- Initial discovery of what components you need before a proper implementation

**Important limitation:** LangFlow is a prototyping and design tool, not a production runtime. Export its output to code and move to `[LG]` + `[LSD]` for anything production-bound.

**Licensing:** Open source (MIT). Self-hostable or cloud-hosted.

---

## `[BFS]` Build from Scratch — When to Skip the Ecosystem

**What it is:** Direct LLM API calls (e.g., raw Anthropic, OpenAI, or Bedrock calls) with custom orchestration logic — no LangChain, no LangGraph.

**When scratch is the right answer:**
- The task is a **single one-shot prompt** with no state or chaining needed
- You have **extreme latency requirements** and can't afford framework overhead
- Your team has **proprietary infrastructure constraints** that don't fit the framework model
- The use case is trivial enough that adding a framework creates more complexity than it solves
- You need to call an LLM from an existing application and don't want a new dependency

**When scratch becomes a trap:**
- You find yourself reinventing state management → time for `[LG]`
- You're writing custom retry/routing logic → time for `[LC]` or `[LG]`
- You can't explain why the model gave a bad answer → time for `[LS]`
- The "simple" use case grew → framework adoption is cheaper than maintaining custom orchestration

**Rule of thumb:** Start from scratch only if you're confident the use case won't grow. If there's any chance of complexity, start with `[LC]` — the migration cost from scratch to LangChain is far higher than starting there.

---

## Ecosystem Relationships at a Glance

```
LangChain  ──grows into──►  LangGraph  ──observed by──►  LangSmith
                                │                              │
                                ├──light deploy──►  LangServe  │
                                │                              │
                                └──full deploy──►  LangSmith Deployment ◄─┘
                                │
                                └──visualized in──►  LangGraph Studio

LangChain  ──visual proto──►  LangFlow  ──export code──►  LangGraph

Build from Scratch  ─(upgrade)─►  LangChain / LangGraph (when complexity grows)
```

---

## Competitor Landscape (for context)

These are alternatives your architect may ask about:

| Tool | Closest Equivalent | Key Differentiator |
|---|---|---|
| **Microsoft Semantic Kernel** | LangChain | .NET/C# first; enterprise Microsoft stack |
| **AutoGen** | LangGraph (multi-agent) | Microsoft research; conversation-centric agents |
| **CrewAI** | LangGraph (multi-agent) | Higher-level abstraction; role-based crews |
| **LlamaIndex** | LangChain (RAG focus) | Superior RAG primitives; knowledge graph support |
| **LangFuse** | LangSmith | Open-source, self-hostable observability |
| **Flowise** | LangFlow | Alternative visual builder; similar positioning |

**LangGraph's competitive moat:** Deeper observability (LangSmith), more granular runtime control, and explicit state management that competitors' loop-based frameworks lack.

---

*Last updated: June 2025 | Based on LangGraph v0.4+, LangChain v1.0 alpha, LangSmith Deployment GA*
