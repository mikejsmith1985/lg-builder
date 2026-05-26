# Jira DoR/DoD Evaluation Agent

An AI agent that evaluates Jira tickets against your team's **Definition of Ready (DoR)**
and **Definition of Done (DoD)** checklists, and posts structured feedback directly to
the ticket as a comment.

Works in two modes:
- **CLI mode** — run as a standalone Python script against a list of tickets or a JQL query
- **MCP Skill mode** — invoke via an AI agent connected to [`sooperset/mcp-atlassian`](https://github.com/sooperset/mcp-atlassian)

---

## What This Agent Does

| Feature | Description |
|---------|-------------|
| **DoR evaluation** | Checks ticket readiness before sprint planning: descriptive summary, meaningful description, acceptance criteria, effort estimate, priority, assignee, issue type |
| **DoD evaluation** | Checks closure quality: status is Done, resolution is set, no open sub-tasks, PR/remote link present, implementation notes in description |
| **Backlog health sweep** | Runs DoR checks across a full JQL result set to produce a backlog quality report |
| **Structured comments** | Posts ✅/❌/⚠️ evaluation tables directly to each Jira ticket |
| **Dry-run mode** | Preview the evaluation output without writing to Jira |

---

## Project Structure

```
jira-agent/
├── README.md                          # This file
├── run_evaluation.py                  # CLI entry point
├── requirements.txt                   # Python dependencies
├── .env.example                       # Environment variable template
├── agent/
│   ├── criteria.py                    # DoR and DoD criteria definitions — edit to customize
│   ├── dor_evaluator.py               # Definition of Ready evaluation logic
│   ├── dod_evaluator.py               # Definition of Done evaluation logic
│   ├── jira_client.py                 # Thin wrapper around the Jira REST API
│   └── reporter.py                    # Builds and posts the structured Markdown comment
├── tests/
│   ├── test_dor_evaluator.py
│   ├── test_dod_evaluator.py
│   └── test_reporter.py
└── skills/
    ├── evaluate-jira-readiness/
    │   └── SKILL.md                   # MCP skill definition for DoR evaluation
    └── evaluate-jira-done/
        └── SKILL.md                   # MCP skill definition for DoD evaluation
```

---

## Prerequisites

- Python 3.10 or later
- A Jira account with read access to the target project and write access to add comments
- For MCP Skill mode: an AI agent connected to [`sooperset/mcp-atlassian`](https://github.com/sooperset/mcp-atlassian)

### Jira Cloud

You need:
- Your Atlassian Cloud base URL: `https://yourcompany.atlassian.net`
- Your Atlassian account email address
- An [Atlassian API token](https://id.atlassian.com/manage-profile/security/api-tokens)

### Jira Data Center / Server

You need:
- Your Jira Data Center base URL: `https://jira.yourcompany.internal`
- A [Personal Access Token (PAT)](https://confluence.atlassian.com/enterprise/using-personal-access-tokens-1026032365.html)
  — or a username/password pair for older instances

---

## Setup

### 1. Clone and install dependencies

```bash
cd jira-agent
pip install -r requirements.txt
```

### 2. Configure environment variables

Copy the example file and fill in your values:

```bash
cp .env.example .env
```

**`.env` for Jira Cloud:**

```env
# Jira Cloud — API token authentication
JIRA_URL=https://yourcompany.atlassian.net
JIRA_AUTH_TYPE=token
JIRA_EMAIL=you@yourcompany.com
JIRA_API_TOKEN=your_api_token_here

# Optional: default project key used when --project flag is omitted
JIRA_DEFAULT_PROJECT=PROJ
```

**`.env` for Jira Data Center / Server:**

```env
# Jira Data Center — Personal Access Token
JIRA_URL=https://jira.yourcompany.internal
JIRA_AUTH_TYPE=pat
JIRA_PAT=your_personal_access_token_here

# OR — username/password (legacy, not recommended)
# JIRA_AUTH_TYPE=basic
# JIRA_USERNAME=your_username
# JIRA_PASSWORD=your_password
```

> **Security note:** Never commit your `.env` file. It is already listed in `.gitignore`.

---

## CLI Usage

### Evaluate a single ticket for Definition of Ready

```bash
python run_evaluation.py --issue PROJ-123 --mode dor
```

### Evaluate a single ticket for Definition of Done

```bash
python run_evaluation.py --issue PROJ-456 --mode dod
```

### Evaluate both DoR and DoD for a single ticket

```bash
python run_evaluation.py --issue PROJ-789 --mode both
```

### Dry-run — preview comment without posting to Jira

```bash
python run_evaluation.py --issue PROJ-123 --mode dor --dry-run
```

### Sweep an entire backlog with a JQL query

```bash
python run_evaluation.py --jql "project = PROJ AND sprint = 'Sprint 42' AND status = 'To Do'" --mode dor
```

### Sweep and limit result count

```bash
python run_evaluation.py --jql "project = PROJ AND status in ('To Do', 'In Progress')" --mode both --max-results 25
```

### All available flags

| Flag | Default | Description |
|------|---------|-------------|
| `--issue` | — | Single Jira issue key to evaluate (e.g., `PROJ-123`) |
| `--jql` | — | JQL query to evaluate multiple issues in one run |
| `--mode` | `dor` | Evaluation mode: `dor`, `dod`, or `both` |
| `--dry-run` | `false` | Print the comment to stdout instead of posting to Jira |
| `--max-results` | `50` | Maximum number of issues returned by a JQL sweep |
| `--project` | `$JIRA_DEFAULT_PROJECT` | Jira project key (used to infer project context) |
| `--no-color` | `false` | Disable colored terminal output |
| `--output` | `console` | Output format: `console` or `json` |

---

## MCP Skill Mode

When your AI agent (Claude, Copilot, etc.) is connected to `sooperset/mcp-atlassian`,
you can invoke the DoR/DoD skills via natural language — the agent reads the skill
definitions and follows the structured workflow automatically.

### Loading the skills

The skills are automatically available when the `AGENTS.md` file at the repo root
references them. If you are using a system prompt instead, add:

```
Read and follow the skill defined in jira-agent/skills/evaluate-jira-readiness/SKILL.md
when asked to evaluate a Jira ticket for readiness.

Read and follow the skill defined in jira-agent/skills/evaluate-jira-done/SKILL.md
when asked to evaluate a Jira ticket for done-ness.
```

### Example prompts

```
Evaluate PROJ-123 for Definition of Ready and post the result as a comment.
```

```
Check whether PROJ-456 is done. Post the DoD evaluation to the ticket.
```

```
Run a DoR check on PROJ-789 but don't post the comment — just show me the result.
```

The agent will:
1. Call `jira_get_issue` to fetch the ticket
2. Evaluate each criterion according to the skill definition
3. Call `jira_add_comment` to post the structured result (unless dry-run)

---

## Customizing DoR/DoD Criteria

All criteria are defined in `agent/criteria.py`. Edit this file to match your team's conventions.

**Example: raising the minimum description length**

```python
# agent/criteria.py
MINIMUM_MEANINGFUL_DESCRIPTION_LENGTH = 100  # changed from 50 to 100
```

**Example: adding a custom required field check**

```python
# agent/criteria.py
from agent.criteria import DEFINITION_OF_READY_CRITERIA, EvaluationCriterion, CriterionSeverity

DEFINITION_OF_READY_CRITERIA.append(
    EvaluationCriterion(
        criterion_id="dor-team-label",
        description="Team label is set",
        severity=CriterionSeverity.REQUIRED,
        guidance="Add one of: team-alpha, team-beta, team-gamma as a label.",
    )
)
```

The evaluators in `agent/dor_evaluator.py` and `agent/dod_evaluator.py` read the
criteria lists at runtime — no other changes are needed.

---

## Running Tests

```bash
# Run all tests
pytest

# Run with coverage
pytest --cov=. --cov-report=term-missing

# Run only unit tests (fast, no Jira connection required)
pytest tests/unit/

# Run integration tests (requires valid .env with Jira credentials)
pytest tests/integration/
```

---

## MCP Tool Reference

This agent uses the following tools from `sooperset/mcp-atlassian`:

| Tool | Purpose |
|------|---------|
| `jira_get_issue` | Fetch full issue details including all fields, subtasks, and remote links |
| `jira_search` | JQL-based search for finding child issues or backlog sweeps |
| `jira_add_comment` | Post the structured DoR/DoD evaluation comment to the ticket |

See the [sooperset/mcp-atlassian documentation](https://github.com/sooperset/mcp-atlassian)
for full tool schemas and authentication setup.

---

## Supported Jira Versions

| Jira Deployment | Supported | Auth Method |
|-----------------|-----------|-------------|
| Jira Cloud | ✅ | API Token (email + token) |
| Jira Data Center 8.x+ | ✅ | Personal Access Token (PAT) |
| Jira Server (legacy) | ⚠️ Partial | Basic auth (username/password) |

---

## Contributing

1. Edit criteria in `criteria.py`
2. Update the corresponding `SKILL.md` if the change affects MCP skill behaviour
3. Add or update tests in `tests/`
4. Run `pytest` and confirm all tests pass
5. Open a pull request against `main`
