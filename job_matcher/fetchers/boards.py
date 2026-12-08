"""Small JSON-API / CMS boards: BambooHR, Workable, WordPress-hosted careers pages."""
import html
import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from ..textutil import has_role_word, html_to_text, is_plausible_title
from .base import http_get, http_post, make_job, require

HEADING_TAGS = ["h1", "h2", "h3", "h4", "h5", "strong", "b"]


def fetch_bamboohr(cfg, session=None):
    """cfg: subdomain (the part before .bamboohr.com)."""
    require(cfg, "name", "subdomain")
    company = cfg.get("company", cfg["name"])
    base = "https://" + cfg["subdomain"] + ".bamboohr.com/careers"
    resp = http_get(base + "/list", session=session, headers={"Accept": "application/json"})
    jobs = []
    if resp.status_code == 200:
        for result in resp.json().get("result", []):
            title = (result.get("jobOpeningName") or "").strip()
            loc = result.get("location")
            location_text = ""
            if isinstance(loc, dict):
                location_text = ", ".join(filter(None, [loc.get("city"), loc.get("state")]))
            if result.get("isRemote") or result.get("locationType") == "1":
                location_text = (location_text + " Remote").strip()
            jobs.append(make_job(
                cfg, title, base + "/" + str(result.get("id", "")), company, location_text, structured=True,
                detail_json_url=base + "/" + str(result.get("id", "")) + "/detail",
            ))
    else:
        raise RuntimeError("BambooHR (" + cfg["name"] + ") returned status " + str(resp.status_code))
    print("[INFO] " + cfg["name"] + ": Found " + str(len(jobs)) + " postings.")
    return jobs


def fetch_workable(cfg, session=None):
    """cfg: account (the slug in apply.workable.com/<account>)."""
    require(cfg, "name", "account")
    company = cfg.get("company", cfg["name"])
    account = cfg["account"]
    resp = http_post(
        "https://apply.workable.com/api/v3/accounts/" + account + "/jobs", session=session,
        json={"query": "", "location": [], "department": []}, headers={"User-Agent": "Mozilla/5.0"},
    )
    jobs = []
    if resp.status_code == 200:
        for item in resp.json().get("results", []):
            title = (item.get("title") or "").strip()
            shortcode = item.get("shortcode", "")
            loc = item.get("location")
            location_text = ""
            if isinstance(loc, dict):
                location_text = ", ".join(filter(None, [loc.get("city"), loc.get("region"), loc.get("country")]))
            if item.get("remote") or item.get("workplace") == "remote":
                location_text = (location_text + " Remote").strip()
            jobs.append(make_job(
                cfg, title, "https://apply.workable.com/" + account + "/j/" + shortcode + "/", company,
                location_text, structured=True,
            ))
    else:
        raise RuntimeError("Workable (" + cfg["name"] + ") returned status " + str(resp.status_code))
    print("[INFO] " + cfg["name"] + ": Found " + str(len(jobs)) + " postings.")
    return jobs


def fetch_greenhouse(cfg, session=None):
    """Greenhouse public job-board API. cfg: board (the slug, e.g. 'cognite'); optional api_url override
    (default https://boards-api.greenhouse.io/v1/boards/<board>/jobs). Works for boards hosted on
    job-boards.greenhouse.io and job-boards.eu.greenhouse.io; the response lists every open job at once."""
    require(cfg, "name", "board")
    company = cfg.get("company", cfg["name"])
    api = cfg.get("api_url") or "https://boards-api.greenhouse.io/v1/boards/" + cfg["board"] + "/jobs"
    resp = http_get(api, session=session, params={"content": "true"})
    if resp.status_code != 200:
        raise RuntimeError("Greenhouse (" + cfg["name"] + ") returned status " + str(resp.status_code))
    jobs = []
    for item in resp.json().get("jobs", []):
        title = (item.get("title") or "").strip()
        url = item.get("absolute_url") or ""
        if not title or not url:
            continue
        loc = item.get("location")
        location_text = (loc.get("name") if isinstance(loc, dict) else "") or ""
        jobs.append(make_job(cfg, title, url, company, location_text, structured=True,
                             description=html_to_text(html.unescape(item.get("content") or ""), 2500)))
    print("[INFO] " + cfg["name"] + " (Greenhouse): Found " + str(len(jobs)) + " postings.")
    return jobs


