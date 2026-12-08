"""Fetcher registry. Add a new source type by writing a function(cfg, session=None) -> [job, ...] and listing it here."""
import re

from .airtable import fetch_airtable_embed
from .boards import fetch_bamboohr, fetch_greenhouse, fetch_wordpress_json, fetch_workable
from .generic import fetch_playwright_generic
from .peoplesoft import fetch_peoplesoft_iframe
from .workday import fetch_workday

TYPE_HANDLERS = {
    "workday": fetch_workday,
    "playwright": fetch_playwright_generic,
    "bamboohr": fetch_bamboohr,
    "greenhouse": fetch_greenhouse,
    "airtable_embed": fetch_airtable_embed,
    "workable": fetch_workable,
    "wordpress_json": fetch_wordpress_json,
    "psft_iframe": fetch_peoplesoft_iframe,
}


_ICIMS_NUM_RE = re.compile(r"icims\.com/jobs/(\d+)", re.IGNORECASE)


def dedupe_within_source(jobs):
    """Drop same-title repeats that point at one posting (iCIMS lists each job twice: the public page
    and its /login apply link, which normalise to different URLs). Keeps the first seen; exact-URL
    duplicates are already merged by id later."""
    seen, out = set(), []
    for job in jobs:
        m = _ICIMS_NUM_RE.search(job.get("url", ""))
        key = (job.get("source"), job.get("title", "").lower(), m.group(1)) if m else None
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        out.append(job)
    return out


def fetch_source(cfg):
    """Run one source. Returns (jobs, error_or_None) and never raises, so one broken site can't kill the run."""
    handler = TYPE_HANDLERS.get(cfg.get("type"))
    if not handler:
        return [], "no handler for source type '" + str(cfg.get("type")) + "'"
    try:
        return dedupe_within_source(handler(cfg)), None
    except Exception as e:  # noqa: BLE001 - deliberate: isolate failures per source
        return [], type(e).__name__ + ": " + str(e)
