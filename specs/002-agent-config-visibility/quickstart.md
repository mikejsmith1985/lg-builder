# Quickstart — Verify Full Agent Configurability & Visibility

Manual end-to-end verification (Article X — behavior, not "200 OK"). Run after implementation.

## Prerequisites

- Backend running (`workflow-poc`) and admin-console UI served.
- A clean store (or known state) so default values are predictable.

## 1. Visibility — the validator's hidden criteria are now on screen (US1 / SC-001)

1. Open the **Agents** tab → select **Definition-of-Ready Validator**.
2. Confirm the detail view shows, as labeled controls (not raw JSON):
   - the **DoR system prompt**,
   - the **keyword lists** (business value / user persona / acceptance criteria / structure tokens),
   - **`min_words_for_llm`** and **max gap questions** thresholds,
   - the **Constraint rules** list (API Dependency / Data Volume / Compliance), each with its relevance keywords, satisfaction keywords, and missing-reason.
3. ✅ Pass when nothing that drives the validator's decision is reachable only via the Raw toggle or source code.

## 2. Editing takes effect on the next run (US2 / SC-003, SC-004)

1. In the validator's **Constraint rules**, edit the "API Dependency Constraint" missing-reason (or tighten `min_words_for_llm`). **Save**.
2. Confirm the field now shows an **overridden** indicator.
3. Run the validator on a sample ticket (the **Test** panel, or trigger a real validation).
4. ✅ Pass when the outcome reflects the edited criterion. Then **Reset to default** and re-run — original behavior returns.

## 3. Invalid edits are refused (SC-005)

1. Set the agent's **Model** to a made-up model id and Save.
2. ✅ Pass when the save is refused with a specific message and the prior model is retained.
3. Clear a required prompt or drop its `{schema}` placeholder → ✅ Pass when refused.

## 4. Cold-start does not wipe edits (D3 regression)

1. Make and save an edit to the built-in validator.
2. Restart the backend (simulate an ACA cold start so `seed_builtin_agents()` runs).
3. Re-open the validator. ✅ Pass when the edit is still applied (override survived re-seeding).

## 5. Assistant parity (US4 / SC-008)

1. With the validator open, ask the docked assistant to change a validator setting (e.g. "set min words for LLM validation to 30").
2. ✅ Pass when the change appears in the Agents tab **immediately**, looks identical to an operator edit (same overridden indicator), and the next run honors it.
3. ✅ Pass when the tab makes clear the assistant can change any configuration.

## 6. Coverage holds for every agent (US3 / SC-002, SC-006)

1. Open each agent (intake, validator, gap, jira, the three watchers, any custom agent).
2. ✅ Pass when each shows its full behavior-driving config; read-only identity is labeled, not missing.
3. (If feasible) add a test agent declaring a new field → ✅ Pass when it surfaces with no per-agent UI change.
