# Feature Specification: Point the Pipeline at Any Repository

**Feature Branch**: `feature/point-to-any-repo`
**Spec Directory**: `specs/001-point-to-any-repo`
**Created**: 2026-06-22
**Status**: Draft
**Input**: User description: "yes allowing the user to just point to any repo is the right solution please implement this now"

## Summary

Today the system operates against a single, operator-configured target repository that everyone shares. This feature lets any team member point the pipeline at a repository of their own choosing and run that repository's own tests against its own code — turning the one-off "hello world" demonstration into a repeatable, self-service capability that works for arbitrary repositories. Each member's run must be independent of everyone else's, so two people targeting two different repositories at the same time never interfere with one another's configuration, credentials, or results.

## Clarifications

### Session 2026-06-22

- Q: How does the runner determine which tests to run? → A: Auto-detect Python + Node, with an optional caller-supplied `test_command` override.
- Q: Which branch/ref does a run test by default? → A: The repository's default branch, with an optional caller-supplied branch/ref.
- Q: What network egress is allowed during a run? → A: Provider host + callback URL + standard package registries (PyPI/npm); other egress denied.
- Q: Default hard execution timeout? → A: 10 minutes, caller-overridable.
- Q: How are concurrent runs capped? → A: Global concurrency cap with queuing (default ~5 concurrent; extras queue).

## User Scenarios & Testing *(mandatory)*

### User Story 1 — A team member runs the pipeline against their own repository (Priority: P1)

A developer wants to validate their own codebase through the pipeline the way the team validated "hello world," without an administrator re-wiring the shared configuration first.

**Why this priority**: This is the core of the request ("just point to any repo"). Without it, the feature delivers nothing. It is independently valuable and demonstrable on its own.

**Independent Test**: Provide a repository identifier for a repository the member can access, trigger a run, and confirm that the run fetches that repository's code, executes that repository's tests, and reports pass/fail results scoped to that repository — without altering any shared/global setting.

**Acceptance Scenarios**:

1. **Given** a member with access to a repository, **When** they specify that repository as the target and trigger a run, **Then** the run operates against that repository's code and its tests, and the results identify which repository they belong to.
2. **Given** a repository identifier the member is not authorized to access, **When** they trigger a run, **Then** the system refuses the run with a clear, actionable message and starts no execution.
3. **Given** a malformed or non-existent repository identifier, **When** they trigger a run, **Then** the system rejects it before execution with a clear validation message.

### User Story 2 — Two members target different repositories at the same time (Priority: P1)

Two developers independently point the pipeline at two different repositories and trigger runs in the same window.

**Why this priority**: The team has more than one developer; the existing single shared configuration row means concurrent users currently overwrite each other. Isolation is what makes "any repo" usable by a team rather than one person at a time.

**Independent Test**: Two members each select a different repository and trigger runs concurrently; confirm each run uses only its own repository, its own credentials, and its own results, and that neither member's selection changes what the other sees or runs.

**Acceptance Scenarios**:

1. **Given** member A targeting repository X and member B targeting repository Y, **When** both trigger runs at the same time, **Then** each run executes against the correct repository and the two runs' results never mix.
2. **Given** member B changes their repository selection while member A's run is in progress, **When** A's run continues, **Then** A's run is unaffected by B's change.

### User Story 3 — Targeting a private repository the member is entitled to (Priority: P2)

A member points the pipeline at a private repository they own or are entitled to, and the system obtains the access it needs for that specific repository.

**Why this priority**: Most real team codebases are private. Public-only support would make the feature a demo rather than a working tool, but P1 can be demonstrated against an accessible repository first.

**Independent Test**: Provide a private repository the member is entitled to, trigger a run, and confirm the run fetches and tests it; provide a private repository the member is not entitled to and confirm the run is refused.

**Acceptance Scenarios**:

1. **Given** a private repository the member is entitled to, **When** they trigger a run, **Then** the run completes against that repository.
2. **Given** a private repository the member is not entitled to, **When** they trigger a run, **Then** the run is refused without exposing whether the repository exists beyond what the member is allowed to know.

### Edge Cases

