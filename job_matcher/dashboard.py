"""Static HTML dashboard. Every scraped value is HTML-escaped: the page also holds your GitHub token
in localStorage, so a hostile job title must never be able to run script."""
import json
import os
from datetime import datetime, timezone
from html import escape
from pathlib import Path

from .cache import posting_age

ASSETS = Path(__file__).parent / "assets"

# Defence in depth: even if something slipped through, the page may only talk to api.github.com.
CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
       "connect-src https://api.github.com; base-uri 'none'; form-action 'none'")


def safe_href(url):
    url = (url or "").strip()
    return url if url.lower().startswith(("http://", "https://")) else ""


def _short(text, n=80):
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1] + "\u2026"


def _score_tooltip(job):
    d = job.get("score_detail") or {}
    parts = ["semantic " + str(d.get("semantic")), "title " + str(d.get("title"))]
    parts.append("feedback " + (str(d["feedback"]) if d.get("feedback") is not None else "n/a"))
    parts.append("location " + str(d.get("location")) + " x" + str(d.get("location_factor")))
    return " | ".join(parts)


def render_job_row(job, cache, today_str):
    job_id = escape(job["id"], quote=True)  # hex in practice; escaped anyway
    entry = cache.get(job["id"], {})
    status = entry.get("status", "new")
    if status not in ("new", "interested", "applied", "dismissed"):
        status = "new"
    age = posting_age(entry.get("first_seen", today_str))
    href = safe_href(job["url"])
    link = ('<a href="' + escape(href, quote=True) + '" target="_blank" rel="noopener noreferrer" class="btn-link" '
            'style="margin-top: 4px;">View Posting &#8599;</a>') if href else ""

    def btn(s, title, icon):
        active = " active-" + s if status == s else ""
        return ('<button title="' + title + '" data-status-btn="' + s + '" class="btn-action' + active +
                '" onclick="queueStatusChange(\'' + job_id + "', '" + s + '\')">' + icon + "</button>")

    return (
        '<tr id="job-row-' + job_id + '" data-status="' + status + '">'
        '<td><span class="score-badge" title="' + escape(_score_tooltip(job), quote=True) + '">'
        + format(job["score"], ".2f") + "</span></td>"
        '<td><div><span class="status-tag status-' + status + '">' + status + "</span></div>"
        "<strong>" + escape(job["title"]) + "</strong><br>"
        '<span class="location-tag">' + (escape(_short(job.get("location_text", ""))) or "\u2014") + "</span><br>"
        + link + "</td>"
        "<td>" + escape(job["company"]) + "</td>"
        "<td>" + escape(age) + "</td>"
        "<td>" + escape(job["source"]) + "</td>"
        '<td><div class="btn-group">'
        + btn("interested", "Mark Interested", "&#11088;")
        + btn("applied", "Mark Applied", "&#128640;")
        + btn("dismissed", "Dismiss Posting", "&#10060;")
        + btn("new", "Reset to Inbox", "&#128229;")
        + "</div></td></tr>"
    )


def render_health(health):
    flagged = [h for h in health if h["flag"]]
    if not flagged:
        return ""
    items = "".join(
        "<li><strong>" + escape(h["name"]) + "</strong>: " + escape(h["message"]) + "</li>" for h in flagged
    )
    return ('<div class="health"><strong>&#9888; Source check</strong> &mdash; these sources returned fewer postings '
            "than usual or failed; their results may be missing today:<ul>" + items + "</ul></div>\n")


def render_dashboard(ranked_jobs, cache, today_str, cfg, health=()):
    title = escape(cfg["dashboard"]["title"].replace("{today}", today_str))
    repo = escape(cfg["dashboard"].get("github_repo") or os.environ.get("GITHUB_REPOSITORY", ""), quote=True)
    rows = "".join(render_job_row(j, cache, today_str) for j in ranked_jobs)
    css = (ASSETS / "dashboard.css").read_text(encoding="utf-8") + (
        "\n.health { background: #fff3cd; border: 1px solid #ffeeba; padding: 10px 15px; border-radius: 6px; margin-bottom: 15px; }"
        "\n.health ul { margin: 6px 0 0 18px; padding: 0; }\n")
    branch_js = json.dumps(cfg["dashboard"].get("data_branch", "") or "").replace("</", "<\\/")
    built_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    js = "const DATA_BRANCH = " + branch_js + ";\nconst BUILT_AT = " + json.dumps(built_at) + ";\n" + (ASSETS / "dashboard.js").read_text(encoding="utf-8")
    th = lambda i, kind, label: '<th onclick="sortTable(%d, \'%s\')">%s</th>' % (i, kind, label)  # noqa: E731
    return (
        "<!DOCTYPE html>\n<html>\n<head>\n<meta charset=\"UTF-8\">\n"
        '<meta http-equiv="Content-Security-Policy" content="' + CSP + '">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        "<title>" + title + "</title>\n<style>\n" + css + "</style>\n<script>\n" + js + "</script>\n</head>\n<body>\n"
        "<h1>" + title + "</h1>\n"
        '<div class="sub">' + str(len(ranked_jobs)) + " postings found. Click statuses freely, then hit &quot;Sync Now&quot; "
        "to save &mdash; nothing is written to GitHub until you sync.</div>\n"
        + render_health(health) +
        '<div class="token-bar">'
        '<input id="ghTokenInput" type="password" placeholder="GitHub token (fine-grained, this repo only, Contents: read/write)">'
        '<input id="ghRepoInput" type="text" placeholder="owner/repo" value="' + repo + '">'
        '<button onclick="setGithubConfig()">Save</button>'
        '<button id="syncBtn" onclick="syncNow()">Sync Now (<span id="pendingCount">0</span>)</button>'
        '<button class="clear-link" onclick="clearBrowserData()">Clear saved token / pending changes</button>'
        "</div>\n"
        '<div class="tabs">'
        + "".join('<button class="tab" id="tab-%s" onclick="filterTab(\'%s\')">%s</button>' % (k, k, k.title())
                  for k in ("new", "interested", "applied", "dismissed", "all"))
        + "</div>\n"
        '<div class="controls"><input id="searchBox" type="text" placeholder="Search title, company..." oninput="applyFilters()"></div>\n'
        '<table id="jobTable"><thead><tr>'
        + th(0, "number", "Score") + th(1, "text", "Job") + th(2, "text", "Company") + th(3, "text", "Posted") + th(4, "text", "Source")
        + "<th>Status</th></tr></thead><tbody>" + rows + "</tbody></table>\n</body>\n</html>\n"
    )
