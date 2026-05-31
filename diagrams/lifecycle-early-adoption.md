---
viewer:
  paths:
    happy:
      label: "Happy Path"
      nodes: [B1, SNJ, J, V, H1, B, Dev, AO, H3, M, P, H4]
      edges:
        - [B1, SNJ]
        - [SNJ, J]
        - [J, V]
        - [V, H1]
        - [H1, B]
        - [B, Dev]
        - [Dev, AO]
        - [AO, H3]
        - [H3, M]
        - [M, P]
        - [P, H4]
    hitl:
      label: "HITL Path"
      nodes: [J, V, R, PO, H1, B, Dev, AIA, AO, H3, M, P, H4]
      edges:
        - [J, V]
        - [V, R]
        - [R, PO]
        - [PO, R]
        - [R, H1]
        - [H1, B]
        - [B, Dev]
        - [Dev, AIA]
        - [AIA, Dev]
        - [Dev, AO]
        - [AO, H3]
        - [H3, Dev]
        - [H3, M]
        - [M, P]
        - [P, H4]
    rejected:
      label: "Rejected Path"
      nodes: [J, V, R, PO, X]
      edges:
        - [J, V]
        - [V, R]
        - [R, PO]
        - [PO, R]
        - [R, X]
  domains:
    business:
      label: "Business Domain"
      nodes: [B1, SNJ, PO, PA]
    dev:
      label: "Development Domain"
      nodes: [D1, Dev, AIA, AO, H3, M]
    convergence:
      label: "Convergence Zone"
      nodes: [J, V, R, H1, B, P, M1, H4]
---
# AI-Augmented SDLC: Early Adoption

The starting posture for our AI-augmented SDLC rollout. AI does the heavy lifting in intake and observability, but **developers remain the primary implementers** in the Build phase, collaborating with AI coding tools rather than handing off to autonomous agents. This is Phase 1 of a phased rollout toward the long-term [vision](./lifecycle-overview.md); each phase retires gates as confidence in AI-generated work grows.

```mermaid
flowchart LR
    %% 1 - INTAKE
    subgraph Intake["1 · Intake"]
        direction TB

        B1[Business User / PO<br/>via ServiceNow]
        D1[Developer / PO<br/>direct in Jira]

        SNJ[AI ServiceNow→Jira<br/>Bridge Agent]
        J[(Jira Ticket)]

        B1 --> SNJ --> J
        D1 --> J

        V[AI 'Ready to Code'<br/>Validator]
        R[AI Requirements<br/>Refinement Agent]
        PO{{Requestor /<br/>Product Owner}}
        X([Auto-Rejected])
        H1{{Human: Triage<br/>& Prioritize}}

        J --> V
        V -->|Ready| H1
        V -->|Not Ready| R
        R <-->|via Microsoft Teams| PO
        R -->|Self-declares ready| H1
        R -->|No response after escalation| X
    end

    B[(Prioritized Backlog)]

    %% 2 - BUILD
    subgraph Build["2 · AI-Augmented Build"]
        direction TB
        Dev{{Human: Developer}}
        AIA[AI Coding Assistant]
        AO[Code · Tests · Docs]
        H3{{Human: PR Review}}
        Dev <-->|AI-assisted coding| AIA
        Dev --> AO --> H3
    end

    M[Merge & Deploy]

    %% 3 - PRODUCTION
    subgraph Prod["3 · Production"]
        direction TB
        P[Live System]
        M1[Production Monitoring]
        PA[Product Analytics]
        H4{{Human: Verify in Production}}
        P --> H4
        P --> M1
        P --> PA
    end

    H1 --> B --> Dev
    H3 -->|Approve| M --> P
    H3 -->|Reject with comments| Dev

    %% Feedback loops
    M1 -.->|auto-creates Jira ticket| J
    PA -.->|Usage signals| B1

    classDef ai fill:#dbeafe,stroke:#1e40af,color:#1e3a8a;
    classDef human fill:#fef3c7,stroke:#b45309,color:#7c2d12;
    classDef intake fill:#ede9fe,stroke:#6d28d9,color:#4c1d95;
    classDef terminal fill:#fee2e2,stroke:#b91c1c,color:#7f1d1d;
    classDef store fill:#dcfce7,stroke:#15803d,color:#14532d;
    class SNJ,V,R,AIA ai;
    class H1,H3,H4,PO,Dev human;
    class B1,D1,M1,PA intake;
    class X terminal;
    class J,B store;
```

