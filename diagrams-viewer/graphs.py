"""
Graph data for all three SDLC diagrams: node/edge definitions, path overlays, and domain classifications.

Each diagram is a dict with keys: title, nodes, edges, paths, domains, layout.
Node positions are hand-placed (preset layout) to mirror the Mermaid source diagrams.
DIAGRAMS is the top-level registry keyed by diagram ID.
"""

# ── Shared colour tokens ──────────────────────────────────────────────────────

PATH_COLORS = {
    "happy":    "#22c55e",  # green-500
    "hitl":     "#f59e0b",  # amber-500
    "rejected": "#ef4444",  # red-500
}

DOMAIN_COLORS = {
    "business":    "#3b82f6",  # blue-500
    "dev":         "#f87171",  # red-400
    "convergence": "#c084fc",  # purple-400
}


# ── 1. SDLC Vision Overview ──────────────────────────────────────────────────
#
# Hand-placed positions mirror the Mermaid LR flowchart:
#   Intake (TB inside) → Backlog → Build (TB inside) → Merge → Production (TB inside)
#   Feedback dotted edges loop back from Production → Intake.

_OVERVIEW_NODES = [
    # Compound subgraph containers — auto-sized around their children
    {"data": {"id": "sg-intake", "label": "1 · Intake"},               "classes": "subgraph"},
    {"data": {"id": "sg-build",  "label": "2 · AI-Augmented Build"},   "classes": "subgraph"},
    {"data": {"id": "sg-prod",   "label": "3 · Production"},           "classes": "subgraph"},

    # ── Intake ──
    # Business user enters via ServiceNow (top-left)
    {"data": {"id": "B1",  "label": "Business User / PO\n(via ServiceNow)",  "parent": "sg-intake"}, "position": {"x": 130, "y": 130},  "classes": "intake"},
    # Developer enters directly (below B1)
    {"data": {"id": "D1",  "label": "Developer / PO\n(direct in Jira)",      "parent": "sg-intake"}, "position": {"x": 130, "y": 320},  "classes": "intake"},
    # AI bridge converts ServiceNow → Jira
    {"data": {"id": "SNJ", "label": "AI ServiceNow→Jira\nBridge Agent",      "parent": "sg-intake"}, "position": {"x": 340, "y": 130},  "classes": "ai"},
    # Jira ticket: convergence point for both entry paths
    {"data": {"id": "J",   "label": "Jira Ticket",                           "parent": "sg-intake"}, "position": {"x": 550, "y": 225},  "classes": "store"},
    # Validator: top exit from J (Ready path)
    {"data": {"id": "V",   "label": "AI 'Ready to Code'\nValidator",         "parent": "sg-intake"}, "position": {"x": 750, "y": 130},  "classes": "ai"},
    # Refinement agent: bottom exit from J (Not Ready path)
    {"data": {"id": "R",   "label": "AI Requirements\nRefinement Agent",     "parent": "sg-intake"}, "position": {"x": 750, "y": 360},  "classes": "ai"},
    # Human triage: receives Ready tickets from V or self-declared from R
    {"data": {"id": "H1",  "label": "Human: Triage\n& Prioritize",           "parent": "sg-intake"}, "position": {"x": 960, "y": 130},  "classes": "human"},
    # Product owner: collaborates with R via Teams to clarify requirements
    {"data": {"id": "PO",  "label": "Requestor /\nProduct Owner",            "parent": "sg-intake"}, "position": {"x": 960, "y": 360},  "classes": "human"},
    # Auto-rejected: tickets that time out during refinement
    {"data": {"id": "X",   "label": "Auto-Rejected",                         "parent": "sg-intake"}, "position": {"x": 960, "y": 510},  "classes": "terminal"},

    # ── Between Intake and Build ──
    {"data": {"id": "B",   "label": "Prioritized\nBacklog"},                                          "position": {"x": 1190, "y": 225}, "classes": "store"},

    # ── Build ──
    {"data": {"id": "A",   "label": "AI Implementation\nAgents",             "parent": "sg-build"},  "position": {"x": 1430, "y": 150}, "classes": "ai"},
    {"data": {"id": "AO",  "label": "Code · Tests · Docs",                   "parent": "sg-build"},  "position": {"x": 1430, "y": 300}, "classes": "ai"},
    {"data": {"id": "H3",  "label": "Human: PR Review",                      "parent": "sg-build"},  "position": {"x": 1430, "y": 450}, "classes": "human"},

    # ── Between Build and Production ──
    {"data": {"id": "M",   "label": "Merge & Deploy"},                                                "position": {"x": 1640, "y": 300}, "classes": "neutral"},

    # ── Production ──
    {"data": {"id": "P",   "label": "Live System",                           "parent": "sg-prod"},   "position": {"x": 1850, "y": 120}, "classes": "neutral"},
    {"data": {"id": "H4",  "label": "Human: Verify\nin Production",          "parent": "sg-prod"},   "position": {"x": 1850, "y": 260}, "classes": "human"},
    {"data": {"id": "M1",  "label": "Production\nMonitoring",                "parent": "sg-prod"},   "position": {"x": 1850, "y": 390}, "classes": "intake"},
    {"data": {"id": "PA",  "label": "Product\nAnalytics",                    "parent": "sg-prod"},   "position": {"x": 1850, "y": 510}, "classes": "intake"},
]

