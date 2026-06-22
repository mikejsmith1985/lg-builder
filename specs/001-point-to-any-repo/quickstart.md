# Quickstart / Validation Guide: Point the Pipeline at Any Repository

Proves the feature end-to-end against a **real disposable repository** (Article X — behavior, not "200 OK"). Run from repo root. Replace `<APP_URL>` with the deployed app URL and `<TOKEN>` with a real repo access token (injected via Forge Vault — never pasted into a file; Article IX).

## Prerequisites

- Backend deployed (`deploy/aca/deploy.sh`) **and** the test-runner job created (same script, see Setup).
- A disposable test repo you control with a tiny passing test (e.g. one `pytest` that asserts `True`) — call it `<owner>/<repo>`.
- Token injected into the session via `mcp__forge-vault__vault_inject` (do not store it in `team.env`).

## Setup (one-time)

```bash
# Build + push app and the ephemeral test-runner image, create the ACA Job:
bash deploy/aca/deploy.sh            # creates/updates app AND the test-runner job
```
Expected: app reachable at `<APP_URL>`; `az containerapp job show -n dbai-test-runner -g dbai-poc-rg` returns the job.

## Scenario 1 — Run against my own repo (User Story 1 / SC-001, SC-003)

```bash
curl -sS -X POST "<APP_URL>/api/build-runs" \
  -H 'Content-Type: application/json' \
  -d '{"repo_target":{"repository":"<owner>/<repo>","access_token":"<TOKEN>","test_command":"pytest -q"}}'
```
Expected: `201` with `repo_ref:"<owner>/<repo>"` and an `owner_key`; **no token field** in the response. Then poll:
```bash
curl -sS "<APP_URL>/api/build-runs/<build_run_id>"
```
Expected: within the time bound, `outcome:"passed"` and a `summary` reflecting the repo's actual tests. ✅ proves real fetch + real test execution, attributed to the repo.

## Scenario 2 — Two members, two repos, concurrently (User Story 2 / SC-002, SC-005)

Trigger two runs with **different** tokens/repos at the same time; poll both.
Expected: each run's `repo_ref`/results match its own repo; neither `owner_key` nor results bleed across; changing one selection mid-run does not affect the other. ✅ isolation.

## Scenario 3 — Private repo, entitled vs. not (User Story 3 / SC-004)

- Entitled token + private repo → run completes (`passed`/`failed` per its tests).
- Token **without** access → `403`/not-accessible, **no run created**, **no code fetched** (verify no `build_run_id` appears). ✅ refusal before fetch.

## Scenario 4 — Bounded & definitive outcomes (FR-009/FR-010, SC-006)

- Repo with a hanging test + small `RUN_TIMEOUT_SECONDS` → `outcome:"aborted"` within the bound (no indefinite hang).
- Repo with **no** tests → `outcome:"no_tests"` (distinct from `passed`).
- Kill the job mid-run (`az containerapp job execution` by name) → backend status poll resolves the run to `aborted` even without a callback. ✅ no false green.

## Scenario 5 — No regression to the existing flow (SC-007)

Trigger a build run **without** `repo_target` (the existing path / hello-world sim).
Expected: identical behavior to before this feature. ✅

## Secret-handling check (Article IX / FR-011/FR-015)

- Grep the run record, API responses, and app logs for the token value → **zero** occurrences.
- Confirm only `owner_key` (a hash) is persisted on the run. ✅

## Test suites (Article V)

```bash
cd workflow-poc
pytest test_repo_target.py test_repo_entitlement.py -q          # unit, <10ms each
pytest test_repo_test_executor.py -q                            # integration: real store + job trigger
pytest test_build_workflow_runner.py -q                         # integration: per-run override resolution
# UX: Cypress trigger flow via run-dev-clean.ps1 (cypress-real-events)
```
See [data-model.md](./data-model.md) and [contracts/](./contracts/) for field/contract details; implementation lives in `tasks.md`.
