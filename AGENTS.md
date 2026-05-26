# AGENTS.md — AI Transformation Vision

This file configures AI agents operating in this repository. It defines which MCP
servers are in use, how agents should behave when connected to each, and which skills
are active. All agents reading this file must follow the instructions in their
relevant section before performing any Jira operations.

---

## Repository Vision

This repository drives our AI-augmented development transformation. The goal is to
shift engineers from manual, repetitive work toward high-value orchestration and
design — with AI agents handling ticket evaluation, code generation, test writing,
and documentation as first-class automated steps in the delivery pipeline.

**Core principles for all agents operating in this repo:**

1. **Intent over implementation** — Agents interpret the business intent of a request
   and choose the best tool or approach, rather than mechanically executing steps.
2. **Minimal footprint** — Agents should read before writing. Prefer dry-run or
   preview modes when uncertain. Never post duplicate comments or overwrite human work.
3. **Explainability** — Every automated comment or action must identify itself as
   AI-generated and explain its reasoning in plain language a PM can understand.
4. **Fail loudly** — If a required input is missing or ambiguous, stop and ask rather
   than guessing. Silent failures are strictly forbidden.
5. **Respect human gates** — Automated evaluations are inputs to human decisions, not
   replacements. Agents must never autonomously close, transition, or delete issues.

---

## MCP Server Configurations

### Atlassian Rovo MCP (Cloud)

> Use this section when connected to the `atlassian-rovo-mcp` server.

When connected to `atlassian-rovo-mcp`:

- **MUST** use Jira project key = `[SET YOUR PROJECT KEY]`
- **MUST** use `cloudId = "https://yourcompany.atlassian.net"` — do **NOT** call
  `getAccessibleAtlassianResources` unless the `cloudId` is genuinely unknown
- **MUST** use `maxResults: 10` for **ALL** Jira JQL search operations to avoid
  rate limiting and oversized payloads
- When fetching issue details, always request the `remotelinks` expand parameter
  to support DoD link checks
- Do not cache issue state between agent turns — always re-fetch before evaluating

---

### mcp-atlassian (Cloud + Data Center)

> Use this section when connected to the `sooperset/mcp-atlassian` server.
> This is the primary MCP integration for this repository.

When connected to `mcp-atlassian`:

- **Tool prefix:** `jira_` for all Jira operations — e.g., `jira_get_issue`, `jira_search`
- **MUST** use `max_results: 10` for **ALL** `jira_search` operations
- Use `jira_get_issue` to fetch full issue details before any evaluation
- Use `jira_search` with JQL for multi-issue queries (backlog sweeps, child issue checks)
- Use `jira_add_comment` to post evaluation feedback — **never** edit or delete existing comments
- Supports both Jira Cloud and Jira Data Center — authentication is configured via
  environment variables (see `jira-agent/.env.example`)
- The `story_points` field may be `customfield_10016` or `customfield_10028` depending
  on the instance — check both before concluding the field is absent
- Jira Cloud descriptions are Atlassian Document Format (ADF) JSON — extract all
  `text` node content before evaluating description length or keyword presence

**Tool quick reference:**

| Tool | When to use |
|------|-------------|
| `jira_get_issue` | Fetch a single issue with all fields |
| `jira_search` | JQL-based search — always set `max_results: 10` |
| `jira_add_comment` | Post DoR/DoD evaluation results to a ticket |

---

## Active Skills

The following skills are available in this repository. When an agent receives a request
that matches a skill's keywords or description, it **must** read and follow the
corresponding `SKILL.md` before proceeding.

| Skill | File | Description |
|-------|------|-------------|
| **evaluate-jira-readiness** | [`jira-agent/skills/evaluate-jira-readiness/SKILL.md`](jira-agent/skills/evaluate-jira-readiness/SKILL.md) | Evaluate a Jira ticket against the Definition of Ready (DoR) before sprint planning |
| **evaluate-jira-done** | [`jira-agent/skills/evaluate-jira-done/SKILL.md`](jira-agent/skills/evaluate-jira-done/SKILL.md) | Evaluate a Jira ticket against the Definition of Done (DoD) at sprint closure or review |

### Skill activation keywords

**evaluate-jira-readiness** activates on:
`definition of ready`, `DoR`, `is this ready`, `ready for sprint`, `backlog refinement`,
`evaluate readiness`, `check ticket`, `sprint planning`, `story points missing`,
`acceptance criteria`

**evaluate-jira-done** activates on:
`definition of done`, `DoD`, `is this done`, `close the ticket`, `sprint review`,
`evaluate done`, `check completion`, `open subtasks`, `resolution not set`, `PR linked`

---

## General Agent Behaviour

### Comment hygiene

- Always prepend AI-generated Jira comments with `## 🤖` and a skill name header
- Include the evaluation date in ISO 8601 format (e.g., `2025-01-15`)
- Never post a second evaluation comment if one already exists from the same day —
  instead, inform the user and offer to post an updated comment

### Dry-run mode

If the user includes the phrase "don't post", "dry run", "preview", or "--dry-run"
in their request, display the comment in the conversation without calling
`jira_add_comment`.

### Scope limits

Agents operating in this repo **must not**:
- Transition issue status (do not call `jira_transition_issue` autonomously)
- Delete or resolve issues
- Modify fields other than adding comments
- Access projects outside the configured `JIRA_DEFAULT_PROJECT` without explicit user confirmation

---

## Related Documentation

- [`jira-agent/README.md`](jira-agent/README.md) — Full setup and CLI usage guide
- [`VISION.md`](VISION.md) — AI transformation vision and principles
- [`GOVERNANCE.md`](GOVERNANCE.md) — Governance and security policies for AI agents
- [`IMPLEMENTATION.md`](IMPLEMENTATION.md) — Phased rollout plan
- [sooperset/mcp-atlassian](https://github.com/sooperset/mcp-atlassian) — MCP server documentation
