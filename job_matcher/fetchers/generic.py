"""Generic careers-page scraper (Playwright) + the pure HTML parsing it relies on.

Parsing is split from browsing so it can be unit-tested against saved HTML (tests/).
Order of preference: schema.org JobPosting JSON-LD (reliable) -> anchors that look like job links.
"""
import json
import re
import time
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from ..textutil import clean_string, html_to_text, is_cta_text, is_plausible_title
from .base import USER_AGENT, make_job

HEADINGS = ["h1", "h2", "h3", "h4", "h5", "strong"]
TITLE_CLASS_RE = re.compile(r"(job|position|posting|vacan\w*|role)[-_ ]?title", re.IGNORECASE)

# A posting URL almost always encodes a specific listing (id, or an ATS job route).
JOB_URL_PATTERN = re.compile(
    r"(/job/|/jobs/(?!search\b|results?\b|list\b|all\b|openings?\b)[\w\-]{3,}|/job-|/position/|/posting/|/vacanc\w*/|/opening/"
    r"|req(uisition)?[_\-]?id?=|jobid=|jr[_\-]?\d|gh_jid=|/jobs\?.*\bid=|icims\.com.*/jobs/\d"
    r"|[?&]pid=\d|/careers/job/\d)",
    re.IGNORECASE,
)

# iCIMS-style card text arrives as one blob:
#   "Apply Now Forward Deployment Engineer Req ID: 3078 Location US home Remote Department ... Apply Now"
CARD_TEXT_PATTERN = re.compile(
    r"^(?:Apply Now\s*)?(?P<title>.+?)\s*Req\.?\s*ID:?\s*\S+\s*Location:?\s*"
    r"(?P<location>.+?)\s*(?:Department|Apply Now|$)",
    re.IGNORECASE,
)

# iCIMS "Apply Now" links end in /login (an application flow); swap to the public posting page.
ICIMS_LOGIN_SUFFIX_RE = re.compile(r"/(login|apply)/?(\?.*)?$", re.IGNORECASE)


def normalize_job_url(url):
    if "icims.com" in url.lower() and ICIMS_LOGIN_SUFFIX_RE.search(url):
        return ICIMS_LOGIN_SUFFIX_RE.sub("/job", url)
    return url


def looks_like_job_href(href):
    return bool(JOB_URL_PATTERN.search((href or "").lower()))


