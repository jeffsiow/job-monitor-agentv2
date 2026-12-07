"""Fetcher registry. Add a new source type by writing a function(cfg, session=None) -> [job, ...] and listing it here."""
from .boards import fetch_bamboohr, fetch_wordpress_json, fetch_workable
from .generic import fetch_playwright_generic
from .peoplesoft import fetch_peoplesoft_iframe
from .workday import fetch_workday

TYPE_HANDLERS = {
    "workday": fetch_workday,
    "playwright": fetch_playwright_generic,
    "bamboohr": fetch_bamboohr,
    "workable": fetch_workable,
    "wordpress_json": fetch_wordpress_json,
    "psft_iframe": fetch_peoplesoft_iframe,
}


def fetch_source(cfg):
    """Run one source. Returns (jobs, error_or_None) and never raises, so one broken site can't kill the run."""
    handler = TYPE_HANDLERS.get(cfg.get("type"))
    if not handler:
        return [], "no handler for source type '" + str(cfg.get("type")) + "'"
    try:
        return handler(cfg), None
    except Exception as e:  # noqa: BLE001 - deliberate: isolate failures per source
        return [], type(e).__name__ + ": " + str(e)
