#!/usr/bin/env bash
# Run a previously-built app from the persistent /apps volume, on demand, in this throwaway
# container. Executes the run command in /apps/<name> under a hard timeout, captures output, and
# POSTs the run outcome + logs back to the app result callback. No rebuild — reuses the built artifact.
#
# Inputs (env, set per execution by AcaAppExecutor):
#   APP_NAME              folder key under /apps
#   RUN_COMMAND           command to run the app
#   CALLBACK_URL          where to POST {phase:"run", outcome, summary, detail}
#   CALLBACK_TOKEN (secret) grant for the callback
#   RUN_TIMEOUT_SECONDS   hard wall-clock bound (default 600)
set -uo pipefail

RUN_TIMEOUT_SECONDS="${RUN_TIMEOUT_SECONDS:-600}"
APP_DIR="/apps/${APP_NAME}"
DETAIL=""

post_result() {
  local outcome="$1" summary="$2" detail
  detail="$(printf '%s' "$DETAIL" | tail -c 6000)"
  python3 - "$outcome" "$summary" "$detail" <<'PY' > /tmp/payload.json
import json, sys
print(json.dumps({"phase": "run", "outcome": sys.argv[1], "summary": sys.argv[2], "detail": sys.argv[3]}))
PY
  curl -sS -X POST "$CALLBACK_URL" -H "Content-Type: application/json" \
    -H "X-Callback-Token: ${CALLBACK_TOKEN}" --data @/tmp/payload.json >/dev/null \
    && echo "posted run outcome=${outcome}" || echo "WARN: run callback POST failed"
}
finish() { post_result "$1" "$2"; exit 0; }

[ -d "$APP_DIR" ] || finish "failed" "App '${APP_NAME}' is not built (no ${APP_DIR}). Rebuild it first."
cd "$APP_DIR" || finish "failed" "Could not enter ${APP_DIR}."
[ -n "${RUN_COMMAND:-}" ] || finish "failed" "No run command configured for this app."

set +e
OUTPUT="$(timeout --signal=TERM "${RUN_TIMEOUT_SECONDS}" bash -lc "$RUN_COMMAND" 2>&1)"
CODE=$?
DETAIL="$OUTPUT"
if [ "$CODE" -eq 124 ] || [ "$CODE" -eq 143 ]; then
  finish "failed" "Run exceeded the ${RUN_TIMEOUT_SECONDS}s time limit (long-running services need the URL variant)."
fi
[ "$CODE" -eq 0 ] && finish "succeeded" "Run completed (exit 0)."
finish "failed" "Run exited ${CODE}."
