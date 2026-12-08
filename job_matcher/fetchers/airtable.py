"""Boards that are an Airtable shared view embedded in a page (e.g. climatetechlist.com).

The page itself contains no job links: the listings live in an airtable.com iframe that draws a
virtualised grid. We open the page, find that frame, scroll it, and read the cells row by row.
Parsing is separated from browsing so it can be tested without a browser.
"""
import re
import time

from ..textutil import is_plausible_title
from .base import USER_AGENT, make_job

TITLE_HEADERS = ("job title", "title", "role", "position", "job", "name")
COMPANY_HEADERS = ("company", "organization", "organisation", "employer")
LOCATION_HEADERS = ("location", "city", "where")
LINK_HEADERS = ("link", "url", "apply", "job link", "application")

ROW_SELECTORS = [".dataRow", "[data-rowid]", "[role=row]"]
CELL_SELECTORS = "[data-columnindex]"
HEADER_SELECTORS = [".headerRow [data-columnindex]", "[role=columnheader]", ".headerCell"]


def _column(headers, names):
    lowered = [h.strip().lower() for h in headers]
    for name in names:  # earlier names win
        for i, h in enumerate(lowered):
            if h == name or (len(name) > 4 and name in h):
                return i
    return None


def parse_airtable_rows(headers, rows, cfg, page_url):
    """headers: [str]; rows: [[(cell_text, [hrefs]), ...], ...]. Returns job dicts."""
    t_i = _column(headers, TITLE_HEADERS)
    c_i = _column(headers, COMPANY_HEADERS)
    l_i = _column(headers, LOCATION_HEADERS)
    u_i = _column(headers, LINK_HEADERS)
    if t_i is None:
        t_i = 0  # best guess: the grid's first (primary) column
    jobs, seen = [], set()
    for cells in rows:
        def text(i):
            return re.sub(r"\s+", " ", cells[i][0]).strip() if i is not None and i < len(cells) else ""
        title, company, location = text(t_i), text(c_i), text(l_i)
        if not is_plausible_title(title):
            continue
        hrefs = [h for _t, hs in cells for h in hs if h.startswith("http") and "airtable.com" not in h]
        if u_i is not None and u_i < len(cells):
            hrefs = [h for h in cells[u_i][1] if h.startswith("http")] + hrefs
            if not hrefs and text(u_i).startswith("http"):
                hrefs = [text(u_i)]
        url = hrefs[0] if hrefs else page_url
        key = (title.lower(), company.lower(), url)
        if key in seen:
            continue
        seen.add(key)
        jobs.append(make_job(cfg, title, url, company or cfg.get("company", cfg["name"]), location,
                             structured=bool(location), url_is_unique=bool(hrefs)))
    return jobs


def _read_grid(frame):
    headers = []
    for sel in HEADER_SELECTORS:
        els = frame.query_selector_all(sel)
        if els:
            headers = [e.inner_text().strip() for e in els]
            break
    rows = []
    for sel in ROW_SELECTORS:
        els = frame.query_selector_all(sel)
        if els:
            for row in els:
                cells = []
                for cell in row.query_selector_all(CELL_SELECTORS):
                    hrefs = [a.get_attribute("href") or "" for a in cell.query_selector_all("a")]
                    cells.append((cell.inner_text(), hrefs))
                if cells:
                    rows.append(cells)
            break
    return headers, rows


def fetch_airtable_embed(cfg, session=None):
    """cfg: urls (or url) = page(s) containing the Airtable embed, or the airtable.com/embed URL itself.
    Optional: max_postings (default 300), extra_wait_seconds (default 6)."""
    from playwright.sync_api import sync_playwright  # lazy: only needed for browser-driven sources

    urls = cfg.get("urls") or [cfg.get("url")]
    max_postings = int(cfg.get("max_postings", 300))
    extra_wait = cfg.get("extra_wait_seconds", 6)
    jobs, seen_ids, debug = [], set(), []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(user_agent=USER_AGENT, viewport={"width": 1400, "height": 1000})
            for url in filter(None, urls):
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=45000)
                    time.sleep(extra_wait)
                    frame = next((f for f in page.frames if "airtable.com" in f.url), None)
                    if frame is None:
                        print("[WARN] " + cfg["name"] + ": no Airtable frame found on " + url)
                        continue
                    stale = 0
                    while len(jobs) < max_postings and stale < 3:
                        headers, rows = _read_grid(frame)
                        if len(debug) < 1 and headers:
                            debug.append((headers, [[c[0][:30] for c in r] for r in rows[:2]]))
                        added = 0
                        for job in parse_airtable_rows(headers, rows, cfg, url):
                            if job["id"] not in seen_ids:
                                seen_ids.add(job["id"])
                                jobs.append(job)
                                added += 1
                        stale = stale + 1 if not added else 0
                        page.mouse.move(700, 600)
                        page.mouse.wheel(0, 900)  # virtualised grid: scroll to render the next rows
                        time.sleep(1.2)
                except Exception as e:  # noqa: BLE001
                    print("[WARN] " + cfg["name"] + " failed on " + url + ": " + str(e))
        finally:
            browser.close()

    print("[INFO] " + cfg["name"] + " (Airtable embed): Found " + str(len(jobs)) + " postings.")
    if debug:
        print("[DEBUG] " + cfg["name"] + " grid headers: " + str(debug[0][0]) + "; first rows: " + str(debug[0][1]))
    return jobs
