#!/usr/bin/env python3
"""Turn a Workday careers URL into a sources.yaml entry.

Open the company's Workday careers page, apply the location filter you want (e.g. Calgary), and paste the
address bar URL here:

    python scripts/workday_config.py "https://aveva.wd3.myworkdayjobs.com/en-GB/AVEVA_careers?locations=ce13858e525f100c6c92e5ed60dd0000"

Prints a ready-to-paste entry. Every filter in the URL (locations, jobFamilyGroup, workerSubType, ...) is kept as a facet.
"""
import re
import sys
from urllib.parse import parse_qs, urlparse

NOT_FACETS = {"q", "searchText", "sort", "page", "redirect"}
LOCALE_RE = re.compile(r"^[a-z]{2}(-[A-Za-z]{2,4})?$")


def workday_entry(url):
    u = urlparse(url)
    m = re.match(r"^([\w-]+)\.(wd\d+)\.myworkdayjobs\.com$", u.netloc, re.IGNORECASE)
    if not m:
        raise ValueError("not a Workday careers URL (expected <tenant>.wdN.myworkdayjobs.com): " + url)
    tenant, wd_host = m.group(1), m.group(2)
    parts = [p for p in u.path.split("/") if p]
    while parts and parts[-1].lower() in ("jobs", "job", "search"):
        parts.pop()  # .../Suncor_External/jobs is the search view of site Suncor_External
    locale = "en-US"
    if parts and LOCALE_RE.match(parts[0]) and len(parts) > 1:
        locale = parts.pop(0)
    if not parts:
        raise ValueError("no site name in the URL path (expected /<locale>/<site>)")
    entry = {"name": tenant.lower().replace("-", "_"), "type": "workday", "company": tenant.title(),
             "tenant": tenant, "wd_host": wd_host, "site": parts[0], "locale": locale}
    facets = {}
    for key, vals in parse_qs(u.query).items():
        if key in NOT_FACETS:
            continue
        ids = [v for val in vals for v in val.split(",") if v]
        if ids:
            facets[key] = ids
    if facets:
        entry["facets"] = facets
    return entry


def to_yaml(entry):
    lines = ["  - name: " + entry["name"], "    type: workday", '    company: "' + entry["company"] + '"',
             "    tenant: " + entry["tenant"], "    wd_host: " + entry["wd_host"], "    site: " + entry["site"],
             "    locale: " + entry["locale"]]
    if "facets" in entry:
        lines.append("    facets:")
        for key, ids in entry["facets"].items():
            lines.append("      " + key + ": [" + ", ".join('"' + i + '"' for i in ids) + "]")
    else:
        lines.append("    # no filters: copy the URL after applying the site's own filters to limit results")
    return "\n".join(lines)


if __name__ == "__main__":
    for arg in sys.argv[1:] or [input("Workday careers URL: ")]:
        print(to_yaml(workday_entry(arg)) + "\n")
