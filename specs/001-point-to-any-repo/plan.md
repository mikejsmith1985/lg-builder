# Implementation Plan: Point the Pipeline at Any Repository

**Branch**: `feature/point-to-any-repo` | **Date**: 2026-06-22 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/001-point-to-any-repo/spec.md`

## Summary

Make the target repository a **per-run parameter** instead of a single global setting, and execute each run's tests in an **isolated, ephemeral container** so any team member can point the pipeline at their own repository and run its own tests without colliding with anyone else. A member supplies a repository identifier plus an access token at trigger time; the token both authorizes access to that repository and serves as the run's identity/ownership key (per clarification: identity = supplied token). Validation happens before any code is fetched; execution happens in a throwaway Azure Container Apps **Job** (one container per run) so arbitrary repository code is isolated and time/resource-bounded; results are attributed to the run and the token-derived owner key, with the raw token never persisted.

## Technical Context

**Language/Version**: Python 3.11 (backend, `workflow-poc/`); TypeScript + React (UI, `admin-console-ui/`)

**Primary Dependencies**: FastAPI (HTTP), LangGraph (workflow orchestration + checkpointer), SQLite (`admin_console_store.py`), Azure Container Apps + `az` CLI (deploy + Jobs), GitHub REST API (repo access via supplied token). No new framework introduced — extends existing build flow (Article VII).

**Storage**: SQLite via `AdminConsoleStore`. New per-run target table `build_run_repo_targets` keyed by `build_run_id` (NOT new columns on the global `full_config` row — avoids the column-per-section gotcha). Raw access tokens are **never** stored; only a salted hash (owner key) is persisted.

**Testing**: pytest (backend, `workflow-poc/test_*.py`), three-layer per Constitution Article V — unit (mocked, <10ms), integration (real store + real job trigger against a disposable test repo), UX (Cypress for the trigger UI).

**Target Platform**: Linux container on Azure Container Apps (single app, scale-to-zero) + ephemeral ACA Jobs for per-run test execution.

**Project Type**: Web service (FastAPI backend + React admin console) with an asynchronous container-job execution sandbox.

**Performance Goals**: Setup-to-trigger under 2 min (SC-001); validation/refusal before any fetch (SC-004); every run reaches a definitive outcome within its time bound (SC-006). Job cold-start (image pull + clone + install) target < 90s for a typical small repo.

**Constraints**: Untrusted member code must not access other members' tokens/results or the shared service (FR-012); tokens are secrets handled zero-knowledge (Article IX); bounded execution with hard timeout + resource cap (FR-009); no regression to existing single-target build flow (SC-007).

**Scale/Scope**: Small team (single-digit to low-tens of concurrent runs). The shared app stays single-replica; per-run isolation is provided by separate job executions, not by scaling the app.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.* (No local `.specify/memory/constitution.md`; the governing Articles are the Forge Constitution in the global agent instructions.)

| Article | Gate | Status |
|---------|------|--------|
| I — Prime Directive (BEST route) | Isolated container-per-run (ACA Jobs) chosen over the POC in-process subprocess, despite more work. | ✅ PASS |
| II — Process Protection | No wildcard process kills; job lifecycle managed via `az containerapp job` by name, never `*`-matched. | ✅ PASS |
| III — Branching | Work on `feature/point-to-any-repo`; merge to `main` via PR only. | ✅ PASS |
| IV — Code Quality | Self-documenting names, `is_/has_` booleans, functions < 40 lines, guard clauses, purpose + doc comments. | ✅ PASS (enforced in implement) |
| V — Testing (three-layer) | Unit (mocked repo-resolution/entitlement/token-redaction), integration (real store + real job trigger), UX (Cypress trigger flow). Red→Green→Refactor. | ✅ PASS (planned) |
| VI — Documentation | Update `CHANGELOG.md` in the PR; spec tree is the per-feature artifact set. No ad-hoc status docs. | ✅ PASS (planned) |
| VII — Framework-First | Reuse ACA Jobs (platform sandbox), existing store/runner/orchestrator extension points, GitHub native token auth, LangGraph checkpointer. No custom sandbox/queue built. | ✅ PASS |
| VIII — Release (local pipeline) | Deploy via existing `deploy/aca/deploy.sh` + `az`; no GitHub Actions for release. Test execution via ACA Jobs is *not* a release pipeline. | ✅ PASS |
| IX — Vault Zero-Knowledge | Supplied token passed as a job execution secret; never logged, never persisted in plaintext; only a salted hash kept. | ✅ PASS |
| X — Verification & Proof | quickstart.md proves end-to-end against a real disposable repo; success measured by SC-001..007, not "200 OK". | ✅ PASS (planned) |
| XI — Output Restraint | Single dashboard file rule respected; no extra summary docs. | ✅ PASS |

**Result**: No violations. Complexity Tracking section omitted (nothing to justify).

## Project Structure

### Documentation (this feature)

```text
specs/001-point-to-any-repo/
├── plan.md              # This file
├── research.md          # Phase 0 output
├── data-model.md        # Phase 1 output
├── quickstart.md        # Phase 1 output
├── contracts/           # Phase 1 output (HTTP + job-runner contracts)
│   ├── http-api.md
│   └── job-runner.md
├── checklists/
│   └── requirements.md  # from /speckit-specify
└── tasks.md             # Phase 2 output (/speckit-tasks)
```

### Source Code (repository root)

```text
workflow-poc/
├── admin_console_models.py          # + RepoRunTarget model; BuildState gains repo-target fields
├── admin_console_store.py           # + build_run_repo_targets table (CRUD); migration in _ensure_schema
├── admin_console_api.py             # + repo target on POST /api/build-runs; + entitlement precheck;
│                                    #   + POST /api/build-runs/{id}/test-results callback endpoint
├── repo_target.py                   # NEW: repo identifier normalize/validate + owner-key hashing
├── repo_entitlement.py              # NEW: pre-execution authorization check (GitHub) for supplied token
├── repo_test_executor.py            # NEW: triggers an ACA Job execution per run; replaces hello-world
│                                    #   subprocess for real repos; polls status; handles timeout/abort
├── build_workflow_orchestrator.py   # inject repo_test_executor at the merge/deploy/execute node
├── build_workflow_runner.py         # resolve per-run target (override → fall back to global) each run
├── github_integration.py            # GithubPrPoller takes per-run repo+token (not just global)
└── test_*.py                        # unit + integration tests mirroring existing conventions

deploy/aca/
├── deploy.sh                        # + create/update the ACA Job (test-runner) alongside the app
├── job-runner/                      # NEW: ephemeral per-run test-runner container
│   ├── Dockerfile                   #   clone → detect/install → run tests → POST results
│   └── run_tests.sh                 #   bounded entrypoint; reads REPO_URL/TOKEN/CALLBACK as job secrets
└── (existing) Dockerfile, nginx.conf, supervisord.conf

admin-console-ui/
└── src/                             # trigger UI: repo identifier + token input; per-run results view
```

**Structure Decision**: Web service + ephemeral job sandbox. The FastAPI app remains the single control plane (single replica, scale-to-zero). Each run's untrusted test execution is offloaded to a **separate ACA Job execution** — this is what provides FR-005/FR-012 isolation without scaling the shared app (which would desync the in-memory config cache). Per-run target data lives in its own table keyed by `build_run_id`, mirroring the existing `build_workflow_runs`/`production_workflow_runs` pattern.

## Complexity Tracking

No constitution violations — section intentionally empty.
