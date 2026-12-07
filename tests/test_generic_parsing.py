import json
import unittest

from job_matcher.fetchers.generic import (clean_card_text, extract_jobposting_jsonld, looks_like_job_href,
                                          normalize_job_url, scan_html_for_jobs)

CFG = {"name": "src", "company": "Acme"}


def scan(html, cfg=CFG, base="https://careers.example.com/search"):
    return scan_html_for_jobs(html, base, cfg, cfg.get("company", "Acme"))


class AnchorFallback(unittest.TestCase):
    def test_icims_card_blob_yields_title_and_location(self):
        html = ('<a href="https://x.icims.com/jobs/3078/forward-deployment-engineer/login">Apply Now Forward Deployment Engineer '
                'Req ID: 3078 Location US home Remote Department Professional Services Apply Now</a>')
        [j] = scan(html)
        self.assertEqual(j["title"], "Forward Deployment Engineer")
        self.assertIn("Remote", j["location_text"])
        self.assertTrue(j["location_structured"])
        self.assertTrue(j["url"].endswith("/job"), j["url"])  # login suffix swapped for the public page

    def test_read_more_anchor_takes_title_from_its_own_card(self):
        html = """
        <div class="card"><h3>Lead Backend Engineer</h3><p>Paris</p><a href="/jobs/1234-lead-backend">Read More</a></div>
        <div class="card"><h3>Senior HR Manager</h3><p>Remote</p><a href="/jobs/5678-senior-hr">Read More</a></div>"""
        jobs = scan(html)
        self.assertEqual([j["title"] for j in jobs], ["Lead Backend Engineer", "Senior HR Manager"])
        self.assertEqual(jobs[0]["url"], "https://careers.example.com/jobs/1234-lead-backend")

    def test_read_more_with_no_card_of_its_own_is_dropped_not_borrowed(self):
        # three links share one container; borrowing the first heading would mislabel the others
        html = """<div><h2>Open roles</h2>
          <a href="/jobs/1111-a">Read More</a><a href="/jobs/2222-b">Read More</a><a href="/jobs/3333-c">Read More</a></div>"""
        self.assertEqual(scan(html), [])

    def test_location_text_before_the_title_does_not_become_the_title(self):
        html = '<a href="/job/987/consultant"><strong>Glen Allen</strong><h3>Senior Lead Consultant</h3></a>'
        [j] = scan(html)
        self.assertEqual(j["title"], "Senior Lead Consultant")

    def test_navigation_links_are_ignored(self):
        html = '<a href="/about/jobs/leadership-team">Leadership</a><a href="/jobs/search">Search jobs</a><a href="/privacy">Privacy Policy</a>'
        self.assertEqual(scan(html), [])

    def test_job_href_pattern(self):
        self.assertTrue(looks_like_job_href("/job/12345/engineer"))
        self.assertTrue(looks_like_job_href("/careers?gh_jid=998877"))
        self.assertFalse(looks_like_job_href("/jobs/search"))
        self.assertFalse(looks_like_job_href("/about-us"))

    def test_normalize_job_url_only_touches_icims_login_links(self):
        self.assertEqual(normalize_job_url("https://a.icims.com/jobs/1/x/login"), "https://a.icims.com/jobs/1/x/job")
        self.assertEqual(normalize_job_url("https://other.com/jobs/1/login"), "https://other.com/jobs/1/login")

    def test_clean_card_text_fallback_strips_apply_now(self):
        self.assertEqual(clean_card_text("Apply Now Project Manager Apply Now"), ("Project Manager", ""))


class JsonLd(unittest.TestCase):
    def page(self, posting):
        return '<script type="application/ld+json">' + json.dumps(posting) + "</script>"

    def test_extracts_fields_and_never_uses_company_homepage_as_job_url(self):
        posting = {"@type": "JobPosting", "title": "Project Manager", "description": "<p>Lead <b>big</b> projects.</p>",
                   "hiringOrganization": {"name": "Real Employer", "sameAs": "https://employer.example"},
                   "jobLocation": {"address": {"addressLocality": "Calgary", "addressRegion": "AB", "addressCountry": "CA"}}}
        [j] = scan(self.page(posting))
        self.assertEqual(j["url"], "https://careers.example.com/search")
        self.assertEqual(j["company"], "Acme")
        self.assertEqual(j["description"], "Lead big projects.")
        self.assertEqual(j["location_text"], "Calgary, AB, CA")
        self.assertTrue(j["location_structured"])

    def test_company_from_posting_flag(self):
        posting = {"@type": "JobPosting", "title": "Project Manager", "url": "https://x.com/j/1",
                   "hiringOrganization": {"name": "Real Employer"}}
        [j] = scan(self.page(posting), cfg={**CFG, "company_from_posting": True})
        self.assertEqual(j["company"], "Real Employer")

    def test_telecommute_and_graph_and_lists(self):
        graph = {"@graph": [{"@type": "WebPage"}, {"@type": ["JobPosting"], "title": "Analyst Role", "url": "/j/9",
                                                    "jobLocationType": "TELECOMMUTE"}]}
        [j] = scan(self.page(graph))
        self.assertEqual(j["url"], "https://careers.example.com/j/9")
        self.assertIn("Remote", j["location_text"])

    def test_json_ld_takes_priority_over_anchors(self):
        html = self.page({"@type": "JobPosting", "title": "Real Posting", "url": "https://x.com/j/1"}) + '<a href="/job/2/other">Other Engineer</a>'
        self.assertEqual([j["title"] for j in scan(html)], ["Real Posting"])

    def test_bad_json_is_ignored(self):
        self.assertEqual(extract_jobposting_jsonld('<script type="application/ld+json">{nope</script>', "https://x.com"), [])


if __name__ == "__main__":
    unittest.main()
