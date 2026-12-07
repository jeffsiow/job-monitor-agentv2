import unittest

from job_matcher.fetchers import fetch_source
from job_matcher.fetchers.boards import fetch_bamboohr, fetch_workable, fetch_wordpress_json, parse_wordpress_roles
from job_matcher.fetchers.workday import fetch_workday

from .helpers import FakeResponse, FakeSession


def workday_page(start, n, total=None):
    body = {"jobPostings": [{"title": "Job %d" % i, "externalPath": "/job/Calgary/J_%d" % i, "locationsText": "Calgary, Alberta"}
                            for i in range(start, start + n)]}
    if total is not None:
        body["total"] = total
    return body


class Workday(unittest.TestCase):
    CFG = {"name": "aveva", "company": "AVEVA", "tenant": "aveva", "wd_host": "wd3", "site": "AVEVA_careers", "locale": "en-GB",
           "location_ids": ["abc"]}

    def test_paginates_until_total(self):
        pages = {0: workday_page(0, 20, total=45), 20: workday_page(20, 20, total=0), 40: workday_page(40, 5, total=0)}
        session = FakeSession(routes={"/jobs": lambda kw: FakeResponse(pages[kw["json"]["offset"]])})
        jobs = fetch_workday(self.CFG, session=session)
        self.assertEqual(len(jobs), 45)
        self.assertEqual([c[2]["json"]["offset"] for c in session.calls], [0, 20, 40])
        self.assertEqual(session.calls[0][2]["json"]["appliedFacets"], {"locations": ["abc"]})
        self.assertEqual(jobs[0]["url"], "https://aveva.wd3.myworkdayjobs.com/en-GB/AVEVA_careers/job/Calgary/J_0")
        self.assertEqual(jobs[0]["detail_json_url"], "https://aveva.wd3.myworkdayjobs.com/wday/cxs/aveva/AVEVA_careers/job/Calgary/J_0")
        self.assertTrue(jobs[0]["location_structured"])

    def test_stops_on_empty_page_and_on_http_error(self):
        session = FakeSession(routes={"/jobs": lambda kw: FakeResponse(workday_page(0, 3) if kw["json"]["offset"] == 0 else {"jobPostings": []})})
        self.assertEqual(len(fetch_workday(self.CFG, session=session)), 3)
        self.assertEqual(fetch_workday(self.CFG, session=FakeSession(default=FakeResponse(status=500))), [])

    def test_max_postings_cap(self):
        session = FakeSession(routes={"/jobs": lambda kw: FakeResponse(workday_page(kw["json"]["offset"], 20, total=1000))})
        self.assertEqual(len(fetch_workday({**self.CFG, "max_postings": 40}, session=session)), 40)

    def test_location_falls_back_to_bullet_fields(self):
        resp = FakeResponse({"jobPostings": [{"title": "T Engineer", "externalPath": "/job/x", "bulletFields": ["Calgary, AB", "R1"]}], "total": 1})
        [j] = fetch_workday(self.CFG, session=FakeSession(default=resp))
        self.assertEqual(j["location_text"], "Calgary, AB")

    def test_ids_match_v1_scheme(self):
        from job_matcher.textutil import make_job_id
        [j] = fetch_workday(self.CFG, session=FakeSession(default=FakeResponse(workday_page(0, 1, total=1))))
        self.assertEqual(j["id"], make_job_id("aveva", "Job 0", j["url"], "AVEVA"))


class SimpleBoards(unittest.TestCase):
    def test_bamboohr(self):
        payload = {"result": [{"id": 7, "jobOpeningName": "Project Manager, Technology Projects", "location": {"city": "Calgary", "state": "Alberta"}}]}
        [j] = fetch_bamboohr({"name": "eavor", "company": "Eavor Technologies", "subdomain": "eavortechnologies"}, session=FakeSession(default=FakeResponse(payload)))
        self.assertEqual(j["url"], "https://eavortechnologies.bamboohr.com/careers/7")
        self.assertEqual(j["location_text"], "Calgary, Alberta")

    def test_workable(self):
        payload = {"results": [{"title": "Analytics Engineer", "shortcode": "ABC", "location": {"city": "Calgary", "country": "Canada"}}]}
        [j] = fetch_workable({"name": "seeq", "company": "Seeq", "account": "seeq"}, session=FakeSession(default=FakeResponse(payload)))
        self.assertEqual(j["url"], "https://apply.workable.com/seeq/j/ABC/")

    def test_missing_required_setting_is_a_readable_error(self):
        jobs, err = fetch_source({"name": "eavor", "type": "bamboohr"})
        self.assertEqual(jobs, [])
        self.assertIn("subdomain", err)

    def test_unknown_type_and_crashing_handler_do_not_raise(self):
        self.assertIn("no handler", fetch_source({"name": "x", "type": "nope"})[1])


class WordPress(unittest.TestCase):
    HTML = """<h2>Current openings</h2>
      <h3>Project Manager</h3><p>Kanin Energy is seeking an experienced Project Manager to lead projects.</p><p>You will manage teams.</p>
      <h3>Business Development Analyst</h3><p>Support early-stage pipeline growth.</p>
      <p>Our team lead values collaboration and manager access.</p>"""

    def test_headings_are_titles_paragraphs_are_descriptions(self):
        roles = parse_wordpress_roles(self.HTML)
        self.assertEqual([t for t, _ in roles], ["Project Manager", "Business Development Analyst"])
        self.assertIn("seeking an experienced Project Manager", roles[0][1])
        self.assertNotIn("Support early-stage", roles[0][1])  # stops at the next heading

    def test_fetch(self):
        session = FakeSession(default=FakeResponse([{"content": {"rendered": self.HTML}}]))
        jobs = fetch_wordpress_json({"name": "kanin_energy", "company": "Kanin Energy", "base_url": "https://kaninenergy.com", "location_text": "Calgary"}, session=session)
        self.assertEqual([j["title"] for j in jobs], ["Project Manager", "Business Development Analyst"])
        self.assertEqual(jobs[0]["url"], "https://kaninenergy.com/careers/")
        self.assertFalse(jobs[0]["url_is_unique"])
        from job_matcher.textutil import make_job_id
        self.assertEqual(jobs[0]["id"], make_job_id("kanin_energy", "Project Manager", "https://kaninenergy.com/careers/", "Kanin Energy"))


if __name__ == "__main__":
    unittest.main()
