import unittest

from job_matcher.cache import prune_junk, update_entries
from job_matcher.config import load_config
from job_matcher.dashboard import render_dashboard, safe_href
from job_matcher.enrich import description_from_detail_json, description_from_html, enrich_descriptions
from job_matcher.health import evaluate_sources

from .helpers import FakeResponse, FakeSession, job


class CacheTests(unittest.TestCase):
    def test_prune_removes_junk_but_keeps_decisions(self):
        cache = {
            "a": {"title": "Read More", "status": "dismissed"},
            "b": {"title": "Read More", "status": "applied"},       # you acted on it: keep
            "c": {"title": "Glen Allen", "status": "new"},
            "d": {"title": "Project Manager", "status": "dismissed"},
            "e": {"title": "x" * 300, "status": "new"},
        }
        self.assertEqual(prune_junk(cache), 3)
        self.assertEqual(sorted(cache), ["b", "d"])

    def test_update_entries_never_touches_user_fields(self):
        j = job()
        cache = {j["id"]: {"title": "old", "company": "old", "status": "applied", "first_seen": "2026-01-01", "updated_at": "2026-02-02T00:00:00Z"}}
        update_entries(cache, [j], "2026-11-29")
        e = cache[j["id"]]
        self.assertEqual((e["status"], e["first_seen"], e["updated_at"]), ("applied", "2026-01-01", "2026-02-02T00:00:00Z"))
        self.assertEqual((e["title"], e["last_seen"], e["url"]), (j["title"], "2026-11-29", j["url"]))


class DashboardSecurity(unittest.TestCase):
    EVIL = '<script>alert(1)</script>"><img src=x onerror=alert(2)>'

    def render(self, **kw):
        cfg = load_config("/nonexistent")
        cfg["dashboard"]["github_repo"] = kw.pop("repo", "")
        j = job(title=kw.get("title", "Project Manager"), company=kw.get("company", "Acme"), url=kw.get("url", "https://ok.example/job/1"),
                location=kw.get("location", "Calgary"))
        j["score"], j["score_detail"] = 0.5, {"semantic": 0.5, "title": 1.0, "feedback": None, "location": "match", "location_factor": 1.0}
        j["source"] = kw.get("source", "src")
        return render_dashboard([j], {}, "2026-11-29", cfg)

    def test_scraped_fields_are_escaped(self):
        html = self.render(title=self.EVIL, company=self.EVIL, location=self.EVIL, source=self.EVIL)
        self.assertNotIn("<script>alert(1)", html)
        self.assertNotIn("<img src=x", html)
        self.assertIn("&lt;script&gt;alert(1)", html)

    def test_non_http_urls_get_no_link(self):
        for bad in ["javascript:alert(1)", "data:text/html,<b>", "  JaVaScRiPt:alert(1)"]:
            self.assertEqual(safe_href(bad), "")
            self.assertNotIn("View Posting", self.render(url=bad))
        self.assertIn('href="https://ok.example/job/1"', self.render())
        self.assertIn('rel="noopener noreferrer"', self.render())

    def test_quote_in_url_cannot_break_out_of_attribute(self):
        html = self.render(url='https://ok.example/"onmouseover="alert(1)')
        self.assertNotIn('"onmouseover=', html)

    def test_csp_and_repo_prefill_escaped(self):
        html = self.render(repo='x"><script>1</script>')
        self.assertIn("Content-Security-Policy", html)
        self.assertIn("connect-src https://api.github.com", html)
        self.assertNotIn("<script>1</script>", html)

    def test_sync_targets_the_data_branch(self):
        html = self.render()
        self.assertIn('const DATA_BRANCH = "data";', html)
        self.assertIn("?ref=", html)
        cfg = load_config("/nonexistent")
        cfg["dashboard"]["data_branch"] = '</script><b>'
        evil = render_dashboard([], {}, "2026-11-29", cfg)
        self.assertNotIn("</script><b>", evil)  # branch name cannot close the script tag

    def test_health_banner(self):
        cfg = load_config("/nonexistent")
        html = render_dashboard([], {}, "2026-11-29", cfg, [{"name": "<b>x</b>", "flag": True, "message": "failed"}])
        self.assertIn("Source check", html)
        self.assertIn("&lt;b&gt;x", html)


