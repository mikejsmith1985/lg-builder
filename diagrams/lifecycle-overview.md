---
viewer:
  paths:
    happy:
      label: "Happy Path"
      nodes: [B1, SNJ, J, V, H1, B, A, AO, H3, M, P, H4]
      edges:
        - [B1, SNJ]
        - [SNJ, J]
        - [J, V]
        - [V, H1]
        - [H1, B]
        - [B, A]
        - [A, AO]
        - [AO, H3]
        - [H3, M]
        - [M, P]
        - [P, H4]
    hitl:
      label: "HITL Path"
      nodes: [J, V, R, PO, H1, B, A, AO, H3, M, P, H4]
      edges:
        - [J, V]
        - [V, R]
        - [R, PO]
        - [PO, R]
        - [R, H1]
        - [H1, B]
        - [B, A]
        - [A, AO]
        - [AO, H3]
        - [H3, A]
        - [H3, R]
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
      nodes: [D1, A, AO, H3, M]
    convergence:
      label: "Convergence Zone"
      nodes: [J, V, R, H1, B, P, M1, H4]
---
# AI-Augmented SDLC: Vision Overview

How work flows through our AI-augmented software development lifecycle — from any source of new work, through AI intake processing, an AI-driven build pipeline, into production, and back.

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
        A[AI Implementation Agents]
        AO[Code · Tests · Docs]
        DOD{Definition of Done Gate}
        H3{{Human: PR Review}}
        A --> AO --> H3
        H3 -->|Approve| DOD
    end

    M[Merge & Deploy]

    %% 3 - PRODUCTION
    subgraph Prod["3 · Production"]
        direction TB
        P[Live System]
        M1[Production Monitoring]
        PA[Product Analytics]
        H4{{Human: Verify in Production}}
        CTL[Close-loop Trigger<br/>Jira Done → SNow Closed]
        P --> H4
        P --> M1
        P --> PA
        H4 --> CTL
    end

    H1 --> B --> A
    DOD -->|PR merged| M --> P
    DOD -->|DoD not met| H3
    H3 -->|Reject: code issue| A
    H3 -->|Reject: requirements unclear| R

    %% Feedback loops
    M1 -.->|auto-creates Jira ticket| J
    PA -.->|Usage signals| B1
    CTL -.->|closes originating ticket| B1

    classDef ai fill:#dbeafe,stroke:#1e40af,color:#1e3a8a;
    classDef human fill:#fef3c7,stroke:#b45309,color:#7c2d12;
    classDef intake fill:#ede9fe,stroke:#6d28d9,color:#4c1d95;
    classDef terminal fill:#fee2e2,stroke:#b91c1c,color:#7f1d1d;
    classDef store fill:#dcfce7,stroke:#15803d,color:#14532d;
    classDef gate fill:#fde68a,stroke:#d97706,color:#78350f;
    classDef trigger fill:#e0e7ff,stroke:#4338ca,color:#312e81;
    class SNJ,V,R,A ai;
    class H1,H3,H4,PO human;
    class B1,D1,M1,PA intake;
    class X terminal;
    class J,B store;
    class DOD gate;
    class CTL trigger;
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

1. **Intake** — Work enters via one of three channels: business users / product owners submitting through ServiceNow (auto-bridged to Jira by an AI agent), developers / POs creating Jira tickets directly, or production monitoring auto-creating defect tickets. Every Jira ticket — regardless of source — is checked by an AI "Ready to Code" Validator against our Definition of Ready. Tickets that pass move to human triage; tickets that fail are handed to an AI Requirements Refinement Agent that works with the requestor or PO over Microsoft Teams to fill the gaps. Tickets unanswered after escalation are auto-rejected. See [intake-detail.md](./intake-detail.md) for the refinement / escalation flow.
2. **AI-Augmented Build** — Prioritized tickets are picked up automatically by AI implementation agents that produce code, tests, and documentation together. The resulting PR is reviewed by a human; an approved PR passes through the **Definition of Done (DoD) gate** which verifies a merged GitHub PR is linked before allowing the close-the-loop step to fire. PRs that fail DoD are held open with the reason posted as a Jira comment. A rejected PR requires a comment and is routed based on it — implementation/code issues loop back to the implementation agents, while comments indicating unclear requirements loop back to the AI Refinement Agent in intake with the reviewer's explanation.
3. **Production** — Live behavior is verified after deploy. Production telemetry feeds back into intake — defects re-enter through monitoring, usage signals surface new enhancement opportunities through business/PO channels. The **Close-loop Trigger** runs each background cycle: when a Jira issue reaches Done and the DoD gate passes, it automatically closes the originating ServiceNow ticket so the business user's request is visibly resolved end-to-end.

## On the human checkpoints

The three human gates shown (intake triage & prioritization, PR review, production verification) reflect the long-term vision. PR review is the load-bearing gate — the place where humans confirm AI-generated code is fit to merge — and even that may eventually relax (sampling, auto-approve below complexity thresholds, scope to higher-risk change classes) as AI confidence and governance maturity grow.

For the practical starting posture, see the companion [early-adoption diagram](./lifecycle-early-adoption.md) — same Intake and Production phases, but Build has the developer as the primary implementer collaborating with AI coding tools (Claude Code, Copilot, Cursor) and PR rejection is human-routed. That file also contains a **Phased Rollout Roadmap** mapping the path from Phase 1 (early adoption) through Phase 4 (this vision).