_OVERVIEW_EDGES = [
    # Intake — forward flow
    {"data": {"id": "eB1SNJ", "source": "B1",  "target": "SNJ", "label": ""}},
    {"data": {"id": "eSNJJ",  "source": "SNJ", "target": "J",   "label": ""}},
    {"data": {"id": "eD1J",   "source": "D1",  "target": "J",   "label": ""}},
    {"data": {"id": "eJV",    "source": "J",   "target": "V",   "label": ""}},
    {"data": {"id": "eVH1",   "source": "V",   "target": "H1",  "label": "Ready"}},
    {"data": {"id": "eVR",    "source": "V",   "target": "R",   "label": "Not Ready"}},
    {"data": {"id": "eRPO",   "source": "R",   "target": "PO",  "label": "via Teams"}},
    {"data": {"id": "ePOR",   "source": "PO",  "target": "R",   "label": "response"}},
    {"data": {"id": "eRH1",   "source": "R",   "target": "H1",  "label": "Self-declares ready"}},
    {"data": {"id": "eRX",    "source": "R",   "target": "X",   "label": "No response → auto-reject"}},

    # Intake → Backlog → Build
    {"data": {"id": "eH1B",  "source": "H1", "target": "B",  "label": ""}},
    {"data": {"id": "eBA",   "source": "B",  "target": "A",  "label": ""}},

    # Build — forward flow
    {"data": {"id": "eAAO",  "source": "A",  "target": "AO", "label": ""}},
    {"data": {"id": "eAOH3", "source": "AO", "target": "H3", "label": ""}},
    {"data": {"id": "eH3M",  "source": "H3", "target": "M",  "label": "Approve"}},

    # Build — rejection loops
    {"data": {"id": "eH3A",  "source": "H3", "target": "A",  "label": "Reject: code issue"}},
    {"data": {"id": "eH3R",  "source": "H3", "target": "R",  "label": "Reject: reqs unclear"}},

    # Build → Production
    {"data": {"id": "eMP",   "source": "M",  "target": "P",  "label": ""}},

    # Production — internal
    {"data": {"id": "ePH4",  "source": "P",  "target": "H4", "label": ""}},
    {"data": {"id": "ePM1",  "source": "P",  "target": "M1", "label": ""}},
    {"data": {"id": "ePPA",  "source": "P",  "target": "PA", "label": ""}},

    # Feedback loops — rendered dashed
    {"data": {"id": "eM1J",  "source": "M1", "target": "J",  "label": "auto-creates ticket"}, "classes": "feedback"},
    {"data": {"id": "ePAB1", "source": "PA", "target": "B1", "label": "Usage signals"},       "classes": "feedback"},
]

_OVERVIEW_PATHS = {
    "happy": {
        "label": "Happy Path",
        "color": PATH_COLORS["happy"],
        "nodes": ["B1", "SNJ", "J", "V", "H1", "B", "A", "AO", "H3", "M", "P", "H4"],
        "edges": ["eB1SNJ", "eSNJJ", "eJV", "eVH1", "eH1B", "eBA", "eAAO", "eAOH3", "eH3M", "eMP", "ePH4"],
    },
    "hitl": {
        "label": "HITL Path",
        "color": PATH_COLORS["hitl"],
        # Ticket fails validation → refinement loop → approved but PR also may be rejected
        "nodes": ["J", "V", "R", "PO", "H1", "B", "A", "AO", "H3", "M", "P", "H4"],
        "edges": ["eJV", "eVR", "eRPO", "ePOR", "eRH1", "eH1B", "eBA", "eAAO", "eAOH3", "eH3A", "eH3R", "eH3M", "eMP", "ePH4"],
    },
    "rejected": {
        "label": "Rejected Path",
        "color": PATH_COLORS["rejected"],
        # Ticket fails validation → no response from requestor → auto-rejected
        "nodes": ["J", "V", "R", "PO", "X"],
        "edges": ["eJV", "eVR", "eRPO", "ePOR", "eRX"],
    },
}