class HealthTests(unittest.TestCase):
    def test_flags_and_baseline_protection(self):
        prev = {"a": {"count": 40}, "b": {"count": 5}, "c": {"count": 12}}
        health, stats = evaluate_sources({"a": 0, "b": 0, "c": 2, "d": 3}, {}, prev)
        flagged = {h["name"] for h in health if h["flag"]}
        self.assertEqual(flagged, {"a", "b", "c"})
        self.assertEqual(stats["a"]["count"], 40)   # a failed run must not become the new baseline
        self.assertEqual(stats["d"]["count"], 3)

    def test_errors_flagged(self):
        health, _ = evaluate_sources({"a": 0}, {"a": "ValueError: boom"}, {})
        self.assertTrue(health[0]["flag"])
        self.assertIn("boom", health[0]["message"])


class Enrichment(unittest.TestCase):
    def cfg(self, **over):
        cfg = load_config("/nonexistent")
        cfg["enrichment"].update(over)
        return cfg

    def test_description_extraction(self):
        ld = '<script type="application/ld+json">{"@type":"JobPosting","title":"T Engineer","description":"<p>Build things</p>"}</script>'
        self.assertEqual(description_from_html(ld), "Build things")
        meta = '<meta name="description" content="' + "word " * 30 + '">'
        self.assertTrue(description_from_html(meta).startswith("word word"))
        self.assertEqual(description_from_html('<meta name="description" content="short">'), "")
        self.assertEqual(description_from_detail_json({"jobPostingInfo": {"jobDescription": "<p>Hi <b>there</b></p>"}}), "Hi there")
        self.assertEqual(description_from_detail_json({"result": {"jobOpening": {"description": "<p>Bamboo</p>"}}}), "Bamboo")
        self.assertEqual(description_from_detail_json("nonsense"), "")

    def test_fetch_policy(self):
        has_desc = job("Has Desc", description="already here", url="https://x.com/job/1")
        workday = job("Workday Job", url="https://x.com/job/2", detail_json_url="https://x.com/wday/cxs/job/2")
        page = job("Page Job", url="https://x.com/job/3")
        shared = job("Shared Url", url="https://x.com/careers/", url_is_unique=False)
        skipped = job("Skip Me", url="https://x.com/job/5")
        session = FakeSession(routes={
            "/wday/": FakeResponse({"jobPostingInfo": {"jobDescription": "<p>From workday</p>"}}),
            "/job/3": FakeResponse(text='<script type="application/ld+json">{"@type":"JobPosting","title":"Page Job","description":"From page"}</script>'),
        })
        attempted, filled = enrich_descriptions([has_desc, workday, page, shared, skipped], self.cfg(),
                                                should_fetch=lambda j: j["title"] != "Skip Me", session=session)
        self.assertEqual((workday["description"], page["description"]), ("From workday", "From page"))
        self.assertEqual((has_desc["description"], skipped["description"]), ("already here", ""))
        self.assertEqual(shared["description"], "")
        self.assertFalse([c for c in session.calls if "careers" in c[1]])  # a shared search-page URL is never fetched
        self.assertEqual((attempted, filled), (3, 2))   # workday, page, shared (shared yields nothing)

    def test_cap_disabled_and_failures_are_harmless(self):
        jobs = [job("J%d" % i, url="https://x.com/job/%d" % i) for i in range(5)]
        self.assertEqual(enrich_descriptions(jobs, self.cfg(enabled=False), session=FakeSession())[0], 0)
        self.assertEqual(enrich_descriptions(jobs, self.cfg(max_fetches=2), session=FakeSession(default=FakeResponse(status=500)))[0], 2)

        class Boom:
            def get(self, *a, **k): raise RuntimeError("network down")
        self.assertEqual(enrich_descriptions(jobs[:1], self.cfg(), session=Boom()), (1, 0))


if __name__ == "__main__":
    unittest.main()
