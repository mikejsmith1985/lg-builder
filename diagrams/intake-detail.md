---
viewer:
  paths:
    happy:
      label: "Happy Path (quick response)"
      nodes: [Start, R, Q, PO, Wait1, Update, Check, Ready]
      edges:
        - [Start, R]
        - [R, Q]
        - [Q, PO]
        - [PO, Wait1]
        - [Wait1, Update]
        - [Update, Check]
        - [Check, Ready]
    hitl:
      label: "HITL Path (escalation loop)"
      nodes: [Start, R, Q, PO, Wait1, Email, Wait2, Update, Check, Ready]
      edges:
        - [Start, R]
        - [R, Q]
        - [Q, PO]
        - [PO, Wait1]
        - [Wait1, Email]
        - [Email, PO]
        - [PO, Wait2]
        - [Wait2, Update]
        - [Update, Check]
        - [Check, R]
        - [Check, Ready]
    rejected:
      label: "Rejected Path"
      nodes: [Start, R, Q, PO, Wait1, Email, Wait2, Reject]
      edges:
        - [Start, R]
        - [R, Q]
        - [Q, PO]
        - [PO, Wait1]
        - [Wait1, Email]
        - [Email, PO]
        - [PO, Wait2]
        - [Wait2, Reject]
  domains:
    business:
      label: "Human Actor"
      nodes: [PO]
    dev:
      label: "AI / Automated"
      nodes: [R, Q, Email, Update]
    convergence:
      label: "State / Decision"
      nodes: [Start, Wait1, Wait2, Check, Ready, Reject]
---
# Intake — Detail View

Drills into the AI Refinement Agent's iterative loop with the requestor / product owner, including the Teams → email → auto-reject escalation path.

For the full lifecycle context, see [lifecycle-overview.md](./lifecycle-overview.md).

```mermaid
flowchart LR
    %% Entry
    Start([Jira Ticket marked 'Not Ready'<br/>by AI Validator])

    %% Refinement loop
    R[AI Refinement Agent<br/>analyzes gaps vs.<br/>Definition of Ready]
    Q[Ask clarifying questions<br/>via Microsoft Teams DM]
    PO{{Requestor /<br/>Product Owner}}

    Wait1{Response<br/>within Teams SLA?}
    Email[Send automated<br/>email escalation]
    Wait2{Response<br/>within escalation SLA?}

    Update[Agent updates<br/>Jira ticket<br/>with new info]
    Check{Agent: all DoR<br/>criteria now met?}

    Ready([Self-declare ready<br/>→ Human Triage<br/>& Prioritize])
    Reject([Auto-Reject<br/>ticket closed,<br/>requestor notified])

    %% Flow
    Start --> R
    R --> Q
    Q --> PO
    PO -.response.-> Wait1
    Wait1 -->|Yes| Update
    Wait1 -->|No| Email
    Email --> PO
    PO -.response.-> Wait2
    Wait2 -->|Yes| Update
    Wait2 -->|No| Reject
    Update --> Check
    Check -->|No, gaps remain| R
    Check -->|Yes| Ready

    %% Styling
    classDef ai fill:#dbeafe,stroke:#1e40af,color:#1e3a8a;
    classDef human fill:#fef3c7,stroke:#b45309,color:#7c2d12;
    classDef channel fill:#fed7aa,stroke:#9a3412,color:#7c2d12;
    classDef decision fill:#fef9c3,stroke:#a16207,color:#713f12;
    classDef ready fill:#dcfce7,stroke:#15803d,color:#14532d;
    classDef terminal fill:#fee2e2,stroke:#b91c1c,color:#7f1d1d;
    class R,Update ai;
    class PO human;
    class Q,Email channel;
    class Wait1,Wait2,Check decision;
    class Ready ready;
    class Reject terminal;
    class Start ready;
```

## Legend

- **Blue rectangles** — AI agents (Refinement Agent, ticket updater)
- **Yellow hexagon** — Human participant (requestor / product owner)
- **Orange rectangles** — Communication channels the agent uses (Microsoft Teams DM, email escalation)
- **Pale yellow diamonds** — Decision points (response received within SLA? DoR criteria met?)
- **Green rounded** — Entry state and successful exit (start of refinement, self-declared ready)
- **Red rounded** — Terminal rejection (ticket auto-closed)
- **Solid arrows** — Agent-initiated actions and flow progression
- **Dotted arrows** — Human responses coming back to the agent

## Notes

- **Definition of Ready (DoR)** — A shared, codified checklist (e.g., problem statement clear, acceptance criteria present, dependencies identified, design constraints noted) used by *both* the Validator and the Refinement Agent. Keeping them on the same criteria means the Refinement Agent can self-declare ready without a redundant re-validation pass.
- **SLAs** — Teams response window and escalation response window are tunable per ticket type or priority. Defaults to be set during implementation; high-priority defects should have tighter SLAs than enhancement requests.
- **Auto-Reject** — Closes the ticket with a clear reason and a path to re-open: requestors who later respond can re-activate the ticket, which re-enters the Validator at the top of the flow.
- **Audit trail** — Every Teams exchange, email escalation, and rejection decision is logged on the Jira ticket so humans triaging or auditing can see the full conversation history.