_OVERVIEW_DOMAINS = {
    "business": {
        "label": "Business Domain",
        "color": DOMAIN_COLORS["business"],
        # Business-facing actors and tools — where non-technical work enters
        "nodes": ["B1", "SNJ", "PO", "PA"],
    },
    "dev": {
        "label": "Development Domain",
        "color": DOMAIN_COLORS["dev"],
        # Developer-facing nodes — where code is produced and reviewed
        "nodes": ["D1", "A", "AO", "H3", "M"],
    },
    "convergence": {
        "label": "Convergence Zone",
        "color": DOMAIN_COLORS["convergence"],
        # Where business intent and dev execution must align — prime candidates for agentic glue
        "nodes": ["J", "V", "R", "H1", "B", "P", "M1", "H4"],
    },
}

LIFECYCLE_OVERVIEW = {
    "title": "SDLC Vision Overview",
    "nodes": _OVERVIEW_NODES,
    "edges": _OVERVIEW_EDGES,
    "paths": _OVERVIEW_PATHS,
    "domains": _OVERVIEW_DOMAINS,
    "layout": {"name": "preset", "fit": True, "padding": 60},
}


# ── 2. Early Adoption (Phase 1) ───────────────────────────────────────────────
#
# Intake and Production are identical to the Vision diagram.
# Build differs: developer is primary implementer; AIA is assistant (bidirectional).
# PR rejection routes back to the Developer (human-decided), not comment-inferred.

_EARLY_NODES = [
    # Compound subgraph containers
    {"data": {"id": "sg-intake", "label": "1 · Intake"},                          "classes": "subgraph"},
    {"data": {"id": "sg-build",  "label": "2 · AI-Augmented Build (Phase 1)"},    "classes": "subgraph"},
    {"data": {"id": "sg-prod",   "label": "3 · Production"},                      "classes": "subgraph"},

    # Intake — identical to Vision
    {"data": {"id": "B1",  "label": "Business User / PO\n(via ServiceNow)",  "parent": "sg-intake"}, "position": {"x": 130, "y": 130},  "classes": "intake"},
    {"data": {"id": "D1",  "label": "Developer / PO\n(direct in Jira)",      "parent": "sg-intake"}, "position": {"x": 130, "y": 320},  "classes": "intake"},
    {"data": {"id": "SNJ", "label": "AI ServiceNow→Jira\nBridge Agent",      "parent": "sg-intake"}, "position": {"x": 340, "y": 130},  "classes": "ai"},
    {"data": {"id": "J",   "label": "Jira Ticket",                           "parent": "sg-intake"}, "position": {"x": 550, "y": 225},  "classes": "store"},
    {"data": {"id": "V",   "label": "AI 'Ready to Code'\nValidator",         "parent": "sg-intake"}, "position": {"x": 750, "y": 130},  "classes": "ai"},
    {"data": {"id": "R",   "label": "AI Requirements\nRefinement Agent",     "parent": "sg-intake"}, "position": {"x": 750, "y": 360},  "classes": "ai"},
    {"data": {"id": "H1",  "label": "Human: Triage\n& Prioritize",           "parent": "sg-intake"}, "position": {"x": 960, "y": 130},  "classes": "human"},
    {"data": {"id": "PO",  "label": "Requestor /\nProduct Owner",            "parent": "sg-intake"}, "position": {"x": 960, "y": 360},  "classes": "human"},
    {"data": {"id": "X",   "label": "Auto-Rejected",                         "parent": "sg-intake"}, "position": {"x": 960, "y": 510},  "classes": "terminal"},

    # Between
    {"data": {"id": "B",   "label": "Prioritized\nBacklog"},                                          "position": {"x": 1190, "y": 225}, "classes": "store"},

    # Build — developer-primary, AI as assistant
    {"data": {"id": "Dev", "label": "Human: Developer",    "parent": "sg-build"},  "position": {"x": 1430, "y": 160}, "classes": "human"},
    {"data": {"id": "AIA", "label": "AI Coding\nAssistant","parent": "sg-build"},  "position": {"x": 1640, "y": 290}, "classes": "ai"},
    {"data": {"id": "AO",  "label": "Code · Tests · Docs", "parent": "sg-build"},  "position": {"x": 1430, "y": 390}, "classes": "ai"},
    {"data": {"id": "H3",  "label": "Human: PR Review",    "parent": "sg-build"},  "position": {"x": 1430, "y": 540}, "classes": "human"},

    # Between
    {"data": {"id": "M",   "label": "Merge & Deploy"},                                                "position": {"x": 1850, "y": 390}, "classes": "neutral"},

    # Production — identical to Vision
    {"data": {"id": "P",   "label": "Live System",                  "parent": "sg-prod"}, "position": {"x": 2060, "y": 120}, "classes": "neutral"},
    {"data": {"id": "H4",  "label": "Human: Verify\nin Production", "parent": "sg-prod"}, "position": {"x": 2060, "y": 260}, "classes": "human"},
    {"data": {"id": "M1",  "label": "Production\nMonitoring",       "parent": "sg-prod"}, "position": {"x": 2060, "y": 390}, "classes": "intake"},
    {"data": {"id": "PA",  "label": "Product\nAnalytics",           "parent": "sg-prod"}, "position": {"x": 2060, "y": 510}, "classes": "intake"},
]

