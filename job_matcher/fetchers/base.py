"""Shared pieces for all fetchers."""
import time

import requests

from ..textutil import make_job_id

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
DEFAULT_TIMEOUT = 20


RETRY_STATUSES = (429, 502, 503, 504)
MAX_ATTEMPTS = 4
MAX_BACKOFF = 30


def _retry_delay(resp, attempt, base=2):
    """Honour Retry-After (seconds) if sent, else back off 2s, 4s, 8s ... capped."""
    try:
        header = (getattr(resp, "headers", None) or {}).get("Retry-After")
        if header:
            return min(float(header), MAX_BACKOFF)
    except (TypeError, ValueError):
        pass
    return min(base * 2 ** attempt, MAX_BACKOFF)


def _with_retries(send, attempts=MAX_ATTEMPTS, base=2):
    resp = send()
    for attempt in range(attempts - 1):
        if resp.status_code not in RETRY_STATUSES:
            break
        time.sleep(_retry_delay(resp, attempt, base))
        resp = send()
    return resp


def http_get(url, session=None, attempts=MAX_ATTEMPTS, backoff=2, **kwargs):
    kwargs.setdefault("timeout", DEFAULT_TIMEOUT)
    kwargs.setdefault("headers", {"User-Agent": USER_AGENT})
    return _with_retries(lambda: (session or requests).get(url, **kwargs), attempts, backoff)


def http_post(url, session=None, attempts=MAX_ATTEMPTS, backoff=2, **kwargs):
    kwargs.setdefault("timeout", DEFAULT_TIMEOUT)
    return _with_retries(lambda: (session or requests).post(url, **kwargs), attempts, backoff)


def make_job(cfg, title, url, company=None, location_text="", structured=False, description="", **extra):
    """Uniform job dict.

    structured=True means location_text came from a dedicated field (API / JSON-LD) rather than
    text scraped from around a link, which makes a *non*-match meaningful (see scoring.classify_location).
    """
    company = company or cfg.get("company", cfg["name"])
    job = {
        "id": make_job_id(cfg["name"], title, url, company),
        "source": cfg["name"],
        "title": title,
        "company": company,
        "url": url or "",
        "location_text": location_text or "",
        "location_structured": bool(structured and location_text),
        "description": description or "",
    }
    job.update(extra)
    return job


def require(cfg, *keys):
    """Config keys a fetcher cannot work without; raises a readable error instead of a KeyError."""
    missing = [k for k in keys if not cfg.get(k)]
    if missing:
        raise ValueError("source '%s' (type %s) is missing required setting(s): %s"
                         % (cfg.get("name", "?"), cfg.get("type", "?"), ", ".join(missing)))