def clean_card_text(raw_text, fallback_location=""):
    """Returns (title, location_text)."""
    raw_text = raw_text.strip()
    m = CARD_TEXT_PATTERN.match(raw_text)
    if m:
        title = m.group("title").strip(" -")
        if title:
            return title, (m.group("location").strip(" -") or fallback_location)
    cleaned = re.sub(r"^(Apply Now)\s*", "", raw_text, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*(Apply Now)$", "", cleaned, flags=re.IGNORECASE)
    return cleaned.strip(), fallback_location


def nearby_text(anchor, max_len=300):
    """Best-effort location text: text of a few ancestor containers (job boards rarely put it in the <a>)."""
    node, collected = anchor, []
    for _ in range(3):
        if node is None or node.parent is None:
            break
        node = node.parent
        txt = node.get_text(" ", strip=True)
        if txt:
            collected.append(txt)
        if len(" ".join(collected)) > max_len:
            break
    return " ".join(collected)[:max_len]


def _title_candidates_in(node):
    out = []
    for el in node.find_all(attrs={"class": TITLE_CLASS_RE}):
        out.append(el.get_text(" ", strip=True))
    for el in node.find_all(HEADINGS):
        out.append(el.get_text(" ", strip=True))
    return out


def _title_from_context(anchor):
    """For anchors labelled 'Read More' / 'View job' etc.: the real title sits in the surrounding card.
    Climb a few levels but stop once the container holds more than two job links (i.e. it is the
    whole list, not one card), so we never borrow a neighbour's heading."""
    node = anchor
    for _ in range(4):
        node = node.parent
        if node is None:
            break
        job_links = [a for a in node.find_all("a", href=True) if looks_like_job_href(a["href"])]
        if len(job_links) > 2:
            break
        for cand in _title_candidates_in(node):
            title, _loc = clean_card_text(cand)
            if is_plausible_title(title, strict=True):
                return title
    return None


def resolve_title(anchor):
    """Returns (title, location_from_card_text) or (None, '')."""
    candidates = _title_candidates_in(anchor)
    full = anchor.get_text(" ", strip=True)
    candidates.append(full)
    for raw in candidates:
        if not raw or len(raw) > 400:
            continue
        title, loc = clean_card_text(raw)
        if is_plausible_title(title, strict=True):
            return title, loc
    if is_cta_text(full):
        title = _title_from_context(anchor)
        if title:
            return title, ""
    return None, ""


def extract_jobposting_jsonld(html, base_url):
    """schema.org JobPosting entries embedded for SEO. Returns dicts with title/url/location/description/company."""
    results = []
    soup = BeautifulSoup(html, "html.parser")
    for script in soup.find_all("script", type="application/ld+json"):
        raw = script.string or script.get_text() or ""
        if not raw.strip():
            continue
        try:
            data = json.loads(raw)
        except Exception:
            continue
        entries = []
        for item in (data if isinstance(data, list) else [data]):
            if not isinstance(item, dict):
                continue
            if isinstance(item.get("@graph"), list):
                entries.extend(item["@graph"])
            else:
                entries.append(item)
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            etype = entry.get("@type")
            if not (etype == "JobPosting" or (isinstance(etype, list) and "JobPosting" in etype)):
                continue
            title = html_to_text(entry.get("title") or "")
            if not title:
                continue
            url = entry.get("url") or base_url  # NOT hiringOrganization.sameAs: that is the company homepage
            if not str(url).startswith("http"):
                url = urljoin(base_url, str(url))
            location_text = ""
            loc = entry.get("jobLocation")
            if isinstance(loc, list):
                loc = loc[0] if loc else {}
            if isinstance(loc, dict):
                addr = loc.get("address", {})
                if isinstance(addr, dict):
                    location_text = ", ".join(filter(None, [
                        addr.get("addressLocality"), addr.get("addressRegion"), addr.get("addressCountry") if isinstance(addr.get("addressCountry"), str) else None,
                    ]))
            if entry.get("jobLocationType") == "TELECOMMUTE":
                location_text = (location_text + " Remote").strip(", ")
            org = entry.get("hiringOrganization")
            company = org.get("name") if isinstance(org, dict) else None
            results.append({
                "title": title, "url": url, "location_text": location_text, "company": company,
                "description": html_to_text(entry.get("description") or ""),
            })
    return results


def scan_html_for_jobs(html, base_url, cfg, company, debug_samples=None):
    """Pure function: HTML in, job dicts out."""
    debug_samples = debug_samples if debug_samples is not None else []
    jsonld = extract_jobposting_jsonld(html, base_url)
    if jsonld:
        found = []
        for jd in jsonld:
            found.append(make_job(
                cfg, jd["title"], normalize_job_url(jd["url"]),
                (jd["company"] if cfg.get("company_from_posting") and jd["company"] else company),
                jd["location_text"], structured=True, description=jd["description"],
            ))
        print("[INFO] " + cfg["name"] + ": used JobPosting structured data (" + str(len(found)) + " postings) for " + base_url)
        return found

    found = []
    soup = BeautifulSoup(html, "html.parser")
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if not looks_like_job_href(href):
            continue
        title, card_location = resolve_title(a)
        if not title:
            continue
        full_url = normalize_job_url(href if href.startswith("http") else urljoin(base_url, href))
        location_text = card_location if card_location and card_location != "" else nearby_text(a)
        structured = bool(card_location)  # location parsed out of an explicit "Location:" label
        if len(debug_samples) < 5:
            debug_samples.append((title[:60], href[:100]))
        found.append(make_job(cfg, title, full_url, company, location_text, structured=structured))
    return found


def fetch_playwright_generic(cfg, session=None):
    """Loads url(s) in headless Chromium (optionally clicking a 'view all' button first) and parses them.

    Optional cfg: wait_until ('domcontentloaded' | 'networkidle'), extra_wait_seconds (default 4),
    scan_frames (also scan iframes), click_button_text, company_from_posting.
    """
    from playwright.sync_api import sync_playwright  # imported lazily: only needed for scraped sources

    jobs = []
    company = cfg.get("company", cfg["name"])
    urls = cfg.get("urls") or [cfg.get("url")]
    click_text = cfg.get("click_button_text")
    wait_until = cfg.get("wait_until", "domcontentloaded")
    extra_wait = cfg.get("extra_wait_seconds", 4)
    scan_frames = cfg.get("scan_frames", False)
    debug_samples = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(user_agent=USER_AGENT)
            for url in urls:
                if not url:
                    continue
                try:
                    page.goto(url, wait_until=wait_until, timeout=45000)
                    time.sleep(extra_wait)
                    if click_text:
                        try:
                            page.get_by_text(click_text, exact=False).first.click(timeout=5000)
                            time.sleep(3)
                        except Exception:
                            print("[INFO] " + cfg["name"] + ": click_button_text '" + click_text + "' not found/clickable, continuing.")
                    for target in (page.frames if scan_frames else [page]):
                        try:
                            html = target.content()
                        except Exception:
                            continue
                        jobs.extend(scan_html_for_jobs(html, url, cfg, company, debug_samples))
                except Exception as e:
                    print("[WARN] " + cfg["name"] + " failed on " + url + ": " + str(e))
        finally:
            browser.close()

    print("[INFO] " + cfg["name"] + " (Playwright, generic): Found " + str(len(jobs)) + " postings.")
    if debug_samples:
        print("[DEBUG] " + cfg["name"] + " fallback matches (title | href):")
        for t, h in debug_samples:
            print("    " + t + " | " + h)
    return jobs


REMOVE_HIDDEN_JS = """() => {
  for (const el of Array.from(document.body.querySelectorAll('*'))) {
    if (!el.isConnected) continue;
    const st = getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden' || el.hidden) el.remove();
  }
  return document.documentElement.outerHTML;
}"""


def render_visible_html(url, extra_wait=3):
    """HTML of the page as a visitor sees it: loaded in a browser, with hidden elements removed.
    CMS pages (Elementor etc.) often keep closed/draft roles in the markup but hide them."""
    from playwright.sync_api import sync_playwright  # lazy import

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(user_agent=USER_AGENT)
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
            time.sleep(extra_wait)
            return page.evaluate(REMOVE_HIDDEN_JS)
        finally:
            browser.close()
