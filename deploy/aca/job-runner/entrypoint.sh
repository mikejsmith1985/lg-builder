#!/usr/bin/env bash
# Mode dispatcher for the shared runner image. One throwaway container, one job, then exit.
#   RUNNER_MODE=test       (default) → run a repo's tests once (point-to-any-repo)
#   RUNNER_MODE=build_app  → build a registered app into the persistent /apps volume
#   RUNNER_MODE=run_app    → run a built app from /apps on demand
set -uo pipefail

case "${RUNNER_MODE:-test}" in
  build_app) exec /usr/local/bin/build_app.sh ;;
  run_app)   exec /usr/local/bin/run_app.sh ;;
  *)         exec /usr/local/bin/run_tests.sh ;;
esac
