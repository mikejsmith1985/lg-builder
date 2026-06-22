# Contract: Ephemeral Test-Runner Job

The per-run isolated executor (R3). One Azure Container Apps **Job execution** per run. Image built from `deploy/aca/job-runner/`. The backend (`repo_test_executor.py`) starts an execution with per-run inputs as **job secrets** and tears it down on completion.

## Inputs (provided as job execution env, secrets where marked)

| Var | Secret | Meaning |
|-----|--------|---------|
| `REPO_URL` | no | Canonical clone URL (`https://host/owner/repo.git`). |
| `REPO_BRANCH` | no | Resolved branch/ref to test. |
| `ACCESS_TOKEN` | **yes** | Supplied member token; used only to clone. Injected as a job secret; never echoed. |
| `TEST_COMMAND` | no | Optional explicit command; if empty, auto-detect. |
| `CALLBACK_URL` | no | `…/api/build-runs/{build_run_id}/test-results`. |
| `CALLBACK_TOKEN` | **yes** | Single-use grant token (R4). |
| `RUN_TIMEOUT_SECONDS` | no | Hard wall-clock bound (FR-009). |

## Entrypoint behavior (`run_tests.sh`)

1. **Clone** `REPO_URL@REPO_BRANCH` with `ACCESS_TOKEN` (token used in a credential helper, never written to a tracked file or printed). Shallow clone.
2. **Detect & install**: pick the ecosystem from manifest files (e.g. `requirements.txt`/`pyproject.toml` → pip; `package.json` → npm) unless `TEST_COMMAND` is set.
3. **Run tests** under a hard `timeout RUN_TIMEOUT_SECONDS …`:
   - exit 0 with collected tests → `outcome=passed` (or `failed` if assertions fail / non-zero).
   - no tests discovered → `outcome=no_tests` (FR-010).
   - timeout/kill → `outcome=aborted` (FR-009).
4. **Report**: `POST CALLBACK_URL` with `X-Callback-Token: CALLBACK_TOKEN` and the JSON in [http-api.md §2]. Output is **token-redacted** before sending (FR-011).
5. **Exit** with a code mirroring the outcome so the backend's status poll (R4) can resolve the run even if the callback POST fails.

## Isolation & safety guarantees (FR-012)

- One fresh container per run — no shared filesystem, env, or process with the app or other runs.
- The container holds only this run's token; it has no access to the app's SQLite, other members' tokens, or other runs' results.
- Network egress is limited to the provider host, the app callback URL, and the standard package registries needed to install dependencies (PyPI, npm); all other egress is denied (FR-012a). Detection/install for Python + Node; an optional supplied `TEST_COMMAND` overrides detection (FR-003a).
- Resource/time bounds enforced by `timeout` in-container **and** the ACA Job `replicaTimeout`/retry as a backstop; each execution runs under a fixed CPU/memory ceiling (default 1 vCPU / 2 GiB) — a memory breach yields `aborted`, never a false pass (FR-009).

## Failure → outcome mapping (no false green — Article X, SC-006)

| Condition | Outcome |
|-----------|---------|
| Tests pass | `passed` |
| Tests run, some fail / non-zero | `failed` |
| No tests discovered | `no_tests` |
| Timeout, OOM, killed | `aborted` |
| Clone/auth failure (token lost entitlement mid-flight) | `aborted` (with access-error detail) |
| Image pull failure / job never starts | `aborted` (resolved by backend status poll, R7) |

## Lifecycle management (Article II)

The backend references the job and its executions **by name**, never via wildcard; it never issues `*`-matched process/job kills. Completed executions are reaped per ACA Job retention settings.
