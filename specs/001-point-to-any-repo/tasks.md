---
description: "Task list for: Point the Pipeline at Any Repository"
---

# Tasks: Point the Pipeline at Any Repository

**Input**: Design documents from `specs/001-point-to-any-repo/`
**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/ (all present)
**Tests**: INCLUDED — Constitution Article V mandates three-layer TDD (Red → Green → Refactor). Unit tests are 100% mocked (<10ms); integration tests use real store + real job trigger against a disposable repo; UX uses Cypress with `cypress-real-events`.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependency on an incomplete task)
- **[Story]**: US1 / US2 / US3 (maps to spec.md user stories)
- All paths are repo-relative; backend lives in `workflow-poc/`, UI in `admin-console-ui/`, deploy in `deploy/aca/`.

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Scaffolding needed before any implementation.

- [ ] T001 Create the ephemeral test-runner scaffold directory `deploy/aca/job-runner/` with placeholder `Dockerfile` and `run_tests.sh` (empty, executable) per contracts/job-runner.md
- [ ] T002 [P] Add a `CHANGELOG.md` entry under "Unreleased" describing the per-run repo targeting feature (Article VI)
- [ ] T003 [P] Add shared pytest fixtures for a temporary `AdminConsoleStore` (in-memory/temp SQLite) and a fake GitHub HTTP client in `workflow-poc/conftest.py` (extend if it exists)

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Core data model, storage, executor seam, and job sandbox that ALL user stories build on.

**⚠️ CRITICAL**: No user story work can begin until this phase is complete.

- [X] T004 [P] Unit tests (write first, must FAIL) for repo identifier normalization + `owner_key` hashing in `workflow-poc/test_repo_target.py` (covers `owner/repo`, full https, trailing `.git`, host casing, unsupported host rejection — R6; stable salted hash — R2)
- [X] T005 [P] Implement `workflow-poc/repo_target.py`: `normalize_repository(identifier) -> (host, owner, repo)`, validation/reject, and `compute_owner_key(token) -> str` (salted SHA-256, never reversible) to make T004 pass
- [X] T006 [P] Add `RepoRunTarget` and `TestRunResult` models (and `outcome` enum: passed/failed/no_tests/aborted) in `workflow-poc/admin_console_models.py` per data-model.md
- [X] T007 Add `build_run_repo_targets` table + CRUD (`upsert_build_run_repo_target`, `get_build_run_repo_target`, `list_build_run_targets_by_owner_key`) and an additive `CREATE TABLE IF NOT EXISTS` migration in `workflow-poc/admin_console_store.py` (mirror the `build_workflow_runs` pattern; do NOT touch the global `full_config` row). Store NEVER persists the raw token (FR-015)
- [X] T008 [P] Store unit tests (write first, must FAIL) for the new table CRUD + "no token column exists" assertion in `workflow-poc/test_admin_console_store.py`
- [ ] T009 Add per-run target + result fields to `BuildState` and its `state_json` (de)serialization in `workflow-poc/schemas.py` (or the BuildState definition) so a run carries `repo_ref`, `owner_key`, and `TestRunResult`
- [X] T010 Implement `CallbackGrant` infra (mint single-use token bound to one `build_run_id`, with expiry; validate-and-consume) in `workflow-poc/admin_console_store.py` (+ helper in api) per data-model.md / R4
- [X] T011 Define the executor seam: an abstract `RepoTestExecutor` interface and inject it at the orchestrator execution node in `workflow-poc/build_workflow_orchestrator.py` (analogous to the optional `aca_deployment_service` injection), defaulting to the existing hello-world sim when no per-run target is present (SC-007)
- [X] T012 Implement `workflow-poc/repo_test_executor.py`: start one ACA Job execution per run with inputs/secrets per contracts/job-runner.md (pass a default `RUN_TIMEOUT_SECONDS=600`, caller-overridable — FR-009/Q4), then **poll execution status** (`az containerapp job execution show` by name — Article II, never wildcard) to detect crash/timeout → `aborted` (R4/R7)
- [X] T012a Implement a global concurrency cap with queuing (default ~5 concurrent executions; extras wait, none rejected) in `workflow-poc/repo_test_executor.py`, backed by the ACA Job parallelism setting where possible (FR-016/Q5)
- [X] T013 Implement the job container: `deploy/aca/job-runner/run_tests.sh` (clone with token via credential helper at the resolved branch — repo default branch when none supplied, FR-001a/Q2; auto-detect Python + Node else use supplied `TEST_COMMAND`, FR-003a/Q1; run under hard `timeout ${RUN_TIMEOUT_SECONDS:-600}`; map outcomes incl. `no_tests` when stack is undetected/uncovered; POST token-redacted results) + `deploy/aca/job-runner/Dockerfile`, per contracts/job-runner.md
- [X] T013a Restrict the job container's network egress to the provider host, the callback URL, and the standard package registries (PyPI/npm); deny all other egress (FR-012a/Q3) — configure in `deploy/aca/job-runner/Dockerfile`/entrypoint and/or the ACA Job network settings
- [X] T014 Extend `deploy/aca/deploy.sh` to build/push the test-runner image and create/update the ACA Job `dbai-test-runner` (by name) in the existing resource group/env, with the parallelism cap (T012a), default per-run `replicaTimeout` aligned to the 10-min default, a per-run **CPU/memory ceiling (default 1 vCPU / 2 GiB)** so a memory breach aborts the run (FR-009/U1), and retry backstop (Article VIII — local pipeline, no GitHub Actions)