## Legend

- **Purple nodes** — Submission channels (where work enters the system)
- **Blue nodes** — AI agents producing or analyzing artifacts
- **Yellow hexagons** — Human checkpoints (approval, review, verification)
- **Green cylinders** — Canonical work-item stores (Jira ticket, backlog)
- **Red rounded** — Terminal rejection state
- **Solid arrows** — Forward flow of work
- **Dotted arrows** — Feedback from production back into intake

## Stages

1. **Intake** — Same as the long-term vision. Work enters via one of three channels: business users / POs submitting through ServiceNow (auto-bridged to Jira by an AI agent), developers / POs creating Jira tickets directly, or production monitoring auto-creating defect tickets. Every Jira ticket is checked by an AI "Ready to Code" Validator. Tickets that pass move to human triage; tickets that fail are handed to an AI Requirements Refinement Agent that works with the requestor or PO over Microsoft Teams to fill the gaps. Tickets unanswered after escalation are auto-rejected. See [intake-detail.md](./intake-detail.md).
2. **AI-Augmented Build** — Developers pull prioritized tickets from the backlog and collaborate with an AI Coding Assistant (e.g., Claude Code, Copilot, Cursor) to implement the change. The developer is the primary author — directing the AI, reviewing its suggestions, integrating its output, and submitting the PR. A different human (peer or lead) reviews the PR. Approved PRs merge and deploy; rejected PRs go back to the developer with reviewer comments, and the developer decides next steps — typically fix-and-resubmit, or escalate to the AI Refinement Agent in intake if the rejection comment indicates unclear requirements.
3. **Production** — Same as the long-term vision. Production Monitoring auto-creates Jira tickets for new defects; Product Analytics feeds usage signals back to the business/PO channel. Deploys are verified by a human in production.

## Phased Rollout Roadmap

This diagram depicts **Phase 1**. Each subsequent phase relaxes or retires specific Build-phase mechanics as confidence in AI-generated work grows.

| Phase | Build Pickup | Build Implementer | PR Rejection Routing |
|---|---|---|---|
| **1 — Early Adoption** (this diagram) | Developer pulls ticket from backlog | Developer + AI Coding Assistant (dev is primary author) | Human-decided (back to developer; dev escalates to refinement if needed) |
| **2 — Intermediate** | Developer pulls ticket from backlog | AI Planning Agent proposes plan → `Human: Approve Plan` gate → AI Implementation Agents build it | Human-decided |
| **3 — Maturing** | AI auto-picks ticket from backlog | AI Implementation Agents | Human-decided |
| **4 — Vision** ([lifecycle-overview.md](./lifecycle-overview.md)) | AI auto-picks ticket from backlog | AI Implementation Agents | Comment-inference routes automatically (back to implementation agents or refinement agent based on rejection comment) |

### Notes on phasing

- **Why developer-as-primary in Phase 1**: AI coding tools are mature, but autonomous AI agents that own tickets end-to-end aren't yet a no-regrets default for most teams. Putting the developer in the seat lets the team build muscle memory with AI tools while preserving full human judgment over what gets committed.
- **What triggers Phase 2**: When developers consistently report that the AI's output is high-quality enough that reviewing a plan + a PR is enough oversight — they no longer feel the need to author code character-by-character.
- **What triggers Phase 3**: When the AI Planning Agent's approved plans rarely diverge from what humans would have planned, and AI Implementation Agents' PRs rarely require substantive code changes during review.
- **What triggers Phase 4**: When PR rejection comments can be reliably classified by intent (code issue vs requirements issue) — this is a separate engineering effort (likely a classifier or LLM-based comment router) that needs its own validation before it replaces human routing decisions.
- **Intake and Production gates**: `Human: Triage & Prioritize` and `Human: Verify in Production` are not phased on this roadmap. They'll relax independently based on org-specific governance, risk tolerance, and AI tooling advancements — see the vision diagram's note on human checkpoints.
