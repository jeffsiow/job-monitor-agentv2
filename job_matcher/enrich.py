"""Fetch posting descriptions so scoring has more to go on than a title.

Sources, cheapest first: already on the job (JSON-LD / WordPress blurb) -> Workday/BambooHR detail JSON
-> the posting page's own JobPosting JSON-LD or meta description. Everything is best-effort: a failed
fetch just leaves the description empty and the job is scored on title + company.
"""
import time
from concurrent.futures import ThreadPoolExecutor

from bs4 import BeautifulSoup

from .fetchers.base import USER_AGENT, http_get
from .fetchers.generic import extract_jobposting_jsonld
from .textutil import html_to_text


def description_from_html(html, url=""):
    for jd in extract_jobposting_jsonld(html, url):
        if jd["description"]:
            return jd["description"]
    soup = BeautifulSoup(html, "html.parser")
    for attrs in ({"property": "og:description"}, {"name": "description"}):
        tag = soup.find("meta", attrs=attrs)
        if tag and len((tag.get("content") or "").strip()) >= 100:
            return tag["content"].strip()
    return ""


def description_from_detail_json(data):
    """Workday: {'jobPostingInfo': {'jobDescription': '<html>'}}; BambooHR: {'result': {'jobOpening': {'description': ...}}}."""
    if not isinstance(data, dict):
        return ""
    info = data.get("jobPostingInfo")
    if isinstance(info, dict) and info.get("jobDescription"):
        return html_to_text(info["jobDescription"])
    opening = (data.get("result") or {}).get("jobOpening") if isinstance(data.get("result"), dict) else None
    if isinstance(opening, dict) and opening.get("description"):
        return html_to_text(opening["description"])
    return ""


def _fetch_one(job, timeout, max_chars, deadline, session):
    if time.monotonic() > deadline:
        return None
    try:
        if job.get("detail_json_url"):
            resp = http_get(job["detail_json_url"], session=session, timeout=timeout,
                            headers={"Accept": "application/json", "User-Agent": USER_AGENT})
            if resp.status_code == 200:
                text = description_from_detail_json(resp.json())
                if text:
                    return text[:max_chars]
        if job.get("url_is_unique", True) and job.get("url", "").startswith("http"):
            resp = http_get(job["url"], session=session, timeout=timeout)
            if resp.status_code == 200:
                return description_from_html(resp.text, job["url"])[:max_chars]
    except Exception:
        return ""
    return ""


def enrich_descriptions(jobs, cfg, should_fetch=lambda job: True, session=None):
    """Fills job['description'] in place for jobs that lack one. Returns (attempted, filled)."""
    ecfg = cfg["enrichment"]
    if not ecfg.get("enabled", True):
        return 0, 0
    max_chars = int(ecfg["max_chars"])
    for job in jobs:  # trim descriptions that arrived with the job
        job["description"] = (job.get("description") or "")[:max_chars]
    todo = [j for j in jobs if not j["description"] and should_fetch(j)][: int(ecfg["max_fetches"])]
    if not todo:
        return 0, 0
    deadline = time.monotonic() + float(ecfg["deadline_seconds"])
    with ThreadPoolExecutor(max_workers=int(ecfg["workers"])) as pool:
        results = list(pool.map(
            lambda j: _fetch_one(j, float(ecfg["timeout_seconds"]), max_chars, deadline, session), todo))
    filled = 0
    for job, text in zip(todo, results):
        if text:
            job["description"] = text
            filled += 1
    return len(todo), filled
