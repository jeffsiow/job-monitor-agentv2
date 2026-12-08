"""Boards that are an Airtable shared view embedded in a page (e.g. climatetechlist.com).

The page itself contains no job links: the listings live in an airtable.com iframe that draws a
virtualised grid. We open the page, find that frame, scroll it, and read the cells row by row.
Parsing is separated from browsing so it can be tested without a browser.
"""
import re
import time
from datetime import datetime, timedelta, timezone

from ..textutil import is_plausible_title
from .base import USER_AGENT, make_job

TITLE_HEADERS = ("job title", "title", "role", "position", "job", "name")
COMPANY_HEADERS = ("company", "organization", "organisation", "employer")
LOCATION_HEADERS = ("job location", "location", "city", "where")
DATE_HEADERS = ("date first listed", "date listed", "date posted", "posted", "date")
DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%b %d, %Y", "%B %d, %Y", "%d %b %Y", "%d %B %Y", "%Y/%m/%d")
LINK_HEADERS = ("apply to job", "link", "url", "apply", "job link", "application")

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


def parse_listed_date(text, first_format=None):
    """Best-effort date from an Airtable date cell; None when the format is not recognised."""
    t = re.sub(r"\s+", " ", text or "").strip()
    for candidate in (t, t[:10]):
        for fmt in ((first_format,) if first_format else ()) + DATE_FORMATS:
            try:
                return datetime.strptime(candidate, fmt).date()
            except ValueError:
                pass
    return None


def row_matches(headers, cells, require):
    """require: {"Location|City": "calgary", "Remote": "onsite"}. Every key needs at least one of its
    (|-separated) columns whose cell text contains the value, case-insensitively."""
    for key, wanted in (require or {}).items():
        names = [k.strip().lower() for k in key.split("|")]
        ok = False
        for i, h in enumerate(headers):
            if any(n in h.strip().lower() for n in names) and i < len(cells) and wanted.lower() in cells[i][0].lower():
                ok = True
                break
        if not ok:
            return False
    return True


def parse_airtable_rows(headers, rows, cfg, page_url, require=None, today=None, stats=None):
    """headers: [str]; rows: [[(cell_text, [hrefs]), ...], ...]. Returns job dicts."""
    t_i = _column(headers, TITLE_HEADERS)  # NB "title" matches 'Position Title'; 'Role' is a category column here
    c_i = _column(headers, COMPANY_HEADERS)
    l_i = _column(headers, LOCATION_HEADERS)
    u_i = _column(headers, LINK_HEADERS)
    d_i = _column(headers, DATE_HEADERS)
    max_age = cfg.get("max_age_days")
    if max_age is not None:
        today = today or datetime.now(timezone.utc).date()
        cutoff = today - timedelta(days=int(max_age))
    stats = stats if stats is not None else {}
    if t_i is None:
        t_i = 0  # best guess: the grid's first (primary) column
    jobs, seen = [], set()
    for cells in rows:
        if require and not row_matches(headers, cells, require):
            continue

        def text(i):
            return re.sub(r"\s+", " ", cells[i][0]).strip() if i is not None and i < len(cells) else ""
        title, company, location = text(t_i), text(c_i), text(l_i)
        if max_age is not None and d_i is not None:
            listed = parse_listed_date(text(d_i), cfg.get("date_format"))
            if listed is None:
                stats["unparsed_dates"] = stats.get("unparsed_dates", 0) + 1
                stats.setdefault("date_sample", text(d_i))  # keep the row; the sample shows the format to support
            elif listed < cutoff:
                stats["too_old"] = stats.get("too_old", 0) + 1
                continue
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


GRID_JS = """() => {
  const rows = {}, order = [], heads = {};
  document.querySelectorAll('[data-rowid]').forEach(r => {
    const id = r.getAttribute('data-rowid');
    if (!rows[id]) { rows[id] = {}; order.push(id); }
    r.querySelectorAll('[data-columnindex]').forEach(c => {
      rows[id][c.getAttribute('data-columnindex')] = {t: c.innerText || '', h: Array.from(c.querySelectorAll('a')).map(a => a.href)};
    });
  });
  document.querySelectorAll('[data-columnindex]').forEach(h => {
    if (h.closest('[data-rowid]')) return;
    const i = h.getAttribute('data-columnindex');
    if (!(i in heads) && (h.innerText || '').trim()) heads[i] = h.innerText.trim();
  });
  return {order, rows, heads};
}"""


