# AI/Agentic Coding Pitfalls and Forge Terminal Mitigations

This document captures two things:

1. The recurring problems the broader industry keeps reporting for AI-assisted and agentic coding.
2. The specific problems I’ve run into while using Forge Terminal, plus the guardrails I added to reduce them.

The goal is simple: make AI coding more reliable, auditable, and harder to fool.

---

## What the wider web keeps warning about

Recent guidance from GitHub, Cisco, NVIDIA, and security-focused reviews keeps pointing at the same failure modes.

| Pitfall | What it looks like | Why it matters |
|---|---|---|
| Hallucinated code | Fake APIs, wrong parameters, plausible-looking but incorrect logic | Code can look right and still fail at runtime |
| Weak specs | Vague prompts that produce “close enough” implementations | The model solves the wrong problem |
| Overreliance | Trusting AI output without real review | Teams lose judgment and ship fragile changes |
| Poor verification | “It compiles” used as proof of correctness | Build success is not functional proof |
| Missing tests | AI-generated code merged with no meaningful test coverage | Edge cases and regressions slip through |
| Security gaps | Hardcoded secrets, unsafe defaults, missing validation, outdated dependencies | AI can introduce vulnerabilities very quickly |
| Context drift | Long sessions forget earlier constraints and decisions | Output becomes inconsistent with the repo |
| Large review burden | Giant AI-generated diffs overwhelm human reviewers | Real issues get buried in noise |
| Tool risk | Agents misuse tools or gain more authority than they should | A small prompt mistake can become an execution mistake |

### Representative sources

- GitHub: [Review AI-generated code](https://docs.github.com/en/copilot/tutorials/review-ai-generated-code)
- GitHub: [Spec-driven development with AI](https://github.blog/ai-and-ml/generative-ai/spec-driven-development-with-ai-get-started-with-a-new-open-source-toolkit/)
- Cisco: [Securing AI-generated code](https://blogs.cisco.com/ai/announcing-new-framework-securing-ai-generated-code)
- NVIDIA: [How code execution drives key risks in agentic AI systems](https://developer.nvidia.com/blog/how-code-execution-drives-key-risks-in-agentic-ai-systems/)
- OWASP ecosystem coverage: [Agentic AI Top 10 risk coverage](https://www.microsoft.com/en-us/security/blog/2026/03/30/addressing-the-owasp-top-10-risks-in-agentic-ai-with-microsoft-copilot-studio/)

---

## What I’ve personally struggled with in Forge Terminal

These are the patterns that showed up in my own sessions and prompted the Forge workflow guardrails.

| Problem I hit | What it looked like | Forge Terminal mitigation |
|---|---|---|
| Process anarchy | Jumping straight from context to code | `AGENTS.md` + `workflow-enforcer` force a phased workflow |
| Quality decay | “Works” but naming, structure, and comments are weak | `code-quality` enforces naming, comments, and structure standards |
| Test avoidance | Unit, integration, and E2E blur together | `testing-standards` separates the test layers |
| Process bleeding | One agent behaves like a separate, inconsistent project | Shared skills, branch discipline, and pre-commit gates keep work aligned |
| Token economy collapse | Long sessions lose the original plan | Plan/checkpoint artifacts preserve state across turns |
| Execution trust gaps | Commands appear successful but aren’t actually validated | Deterministic verification and explicit exit-code checks |
| Unsafe cleanup | Killing the wrong process breaks the whole session | PID-only process termination rules |
| Skill drift | Different sessions behave differently | Skills are scaffolded and loaded consistently |
| Wall-of-text overload | Too much context in one shot | Task decomposition and specialized sub-agents |
| Release theater | A tag is treated like a release | Local release workflow with direct verification |
| Silent review misses | Important feedback is ignored because the task “looks done” | Pre-delivery checklist blocks incomplete delivery |
| Hallucinated architecture | New designs ignore prior repo history | Session store search brings back earlier decisions |
| Cargo cult behavior | Different sessions invent different conventions | Stored repository memory makes conventions explicit |
| Blind handoff | Intermediate outputs vanish between phases | Session artifacts persist working material |
| Zombie processes | Servers stay alive after tests finish | Explicit lifecycle management for terminal sessions |
| Cross-platform breakage | A build works on one machine and fails on Windows | Adaptive build environments route to the right runtime |
| Scope creep | A simple task quietly becomes a refactor of the world | `sequential-tasks` forces one task at a time |
| Invisible failures | Lint/type issues hide behind green-looking output | Linting and type checking are active gates |
| Documentation debt | README and changelog fall behind code | `documentation` treats docs as part of delivery |
| Too many options | The model picks an architecture too early | `ask_user` checkpoints force explicit decisions |

---

## What Forge Terminal is doing differently

Forge Terminal is not trying to “make the model smarter.” It is trying to make the workflow harder to fool.

### 1. Specs before code
Instead of “write something and hope,” the workflow asks for planning, constraints, and checkpoints before implementation starts.

### 2. Human-in-the-loop by default
The system expects review, approval, and decision checkpoints whenever the task is ambiguous or long-running.

### 3. State is externalized
Important context is stored in plans, checkpoints, artifacts, session history, and repository memory so it does not disappear when context windows shrink.

### 4. Verification is explicit
Builds, tests, linting, and process checks are treated as proof, not as wishful thinking.

### 5. Tooling is constrained
The agent is supposed to use the right tool for the right job, not improvise through broad, unbounded action.

---

## Practical checklist for agentic coding

When I’m using an AI agent on a real task, I now want to see all of this:

- A written plan before code
- A named branch before changes
- Tests that match the change
- Explicit verification of the result
- A changelog entry when user-visible behavior changes
- A clear way to resume if the work pauses
- A clean handoff that another person can understand

If any of those are missing, the result is not trustworthy yet.

---

## Bottom line

AI/agentic coding is useful, but the common failure modes are predictable:

- the model invents details,
- the session drifts,
- tests get skipped,
- security gets weaker,
- and the human stops checking carefully.

Forge Terminal helps by turning those failure modes into workflow rules instead of hoping discipline will appear on its own.