- A repository has no tests, or the test step produces no results — the run must finish with an unambiguous "no tests found / nothing to report" outcome rather than a false pass or a hang.
- A repository's tests run too long, hang, or consume excessive resources — the run must be bounded and terminated with a timeout/abort outcome, and must not block other members' runs.
- A repository's code is hostile or buggy in a way that would crash or corrupt the run environment — one member's run must not be able to read another member's credentials/results or destabilize the shared service.
- Access to a repository is revoked between selection and execution — the run must fail cleanly with an access error.
- The same member triggers repeat runs against the same repository — results from each run are distinguishable and one does not overwrite the other.
- A repository identifier is provided in an unexpected but valid form (e.g., with or without a trailing suffix, different host casing) — the system normalizes or rejects it predictably.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: A member MUST be able to specify, at the time of triggering a run, the repository the run should operate against, by providing a repository identifier.
- **FR-001a**: A run MUST test the repository's default branch when no branch/ref is supplied, and MUST test a caller-supplied branch/ref when one is given. The existing Jira-pattern branch behavior applies only to the existing SDLC build flow, not to ad-hoc member-supplied runs.
- **FR-002**: The system MUST validate the supplied repository identifier and the member's authorization to access it before starting any execution, and MUST refuse the run with a clear message if either check fails.
- **FR-003**: A run MUST fetch and operate on the code of the specified repository, and MUST execute that repository's own tests against that repository's own code.
- **FR-003a**: The runner MUST auto-detect and run tests for Python and Node repositories, and MUST accept an optional caller-supplied test command that, when provided, overrides auto-detection (enabling any other stack). A repository whose stack is neither detected nor covered by a supplied command resolves to the `no tests` outcome (FR-010), not a failure.
- **FR-004**: Run results MUST be attributable to the specific repository and the specific run that produced them, so a member can tell which results belong to which repository.
- **FR-005**: Concurrent runs targeting different repositories MUST be isolated from one another: one member's repository selection, credentials, and results MUST NOT alter or leak into another member's run.
- **FR-006**: Selecting or changing a repository target for one run MUST NOT change the target of any other member's in-progress or future run, and MUST NOT mutate a single shared global setting that everyone depends on.
- **FR-007**: The system MUST support targeting private repositories that the requesting member is entitled to access, obtaining the access needed scoped to that repository only.
- **FR-008**: The system MUST NOT require an administrator to manually re-configure a shared target before a member can run against a new repository.
- **FR-009**: A run's test execution MUST be bounded by both a time limit and a resource limit so that a non-terminating, failing, or resource-heavy repository cannot hang or degrade the service or other members' runs. The default hard time bound is 10 minutes per run, overridable by the caller; exceeding it yields the `aborted` outcome. Each run MUST also execute under a fixed CPU and memory ceiling (default: 1 vCPU / 2 GiB per run); breaching the memory ceiling yields the `aborted` outcome (not a false pass).
- **FR-010**: When a repository has no discoverable tests or produces no results, the run MUST finish with an explicit "no tests / no results" outcome distinct from "tests passed."
- **FR-011**: Credentials used to access a member's repository MUST NOT be exposed in results, logs, or to other members, consistent with the project's zero-knowledge handling of secrets.
- **FR-012**: Execution of one repository's (potentially untrusted) code MUST NOT be able to access another member's data/credentials or compromise the shared service.
- **FR-012a**: A run's network egress MUST be limited to the repository provider host, the result-callback URL, and the standard package registries needed to install dependencies (PyPI, npm); all other outbound egress MUST be denied. Isolation otherwise relies on the throwaway per-run container and the time/resource bound (FR-009).

- **FR-013**: A member MUST be identified by the repository access token they supply at trigger time: the token both authorizes access to the target repository (FR-002/FR-007) and serves as the identity/ownership key used to isolate and attribute the run (FR-005/FR-006). The system MUST NOT require a separate login/account.
- **FR-014**: A supplied access token MUST scope a run only to the repositories that token is entitled to; a run MUST be refused if the supplied token does not grant access to the requested repository.
- **FR-015**: The supplied token MUST be treated as a secret for the lifetime of the run and discarded afterward — never persisted in plaintext, surfaced in results/logs, or made readable by another run (consistent with FR-011 and Constitution Article IX).
- **FR-016**: The system MUST enforce a global cap on concurrently executing runs (default approximately 5); runs requested beyond the cap MUST be queued and started as capacity frees, rather than rejected or run unbounded. Queued runs MUST still reach a definitive outcome.

