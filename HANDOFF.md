# Session Handoff — DBAI

**Branch:** `feature/python-admin-console-control-plane`  
**Date:** 2026-05-31  
**Repo remote:** `git@github.com:smithbros/ai-transformation-vision.git` (private)  
**GitHub owner/repo:** `smithbros/ai-transformation-vision`

---

## Track 1 — Diagram Viewer (THIS SESSION)

### What was built

An interactive SDLC diagram viewer with three toggleable overlays:
- **Happy Path** (green border + edge colour)
- **HITL Path** (amber)
- **Rejected Path** (red)
- **Domain coloring** (blue = Business, red = Dev, purple = Convergence) — rendered as Cytoscape `outline-*` ring outside the node border so it never conflicts with path borders

#### Local Dash app (working, running on port 8052)
```
diagrams-viewer/
├── app.py            ← Dash + Cytoscape.js application
├── graphs.py         ← all 3 diagram definitions with hand-placed preset positions
├── styles.py         ← stylesheet builder (domain = outline ring, path = border + edge)
└── requirements.txt  ← dash, dash-cytoscape, pyyaml
```
Start: `cd diagrams-viewer && python app.py`

#### Static site build (built, tested locally on port 8053)
```
diagrams-viewer/
├── build.py          ← Mermaid + YAML frontmatter parser → dist/
├── src/
│   ├── index.html
│   ├── app.js        ← vanilla JS, same stylesheet logic as styles.py
│   └── styles.css
└── dist/             ← generated output (NOT committed)
```
Build: `cd diagrams-viewer && python build.py`  
All 3 diagrams parse cleanly (24, 44, 46 elements respectively).

#### Diagram frontmatter added
All 3 files in `diagrams/` now have YAML `viewer:` frontmatter blocks defining
`paths` (node lists + `[source, target]` edge pairs) and `domains` (node lists).
The `build.py` parser reads these to wire up the overlay system automatically.

### Architecture decision made

**Option B — static site on GitHub Pages with client-side GitHub API fetch.**

- No CI/CD pipeline needed
- GitHub Pages serves from `main` branch, `/docs` folder (GH Pages only allows `/` or `/docs`)
- The JS app fetches `diagrams/*.md` directly from the GitHub API at load time
- A **Pull button** re-fetches on demand
- The Mermaid parser runs entirely in the browser (JS port of `build.py`'s parser)

The GitHub Actions workflow at `.github/workflows/deploy-diagrams.yml` was created
**but is not the final approach** — it can be deleted.

### Where this session was cut off

We hit the auth question for the private repo and ran out of time.

**Vault entry available:** `GITHUB_APP_PRIVATE_KEY`  
**Vault MCP tools are NOW available** (confirmed at end of session):
```
mcp__forge-vault__vault_inject
mcp__forge-vault__terminal_execute
mcp__forge-vault__terminal_sessions
```

### OPEN DESIGN QUESTION — Auth for private repo browser fetch

A **GitHub App private key** (PEM RSA) cannot safely live in browser `localStorage`
(it would mint unlimited tokens if leaked). Options:

| Option | Complexity | Notes |
|---|---|---|
| **A) PAT in localStorage** | Low | Ask user to create a fine-grained PAT (`contents: read` on this repo). Store in localStorage. Simple UI: paste once, stored forever. | 
| **B) GitHub App → installation token via FastAPI proxy** | Medium | `build.py` / a thin FastAPI endpoint on workflow-poc mints a short-lived installation token using the App key. Browser calls the local endpoint. Good security, needs the local server running. |
| **C) Run `build.py` locally, commit `docs/`** | Lowest | No browser auth at all. `build.py` reads local `.md` files (no GitHub API needed). User runs it before pushing. "Pull" button becomes "run build.py". |

**Recommendation for next session:** Go with Option A (fine-grained PAT) for the browser.
The `GITHUB_APP_PRIVATE_KEY` vault entry is better suited to a server-side workflow
(Option B). If the user wants zero browser-side tokens, go Option C.

### Next steps for diagram viewer

1. **Decide auth option** (A, B, or C above)
2. **Build `docs/` static site:**
   - Move/copy `src/` files to `docs/`
   - Port Mermaid parser from `build.py` to JS (or keep build.py + commit output)
   - Add Pull button + auth UI (token input modal or proxy endpoint)
3. **Configure GitHub Pages:** Settings → Pages → Branch: `main`, Folder: `/docs`
4. **Delete** `.github/workflows/deploy-diagrams.yml` (no longer needed)
5. **Usage signals discussion:** Clarify what "Usage signals" in the Production → B1 
   feedback arrow should mean. See conversation context for the three interpretations.

---

## Track 2 — Langfuse (PREVIOUS SESSION, still pending)

### What needs to happen

Langfuse keys are in the Forge Vault. Inject them into `team.env`:

```
Step 1 — inject:
  mcp__forge-vault__vault_inject({ secret_names: ["LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_HOST"] })

Step 2 — source the returned script:
  mcp__forge-vault__terminal_execute({ session_id: "<tab from terminal_sessions>", command: ". 'C:\\...\\script.ps1'" })

Step 3 — write to team.env:
  LANGFUSE_PUBLIC_KEY=   →  fill in value
  LANGFUSE_SECRET_KEY=   →  fill in value
  WORKFLOW_OBSERVABILITY_PROVIDER=logging  →  langfuse

Step 4 — restart:
  docker compose restart workflow-runner
```

### After Langfuse is wired
- Install Langfuse AI skill from `github.com/langfuse/skills`
- Add `langfuse.generation()` tracing to:
  - `workflow-poc/llm_validation_client.py`
  - `workflow-poc/gap_logic.py`
  - `workflow-poc/discord_reply_bridge.py`
- Add `langfuse.trace()` at workflow level in `langgraph_orchestrator.py`

---

## Vault / MCP — What works and what doesn't

| Context | vault_inject available? |
|---|---|
| Claude Code CLI inside Forge Terminal | YES — MCP server connected via `mcp-forge-vault/index.js` |
| Web/browser Claude Code session | NO — MCP server not connected |
| This session (end of session) | YES — tools appeared in deferred tools list |

**Root cause of previous failure:** Old sessions tried to hit `localhost:3005/api/vault/inject`
via HTTP with a bearer token. That requires Forge's hosted auth token which agents can't access.
The correct path is always `mcp__forge-vault__vault_inject` (MCP tool, no bearer token needed).

---

## Key files changed this session

```
diagrams/lifecycle-overview.md          ← YAML viewer: frontmatter added
diagrams/lifecycle-early-adoption.md    ← YAML viewer: frontmatter added  
diagrams/intake-detail.md              ← YAML viewer: frontmatter added
diagrams-viewer/app.py                  ← Dash viewer (new)
diagrams-viewer/graphs.py               ← graph data with preset positions (new)
diagrams-viewer/styles.py               ← stylesheet builder, outline-based domain coloring (new)
diagrams-viewer/build.py               ← Mermaid + frontmatter parser (new)
diagrams-viewer/src/index.html          ← static site template (new)
diagrams-viewer/src/app.js              ← static site JS (new)
diagrams-viewer/src/styles.css          ← static site CSS (new)
diagrams-viewer/requirements.txt        ← added pyyaml
.github/workflows/deploy-diagrams.yml  ← created but SUPERSEDED — delete next session
```
