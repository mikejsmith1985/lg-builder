#!/usr/bin/env bash
# Ephemeral test-runner entrypoint for "point the pipeline at any repo".
#
# Runs ONE member repository's own tests in a throwaway container, bounded by a hard timeout, then
# POSTs a definitive outcome back to the app's result callback. Every path ends in exactly one of
# passed | failed | no_tests | aborted — never a silent/false success.
#
# Inputs (env, set per execution by repo_test_executor.AcaJobRepoTestExecutor):
#   REPO_URL              https clone URL (no token)
#   REPO_BRANCH           branch/ref to test; empty = the repo's default branch
#   TEST_COMMAND          explicit test command; empty = auto-detect (Python / Node)
#   CALLBACK_URL          where to POST the result
#   RUN_TIMEOUT_SECONDS   hard wall-clock bound (default 600)
#   ACCESS_TOKEN  (secret) clone credential — used only here, never logged
#   CALLBACK_TOKEN (secret) single-use grant for the result callback
set -uo pipefail

RUN_TIMEOUT_SECONDS="${RUN_TIMEOUT_SECONDS:-600}"
WORKDIR="$(mktemp -d)"
DETAIL=""

# Redact the token from any captured output before it leaves the container (FR-011). Only when a
# token exists — an empty token makes sed's pattern empty and would swallow the whole output.
redact() {
  if [ -n "${ACCESS_TOKEN:-}" ]; then sed -e "s/${ACCESS_TOKEN//\//\\/}/***REDACTED***/g"; else cat; fi
}

post_result() {
  # $1=outcome $2=summary
  local outcome="$1" summary="$2"
  local detail
  detail="$(printf '%s' "$DETAIL" | tail -c 4000 | redact)"
  # Build JSON safely with python (handles escaping of summary/detail).
  python3 - "$outcome" "$summary" "$detail" <<'PY' > /tmp/payload.json
import json, sys
print(json.dumps({"outcome": sys.argv[1], "summary": sys.argv[2], "detail": sys.argv[3]}))
PY
  curl -sS -X POST "$CALLBACK_URL" \
    -H "Content-Type: application/json" \
    -H "X-Callback-Token: ${CALLBACK_TOKEN}" \
    --data @/tmp/payload.json >/dev/null \
    && echo "posted outcome=${outcome}" \
    || echo "WARN: callback POST failed (status poll fallback will resolve the run)"
}

finish() { post_result "$1" "$2"; exit 0; }

# ── Clone (token via URL injection; never echoed) ────────────────────────────────
CLONE_URL="https://x-access-token:${ACCESS_TOKEN}@${REPO_URL#https://}"
BRANCH_ARG=()
[ -n "${REPO_BRANCH:-}" ] && BRANCH_ARG=(--branch "$REPO_BRANCH")
if ! git clone --depth 1 "${BRANCH_ARG[@]}" "$CLONE_URL" "$WORKDIR/repo" 2>/tmp/clone.err; then
  DETAIL="$(cat /tmp/clone.err)"
  finish "aborted" "Clone failed (repo unavailable or access revoked)."
fi
cd "$WORKDIR/repo" || finish "aborted" "Could not enter cloned repository."

# ── Detect how to install + run tests ────────────────────────────────────────────
RUN_CMD=""
if [ -n "${TEST_COMMAND:-}" ]; then
  RUN_CMD="$TEST_COMMAND"
elif [ -f requirements.txt ] || [ -f pyproject.toml ] || [ -f setup.py ]; then
  [ -f requirements.txt ] && pip install -q -r requirements.txt >/tmp/install.log 2>&1
  [ -f pyproject.toml ] && pip install -q . >>/tmp/install.log 2>&1
  RUN_CMD="python -m pytest -q"
elif [ -f package.json ]; then
  npm install --silent >/tmp/install.log 2>&1
  RUN_CMD="npm test --silent"
else
  finish "no_tests" "No recognized Python or Node test setup and no test command supplied."
fi

# ── Run under a hard timeout ─────────────────────────────────────────────────────
set +e
OUTPUT="$(timeout --signal=TERM "${RUN_TIMEOUT_SECONDS}" bash -lc "$RUN_CMD" 2>&1)"
CODE=$?
set -e 2>/dev/null || true
DETAIL="$OUTPUT"

if [ "$CODE" -eq 124 ] || [ "$CODE" -eq 143 ]; then
  finish "aborted" "Tests exceeded the ${RUN_TIMEOUT_SECONDS}s time limit."
fi
# pytest exit code 5 = no tests collected → distinct "no_tests" outcome (FR-010).
if [ "$CODE" -eq 5 ]; then
  finish "no_tests" "No tests were collected."
fi
if [ "$CODE" -eq 0 ]; then
  finish "passed" "Tests passed."
fi
finish "failed" "Tests failed (exit ${CODE})."
