"""Configuration: built-in defaults, overridden by config.yaml (all optional)."""
import copy
import os
from pathlib import Path

import yaml

DEFAULTS = {
    "location": {
        # Text that means "fine for me". Matched case-insensitively as substrings.
        "match": ["calgary", "alberta", "remote", "work from home", "telecommute", "distributed"],
        # Country-only text ("Canada") is only a weak signal.
        "weak": ["canada"],
        # Explicit places you do NOT want. Only ever used to flag a mismatch.
        "reject": [],
        # "Remote" limited to these regions doesn't count (unless a match/weak term is also present).
        "remote_excluded_regions": [
            "united states", "usa", "u.s.", "us only", "emea", "apac", "europe", "uk", "india", "latam",
        ],
        # true = drop postings located outside Canada/the US entirely (see regions.py); extra terms optional.
        "exclude_outside_canada_us": False,
        "exclude_extra": [],
        "keep_extra": [],
        # Multiplier applied to the final score.
        "factors": {"match": 1.0, "weak": 0.95, "unknown": 0.9, "mismatch": 0.4},
    },
    "titles": {
        "boost": ["project manager", "program manager", "project engineer", "project director"],
        "avoid": ["intern", "internship"],
    },
    "weights": {"semantic": 0.5, "title": 0.25, "feedback": 0.25},
    "semantic": {
        "backend": "auto",  # auto | fastembed | lexical
        "model": "BAAI/bge-small-en-v1.5",
        "top_k": 3,  # a posting's score = mean similarity to its k best-matching experience entries
    },
    "feedback": {"k": 3, "min_positive": 3, "min_negative": 3},
    "enrichment": {
        "enabled": True,
        "max_fetches": 120,
        "workers": 8,
        "timeout_seconds": 15,
        "deadline_seconds": 150,
        "max_chars": 2500,
    },
    "reports": {"keep": 14},  # how many dated reports/report-*.html to keep
    "dashboard": {
        "title": "Job Matching Dashboard \u2014 {today}",
        "github_repo": "",  # blank -> $GITHUB_REPOSITORY, else the user types it in the page
        "data_branch": "data",  # branch holding jobs_cache.json (Sync Now writes there); "" = same branch as the page
    },
}


def base_dir():
    return Path(os.environ.get("JOB_MATCHER_HOME") or Path(__file__).resolve().parent.parent)


def _merge(base, override):
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = value
    return base


def load_config(path=None):
    cfg = copy.deepcopy(DEFAULTS)
    path = Path(path) if path else base_dir() / "config.yaml"
    if path.exists():
        with open(path, "r", encoding="utf-8") as f:
            _merge(cfg, yaml.safe_load(f) or {})
    return cfg


def _first_existing(*candidates):
    return next((p for p in candidates if p.exists()), candidates[0])


class Paths:
    """All file locations.

    root = the code checkout. data = where *your* files live (cache, sources, config, generated dashboard).
    They are the same folder unless JOB_MATCHER_DATA points elsewhere, which is how the GitHub Action keeps
    your data on a separate `data` branch checked out next to the code. sources.yaml / config.yaml are also
    looked up in root as a fallback so a single-folder setup keeps working.
    """

    def __init__(self, root=None, data=None):
        self.root = Path(root) if root else base_dir()
        self.data = Path(data) if data else Path(os.environ.get("JOB_MATCHER_DATA") or self.root)
        self.experience = self.data / "experience_library.md"
        self.cache = self.data / "jobs_cache.json"
        self.sources = _first_existing(self.data / "sources.yaml", self.root / "sources.yaml")
        self.config = _first_existing(self.data / "config.yaml", self.root / "config.yaml")
        self.source_stats = self.data / "source_stats.json"
        self.reports = self.data / "reports"
        self.docs = self.data / "docs"


def load_experience(paths):
    """Your experience library: the EXPERIENCE_LIBRARY environment variable (a GitHub Actions secret, so the
    text never enters a public repo) or, locally, experience_library.md."""
    text = os.environ.get("EXPERIENCE_LIBRARY", "")
    if text.strip():
        return text
    if paths.experience.exists():
        return paths.experience.read_text(encoding="utf-8")
    raise SystemExit(
        "No experience library found. Provide it as the EXPERIENCE_LIBRARY secret (GitHub Actions) or as "
        + str(paths.experience) + " (see experience_library.example.md for the expected shape)."
    )
