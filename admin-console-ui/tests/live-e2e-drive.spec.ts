// Drives — and asserts — the full idea->build->production->bug-fix chain live, end to end.
//
// This is the companion to live-e2e-setup.spec.ts. Setup configures the console; this
// spec triggers the HITL-path scenario and then watches the backend run-state APIs prove
// each phase handoff actually fired against the real stack (real Discord SimHITL replies,
// real Jira, real monitoring):
//
//   intake   : ServiceNow incident -> DoR validation -> HITL checkpoint -> SimHITL reply
//              -> Jira issue created -> a BUILD run is spawned (jira_issue_id set)
//   build    : assignment -> AI planning -> dev HITL -> PR-review HITL -> DEPLOYING
//              -> a PRODUCTION run is spawned (build_run_id linked)
//   production: verification -> monitoring detects a defect -> a bug-fix intake is spawned
//              -> PRODUCTION_COMPLETE (Jira issue closed on clean completion)
//
// It is a LIVE drive, not a CI unit test: it needs the full harness running
// (python run_live_harness.py) plus vault-injected secrets, and it can take many minutes
// because it waits on real SLA timers, LLM calls, and deploys. It is therefore skipped
// unless LIVE_E2E_DRIVE=1 is set in the environment.
//
// Run (from admin-console-ui/, with the harness already up in another shell):
//   LIVE_E2E_DRIVE=1 npx playwright test tests/live-e2e-drive.spec.ts --project=chromium --headed --workers=1
// (Pin --project=chromium so the one shared backend chain is driven once, not once per browser.)
import { test, expect, type APIRequestContext } from '@playwright/test'

// ── Constants ───────────────────────────────────────────────────────────────────

const ADMIN_API_BASE_URL = 'http://localhost:8000'
const HITL_SCENARIO_NAME = 'hitl_path'

// The deployment status a build run reaches once both build HITL gates (dev-submitted-PR
// and PR-review-decision) have been answered by the SimHITL bots.
const BUILD_STATUS_DEPLOYING = 'DEPLOYING'
// The terminal status a production run reaches after verification + monitoring + any
// bug-fix loop complete cleanly.
const PRODUCTION_STATUS_COMPLETE = 'PRODUCTION_COMPLETE'

// Per-phase wait budgets. These are deliberately generous: the response SLA, real LLM
// planning, Discord reply round-trips, and a real container deploy all add latency.
const INTAKE_TO_BUILD_TIMEOUT_MS = 6 * 60 * 1000
const BUILD_TO_DEPLOYING_TIMEOUT_MS = 8 * 60 * 1000
const DEPLOYING_TO_PRODUCTION_TIMEOUT_MS = 4 * 60 * 1000
const PRODUCTION_TO_COMPLETE_TIMEOUT_MS = 10 * 60 * 1000
const POLL_INTERVAL_MS = 5 * 1000

// Total per-test budget must exceed the sum of the phase budgets it awaits.
const FULL_CHAIN_TEST_TIMEOUT_MS = 35 * 60 * 1000

// Only run when explicitly opted in — the whole stack and live secrets must be present.
const isLiveDriveEnabled = process.env.LIVE_E2E_DRIVE === '1'

// ── Run-state shapes (subset of the API responses we assert on) ─────────────────

interface BuildRun {
  build_run_id: string
  intake_ticket_id: string
  jira_issue_id: string
  workflow_status: string
}

interface ProductionRun {
  production_run_id: string
  build_run_id: string
  workflow_status: string
  defects_detected: string[]
  spawned_intake_run_ids: string[]
}

// ── Helpers ─────────────────────────────────────────────────────────────────────

/** GET a JSON array from the admin API, failing the test if the request is not OK. */
async function getJsonArray<ItemType>(request: APIRequestContext, path: string): Promise<ItemType[]> {
  const response = await request.get(`${ADMIN_API_BASE_URL}${path}`)
  expect(response.ok(), `GET ${path} returned ${response.status()}`).toBeTruthy()
  return (await response.json()) as ItemType[]
}

/** Return the set of existing build_run_ids so we can detect the NEW one our trigger creates. */
async function snapshotBuildRunIds(request: APIRequestContext): Promise<Set<string>> {
  const existingRuns = await getJsonArray<BuildRun>(request, '/api/build-runs')
  return new Set(existingRuns.map((run) => run.build_run_id))
}

/** Return the set of existing production_run_ids for the same new-run detection. */
async function snapshotProductionRunIds(request: APIRequestContext): Promise<Set<string>> {
  const existingRuns = await getJsonArray<ProductionRun>(request, '/api/production-runs')
  return new Set(existingRuns.map((run) => run.production_run_id))
}

// ── Test suite ───────────────────────────────────────────────────────────────────