_EARLY_EDGES = [
    # Intake — same as Vision
    {"data": {"id": "eB1SNJ", "source": "B1",  "target": "SNJ", "label": ""}},
    {"data": {"id": "eSNJJ",  "source": "SNJ", "target": "J",   "label": ""}},
    {"data": {"id": "eD1J",   "source": "D1",  "target": "J",   "label": ""}},
    {"data": {"id": "eJV",    "source": "J",   "target": "V",   "label": ""}},
    {"data": {"id": "eVH1",   "source": "V",   "target": "H1",  "label": "Ready"}},
    {"data": {"id": "eVR",    "source": "V",   "target": "R",   "label": "Not Ready"}},
    {"data": {"id": "eRPO",   "source": "R",   "target": "PO",  "label": "via Teams"}},
    {"data": {"id": "ePOR",   "source": "PO",  "target": "R",   "label": "response"}},
    {"data": {"id": "eRH1",   "source": "R",   "target": "H1",  "label": "Self-declares ready"}},
    {"data": {"id": "eRX",    "source": "R",   "target": "X",   "label": "No response → auto-reject"}},
    {"data": {"id": "eH1B",   "source": "H1",  "target": "B",   "label": ""}},

    # Intake → Build
    {"data": {"id": "eBDev",  "source": "B",   "target": "Dev", "label": ""}},

    # Build — developer-primary with bidirectional AI assistance
    {"data": {"id": "eDevAIA","source": "Dev", "target": "AIA", "label": "AI-assisted coding"}},
    {"data": {"id": "eAIADev","source": "AIA", "target": "Dev", "label": "suggestions"}},
    {"data": {"id": "eDevAO", "source": "Dev", "target": "AO",  "label": ""}},
    {"data": {"id": "eAOH3",  "source": "AO",  "target": "H3",  "label": ""}},
    {"data": {"id": "eH3M",   "source": "H3",  "target": "M",   "label": "Approve"}},

    # Build rejection — back to developer (not comment-inferred like Vision)
    {"data": {"id": "eH3Dev", "source": "H3",  "target": "Dev", "label": "Reject with comments"}},

    # Build → Production
    {"data": {"id": "eMP",    "source": "M",   "target": "P",   "label": ""}},

    # Production — same as Vision
    {"data": {"id": "ePH4",   "source": "P",   "target": "H4",  "label": ""}},
    {"data": {"id": "ePM1",   "source": "P",   "target": "M1",  "label": ""}},
    {"data": {"id": "ePPA",   "source": "P",   "target": "PA",  "label": ""}},

    # Feedback loops
    {"data": {"id": "eM1J",   "source": "M1",  "target": "J",   "label": "auto-creates ticket"}, "classes": "feedback"},
    {"data": {"id": "ePAB1",  "source": "PA",  "target": "B1",  "label": "Usage signals"},       "classes": "feedback"},
]