**Checkpoint**: Data model, storage, executor seam, and job sandbox exist and are unit-tested. User stories can begin.

---

## Phase 3: User Story 1 — Member runs the pipeline against their own repository (Priority: P1) 🎯 MVP

**Goal**: A member supplies a repository + token at trigger time and gets that repo's own tests run against its own code, with results attributed to the repo — no admin re-config.

**Independent Test**: `POST /api/build-runs` with a `repo_target` for an accessible repo → run fetches that repo, runs its tests, and `GET /api/build-runs/{id}` returns a definitive outcome + `repo_ref` (quickstart Scenario 1).

### Tests for User Story 1 (write first, must FAIL)

- [X] T015 [P] [US1] Contract test for `POST /api/build-runs` with a `repo_target` block (201 + `repo_ref` + `owner_key`, **no token echoed**; 400 on malformed identifier) in `workflow-poc/test_admin_console_api.py` per contracts/http-api.md §1
- [X] T016 [P] [US1] Contract test for `POST /api/build-runs/{id}/test-results` callback (200 records result; 401 bad token; 404 unknown run) in `workflow-poc/test_admin_console_api.py` per contracts/http-api.md §2
- [ ] T017 [P] [US1] Integration test: trigger a run (no branch/command supplied) against a disposable repo with a passing test → tests the repo's **default branch** with **auto-detected** runner → callback recorded → `outcome:"passed"` with correct `repo_ref`; plus a case where the stack is undetected/uncovered → `outcome:"no_tests"` (FR-003a/FR-001a) in `workflow-poc/test_repo_test_executor.py`
- [ ] T018 [P] [US1] Regression test: a build run WITHOUT `repo_target` behaves exactly as today (hello-world sim path) in `workflow-poc/test_build_workflow_runner.py` (SC-007)

### Implementation for User Story 1

- [X] T019 [US1] Extend `start_build_run()` in `workflow-poc/admin_console_api.py` to accept optional `repo_target` (`repository`, `access_token`, optional `branch`/`ref`, optional `test_command`, optional `timeout_seconds`): normalize via repo_target.py, compute owner_key, persist `RepoRunTarget` (no token), mint `CallbackGrant`, create run — never store/return the token (depends on T005/T006/T007/T010)
- [ ] T020 [US1] Resolve the per-run target at run start in `workflow-poc/build_workflow_runner.py`: branch = supplied ref else the repo's **default branch** (FR-001a/Q2; not the Jira pattern); test command = supplied else auto-detect (FR-003a/Q1); timeout = supplied else 600s (Q4); pass repo/branch/token/command/timeout to the executor (depends on T011/T012)
- [ ] T021 [US1] No-regression guard for the legacy SDLC PR-gated path: the member test-run path does NOT poll for a PR (no FR requires it), so ensure `GithubPrPoller` still reads the GLOBAL config unchanged for the existing SDLC build flow and is simply bypassed when a `repo_target` is present, in `workflow-poc/github_integration.py` + `build_workflow_runner.py` (SC-007/M1). If a future requirement gates a member run on a PR, scope that separately.
- [X] T022 [US1] Implement the callback endpoint `POST /api/build-runs/{id}/test-results` in `workflow-poc/admin_console_api.py` (validate-and-consume grant, record `TestRunResult` onto BuildState)
- [X] T023 [US1] Surface results: include embedded `TestRunResult` (outcome/summary/detail_ref/repo_ref) in `get_build_run()` response in `workflow-poc/admin_console_api.py`
- [ ] T024 [US1] Token redaction + validation/error handling on the trigger path (malformed identifier → 400; provider unreachable → 502) and ensure no token in logs (Article IX)

