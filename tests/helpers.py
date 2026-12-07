"""Shared test helpers: fake HTTP session, job factory, temp project directory."""
import json
import tempfile
from pathlib import Path

from job_matcher.config import Paths, load_config
from job_matcher.fetchers.base import make_job

SOURCE_CFG = {"name": "src", "company": "Acme"}


class FakeResponse:
    def __init__(self, payload=None, status=200, text=None):
        self.status_code = status
        self._payload = payload
        self.text = text if text is not None else (json.dumps(payload) if payload is not None else "")

    def json(self):
        return self._payload


class FakeSession:
    """Routes by URL substring; records every call."""

    def __init__(self, routes=None, default=None):
        self.routes, self.default, self.calls = routes or {}, default, []

    def _answer(self, method, url, kwargs):
        self.calls.append((method, url, kwargs))
        for key, handler in self.routes.items():
            if key in url:
                return handler(kwargs) if callable(handler) else handler
        return self.default or FakeResponse(status=404)

    def get(self, url, **kwargs):
        return self._answer("GET", url, kwargs)

    def post(self, url, **kwargs):
        return self._answer("POST", url, kwargs)


def job(title="Project Manager", company="Acme", url=None, source="src", location="Calgary, AB",
        structured=True, description="", **extra):
    url = url or "https://jobs.example.com/job/" + title.lower().replace(" ", "-")
    return make_job({"name": source, "company": company}, title, url, company, location, structured, description, **extra)


def temp_project(experience="# Me\n\n### Project Manager\n\n- Led a team of project managers delivering capital projects on schedule and on budget.\n",
                 sources=None, cache=None, config_text=None):
    """Creates a throwaway project directory; returns (Paths, cfg)."""
    root = Path(tempfile.mkdtemp(prefix="jm-test-"))
    paths = Paths(root)
    paths.experience.write_text(experience, encoding="utf-8")
    import yaml
    paths.sources.write_text(yaml.safe_dump({"sources": sources if sources is not None else [{"name": "src", "type": "workday"}]}))
    if cache is not None:
        paths.cache.write_text(json.dumps(cache))
    paths.config.write_text(config_text or "semantic: {backend: lexical}\nenrichment: {enabled: false}\n")
    return paths, load_config(paths.config)
