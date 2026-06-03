# LG-Builder

**LG-Builder is an agentic software-delivery pipeline built on LangGraph.** It watches a System of
Record for new work, gates it through human-in-the-loop checkpoints (Definition of Ready), hands the
ready work to an AI coding agent that builds it, enforces human review before merge/promote, then
observes production and loops any detected defect back through the same pipeline — closing the loop.

The admin console (`/admin-console-ui`) is its dashboard and connector-configuration surface; the real
work is the LangGraph agents in `/workflow-poc`. The original three-stage SDLC flow (Intake →
AI-Augmented Build → Production) is the first template that runs on it, not the framework itself.

## Vision

We’re transforming how we build and maintain software by moving to an AI-augmented development process.

Instead of manually writing code, we’ll define clear intent and leverage specialized AI agents to generate code, tests, documentation, and architecture. Our developers will shift from being individual coders to orchestrators and reviewers — focusing on system design, complex problem solving, and quality oversight.

This approach will cover the full lifecycle:
- **Idea & R&D Intake** — turning business ideas and research concepts into working prototypes rapidly
- **New Development** — accelerating feature delivery through AI-assisted implementation
- **Production Issue Response** — automatically analyzing production problems, reproducing issues, and generating fixes

The end goal is faster delivery, higher code consistency, fewer production issues, and engineers spending their time on high-value work instead of repetitive tasks.

## Repository Structure

- [`/diagrams`](./diagrams/) - Architecture diagrams (Mermaid)
- [`/workflow-poc`](./workflow-poc/) - Workflow runner + admin console backend (LangGraph orchestration)
- [`VISION.md`](./VISION.md) - Full vision document
- [`GOVERNANCE.md`](./GOVERNANCE.md) - Governance and security policies
- [`IMPLEMENTATION.md`](./IMPLEMENTATION.md) - Phased rollout plan
- [`ROI.md`](./ROI.md) - Cost, benefits, and metrics
- [`AI-WORKFLOW.md`](./AI-WORKFLOW.md) - Framework research and comparison
- [`POC-SETUP.md`](./POC-SETUP.md) - Setup guide for proof of concept

## Getting Started

### Research Phase
See [`AI-WORKFLOW.md`](./AI-WORKFLOW.md) for detailed comparison of AI agent frameworks (CrewAI, LangChain, LlamaIndex, AutoGen).

### Running the stack
The working implementation lives in `/workflow-poc` (LangGraph workflow runner +
admin console backend) with a React admin console in `/admin-console-ui`. Bring up
the full stack — API, UI, and runner — with Docker:
```bash
docker compose up -d --build
# Admin console: http://localhost:3000   API: http://localhost:8000
```
Configure the AI provider/model and integrations from the admin console
(Settings → AI Runtime); see [`workflow-poc/README.md`](./workflow-poc/README.md) for service details.

This is a living document. All diagrams are built with Mermaid for easy collaboration and version control.
