# Daily Job Matcher

Every morning a GitHub Action scrapes the careers pages you list, scores each posting against **your own
experience library**, and publishes a ranked dashboard where you mark jobs *interested / applied / dismissed*.
Those decisions feed back into the next day's ranking.

```
sources.yaml ──► fetchers ──► descriptions ──► scoring ──► docs/index.html (dashboard)
                (Workday, Playwright,  (JSON-LD, Workday     (experience match + title +
                 BambooHR, Workable…)   detail API, page)     your past decisions, × location)
```

## Two branches

| Branch | Contents |
|---|---|
| `main` | The code, tests, workflows and `*.example` files. Nothing personal. |
| `data` | **Your** `config.yaml`, `sources.yaml`, `jobs_cache.json` (your decisions), and the generated dashboard (`docs/`, `reports/`). The daily Action commits here, and the dashboard's *Sync Now* writes here. |

Your experience library is **never committed**. It is stored as the `EXPERIENCE_LIBRARY` Actions secret, so the
repo can be public (GitHub Pages is free for public repos) without publishing your resume. Everything on `data`
*is* public in a public repo, including which jobs you marked interested, applied or dismissed.

## Deploy your own (≈10 minutes)

1. **Create a new repo** from this one (use as template, or push this code to a new repo's `main`).
2. **Create the `data` branch** from a clone of `main`:
   ```bash
   bash scripts/init_data_branch.sh
   ```
3. **Edit your files on the `data` branch** (the GitHub web editor works: pick the branch in the dropdown):
   * `config.yaml`: your location terms, places to reject, title boost/avoid phrases, weights.
   * `sources.yaml`: the careers pages to watch (see `sources.example.yaml` for each type).
4. **Add your experience library as a secret:** Settings → Secrets and variables → Actions → *New repository
   secret* → name `EXPERIENCE_LIBRARY`, value = the full text of your library
   (shape: `experience_library.example.md`; **one accomplishment or skill group per bullet**; keep it under
   ~45 KB, the secret size limit is 48 KB).
5. **Settings → Actions → General → Workflow permissions →** *Read and write permissions*.
6. **Settings → Pages →** deploy from branch `data`, folder `/docs`.
7. **Actions → Daily Job Matcher → Run workflow.** After that it runs daily (change the cron in
   `.github/workflows/daily.yml`). Your dashboard is at `https://<you>.github.io/<repo>/`.

### The dashboard's "Sync Now"
Status clicks are saved in your browser until you press **Sync Now**, which writes `jobs_cache.json` on the
`data` branch through the GitHub API. Create a **fine-grained personal access token** limited to *this repository
only* with **Contents: Read and write**, paste it into the page once (it stays in that browser's localStorage).
If a sync lands while the daily run is in progress, the run detects the conflict, takes your latest statuses and
re-runs, so nothing is lost.

## What you edit

| File (on `data`, or the secret) | Purpose |
|---|---|
| `EXPERIENCE_LIBRARY` secret | Your accomplishments and skills, one per bullet. Each bullet is matched separately. |
| `sources.yaml` | Where to look. Types: `workday`, `playwright` (any page), `bamboohr`, `workable`, `wordpress_json`, `psft_iframe`. |
| `config.yaml` | Location rules, title phrases, weights, model, limits. Every key is optional; the built-in defaults are tuned to a Calgary search, so set your own location terms. |

## How scoring works

`score = (0.5·semantic + 0.25·title + 0.25·feedback) × location_factor` (weights in `config.yaml`)

* **semantic**: similarity between the posting (title, company, description) and the *3 best-matching entries*
  of your library, using a small local embedding model (`BAAI/bge-small-en-v1.5` via ONNX; no API keys, nothing
  leaves the runner). Percentile-ranked within each day's batch.
* **title**: whole-word boost/avoid phrases from `config.yaml`.
* **feedback**: how close a posting's title is to jobs you pursued versus dismissed (needs ≥3 of each).
  A job never counts its own decision.
* **location** (a multiplier, so a wrong-city job can't be rescued by a good title): `match` ×1.0, `weak`
  (just the country) ×0.95, `unknown` ×0.9, `mismatch` ×0.4. Text scraped from around a link is noisy, so it can
  only *raise* a posting; a mismatch needs a structured location field or a place you listed under `reject`.

Hover a score in the dashboard to see its parts. Run **`python -m job_matcher eval`** (or the manual *Evaluate
scoring* workflow) to measure how well the current setup separates jobs you pursued from ones you dismissed, and
to list candidate boost/avoid terms. Treat it as a guide: it only sees titles, and a few dozen positives is a small sample.

## Running locally

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
git worktree add data data                    # your data branch, next to the code (git-ignored on main)
cp /path/to/your/library.md data/experience_library.md   # git-ignored on the data branch too
JOB_MATCHER_DATA=data python -m job_matcher   # run   (also: eval, prune-cache)
python -m unittest discover                   # tests (no browser or model needed)
```

## Troubleshooting

* **A source stopped returning jobs**: the dashboard shows a *Source check* banner, the workflow run shows a
  warning annotation, and `source_stats.json` keeps the last healthy count. Sites redesign; for `playwright`
  sources check the `[DEBUG] … fallback matches` lines in the run log.
* **"No experience library found"**: the `EXPERIENCE_LIBRARY` secret is missing or empty.
* **Scores look rough, log says "Falling back to lexical matching"**: the embedding model couldn't be loaded
  (first run offline, or `fastembed` missing). Fix the install; it caches the model after the first download.
* **Add a company**: a Workday board needs `tenant`, `wd_host`, `site` from its URL; anything else can start as a
  `playwright` entry pointing at a careers URL already filtered to your city.

## Notes

* A posting whose *title* is edited by the employer counts as a new job (ids hash the title).
* `reports/` keeps the last 14 dated dashboards (`reports.keep`); `docs/index.html` is always the latest.
* No license is included; add one before accepting contributions.
