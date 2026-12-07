"""Shared pieces for all fetchers."""
import requests

from ..textutil import make_job_id

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
DEFAULT_TIMEOUT = 20


def http_get(url, session=None, **kwargs):
    kwargs.setdefault("timeout", DEFAULT_TIMEOUT)
    kwargs.setdefault("headers", {"User-Agent": USER_AGENT})
    return (session or requests).get(url, **kwargs)


def http_post(url, session=None, **kwargs):
    kwargs.setdefault("timeout", DEFAULT_TIMEOUT)
    return (session or requests).post(url, **kwargs)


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