_EARLY_PATHS = {
    "happy": {
        "label": "Happy Path",
        "color": PATH_COLORS["happy"],
        "nodes": ["B1", "SNJ", "J", "V", "H1", "B", "Dev", "AO", "H3", "M", "P", "H4"],
        "edges": ["eB1SNJ", "eSNJJ", "eJV", "eVH1", "eH1B", "eBDev", "eDevAO", "eAOH3", "eH3M", "eMP", "ePH4"],
    },
    "hitl": {
        "label": "HITL Path",
        "color": PATH_COLORS["hitl"],
        "nodes": ["J", "V", "R", "PO", "H1", "B", "Dev", "AIA", "AO", "H3", "M", "P", "H4"],
        "edges": ["eJV", "eVR", "eRPO", "ePOR", "eRH1", "eH1B", "eBDev", "eDevAIA", "eAIADev", "eDevAO", "eAOH3", "eH3Dev", "eH3M", "eMP", "ePH4"],
    },
    "rejected": {
        "label": "Rejected Path",
        "color": PATH_COLORS["rejected"],
        "nodes": ["J", "V", "R", "PO", "X"],
        "edges": ["eJV", "eVR", "eRPO", "ePOR", "eRX"],
    },
}

_EARLY_DOMAINS = {
    "business": {
        "label": "Business Domain",
        "color": DOMAIN_COLORS["business"],
        "nodes": ["B1", "SNJ", "PO", "PA"],
    },
    "dev": {
        "label": "Development Domain",
        "color": DOMAIN_COLORS["dev"],
        "nodes": ["D1", "Dev", "AIA", "AO", "H3", "M"],
    },
    "convergence": {
        "label": "Convergence Zone",
        "color": DOMAIN_COLORS["convergence"],
        "nodes": ["J", "V", "R", "H1", "B", "P", "M1", "H4"],
    },
}

LIFECYCLE_EARLY = {
    "title": "SDLC Early Adoption (Phase 1)",
    "nodes": _EARLY_NODES,
    "edges": _EARLY_EDGES,
    "paths": _EARLY_PATHS,
    "domains": _EARLY_DOMAINS,
    "layout": {"name": "preset", "fit": True, "padding": 60},
}


# ── 3. Intake Detail ──────────────────────────────────────────────────────────
#
# Hand-placed positions mirror the Mermaid TB flowchart:
#   Main column (x≈500): Start → Ra → Q → Wait1 → Update → Check
#   Human offset (x≈730): PO
#   Escalation column (x≈280): Email → Wait2 → Reject
#   Exit right (x≈730): Ready

_INTAKE_NODES = [
    {"data": {"id": "Start",  "label": "Jira Ticket\nmarked 'Not Ready'"},           "position": {"x": 500, "y": 80},  "classes": "ready"},
    {"data": {"id": "Ra",     "label": "AI Refinement Agent\nanalyzes gaps vs DoR"}, "position": {"x": 500, "y": 210}, "classes": "ai"},
    {"data": {"id": "Q",      "label": "Ask clarifying questions\nvia Teams DM"},    "position": {"x": 500, "y": 360}, "classes": "channel"},
    # Product owner: human participant, offset right to show they receive/respond
    {"data": {"id": "PO",     "label": "Requestor /\nProduct Owner"},                "position": {"x": 730, "y": 430}, "classes": "human"},
    {"data": {"id": "Wait1",  "label": "Response within\nTeams SLA?"},               "position": {"x": 500, "y": 500}, "classes": "decision"},
    # Escalation left branch — triggered when Teams SLA times out
    {"data": {"id": "Email",  "label": "Send automated\nemail escalation"},          "position": {"x": 280, "y": 620}, "classes": "channel"},
    {"data": {"id": "Wait2",  "label": "Response within\nescalation SLA?"},          "position": {"x": 280, "y": 760}, "classes": "decision"},
    # Update: receives Yes from Wait1 OR Yes from Wait2
    {"data": {"id": "Update", "label": "Agent updates\nJira ticket with new info"},  "position": {"x": 500, "y": 680}, "classes": "ai"},
    {"data": {"id": "Check",  "label": "All DoR criteria\nnow met?"},                "position": {"x": 500, "y": 840}, "classes": "decision"},
    {"data": {"id": "Ready",  "label": "Self-declare ready\n→ Human Triage"},        "position": {"x": 730, "y": 940}, "classes": "ready"},
    {"data": {"id": "Reject", "label": "Auto-Reject\n(ticket closed)"},              "position": {"x": 280, "y": 940}, "classes": "terminal"},
]

