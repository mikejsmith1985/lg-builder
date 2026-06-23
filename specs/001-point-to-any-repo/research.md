# Phase 0 Research: Point the Pipeline at Any Repository

All Technical Context unknowns are resolved below. Each entry: Decision · Rationale · Alternatives considered.

## R1 — Per-run target vs. global config

**Decision**: Store the target repository per run in a new `build_run_repo_targets` table keyed by `build_run_id`, resolved at run time with fallback to the existing global `BuildWorkflowConfig` (override → global). Do **not** add columns to the global `full_config` row.

**Rationale**: The global single-row config is the established collision point (one `is_active=1` row; concurrent writers clobber each other — confirmed in the concurrency review and `admin_console_store.py` `upsert_full_config`). The codebase already isolates per-run data in `build_workflow_runs`/`production_workflow_runs` keyed by run id (`admin_console_store.py:196-205`). Mirroring that pattern satisfies FR-005/FR-006 with no new infrastructure (Article VII) and keeps the existing single-target flow working unchanged (SC-007).

**Alternatives considered**: (a) Extend `BuildWorkflowConfig` to a map of repos — rejected: still a single global row, still collides, and the "column-per-section gotcha" makes it brittle. (b) Per-user config rows — rejected: there is no user/account system; identity is the supplied token (clarification B), so per-run is the correct grain.

## R2 — Identity & isolation from a supplied token (clarification B)

**Decision**: Identity/ownership = a salted SHA-256 **owner key** derived from the supplied access token (`owner_key = sha256(salt || token)`), stored on the run. The raw token is held only in memory for the duration of triggering the job, passed to the job as a secret, and then dropped. The owner key isolates and attributes runs; it is non-reversible.

**Rationale**: Satisfies FR-013/FR-015 — gives a stable per-member key for isolation/attribution without a login system and without persisting the secret (Article IX). A hash lets the UI group "my runs" (same token → same owner key) while leaking nothing.

**Alternatives considered**: (a) Store the token to identify the owner — rejected: violates Article IX / FR-015. (b) Random per-run id only — rejected: loses cross-run "my runs" grouping the member needs. (c) Real accounts/SSO — rejected by clarification (Option B chosen; out of scope).

## R3 — Where untrusted repo tests execute (the sandbox)

**Decision**: Execute each run's tests in an **ephemeral Azure Container Apps Job** execution — one container per run, started on demand, with the platform's `replicaTimeout`/retry as the hard bound. A single pre-built "test-runner" image (`deploy/aca/job-runner/`) clones the repo with the supplied token, detects and installs the project, runs its tests, and reports results back. The current in-process subprocess (`build_code_execution.py`, `SIM_BUILD_MODE`) stays for the hello-world simulation but is **not** used for real member repos.

**Rationale**: Running arbitrary member code in the shared app process would expose other members' tokens/results and could crash the shared service (FR-012) — unacceptable. ACA Jobs are the framework-native primitive for isolated, bounded, on-demand container execution (Article VII), keep execution in the same Azure/"container environment" the team already uses, and give OS-level isolation + a configurable timeout (FR-009). The app stays single-replica (no config-cache desync).

