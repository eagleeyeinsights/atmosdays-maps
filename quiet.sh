#!/usr/bin/env bash
# Runs a private job without showing its output: this project's run logs are public.
# The output goes to private storage; here you see only whether it worked.
set -uo pipefail
log="$RUNNER_TEMP/private.log"
start=$(date +%s)
env -u LOG_TOKEN -u GITHUB_STEP_SUMMARY -u GITHUB_OUTPUT -u GITHUB_ENV -u GITHUB_PATH bash -e "$@" >"$log" 2>&1
code=$?
echo "finished in $(( $(date +%s) - start )) seconds, exit code $code"
if [ -n "${LOG_TOKEN:-}" ]; then
  name="${LOG_NAME:-job}-$(date -u +%H).log.gz"
  gzip -c "$log" >"$RUNNER_TEMP/$name"
  GH_TOKEN="$LOG_TOKEN" gh release upload job-logs "$RUNNER_TEMP/$name" --clobber -R "$DATA_REPO" >/dev/null 2>&1 \
    && echo "details saved privately" || echo "::warning::the private log was not saved"
fi
exit $code
