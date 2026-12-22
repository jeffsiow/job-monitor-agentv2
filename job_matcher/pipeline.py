"""The daily run: fetch -> dedupe -> enrich -> score -> update cache -> write dashboard."""
import json
import os
import re

import yaml

from .cache import load_cache, prune_junk, save_cache, update_entries, utc_today
from .config import Paths, load_config, load_experience
from .dashboard import render_dashboard
from .embeddings import build_embedder
from .enrich import enrich_descriptions
from .fetchers import fetch_source
from .health import evaluate_sources, load_stats
from .regions import outside_canada_us
from .scoring import job_location_class, score_jobs



def load_sources(path):
    if not path.exists():
        raise SystemExit("sources.yaml not found at " + str(path) + " - copy sources.example.yaml there and edit it.")
    with open(path, "r", encoding="utf-8") as f:
        return (yaml.safe_load(f) or {}).get("sources", [])


def _annotate(message):
    print("[WARN] " + message)
    if os.environ.get("GITHUB_ACTIONS"):
        print("::warning title=Job Matcher::" + message)  # shows up on the workflow run summary


def prune_reports(reports_dir, keep):
    files = sorted(p for p in reports_dir.glob("report-*.html") if re.fullmatch(r"report-\d{4}-\d{2}-\d{2}\.html", p.name))
    removed = 0
    for p in files[: max(0, len(files) - int(keep))]:
        p.unlink()
        removed += 1
    return removed


def run(paths=None, cfg=None, fetch=fetch_source, embedder=None):
    paths = paths or Paths()
    cfg = cfg or load_config(paths.config)
    today = utc_today()

    experience = load_experience(paths)

    cache = load_cache(paths.cache)
    pruned = prune_junk(cache)
    if pruned:
        print("[INFO] Removed " + str(pruned) + " junk entries (e.g. 'Read More') from the cache.")

    counts, errors, all_jobs = {}, {}, []
    for scfg in load_sources(paths.sources):
        name = scfg.get("name", "?")
        jobs, err = fetch(scfg)
        counts[name] = len(jobs)
        if err:
            errors[name] = err
            _annotate("source '" + name + "' failed: " + err)
        all_jobs.extend(jobs)

    seen, unique = set(), []
    for job in all_jobs:
        if job["id"] not in seen:
            seen.add(job["id"])
            unique.append(job)
    print("[INFO] Total postings before de-dup: " + str(len(all_jobs)) + ", after de-dup: " + str(len(unique)))

    if cfg["location"].get("exclude_outside_canada_us"):
        kept, dropped = [], []
        for job in unique:
            keep_anyway = cache.get(job["id"], {}).get("status") in ("interested", "applied")
            (dropped if outside_canada_us(job, cfg["location"]) and not keep_anyway else kept).append(job)
        if dropped:
            print("[INFO] Dropped " + str(len(dropped)) + " postings outside Canada/US, e.g. "
                  + "; ".join(j["title"][:35] + " (" + (j.get("location_text") or "")[:25] + ")" for j in dropped[:4]))
        unique = kept

    health, new_stats = evaluate_sources(counts, errors, load_stats(paths.source_stats))
    for h in health:
        if h["flag"] and h["name"] not in errors:
            _annotate("source '" + h["name"] + "' " + h["message"])

    if not unique:
        raise SystemExit("No postings were fetched from any source; leaving the existing dashboard untouched.")

    def worth_describing(job):
        if cache.get(job["id"], {}).get("status") == "dismissed":
            return False
        return job_location_class(job, cfg["location"]) != "mismatch"

    attempted, filled = enrich_descriptions(unique, cfg, worth_describing)
    print("[INFO] Descriptions: fetched " + str(filled) + " of " + str(attempted) + " attempted.")

    embedder = embedder or build_embedder(cfg)
    info = score_jobs(unique, cache, embedder, experience, cfg)
    print("[INFO] Scored with " + info["embedder"] + "; " + str(info["chunks"]) + " experience entries; feedback "
          + ("on" if info["feedback_active"] else "off (not enough interested/dismissed jobs yet)"))

    ranked = sorted(unique, key=lambda j: j["score"], reverse=True)
    update_entries(cache, ranked, today)
    save_cache(paths.cache, cache)

    html = render_dashboard(ranked, cache, today, cfg, health)
    paths.reports.mkdir(exist_ok=True)
    paths.docs.mkdir(exist_ok=True)
    (paths.reports / ("report-" + today + ".html")).write_text(html, encoding="utf-8")
    (paths.docs / "index.html").write_text(html, encoding="utf-8")
    removed = prune_reports(paths.reports, cfg["reports"]["keep"])
    with open(paths.source_stats, "w", encoding="utf-8") as f:
        json.dump(new_stats, f, indent=2)
    print("[INFO] Dashboard written (" + str(len(ranked)) + " postings); " + str(removed) + " old report(s) pruned.")
    return ranked