test.describe('Live E2E Drive — full idea->build->production->bug-fix chain', () => {
  test.skip(!isLiveDriveEnabled, 'Set LIVE_E2E_DRIVE=1 and start the harness (run_live_harness.py) to run the live drive.')

  // Serial + single worker: the whole suite drives one shared backend chain.
  test.describe.configure({ mode: 'serial' })

  test('pre-flight — console is configured for SimHITL + SBRO before driving', async ({ request }) => {
    const response = await request.get(`${ADMIN_API_BASE_URL}/api/config`)
    expect(response.ok(), 'GET /api/config failed — is the admin API up?').toBeTruthy()
    const savedConfig = await response.json()

    // The setup spec must have run first (or startup_configure seeded the DB).
    expect(
      savedConfig.runtime?.conversation_policy?.sim_hitl_enabled,
      'SimHITL is not enabled — run live-e2e-setup.spec.ts first.'
    ).toBe(true)
    expect(savedConfig.jira?.project_key, 'Jira project key is not SBRO — run setup first.').toBe('SBRO')
  })

  test('full chain — trigger HITL path and watch every phase handoff fire', async ({ request }) => {
    test.setTimeout(FULL_CHAIN_TEST_TIMEOUT_MS)

    // Snapshot existing runs so we can unambiguously identify the ones THIS trigger creates.
    const buildRunIdsBefore = await snapshotBuildRunIds(request)
    const productionRunIdsBefore = await snapshotProductionRunIds(request)

    // ── Trigger intake: create the vague ServiceNow incident that forces a HITL checkpoint.
    const triggerResponse = await request.post(`${ADMIN_API_BASE_URL}/api/test/live-scenarios/${HITL_SCENARIO_NAME}`)
    expect(triggerResponse.status(), 'scenario trigger should return 201').toBe(201)
    const triggeredScenario = await triggerResponse.json()
    const createdIncidentNumber: string = triggeredScenario.incident_number
    expect(createdIncidentNumber, 'scenario response should carry an incident number').toBeTruthy()
    test.info().annotations.push({ type: 'incident', description: createdIncidentNumber })

    // ── intake -> build: a new build run appears with a Jira issue id, proving the
    //    DoR validation -> SimHITL reply -> Jira-create -> build-spawn handoff fired.
    let newBuildRun: BuildRun | undefined
    await expect
      .poll(
        async () => {
          const currentBuildRuns = await getJsonArray<BuildRun>(request, '/api/build-runs')
          newBuildRun = currentBuildRuns.find(
            (run) => !buildRunIdsBefore.has(run.build_run_id) && run.jira_issue_id.trim() !== ''
          )
          return newBuildRun?.jira_issue_id ?? ''
        },
        {
          message: 'Expected a new build run with a Jira issue id (intake->build handoff)',
          timeout: INTAKE_TO_BUILD_TIMEOUT_MS,
          intervals: [POLL_INTERVAL_MS],
        }
      )
      .not.toBe('')

    const newBuildRunId = newBuildRun!.build_run_id
    test.info().annotations.push({ type: 'build_run', description: `${newBuildRunId} jira=${newBuildRun!.jira_issue_id}` })

    // ── build -> DEPLOYING: both build HITL gates answered by the SimHITL bots.
    await expect
      .poll(
        async () => {
          const buildRuns = await getJsonArray<BuildRun>(request, '/api/build-runs')
          return buildRuns.find((run) => run.build_run_id === newBuildRunId)?.workflow_status ?? ''
        },
        {
          message: `Expected build run ${newBuildRunId} to reach ${BUILD_STATUS_DEPLOYING}`,
          timeout: BUILD_TO_DEPLOYING_TIMEOUT_MS,
          intervals: [POLL_INTERVAL_MS],
        }
      )
      .toBe(BUILD_STATUS_DEPLOYING)

    // ── DEPLOYING -> production: a production run linked to our build run is spawned.
    let newProductionRun: ProductionRun | undefined
    await expect
      .poll(
        async () => {
          const productionRuns = await getJsonArray<ProductionRun>(request, '/api/production-runs')
          newProductionRun = productionRuns.find(
            (run) => run.build_run_id === newBuildRunId && !productionRunIdsBefore.has(run.production_run_id)
          )
          return newProductionRun?.production_run_id ?? ''
        },
        {
          message: `Expected a production run linked to build ${newBuildRunId} (build->production handoff)`,
          timeout: DEPLOYING_TO_PRODUCTION_TIMEOUT_MS,
          intervals: [POLL_INTERVAL_MS],
        }
      )
      .not.toBe('')

    const newProductionRunId = newProductionRun!.production_run_id
    test.info().annotations.push({ type: 'production_run', description: newProductionRunId })

    // ── production -> COMPLETE: verification + monitoring + bug-fix loop finish cleanly.
    await expect
      .poll(
        async () => {
          const productionRuns = await getJsonArray<ProductionRun>(request, '/api/production-runs')
          return productionRuns.find((run) => run.production_run_id === newProductionRunId)?.workflow_status ?? ''
        },
        {
          message: `Expected production run ${newProductionRunId} to reach ${PRODUCTION_STATUS_COMPLETE}`,
          timeout: PRODUCTION_TO_COMPLETE_TIMEOUT_MS,
          intervals: [POLL_INTERVAL_MS],
        }
      )
      .toBe(PRODUCTION_STATUS_COMPLETE)

    // ── Final assertions on the completed production run: the monitoring->defect->bug-fix
    //    loop must have left evidence — a detected defect and a spawned bug-fix intake run.
    const finalProductionRuns = await getJsonArray<ProductionRun>(request, '/api/production-runs')
    const completedProductionRun = finalProductionRuns.find((run) => run.production_run_id === newProductionRunId)!
    expect(completedProductionRun.defects_detected.length, 'monitoring should have detected at least one defect').toBeGreaterThan(0)
    expect(
      completedProductionRun.spawned_intake_run_ids.length,
      'a bug-fix intake run should have been spawned from the detected defect'
    ).toBeGreaterThan(0)
  })
})
