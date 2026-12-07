#!/usr/bin/env bash
# One-time setup: create and push the `data` branch (your cache, sources and config) from the example files.
# Run from a clone of this repo's main branch:   bash scripts/init_data_branch.sh
set -euo pipefail

ROOT="$(git rev-parse --show-toplevel)"
REMOTE="${REMOTE:-origin}"
BRANCH="${DATA_BRANCH:-data}"

if git ls-remote --exit-code --heads "${REMOTE}" "${BRANCH}" >/dev/null 2>&1; then
  echo "Branch '${BRANCH}' already exists on ${REMOTE}; nothing to do." >&2
  exit 1
fi

TMP="$(mktemp -d)"
trap 'git -C "${ROOT}" worktree remove --force "${TMP}" 2>/dev/null || true' EXIT
git -C "${ROOT}" worktree add --detach "${TMP}" HEAD >/dev/null
cd "${TMP}"
git checkout -q --orphan "${BRANCH}"
git rm -rfq . 2>/dev/null || true

cp "${ROOT}/config.example.yaml"  config.yaml
cp "${ROOT}/sources.example.yaml" sources.yaml
echo '{}' > jobs_cache.json
printf '# Your own data. Never put experience_library.md here: it comes from the EXPERIENCE_LIBRARY secret.\nexperience_library.md\n' > .gitignore
cat > README.md <<'MD'
# data branch

Your own files: `config.yaml`, `sources.yaml`, `jobs_cache.json` (your interested/applied/dismissed decisions),
`source_stats.json`, and the generated dashboard in `docs/` and `reports/`. The Action updates this branch daily.
The code lives on `main`.
MD

git add -A
git commit -qm "Initialise data branch"
git push "${REMOTE}" "HEAD:${BRANCH}"
echo "Created ${REMOTE}/${BRANCH}. Next: edit config.yaml and sources.yaml on that branch, add the EXPERIENCE_LIBRARY secret."
