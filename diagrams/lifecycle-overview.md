# AI-Augmented SDLC: Vision Overview

How work flows through our AI-augmented software development lifecycle — from any source of new work, through AI intake processing, an AI-driven build pipeline, into production, and back.

```mermaid
flowchart LR
    %% 1 - INTAKE
    subgraph Intake["1 · Intake"]
        direction TB

        B1[Business User / PO<br/>via ServiceNow]
        D1[Developer / PO<br/>direct in Jira]
        M1[Production Monitoring<br/>auto-creates Jira]

        SNJ[AI ServiceNow→Jira<br/>Bridge Agent]
        J[(Jira Ticket)]

        B1 --> SNJ --> J
        D1 --> J
        M1 --> J

        V[AI 'Ready to Code'<br/>Validator]
        R[AI Requirements<br/>Refinement Agent<br/>+ Requestor/PO via Teams]
        X([Auto-Rejected])
        H1{{Human: Triage<br/>& Prioritize}}

        J --> V
        V -->|Ready| H1
        V -->|Not Ready| R
        R -->|Self-declares ready| H1
        R -->|No response after escalation| X
    end

    B[(Prioritized Backlog)]

    %% 2 - BUILD
    subgraph Build["2 · AI-Augmented Build"]
        direction TB
        H2{{Human: Pre-build Approval}}
        A[AI Implementation Agents]
        AO[Code · Tests · Docs]
        H3{{Human: Code Review}}
        H2 --> A --> AO --> H3
    end

    M[Merge & Deploy]

    %% 3 - PRODUCTION
    subgraph Prod["3 · Production"]
        direction TB
        P[Live System]
        H4{{Human: Verify in Production}}
        P --> H4
    end

    H1 --> B --> H2
    H3 --> M --> P

    %% Feedback loops
    P -.->|New defects| M1
    P -.->|Usage signals| B1

    classDef ai fill:#dbeafe,stroke:#1e40af,color:#1e3a8a;
    classDef human fill:#fef3c7,stroke:#b45309,color:#7c2d12;
    classDef intake fill:#ede9fe,stroke:#6d28d9,color:#4c1d95;
    classDef terminal fill:#fee2e2,stroke:#b91c1c,color:#7f1d1d;
    classDef store fill:#dcfce7,stroke:#15803d,color:#14532d;
    class SNJ,V,R,A ai;
    class H1,H2,H3,H4 human;
    class B1,D1,M1 intake;
    class X terminal;
    class J,B store;
```

## Legend

- **Purple nodes** — Submission channels (where work enters the system)
- **Blue nodes** — AI agents producing or analyzing artifacts
- **Amber diamonds** — Human checkpoints (approval, review, verification)
- **Green cylinders** — Canonical work-item stores (Jira ticket, backlog)
- **Red rounded** — Terminal rejection state
- **Solid arrows** — Forward flow of work
- **Dotted arrows** — Feedback from production back into intake

## Stages

1. **Intake** — Work enters via one of three channels: business users / product owners submitting through ServiceNow (auto-bridged to Jira by an AI agent), developers / POs creating Jira tickets directly, or production monitoring auto-creating defect tickets. Every Jira ticket — regardless of source — is checked by an AI "Ready to Code" Validator against our Definition of Ready. Tickets that pass move to human triage; tickets that fail are handed to an AI Requirements Refinement Agent that works with the requestor or PO over Microsoft Teams to fill the gaps. Tickets unanswered after escalation are auto-rejected. See [intake-detail.md](./intake-detail.md) for the refinement / escalation flow.
2. **AI-Augmented Build** — Approved work flows to AI implementation agents that produce code, tests, and documentation together, gated by human code review before merge & deploy.
3. **Production** — Live behavior is verified after deploy. Production telemetry feeds back into intake — defects re-enter through monitoring, usage signals surface new enhancement opportunities through business/PO channels.

## On the human checkpoints

The four human gates shown (intake prioritization, pre-build approval, code review, production verification) reflect today's posture. They exist to build organizational confidence in AI-generated work. As AI tooling matures and as organizational governance, risk tolerance, and trust evolve, these gates can be selectively removed, downgraded to sampling/audit checks, or scoped to higher-risk change classes — right-sized to actual risk rather than removed wholesale.