**Alternatives considered**: (a) In-process subprocess (today's path) — rejected: no isolation, shared secrets, can hang the service. (b) Docker-in-Docker inside the app container — rejected: ACA doesn't support privileged DinD cleanly; reinvents the Jobs primitive (Article VII). (c) Delegate to the repo's own GitHub Actions — rejected: "any repo" includes repos with no CI configured, and it moves execution out of the controlled environment; brushes Article VIII. (d) Forge adaptive build env (`environment_run`) — rejected: it's a local/developer-machine tool, not a multi-member shared trigger surface.

## R4 — How job results get back (no shared DB)

**Decision**: The job **POSTs results** to a new callback endpoint `POST /api/build-runs/{build_run_id}/test-results` authenticated by a short-lived, single-use **callback token** minted when the job is triggered and bound to that run. The backend also **polls job execution status** (`az containerapp job execution show`) as a fallback to detect crash/timeout/abort (FR-006/FR-009) so a job that dies without posting still resolves to a definitive outcome (SC-006).

**Rationale**: The app's SQLite is local to the app container and not shared with the job, so a callback is the simplest reliable channel. The single-use callback token prevents a hostile repo's code from posting fake results for other runs (FR-012). Status polling guarantees no run hangs even if the callback never arrives.

**Alternatives considered**: (a) Shared volume/DB — rejected: ACA Jobs don't share the app's local SQLite; adds infra. (b) Poll-only (parse job logs) — rejected: brittle parsing; callback gives structured results. (c) Callback-only — rejected: a crashed job never calls back, violating SC-006; hence the poll fallback.

## R5 — Pre-execution entitlement check

**Decision**: Before creating the run/job, call the GitHub REST API with the supplied token to confirm the token can read the requested repository (e.g., `GET /repos/{owner}/{repo}` returns 200). Refuse with a clear message on 401/403/404 **without** revealing whether a private repo exists beyond what the token is allowed to know (FR-002/FR-007, SC-004).

**Rationale**: Cheapest correct gate — the same token that will clone is the token that proves entitlement; one lightweight call refuses unauthorized runs before any code is fetched (SC-004). Reuses the existing GitHub REST integration pattern (`github_integration.py`).

**Alternatives considered**: (a) Skip and let the clone fail — rejected: wastes a job spin-up and leaks failure detail; SC-004 wants refusal *before* fetch. (b) GitHub App installation introspection — rejected: members supply their own PATs/tokens (clarification B), not an app install.

## R6 — Repo identifier normalization

**Decision**: Accept `https://github.com/<owner>/<repo>(.git)` and `<owner>/<repo>` shorthand; normalize to a canonical `owner/repo` + host. Reject anything that doesn't resolve to a supported host (GitHub, the only integrated provider). Edge cases (trailing `.git`, host casing) normalized predictably (spec Edge Cases).

**Rationale**: Predictable validation (spec edge case) and prevents SSRF-style targeting of unintended hosts by constraining to the integrated provider (out-of-scope: other providers).

**Alternatives considered**: Free-form URL passthrough — rejected: invites unsupported hosts and ambiguous parsing.

## R7 — Image-pull rate limit risk (operational)

**Decision**: Build/push the test-runner image once to the same registry the app uses; ACA Job executions pull it on cold start. Document the Docker Hub unauthenticated pull-rate-limit risk (known issue) as an operational note and prefer the project registry; `az containerapp job execution` failures from `ImagePullFailure` are surfaced as an aborted run, not a silent pass.

**Rationale**: Memory of prior 429 `ImagePullFailure` incidents on ACA. Surfacing pull failures as explicit aborts upholds SC-006 / Article X (no false green).

**Alternatives considered**: Build per-run — rejected: far slower, more rate-limit exposure.

## R8 — Admission control: reconciling FR-016 (queue) with FR-015 (never persist the token)

**Tension**: FR-016 says *queue* (don't reject) at capacity; FR-015 says *never persist* the access token. A job needs the token to clone, and the token only arrives in the trigger request — so to queue a run for later start you must retain its token for the wait, which fights FR-015's intent.

**Decision (Option B)**: An **in-process admission queue** (`repo_run_queue.RepoRunQueue`). The trigger enqueues the run *with its token held in memory only* and returns; a drainer (inline after trigger, after each result callback, and a periodic lifespan tick) starts queued runs as a slot frees, then drops the token. The token is **never written to the DB, a log, or any durable store** — the in-memory window simply widens to include the wait, which satisfies FR-015's actual bar ("memory-only, never persisted") while delivering FR-016 (queue, not reject). The real concurrency cap is a **DB-backed in-flight count** (`count_in_flight_repo_runs`: started, unfinished, unexpired) so it's correct across the separate API and runner processes; the executor's own counter is disabled. Only a genuinely **full queue** (overload) returns 503. Crash safety: in-memory queued runs are lost on restart, but the runner's expiry sweep aborts any run with no result, so nothing hangs (SC-006).

**Rationale**: Single-replica app → an in-process queue needs no broker or cross-replica coordination. Moving job-start off the request path also removes seconds of `az`-start latency from the trigger response.

**Alternatives considered**: (A) `503` + client retry — simplest, strict FR-015, but not a server-side queue; fine at POC scale, kept as the fallback. (C) GitHub App / short-lived per-job credentials — the *scalable* answer (no durable member secret, enabling a durable shared queue at multi-replica scale), deferred as the B'+C hardening. The staged path is **A → B (now) → B'+C (scale)**; B's enqueue→drainer→executor interface is unchanged at scale — only the queue's backing store and the credential source change.

## R9 — How the app starts the ACA Job (managed identity, not az CLI)

**Problem found at deploy time**: the first executor (`AcaJobRepoTestExecutor`) shells out to `az containerapp job start`, but the app container has **no az CLI and no Azure identity** — so real runs would fail. (The subscription also blocks ACR Tasks, so images are built locally and pushed to ACR via `az acr login`.)

**Decision**: Start Job executions from the app via its **system-assigned managed identity** using the Azure SDK (`azure-mgmt-appcontainers` + `azure-identity`), not the CLI. The SDK call is isolated behind a narrow `JobControlClient` seam (`start_job_execution(env)` / `get_execution_status(name)`), so `ManagedIdentityJobExecutor` is fully unit-tested with a fake and the real `AzureSdkJobControlClient` is a thin, lazily-imported adapter (the module loads fine without `azure` installed — tests and sim mode don't need it). Per-run inputs (incl. the token) are passed as a per-execution **env override** on `begin_start`; no secret ever lives in the container. `deploy.sh` (`REPO_TEST_MODE=aca`) assigns the identity, grants it rights to start the Job, and sets `REPO_TEST_JOB_NAME`/`REPO_TEST_RESOURCE_GROUP`/`AZURE_SUBSCRIPTION_ID`. The factory prefers this executor when a subscription id is present, falls back to the az-CLI executor when only job+rg are set (local dev with az), and to sim otherwise.

**Verification caveat**: the per-execution override container `name` must match the Job's container name (configurable via `REPO_TEST_JOB_CONTAINER`); the first real execution should be confirmed and the name adjusted if needed. Until then, prod runs in **sim** mode (which needs no Azure identity).

**First real-run findings (2026-06-23)**: (1) the Portal Contributor grant silently didn't save — created it via ARM REST instead (`az role assignment create/list` fails with `MissingSubscription` for a personal MSA, but `az rest` PUT to the roleAssignments API with the object-id works since the account has Owner). (2) `begin_start` rejected the env-override container with `ContainerAppImageRequired` — Azure does NOT inherit the Job's image; the override container must also carry an `image`. Fixed: the executor resolves the Job's own image (via `jobs.get`) and includes it in the template (`build_execution_template`), overridable via `REPO_TEST_JOB_IMAGE`.

**Alternatives considered**: install az CLI in the app image (heavy, fragile, still needs an identity) — rejected in favor of the SDK + MI.

## Open questions

None. All Technical Context unknowns resolved; spec has no remaining `[NEEDS CLARIFICATION]`.
