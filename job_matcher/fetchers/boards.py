"""Small JSON-API / CMS boards: BambooHR, Workable, WordPress-hosted careers pages."""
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
        print("[WARN] " + cfg["name"] + " BambooHR returned status " + str(resp.status_code))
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
        print("[WARN] " + cfg["name"] + " Workable returned status " + str(resp.status_code))
    print("[INFO] " + cfg["name"] + ": Found " + str(len(jobs)) + " postings.")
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


def fetch_wordpress_json(cfg, session=None):
    """cfg: base_url (site root), page_slug (default 'careers')."""
    require(cfg, "name", "base_url")
    company = cfg.get("company", cfg["name"])
    base = cfg["base_url"].rstrip("/")
    slug = cfg.get("page_slug", "careers")
    resp = http_get(base + "/wp-json/wp/v2/pages?slug=" + slug, session=session)
    jobs = []
    if resp.status_code == 200 and resp.json():
        content = resp.json()[0].get("content", {}).get("rendered", "")
        seen = set()
        for title, blurb in parse_wordpress_roles(content):
            if title.lower() in seen:
                continue
            seen.add(title.lower())
            jobs.append(make_job(
                cfg, title, base + "/" + slug + "/", company, cfg.get("location_text", ""), structured=bool(cfg.get("location_text")),
                description=blurb, url_is_unique=False,
            ))
    print("[INFO] " + cfg["name"] + ": Found " + str(len(jobs)) + " postings.")
    return jobs