### Key Entities

- **Repository Target**: A reference to the repository a run operates on — its identifier and the access scope needed to read it and run its tests. Chosen per run rather than fixed globally.
- **Run**: A single execution against one Repository Target, owned by the member who triggered it, with its own status, results, and lifetime. Isolated from other runs.
- **Run Results**: The outcome of executing a repository's tests — pass/fail/no-tests/aborted, plus the information needed to attribute results to a repository and run.
- **Member / Requester**: The person who triggers a run, identified by the repository access token they supply. The token determines which repositories may be targeted and keys the isolation/attribution of their runs. No separate account exists.
- **Access Grant (Supplied Token)**: The member-supplied access token that both authorizes reading a specific (possibly private) repository and identifies the run's owner. Scoped to what the token can reach, treated as a secret, and discarded after the run.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A team member can take a repository they have never run before, point the pipeline at it, and obtain test results without any administrator action — completing the setup-to-trigger step in under 2 minutes.
- **SC-002**: Two or more members can run against different repositories at the same time with zero cross-contamination of selection, credentials, or results across 100% of concurrent runs.
- **SC-003**: At least 95% of runs against repositories that have tests return a correct pass/fail outcome that matches the repository's tests run directly.
- **SC-004**: 100% of runs against repositories the requester is not authorized to access are refused before any code is fetched or executed.
- **SC-005**: No run can cause another member's run to fail, stall, or expose its data — verified by adversarial concurrent and hostile-repository tests.
- **SC-006**: Every run terminates with a definitive outcome (passed, failed, no-tests, or aborted) within its configured time bound (default 10 minutes) — no run hangs indefinitely.
- **SC-007**: A previously single-repo workflow now accepts an arbitrary member-supplied repository with no regression to existing single-target behavior.

## Assumptions

- **Identity = supplied repository access token** (resolved via clarification) — a member is "whoever holds a valid access token for the target repository." The token authorizes the run and keys its isolation/attribution; no login/account system is introduced.
- **"Any repo" means member-supplied, per-run targeting** — a member points at a repository at trigger time (optionally remembered as their default), rather than an administrator curating a fixed registry. This matches the request "just point to any repo."
- **Isolation is mandatory, not optional** — the existing single shared global configuration (one active config row, one global repository target) is treated as a defect for multi-user use; this feature must not rely on it for per-run targeting.
- **Private repositories are in scope** — real team codebases are private; the feature must obtain repository-scoped access for the requesting member rather than assuming public repositories only.
- **Untrusted code is assumed** — a member's repository may contain arbitrary or faulty code; execution must be isolated and bounded so it cannot harm the service or other members (aligns with running real, not simulated, repositories — superseding the "hello world" simulation-only path).
- **Secret handling stays zero-knowledge for the agent** — the repository access token is the *member's own* secret, supplied by the member at trigger time over TLS, held in memory only for the duration of the run, and never persisted, logged, or surfaced in conversation/results (only the salted `owner_key` is stored). The agent/system never authors or handles the token value (the member owns it), which satisfies Article IX. This supersedes any reading of "injected out of band" — member-supplied-at-trigger is the intended channel (see FR-013/FR-015).
- **Existing pipeline stages are reused** — fetching code, running tests, and reporting results extend the current build/test flow rather than introducing a parallel system (Constitution Article VII, Framework-First); the repository target becomes a parameter of a run instead of a global constant.

## Dependencies

- A means to verify a requesting member's entitlement to a target repository (authorization check) before execution.
- A repository-scoped access mechanism for private repositories.
- An isolated, bounded execution environment for running an arbitrary repository's tests without affecting the shared service or other runs.
- Per-run storage/attribution of results that does not depend on the single shared global configuration record.

## Out of Scope

- A curated catalog/registry of approved repositories with admin governance (this feature is self-service, member-supplied targeting; a registry could layer on later).
- Repositories hosted on providers the platform does not already integrate with.
- Building a general-purpose CI/CD product; the goal is to let members run *their* repository's tests through the *existing* pipeline.
- Establishing a full user authentication/identity/account system or SSO — identity is the supplied repository access token (FR-013), nothing more.
- Writing changes back to members' repositories beyond what the existing pipeline already does for the shared repository.