def read_grid(frame):
    """Returns (headers, rows) with cells aligned to headers by Airtable's column index."""
    data = frame.evaluate(GRID_JS)
    indexes = sorted({int(i) for r in data["rows"].values() for i in r} | {int(i) for i in data["heads"]})
    headers = [data["heads"].get(str(i), "") for i in indexes]
    rows = []
    for rid in data["order"]:
        row = data["rows"][rid]
        rows.append([((row[str(i)]["t"], row[str(i)]["h"]) if str(i) in row else ("", [])) for i in indexes])
    return headers, rows


def _find_frame(page):
    return next((f for f in page.frames if "airtable.com" in f.url), None)


def _wait_for_frame(page, seconds=30):
    """The embed is often lazy-loaded, so scroll the page a little while waiting."""
    for i in range(seconds):
        frame = _find_frame(page)
        if frame is not None:
            return frame
        if i % 4 == 3:
            page.mouse.wheel(0, 700)
        time.sleep(1)
    return None


def _describe_page(page):
    """What did we get instead of the embed? (consent wall, bot check, error page ...)"""
    try:
        body = page.inner_text("body")[:200].replace("\n", " ")
    except Exception:  # noqa: BLE001
        body = "?"
    return "title=" + repr(page.title()[:80]) + " frames=" + str([f.url[:80] for f in page.frames]) + " body=" + repr(body)


def fetch_airtable_embed(cfg, session=None):
    """cfg: urls (or url) = page(s) containing the Airtable embed, or the airtable.com/embed URL itself.
    Optional: max_postings (default 300), extra_wait_seconds (default 6)."""
    from playwright.sync_api import sync_playwright  # lazy: only needed for browser-driven sources

    entries = [u if isinstance(u, dict) else {"url": u} for u in (cfg.get("urls") or [cfg.get("url")])]
    max_postings = int(cfg.get("max_postings", 300))  # per page
    max_rows = int(cfg.get("max_rows_scanned", 2000))  # per page, matching or not
    extra_wait = cfg.get("extra_wait_seconds", 6)
    jobs, seen_ids, debug, stats = [], set(), [], {}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(user_agent=USER_AGENT, viewport={"width": 2400, "height": 1000})
            for entry in entries:
                url, require = entry.get("url"), entry.get("require")
                if not url:
                    continue
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=45000)
                    frame = _wait_for_frame(page)
                    if frame is None and entry.get("embed_url"):
                        print("[INFO] " + cfg["name"] + ": no Airtable frame on the page (" + _describe_page(page) + "); opening the embed directly")
                        page.goto(entry["embed_url"], wait_until="domcontentloaded", timeout=45000)
                        frame = page.main_frame if "airtable.com" in page.url else None
                    if frame is None:
                        print("[WARN] " + cfg["name"] + ": no Airtable frame found on " + url + " (" + _describe_page(page) + ")")
                        continue
                    print("[INFO] " + cfg["name"] + ": Airtable frame for " + url + " -> " + frame.url[:300])
                    time.sleep(extra_wait)
                    stale, start, raw_seen = 0, len(jobs), set()
                    while len(jobs) - start < max_postings and len(raw_seen) < max_rows and stale < 3:
                        headers, rows = read_grid(frame)
                        if len(debug) < 2 and headers:
                            debug.append((headers, [[c[0][:30] for c in r] for r in rows[:2]]))
                        fresh = [r for r in rows if tuple(c[0] for c in r[:3]) not in raw_seen]
                        raw_seen.update(tuple(c[0] for c in r[:3]) for r in fresh)
                        for job in parse_airtable_rows(headers, fresh, cfg, url, require, stats=stats):
                            if job["id"] not in seen_ids:
                                seen_ids.add(job["id"])
                                jobs.append(job)
                        stale = stale + 1 if not fresh else 0  # stop when scrolling reveals no new rows
                        page.mouse.move(700, 600)
                        page.mouse.wheel(0, 900)  # virtualised grid: scroll to render the next rows
                        time.sleep(1.2)
                except Exception as e:  # noqa: BLE001
                    print("[WARN] " + cfg["name"] + " failed on " + url + ": " + str(e))
        finally:
            browser.close()

    print("[INFO] " + cfg["name"] + " (Airtable embed): Found " + str(len(jobs)) + " postings.")
    if stats:
        print("[INFO] " + cfg["name"] + ": date filter (last " + str(cfg.get("max_age_days")) + " days) skipped "
              + str(stats.get("too_old", 0)) + " older rows; " + str(stats.get("unparsed_dates", 0))
              + " rows had an unreadable date (sample: " + repr(stats.get("date_sample", "")) + ")")
    if debug:
        print("[DEBUG] " + cfg["name"] + " grid headers: " + str(debug[0][0]) + "; first rows: " + str(debug[0][1]))
    return jobs
