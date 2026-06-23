# Ephemeral test-runner image for "point the pipeline at any repo".
#
# One throwaway container per run: clone a member's repo, install + run its tests under a hard
# timeout, POST the outcome back, exit. Carries git + Python + Node so the common stacks auto-detect
# (FR-003a). Untrusted code runs here, isolated from the app and from other runs.
FROM python:3.11-slim

# git (clone), curl (callback), and Node.js (npm test for Node repos).
RUN apt-get update \
    && apt-get install -y --no-install-recommends git curl ca-certificates gnupg \
    && curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

# Run as a non-root user — defense in depth for executing untrusted repository code (FR-012).
RUN useradd --create-home --uid 10001 runner
WORKDIR /home/runner

COPY run_tests.sh build_app.sh run_app.sh entrypoint.sh /usr/local/bin/
RUN chmod +x /usr/local/bin/run_tests.sh /usr/local/bin/build_app.sh \
        /usr/local/bin/run_app.sh /usr/local/bin/entrypoint.sh \
    && chown -R runner:runner /home/runner

USER runner

# The container does one thing (test | build_app | run_app, per RUNNER_MODE) and exits — perfect
# for an ACA Job execution. The apps modes read/write the mounted /apps volume.
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