**Checkpoint**: MVP — a member can point at an accessible repo and get real, attributed test results. STOP & validate via quickstart Scenario 1.

---

## Phase 4: User Story 2 — Two members target different repositories at the same time (Priority: P1)

**Goal**: Concurrent runs against different repos stay fully isolated — selection, credentials, and results never cross; one member's change never affects another's run.

**Independent Test**: Two concurrent runs with different tokens/repos → each result matches its own repo; `?owner_key=` returns only that member's runs; a second callback for a run is refused (quickstart Scenario 2).

### Tests for User Story 2 (write first, must FAIL)

- [ ] T025 [P] [US2] Concurrency integration test: two simultaneous runs (different repos/tokens) → no cross-contamination of `repo_ref`/results/`owner_key` in `workflow-poc/test_repo_test_executor.py` (SC-002/SC-005)
- [ ] T026 [P] [US2] Single-use callback test: a second POST to `/test-results` for the same run → 409; expired grant → 401 in `workflow-poc/test_admin_console_api.py` (FR-012)
- [ ] T027 [P] [US2] "My runs" test: `GET /api/build-runs?owner_key=…` returns only that owner's runs in `workflow-poc/test_admin_console_api.py`

### Implementation for User Story 2

- [ ] T028 [US2] Enforce single-use + expiry on `CallbackGrant` consumption in the callback endpoint (`workflow-poc/admin_console_api.py`) so a hostile repo cannot post for another run (depends on T010/T022)
- [ ] T029 [US2] Add `?owner_key=` filter to `list_build_runs()` in `workflow-poc/admin_console_api.py` backed by `list_build_run_targets_by_owner_key` (T007)
- [ ] T030 [US2] Assert no global-config mutation on the per-run path (the trigger writes only `build_run_repo_targets`, never `full_config`) — add a guard/test in `workflow-poc/test_build_workflow_runner.py` (FR-006)
- [ ] T031 [US2] Ensure each job execution receives ONLY its own run's token/grant (no shared env) in `workflow-poc/repo_test_executor.py` (FR-012)
- [ ] T031b [P] [US2] Concurrency-cap test: with the cap set low, requests beyond the cap are queued (not rejected) and every queued run still reaches a definitive outcome in `workflow-poc/test_repo_test_executor.py` (FR-016/Q5)
- [ ] T031c [P] [US2] Hostile-repository test: run a deliberately malicious/abusive repo (e.g., attempts secret exfiltration, fork-bomb/resource exhaustion, network egress to a disallowed host) and assert it CANNOT read another run's token/results, cannot reach denied egress, and is bounded to `aborted` without degrading the service in `workflow-poc/test_repo_test_executor.py` (SC-005/FR-012/FR-012a/G1)

**Checkpoint**: Concurrent multi-member use is isolated and verified.

---

## Phase 5: User Story 3 — Targeting a private repository the member is entitled to (Priority: P2)

**Goal**: Private repos work when the supplied token is entitled, and are refused (before any fetch) when it is not — without leaking repo existence beyond entitlement.

**Independent Test**: Entitled token + private repo → run completes; unentitled token → refused with no run created and no code fetched (quickstart Scenario 3 / SC-004).

### Tests for User Story 3 (write first, must FAIL)

- [X] T032 [P] [US3] Unit tests for the entitlement precheck (200 → allow; 401/403/404 → refuse with non-disclosing message) in `workflow-poc/test_repo_entitlement.py` (mocked GitHub)
- [ ] T033 [P] [US3] Integration test: unentitled token → `403`/not-accessible, NO `build_run_id` created, NO clone attempted in `workflow-poc/test_admin_console_api.py` (SC-004)

### Implementation for User Story 3

