"""PeopleSoft careers pages that render results inside iframes (City of Calgary)."""
import time

from bs4 import BeautifulSoup

from ..textutil import has_role_word, is_plausible_title
from .base import USER_AGENT, make_job, require


def parse_peoplesoft_titles(html):
    soup = BeautifulSoup(html, "html.parser")
    titles = []
    for el in soup.find_all(["a", "span"]):
        text = el.get_text(" ", strip=True)
        if text and len(text) <= 140 and has_role_word(text) and is_plausible_title(text):
            titles.append(text)
    return titles


def fetch_peoplesoft_iframe(cfg, session=None):
    """cfg: url (the search-results page). Every posting shares that URL: PeopleSoft exposes no stable per-job link."""
    from playwright.sync_api import sync_playwright

    require(cfg, "name", "url")
    company = cfg.get("company", cfg["name"])
    url = cfg["url"]
    jobs, seen = [], set()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(user_agent=USER_AGENT)
            page.goto(url, wait_until="networkidle", timeout=40000)
            time.sleep(5)
            for frame in page.frames:
                try:
                    html = frame.content()
                except Exception:
                    continue
                for title in parse_peoplesoft_titles(html):
                    if title in seen:
                        continue
                    seen.add(title)
                    jobs.append(make_job(cfg, title, url, company, cfg.get("location_text", "Calgary"),
                                         structured=True, url_is_unique=False))
        finally:
            browser.close()
    print("[INFO] " + cfg["name"] + ": Found " + str(len(jobs)) + " postings.")
    return jobs
