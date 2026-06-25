## Research Documents

| Description                     | Link                                                      |
|---------------------------------|-----------------------------------------------------------|
| Research Paper with comparisons | https://www.zenml.io/blog/langgraph-alternatives          |
| LangGraph                       | https://www.langchain.com/langgraph                       |
| LangChain                       | https://www.langchain.com                                 |
| llamaindex                      | https://www.llamaindex.ai/                                |
| microsoft autogen               | https://www.microsoft.com/en-us/research/project/autogen/ |

---

## Framework Comparison Matrix

| Criteria | LangGraph | LangChain | LlamaIndex | Microsoft AutoGen |
|----------|-----------|-----------|------------|-------------------|
| **License** | MIT (Open Source) | MIT (Open Source) | MIT (Open Source) | Apache 2.0 (Open Source) |
| **Primary Focus** | Stateful multi-agent graphs | General LLM apps | RAG & data retrieval | Autonomous agent systems |
| **Learning Curve** | ⭐⭐⭐ Moderate | ⭐⭐⭐ Moderate | ⭐⭐ Easy-Moderate | ⭐⭐⭐⭐ Advanced |
| **Community Size** | Growing fast | Largest | Large | Growing |
| **Documentation** | Good | Extensive | Good | Good |
| **Setup Complexity** | Moderate | Moderate | Simple | Complex |
| **Agent Orchestration** | ⭐⭐⭐⭐⭐ Excellent | ⭐⭐⭐ Good | ⭐⭐ Limited | ⭐⭐⭐⭐⭐ Excellent |
| **State Management** | ⭐⭐⭐⭐⭐ Explicit, checkpointed | ⭐⭐⭐ Good | ⭐⭐ Limited | ⭐⭐⭐ Good |
| **Human-in-the-Loop** | ⭐⭐⭐⭐⭐ Native interrupt/resume | ⭐⭐⭐ Via custom code | ⭐⭐ Limited | ⭐⭐⭐ Good |
| **RAG Capabilities** | Via LangChain | ⭐⭐⭐ Good | ⭐⭐⭐⭐⭐ Excellent | ⭐⭐⭐ Good |
| **Integrations** | ⭐⭐⭐⭐⭐ Inherits LangChain | ⭐⭐⭐⭐⭐ Extensive | ⭐⭐⭐⭐ Many | ⭐⭐⭐ Moderate |
| **Best For Our Vision** | ⭐⭐⭐⭐⭐ Perfect fit | ⭐⭐⭐⭐ Complementary | ⭐⭐⭐ Support tool | ⭐⭐⭐⭐ Advanced use |

## Key Strengths by Framework

### LangGraph
- **Explicit, checkpointed state machine** — the workflow is a `StateGraph` whose every transition is persisted, so a restart resumes the same checkpoint instead of starting over
- **Native Human-in-the-Loop** — first-class `interrupt`/`resume` for pause-for-human-input gates (Definition of Ready clarification, PR review approval)
- **Deterministic control flow** — explicit nodes and edges instead of an opaque agent loop, which is essential for an auditable SDLC pipeline
- Inherits the full LangChain integration and tool ecosystem
- **Best match for our transformation vision**

### LangChain
- Most mature ecosystem with 500+ integrations
- Flexible chains for complex workflows
- Strong memory and state management
- Great for custom integrations (GitHub, Jira, monitoring) and the unified LLM client layer
- Industry standard with proven production use

### LlamaIndex
- Specialized for document understanding and retrieval
- Advanced indexing strategies
- Excellent for knowledge base applications
- Perfect for retrieving context from docs/codebases
- Complements agent frameworks well

### Microsoft AutoGen
- Most sophisticated conversation patterns
- Multi-agent debates and collaboration
- Built-in code execution environment
- Strong research backing
- Best for cutting-edge autonomous systems

## Recommended Architecture

```
┌─────────────────────────────────────────────────┐
│         Orchestration Layer (LangGraph)         │
│  ┌──────────┐  ┌──────────┐  ┌──────────┐       │
│  │  Intake  │  │ Validate │  │   HITL   │       │
│  │   Node   │→ │   Node   │→ │  Pause   │       │
│  └──────────┘  └──────────┘  └──────────┘       │
└─────────────────────────────────────────────────┘
                     ↓
┌─────────────────────────────────────────────────┐
│       Integration Layer (LangChain)             │
│  ┌──────────┐  ┌──────────┐  ┌──────────┐       │
│  │  GitHub  │  │   Jira   │  │Monitoring│       │
│  └──────────┘  └──────────┘  └──────────┘       │
└─────────────────────────────────────────────────┘
                     ↓
┌─────────────────────────────────────────────────┐
│      Knowledge Layer (LlamaIndex)               │
│  ┌──────────┐  ┌──────────┐  ┌──────────┐       │
│  │   Docs   │  │ Codebase │  │ History  │       │
│  └──────────┘  └──────────┘  └──────────┘       │
└─────────────────────────────────────────────────┘
```

## Framework Decision

**LangGraph is the orchestration framework.** The workflow runner (`workflow-poc/langgraph_orchestrator.py`)
is a LangGraph `StateGraph` driving deterministic agent services: intake → Definition-of-Ready
validation → (ready path → Jira/ServiceNow writeback) or (not-ready path → gap analysis → HITL pause).

Why LangGraph over a higher-level, loop-based agent framework:
1. **Explicit state and checkpointing** — every transition is persisted; a restart resumes the same checkpoint
2. **Native interrupt/resume** — the Human-in-the-Loop gates map directly onto LangGraph's primitives
3. **Auditable, deterministic control flow** — required for a governed SDLC pipeline, not an opaque agent loop
4. **No lock-in beyond LangChain** — it inherits the LangChain integration and LLM-client ecosystem we already use

## Next Steps

1. Extend the LangGraph workflow with the production-issue-response path
2. Validate the end-to-end pipeline with the pilot team
3. Add LlamaIndex for codebase/context retrieval as the knowledge layer matures
4. Consider AutoGen for advanced Phase 3+ autonomous capabilities