- [X] T034 [P] [US3] Implement `workflow-poc/repo_entitlement.py`: `check_entitlement(host, owner, repo, token) -> Result` via GitHub REST (`GET /repos/{owner}/{repo}`), mapping 401/403/404 to a single non-disclosing refusal (R5)
- [ ] T035 [US3] Wire the entitlement precheck into `start_build_run()` BEFORE persisting the target or creating the run, so unauthorized targets never persist/fetch (`workflow-poc/admin_console_api.py`) (depends on T019/T034)
- [ ] T036 [US3] Map mid-flight clone/auth failure (token lost access) to `outcome:"aborted"` with an access-error detail in `deploy/aca/job-runner/run_tests.sh` + executor status handling (`workflow-poc/repo_test_executor.py`)

**Checkpoint**: Private-repo support with correct, non-leaky authorization.

---

## Phase 6: Polish & Cross-Cutting Concerns

- [ ] T037 [P] [US1] UI: add repository identifier + access-token input to the run-trigger surface in `admin-console-ui/src/` (token field is write-only, never rendered back)
- [ ] T038 [P] [US1] UI: per-run results view showing `repo_ref` + outcome, and a "my runs" filter using `owner_key`, in `admin-console-ui/src/`
- [ ] T039 [US2] UX test (Cypress + `cypress-real-events`, via `run-dev-clean.ps1`): trigger a run from the UI and see a real outcome (Article V)
- [ ] T040 [P] Secret-handling audit: grep run records, API responses, and logs for the token value → zero occurrences; add a test asserting redaction (quickstart "Secret-handling check", Article IX)
- [ ] T041 [P] Operational note + handling for image-pull/`ImagePullFailure` → surfaced as `aborted`, not silent pass, documented near `repo_test_executor.py` (R7, Article X)
- [ ] T042 Run the full quickstart.md validation (Scenarios 1–5 + secret check) against the deployed app + job and record evidence (Article X)
- [ ] T043 [P] Update `CHANGELOG.md` with the final behavior summary before opening the PR (Article VI)

---

## Dependencies & Execution Order

### Phase dependencies
- **Setup (P1)** → no deps.
- **Foundational (P2)** → after Setup; **blocks all user stories**.
- **US1 (P3)** → after Foundational. **MVP.**
- **US2 (P4)** → after Foundational; builds on US1's trigger/callback (T028 depends on T022).
- **US3 (P5)** → after Foundational; T035 depends on US1's T019.
- **Polish (P6)** → after the targeted stories.

### Within each story
- Tests written first and FAIL before implementation (Red → Green → Refactor).
- Models → store → services → endpoints → integration.

### Parallel opportunities
- Setup: T002, T003 in parallel.
- Foundational: T004, T006, T008 in parallel; T005 after T004; T007 before T008's CRUD assertions; T011–T014 can progress alongside model work (different files).
- US1 tests T015–T018 in parallel; US2 tests T025–T027 in parallel; US3 tests T032–T033 in parallel.
- Polish: T037, T038, T040, T041, T043 in parallel.

---

## Parallel Example: User Story 1 tests

```bash
# Launch US1 tests together (all must FAIL first):
Task: "Contract test POST /api/build-runs with repo_target in workflow-poc/test_admin_console_api.py"
Task: "Contract test callback endpoint in workflow-poc/test_admin_console_api.py"
Task: "Integration test run→passed in workflow-poc/test_repo_test_executor.py"
Task: "Regression test no-repo_target path in workflow-poc/test_build_workflow_runner.py"
```

---

## Implementation Strategy

### MVP first (US1 only)
1. Phase 1 Setup → 2. Phase 2 Foundational (CRITICAL) → 3. Phase 3 US1 → 4. STOP & validate quickstart Scenario 1 → 5. Deploy/demo.

### Incremental delivery
Foundational → US1 (MVP, point at any accessible repo) → US2 (multi-member isolation) → US3 (private repos) → Polish (UI + UX + audits). Each story is independently testable and adds value without breaking the previous.

---

## Notes
- [P] = different files, no incomplete dependency.
- The raw access token is never persisted, logged, or returned — only the salted `owner_key` (FR-011/FR-015, Article IX).
- Every run must reach a terminal outcome (passed/failed/no_tests/aborted); the status-poll fallback guarantees no hang (SC-006).
- Commit after each task or logical group; merge the feature via PR to `main` (Article III).