def parse_wordpress_roles(content_html):
    """Roles on a WordPress careers page are headings; the paragraphs that follow are the blurb.

    v1 treated every <p> containing 'lead'/'manager'/... as a title, producing whole paragraphs
    ('Kanin Energy is seeking ...') as job titles. Returns [(title, description), ...]."""
    soup = BeautifulSoup(content_html or "", "html.parser")
    roles = []
    for heading in soup.find_all(HEADING_TAGS):
        title = heading.get_text(" ", strip=True)
        if not title or len(title) > 100 or not has_role_word(title) or not is_plausible_title(title):
            continue
        blurb = []
        for sib in heading.find_all_next():
            if sib is heading:
                continue
            if sib.name in HEADING_TAGS and sib.get_text(strip=True):
                break
            if sib.name == "p":
                blurb.append(sib.get_text(" ", strip=True))
        roles.append((title, " ".join(blurb)[:2500]))
    return roles


def parse_careers_links(html, base_url):
    """Fallback for CMS pages whose roles are a list of cards, each with a 'View job description' style
    link to its own page. The title is the heading in the card; returns [(title, url, blurb), ...]."""
    soup = BeautifulSoup(html or "", "html.parser")
    host = urlparse(base_url).netloc
    roles, seen = [], set()
    for a in soup.find_all("a", href=True):
        label = a.get_text(" ", strip=True).lower()
        if "description" not in label and not re.search(r"\b(view|read|apply|learn)\b.*\b(job|role|position|posting)\b", label):
            continue
        url = urljoin(base_url, a["href"])
        if urlparse(url).netloc != host or url.rstrip("/") == base_url.rstrip("/") or url in seen:
            continue
        node, title, blurb = a, None, ""
        for _ in range(5):
            node = node.parent
            if node is None:
                break
            heads = [h.get_text(" ", strip=True) for h in node.find_all(HEADING_TAGS)]
            heads = [h for h in heads if h and is_plausible_title(h) and has_role_word(h)]
            if heads:
                title = heads[0]
                blurb = " ".join(p.get_text(" ", strip=True) for p in node.find_all("p"))[:2500]
                break
        if title:
            seen.add(url)
            roles.append((title, url, blurb))
    return roles


def fetch_wordpress_json(cfg, session=None):
    """cfg: base_url (site root), page_slug (default 'careers').

    Tries the WordPress REST API first; if that is blocked or returns something that is not JSON
    (security plugins often do this), falls back to reading the public careers page HTML.
    Set render: true to load the page in a browser and keep only visible roles."""
    require(cfg, "name", "base_url")
    company = cfg.get("company", cfg["name"])
    base = cfg["base_url"].rstrip("/")
    slug = cfg.get("page_slug", "careers")
    location_text = cfg.get("location_text", "")
    structured = bool(location_text)
    page_url = base + "/" + slug + "/"
    jobs, seen = [], set()

    if cfg.get("render"):
        # Only what a visitor can see: the REST copy of the page can include roles that are hidden or stale.
        from .generic import render_visible_html
        for title, url, blurb in parse_careers_links(render_visible_html(page_url), page_url):
            if title.lower() not in seen:
                seen.add(title.lower())
                jobs.append(make_job(cfg, title, url, company, location_text, structured=structured, description=blurb))
        print("[INFO] " + cfg["name"] + ": Found " + str(len(jobs)) + " postings (rendered page).")
        return jobs

    content = None
    try:
        resp = http_get(base + "/wp-json/wp/v2/pages?slug=" + slug, session=session)
        if resp.status_code == 200:
            data = resp.json()
            if data:
                content = data[0].get("content", {}).get("rendered", "")
    except ValueError:  # JSONDecodeError subclasses ValueError
        print("[INFO] " + cfg["name"] + ": REST API did not return JSON, reading the page HTML instead.")

    if content:
        for title, blurb in parse_wordpress_roles(content):
            if title.lower() in seen:
                continue
            seen.add(title.lower())
            jobs.append(make_job(cfg, title, page_url, company, location_text, structured=structured,
                                 description=blurb, url_is_unique=False))

    if not jobs:
        resp = http_get(page_url, session=session)
        if resp.status_code != 200:
            raise RuntimeError("careers page " + page_url + " returned status " + str(resp.status_code))
        for title, url, blurb in parse_careers_links(resp.text, page_url):
            if title.lower() in seen:
                continue
            seen.add(title.lower())
            jobs.append(make_job(cfg, title, url, company, location_text, structured=structured, description=blurb))
    print("[INFO] " + cfg["name"] + ": Found " + str(len(jobs)) + " postings.")
    return jobs
