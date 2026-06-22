# Phase 1 Data Model: Point the Pipeline at Any Repository

Derived from spec Key Entities + Functional Requirements. Storage is SQLite via `AdminConsoleStore`.

## Entity: RepoRunTarget

The per-run target a member points at. Stored in a **new** table `build_run_repo_targets`, keyed 1:1 by `build_run_id` (mirrors `build_workflow_runs`). **Never** stores the raw access token.

| Field | Type | Notes / Validation |
|-------|------|--------------------|
| `build_run_id` | TEXT PK | Foreign-equivalent to `build_workflow_runs.build_run_id`. |
| `host` | TEXT | Normalized provider host; must be a supported provider (GitHub). (R6) |
| `owner` | TEXT | Repo owner/org, normalized lowercase. Required. |
| `repo` | TEXT | Repo name, `.git` stripped. Required. |
| `branch_pattern` | TEXT | Optional; default inherits global `github_branch_pattern` (`{jira_id}`). |
| `owner_key` | TEXT | `sha256(salt || token)` — identity/ownership key (R2). Indexed for "my runs". Required. |
| `test_command` | TEXT | Optional override for how to run the repo's tests; default = auto-detect in the runner. |
| `created_at` | TEXT (ISO-8601) | Set on insert. |

**Excluded by design**: the raw access token (FR-015 — held in memory only, passed to the job as a secret, then dropped).

**Validation rules**:
- `host`/`owner`/`repo` come from normalizing the supplied identifier (R6); reject if not a supported host or not parseable (FR-002).
- `owner_key` required — a run cannot exist without an identity (FR-013).
- Insert occurs only **after** the entitlement precheck passes (R5) so unauthorized targets never persist (SC-004).

## Entity: TestRunResult

The outcome reported back by the job (or synthesized on timeout/abort). Persisted onto the run's existing `state_json` (BuildState) — no separate table needed.

| Field | Type | Notes |
|-------|------|-------|
| `outcome` | ENUM | `passed` \| `failed` \| `no_tests` \| `aborted`. Exhaustive (FR-010, SC-006). |
| `summary` | TEXT | Human-readable one-line result (e.g., "12 passed, 1 failed"). |
| `detail_ref` | TEXT | Pointer/excerpt of captured test output (token-redacted, FR-011). |
| `started_at` / `finished_at` | TEXT | For duration + timeout bound (FR-009). |
| `executor` | TEXT | `aca-job` (real repo) \| `sim` (hello-world). |
| `repo_ref` | TEXT | `owner/repo@resolved-branch` for attribution (FR-004). |

**State transitions** (outcome):
```
(run created) → running → passed | failed | no_tests        # via callback (R4)
running → aborted                                            # via timeout / status-poll fallback (R4)
```
`aborted` also covers job ImagePullFailure / crash (R7). Once terminal, results are immutable; a repeat run is a new `build_run_id` (spec edge case).

## Entity: CallbackGrant (transient)

A short-lived, single-use token authorizing one job to post results for exactly one run (R4). Not a durable domain entity — minted at trigger, validated once, then invalidated.

| Field | Type | Notes |
|-------|------|-------|
| `build_run_id` | TEXT | The only run this grant may post to. |
| `callback_token` | TEXT | Random, single-use; compared on the callback endpoint. |
| `expires_at` | TEXT | Bound to the run's max duration. |
| `used` | BOOL | Set true on first successful post; subsequent posts refused (FR-012). |

Stored alongside the run (in `state_json` or a small `build_run_callbacks` table); never returned to the UI.

## Relationships

```
build_workflow_runs (1) ──1:1── (1) build_run_repo_targets   [build_run_id]
build_workflow_runs (1) ──has── (1) TestRunResult            [embedded in state_json]
build_workflow_runs (1) ──has── (0..1) CallbackGrant         [transient, per active run]
build_run_repo_targets (N) ──grouped by── owner_key          ["my runs" for one member]
```

## Resolution rule (override → global)

At run start (`build_workflow_runner.py`), resolve the effective target:
```
target = store.get_build_run_repo_target(build_run_id)
repo   = target.repo_url      if target else global_config.github_repo_url
token  = in_memory_supplied_token (per-run)  # never read from global for member runs
branch = target.branch_pattern if target and target.branch_pattern else global_config.github_branch_pattern
```
Absent a per-run target, behavior is identical to today (SC-007 — no regression).

## Migration

Add to `AdminConsoleStore` schema bootstrap (`_ensure_schema`), following the additive `CREATE TABLE IF NOT EXISTS` + `ADD COLUMN`-if-missing pattern already used (`admin_console_store.py:308-337`). New table only — the global `full_config` row is untouched (avoids the column-per-section gotcha).
