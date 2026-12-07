"""jobs_cache.json: one entry per job id with status/first_seen/etc. Shared with the dashboard."""
import json
from datetime import datetime, timezone

from .textutil import is_plausible_title

POSITIVE = ("interested", "applied")


def utc_now():
    return datetime.now(timezone.utc)


def utc_today():
    return utc_now().strftime("%Y-%m-%d")


def load_cache(path):
    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except Exception as e:  # corrupt file shouldn't kill the run, but must be loud
            print("[WARN] Failed to read " + path.name + ": " + str(e))
    return {}


def save_cache(path, data):
    tmp = path.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    tmp.replace(path)


def is_junk_entry(entry):
    title = entry.get("title", "")
    return len(title) > 200 or not is_plausible_title(title, strict=True)


def prune_junk(cache):
    """Drop cached entries whose 'title' is clearly not a job title (e.g. 'Read More') and that
    carry no user decision worth keeping. Applied/interested entries are always kept."""
    doomed = [
        job_id for job_id, e in cache.items()
        if e.get("status", "new") in ("new", "dismissed") and is_junk_entry(e)
    ]
    for job_id in doomed:
        del cache[job_id]
    return len(doomed)


def update_entries(cache, jobs, today_str):
    """Record every job seen today; never touches user-owned fields (status, updated_at)."""
    for job in jobs:
        entry = cache.setdefault(job["id"], {"status": "new", "first_seen": today_str})
        entry.setdefault("status", "new")
        entry.setdefault("first_seen", today_str)
        entry["title"] = job["title"]
        entry["company"] = job["company"]
        entry["source"] = job["source"]
        entry["url"] = job["url"]
        entry["last_seen"] = today_str


def posting_age(first_seen_str):
    if not first_seen_str:
        return "New"
    try:
        delta = (utc_now() - datetime.strptime(first_seen_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)).days
    except Exception:
        return first_seen_str
    if delta <= 0:
        return "Today"
    return "1 day ago" if delta == 1 else str(delta) + " days ago"
