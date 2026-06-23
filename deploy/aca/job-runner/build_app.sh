#!/usr/bin/env bash
# Build a registered app ONCE into the persistent /apps volume, so it can be run on demand later
# without rebuilding. Clones the repo into /apps/<name>, runs the build command (or auto-detects
# pip/npm), then POSTs the build outcome back to the app result callback.
#
# Inputs (env, set per execution by AcaAppExecutor):
#   APP_NAME              folder key under /apps
#   REPO_URL              https clone URL (no token)
#   REPO_BRANCH           branch/ref; empty = default branch
#   BUILD_COMMAND         explicit build command; empty = auto-detect
#   ACCESS_TOKEN  (secret) clone credential (private repos); used only here, never logged
#   CALLBACK_URL          where to POST {phase:"build", outcome, summary, detail}
#   CALLBACK_TOKEN (secret) grant for the callback
#   RUN_TIMEOUT_SECONDS   hard wall-clock bound for the build (default 900)
set -uo pipefail

RUN_TIMEOUT_SECONDS="${RUN_TIMEOUT_SECONDS:-900}"
APPS_ROOT="/apps"
APP_DIR="${APPS_ROOT}/${APP_NAME}"
DETAIL=""

# Redact the clone token from captured output — but only when a token exists; an empty token would
# make sed's pattern empty and swallow the whole output.
redact() {
  if [ -n "${ACCESS_TOKEN:-}" ]; then sed -e "s/${ACCESS_TOKEN//\//\\/}/***REDACTED***/g"; else cat; fi
}

post_result() {
  local outcome="$1" summary="$2" detail
  detail="$(printf '%s' "$DETAIL" | tail -c 4000 | redact)"
  python3 - "$outcome" "$summary" "$detail" <<'PY' > /tmp/payload.json
import json, sys
print(json.dumps({"phase": "build", "outcome": sys.argv[1], "summary": sys.argv[2], "detail": sys.argv[3]}))
PY
  curl -sS -X POST "$CALLBACK_URL" -H "Content-Type: application/json" \
    -H "X-Callback-Token: ${CALLBACK_TOKEN}" --data @/tmp/payload.json >/dev/null \
    && echo "posted build outcome=${outcome}" || echo "WARN: build callback POST failed"
}
finish() { post_result "$1" "$2"; exit 0; }

# Fresh build: remove any prior artifact so updates are clean.
rm -rf "$APP_DIR" 2>/dev/null || true
if ! mkdir -p "$APP_DIR" 2>/tmp/mkdir.err; then
  DETAIL="$(cat /tmp/mkdir.err)"
  finish "failed" "Could not create ${APP_DIR} on the apps volume (check mount permissions)."
fi

CLONE_URL="https://x-access-token:${ACCESS_TOKEN}@${REPO_URL#https://}"
BRANCH_ARG=()
[ -n "${REPO_BRANCH:-}" ] && BRANCH_ARG=(--branch "$REPO_BRANCH")
if ! git clone --depth 1 "${BRANCH_ARG[@]}" "$CLONE_URL" "$APP_DIR" 2>/tmp/clone.err; then
  DETAIL="$(cat /tmp/clone.err)"
  finish "failed" "Clone failed (repo unavailable or access revoked)."
fi
cd "$APP_DIR" || finish "failed" "Could not enter ${APP_DIR}."

# Build: explicit command, else auto-detect Python / Node dependency install.
BUILD_CMD="${BUILD_COMMAND:-}"
if [ -z "$BUILD_CMD" ]; then
  if [ -f requirements.txt ]; then BUILD_CMD="pip install -r requirements.txt"
  elif [ -f pyproject.toml ]; then BUILD_CMD="pip install ."
  elif [ -f package.json ]; then BUILD_CMD="npm ci || npm install"
  else BUILD_CMD="true"; fi  # nothing to build (e.g. a plain script) — still a valid app
fi

set +e
OUTPUT="$(timeout --signal=TERM "${RUN_TIMEOUT_SECONDS}" bash -lc "$BUILD_CMD" 2>&1)"
CODE=$?
DETAIL="$OUTPUT"
if [ "$CODE" -eq 124 ] || [ "$CODE" -eq 143 ]; then
  finish "failed" "Build exceeded the ${RUN_TIMEOUT_SECONDS}s time limit."
fi
[ "$CODE" -eq 0 ] && finish "succeeded" "Build complete."
finish "failed" "Build failed (exit ${CODE})."
