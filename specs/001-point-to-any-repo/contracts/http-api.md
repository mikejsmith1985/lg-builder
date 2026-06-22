# Contract: HTTP API (additions)

Additions/changes to the FastAPI surface in `admin_console_api.py`. Existing routes are unchanged unless noted. All examples are illustrative; the access token is a secret and is never echoed back, logged, or persisted in plaintext (FR-011/FR-015).

## 1. Trigger a run against a chosen repository (extends `POST /api/build-runs`)

`start_build_run()` (`admin_console_api.py:3951`) gains an optional `repo_target` block. When present, the run targets that repository; when absent, behavior is identical to today (SC-007).

**Request**
```jsonc
POST /api/build-runs
{
  "intake_ticket_id": "…",          // existing fields unchanged
  "repo_target": {                   // NEW, optional
    "repository": "octocat/hello-world",   // or full https URL; normalized (R6)
    "access_token": "ghp_…",               // secret; used for entitlement + clone, never stored
    "branch_pattern": "{jira_id}",         // optional; inherits global default
    "test_command": "pytest -q"            // optional; auto-detected if omitted
  }
}
```

**Behavior**
1. Normalize `repository` → `host/owner/repo`; reject malformed/unsupported host → `400` (FR-002, R6).
2. **Entitlement precheck** with `access_token` (R5). On failure → `403` (or `404`-style "not found or not accessible", not distinguishing existence beyond entitlement) and **no run is created** (SC-004).
3. Compute `owner_key = sha256(salt||access_token)`; persist `RepoRunTarget` (no token) keyed by the new `build_run_id`.
4. Mint a single-use `CallbackGrant` for the run.
5. Create the run (`ASSIGNED`) as today; the runner will trigger the isolated executor.

**Admission (R8)**: the run is held in an in-process queue (token in memory only) and started when a concurrency slot frees; at capacity it is **queued, not rejected** (FR-016). Only a genuinely full queue (overload) returns `503`. `test_outcome` is `null` while queued/running and set when the job reports back. `test_status` exposes the live lifecycle: `queued` → `running` → `passed`/`failed`/`no_tests`/`aborted` (null for non-repo SDLC runs).

**Responses**
- `201` → `BuildRunResponse` (existing shape) + `repo_ref: "owner/repo"` and `owner_key`. **No token field.**
- `400` malformed repository identifier. `403` token not entitled to repository. `502` provider unreachable during precheck. `503` test-run queue full (retry shortly).

## 2. Result callback (new) `POST /api/build-runs/{build_run_id}/test-results`

Called **by the job runner** (R4), not the UI. Authenticated by the single-use callback token.

**Request**
```jsonc
POST /api/build-runs/{build_run_id}/test-results
Headers: X-Callback-Token: <single-use token>
{
  "outcome": "passed",            // passed | failed | no_tests
  "summary": "12 passed, 0 failed",
  "detail": "…token-redacted captured output…",
  "started_at": "2026-06-22T…Z",
  "finished_at": "2026-06-22T…Z"
}
```

**Behavior**: validate token matches the run's grant and is unused/unexpired (else `401`/`409`); record `TestRunResult` onto the run; mark grant `used`. Idempotent-safe: a second post is refused `409` (FR-012).

**Responses**: `200` accepted · `401` bad/expired token · `404` unknown run · `409` already reported.

## 3. List my runs (extends `GET /api/build-runs`)

`list_build_runs()` (`admin_console_api.py:3977`) gains optional `?owner_key=` to return only runs for one member (R2). Without it, behavior is unchanged.

**Response** items include `repo_ref`, `outcome`, `owner_key` — never a token.

## 4. Get a run (extends `GET /api/build-runs/{build_run_id}`)

`get_build_run()` (`admin_console_api.py:3988`) response includes the embedded `TestRunResult` (outcome/summary/detail_ref/repo_ref) when present.

## Cross-cutting guarantees
- No endpoint ever returns, logs, or stores the supplied `access_token` (Article IX, FR-011/FR-015).
- Every run reaches a terminal `outcome` (passed/failed/no_tests/aborted) — the status-poll fallback (R4) writes `aborted` if no callback arrives within the bound (SC-006).
- Unauthorized targets produce no run and no fetched code (SC-004).
