# AI-Augmented SDLC: Vision Overview

How work flows through our AI-augmented software development lifecycle — from any source of new work, through an AI-driven build pipeline, into production, and back.

```mermaid
flowchart LR
    %% 1 - INTAKE
    subgraph Intake["1 · Intake"]
        direction TB
        I1[New Product Idea]
        I2[Enhancement Request]
        I3[Production Defect]
        T[AI Triage & Discovery Agent]
        H1{{Human: Triage & Prioritize}}
        I1 --> T
        I2 --> T
        I3 --> T
        T --> H1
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
    P -.->|New defects| I3
    P -.->|Usage signals| I2

    classDef ai fill:#dbeafe,stroke:#1e40af,color:#1e3a8a;
    classDef human fill:#fef3c7,stroke:#b45309,color:#7c2d12;
    classDef intake fill:#ede9fe,stroke:#6d28d9,color:#4c1d95;
    class T,A ai;
    class H1,H2,H3,H4 human;
    class I1,I2,I3 intake;
```

## Legend

- **Purple nodes** — Sources of work entering the system
- **Blue nodes** — AI agents producing or analyzing artifacts
- **Amber diamonds** — Human checkpoints (approval, review, verification)
- **Solid arrows** — Forward flow of work
- **Dotted arrows** — Feedback from production back into intake

## Stages

1. **Intake** — All work originates from one of three lanes (new product ideas, enhancements to existing products, or production defects) and is normalized by an AI triage & discovery agent before being prioritized into a single shared backlog.
2. **AI-Augmented Build** — Approved work flows to AI implementation agents that produce code, tests, and documentation together, gated by human code review before merge & deploy.
3. **Production** — Live behavior is verified after deploy. Production telemetry feeds back into intake — defects re-enter as bugs, usage signals surface new enhancement opportunities.

## On the human checkpoints

The four human gates shown (intake prioritization, pre-build approval, code review, production verification) reflect today's posture. They exist to build organizational confidence in AI-generated work. As AI tooling matures and as organizational governance, risk tolerance, and trust evolve, these gates can be selectively removed, downgraded to sampling/audit checks, or scoped to higher-risk change classes — right-sized to actual risk rather than removed wholesale.