_INTAKE_EDGES = [
    {"data": {"id": "eStartRa",    "source": "Start",  "target": "Ra",     "label": ""}},
    {"data": {"id": "eRaQ",        "source": "Ra",     "target": "Q",      "label": ""}},
    {"data": {"id": "eQPO",        "source": "Q",      "target": "PO",     "label": ""}},
    {"data": {"id": "ePOW1",       "source": "PO",     "target": "Wait1",  "label": "response"}, "classes": "feedback"},
    {"data": {"id": "eW1Update",   "source": "Wait1",  "target": "Update", "label": "Yes"}},
    {"data": {"id": "eW1Email",    "source": "Wait1",  "target": "Email",  "label": "No — timeout"}},
    {"data": {"id": "eEmailPO",    "source": "Email",  "target": "PO",     "label": ""}},
    {"data": {"id": "ePOW2",       "source": "PO",     "target": "Wait2",  "label": "response"}, "classes": "feedback"},
    {"data": {"id": "eW2Update",   "source": "Wait2",  "target": "Update", "label": "Yes"}},
    {"data": {"id": "eW2Reject",   "source": "Wait2",  "target": "Reject", "label": "No — timeout"}},
    {"data": {"id": "eUpdateCheck","source": "Update", "target": "Check",  "label": ""}},
    # Loop back to refinement agent when gaps remain
    {"data": {"id": "eCheckRa",    "source": "Check",  "target": "Ra",     "label": "No, gaps remain"}},
    {"data": {"id": "eCheckReady", "source": "Check",  "target": "Ready",  "label": "Yes — all criteria met"}},
]

_INTAKE_PATHS = {
    "happy": {
        "label": "Happy Path (quick response)",
        "color": PATH_COLORS["happy"],
        "nodes": ["Start", "Ra", "Q", "PO", "Wait1", "Update", "Check", "Ready"],
        "edges": ["eStartRa", "eRaQ", "eQPO", "ePOW1", "eW1Update", "eUpdateCheck", "eCheckReady"],
    },
    "hitl": {
        "label": "HITL Path (escalation → loop)",
        "color": PATH_COLORS["hitl"],
        "nodes": ["Start", "Ra", "Q", "PO", "Wait1", "Email", "Wait2", "Update", "Check", "Ready"],
        "edges": ["eStartRa", "eRaQ", "eQPO", "ePOW1", "eW1Email", "eEmailPO", "ePOW2", "eW2Update", "eUpdateCheck", "eCheckRa", "eCheckReady"],
    },
    "rejected": {
        "label": "Rejected Path",
        "color": PATH_COLORS["rejected"],
        "nodes": ["Start", "Ra", "Q", "PO", "Wait1", "Email", "Wait2", "Reject"],
        "edges": ["eStartRa", "eRaQ", "eQPO", "ePOW1", "eW1Email", "eEmailPO", "ePOW2", "eW2Reject"],
    },
}

# Domain coloring reframed for intake-detail: AI/Automated vs Human Actor vs State/Decision
_INTAKE_DOMAINS = {
    "business": {
        "label": "Human Actor",
        "color": DOMAIN_COLORS["business"],
        "nodes": ["PO"],
    },
    "dev": {
        "label": "AI / Automated",
        "color": DOMAIN_COLORS["dev"],
        "nodes": ["Ra", "Q", "Email", "Update"],
    },
    "convergence": {
        "label": "State / Decision",
        "color": DOMAIN_COLORS["convergence"],
        "nodes": ["Start", "Wait1", "Wait2", "Check", "Ready", "Reject"],
    },
}

INTAKE_DETAIL = {
    "title": "Intake — Refinement Detail",
    "nodes": _INTAKE_NODES,
    "edges": _INTAKE_EDGES,
    "paths": _INTAKE_PATHS,
    "domains": _INTAKE_DOMAINS,
    "layout": {"name": "preset", "fit": True, "padding": 60},
}


# ── Registry ─────────────────────────────────────────────────────────────────

DIAGRAMS = {
    "lifecycle-overview": LIFECYCLE_OVERVIEW,
    "lifecycle-early":    LIFECYCLE_EARLY,
    "intake-detail":      INTAKE_DETAIL,
}
