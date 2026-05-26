# AI-Augmented Development Lifecycle

High-level view of how AI agents support our software development lifecycle, from idea intake through production issue response.

```mermaid
flowchart LR
    subgraph Intake["Idea & R&D Intake"]
        I1[Business Idea]
        I2[Research Concept]
        I1 --> IA[AI Prototype Agent]
        I2 --> IA
        IA --> IP[Working Prototype]
    end

    subgraph Dev["New Development"]
        D1[Intent / Requirements]
        D1 --> DA[AI Implementation Agents]
        DA --> DC[Code]
        DA --> DT[Tests]
        DA --> DD[Docs]
        DC --> DR[Human Review]
        DT --> DR
        DD --> DR
        DR --> DM[Merge & Deploy]
    end

    subgraph Prod["Production Issue Response"]
        P1[Production Alert]
        P1 --> PA[AI Triage Agent]
        PA --> PR[Repro & Root Cause]
        PR --> PF[AI Fix Agent]
        PF --> PV[Human Verify]
        PV --> PD[Hotfix Deploy]
    end

    IP -.->|Validated| D1
    DM -.->|Live System| P1

    classDef ai fill:#dbeafe,stroke:#1e40af,color:#1e3a8a;
    classDef human fill:#fef3c7,stroke:#b45309,color:#7c2d12;
    class IA,DA,PA,PF ai;
    class DR,PV human;
```

## Legend

- **Blue nodes**: AI agents generating or analyzing artifacts
- **Amber nodes**: Human review/approval checkpoints
- **Dotted arrows**: Cross-stage handoffs (e.g., prototype graduates to development; deployed code becomes the production surface)

## Notes

This is the initial overview diagram. Future diagrams will detail each subsystem (agent orchestration, governance gates, CI/CD integration, etc.).
