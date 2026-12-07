#!/usr/bin/env bash
# Run the matcher, then commit and push the results to the *data* branch (checked out in $JOB_MATCHER_DATA).
# If the push is rejected because someone (usually the dashboard's "Sync Now") changed jobs_cache.json while we
# were running, throw our commit away, take the fresh remote state and run again -- the run is idempotent, and
# re-running guarantees your latest statuses are kept.
set -euo pipefail

DATA_DIR="${JOB_MATCHER_DATA:?JOB_MATCHER_DATA must point at the checked-out data branch}"
BRANCH="${DATA_BRANCH:-data}"
RUN_CMD="${RUN_CMD:-python -m job_matcher}"
g() { git -C "${DATA_DIR}" "$@"; }

g config user.name "github-actions[bot]"
g config user.email "github-actions[bot]@users.noreply.github.com"

for attempt in 1 2 3; do
  echo "== run attempt ${attempt} =="
  ${RUN_CMD}

  g add -A
  if g diff --staged --quiet; then
    echo "No changes to commit."
    exit 0
  fi
  g commit -m "Auto-update job recommendations and cache"

  if g pull --rebase origin "${BRANCH}" && g push origin "HEAD:${BRANCH}"; then
    echo "Pushed."
    exit 0
  fi

  echo "Push failed (remote changed while running); resetting to remote and retrying."
  g rebase --abort 2>/dev/null || true
  g fetch origin "${BRANCH}"
  g reset --hard "origin/${BRANCH}"
done

echo "Giving up after 3 attempts." >&2
exit 1
