import unittest

from job_matcher.fetchers import fetch_source
from job_matcher.fetchers.boards import fetch_bamboohr, fetch_greenhouse, fetch_workable, fetch_wordpress_json, parse_wordpress_roles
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
        with self.assertRaises(RuntimeError):  # a failed first page is a failure, not "0 postings"
            fetch_workday(self.CFG, session=FakeSession(default=FakeResponse(status=500)))

    def test_facets_are_sent(self):
        seen = []
        session = FakeSession(routes={"/jobs": lambda kw: (seen.append(kw["json"]), FakeResponse(workday_page(0, 1, total=1)))[1]})
        fetch_workday({**self.CFG, "location_ids": ["L"], "facets": {"jobFamilyGroup": ["A", "B"]}}, session=session)
        self.assertEqual(seen[0]["appliedFacets"], {"jobFamilyGroup": ["A", "B"], "locations": ["L"]})

    def test_429_is_retried_then_succeeds(self):
        from unittest import mock
        answers = [FakeResponse(status=429), FakeResponse(status=429), FakeResponse(workday_page(0, 2, total=2))]
        session = FakeSession(routes={"/jobs": lambda kw: answers.pop(0)})
        with mock.patch("job_matcher.fetchers.base.time.sleep") as sleep:
            jobs = fetch_workday(self.CFG, session=session)
        self.assertEqual(len(jobs), 2)
        self.assertEqual(sleep.call_count, 2)

    def test_429_falls_back_to_browser(self):
        from unittest import mock
        calls = []

        class FakeBrowser:
            def __init__(self, landing_url):
                calls.append(("open", landing_url))

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                calls.append(("close",))

            def post(self, url, payload):
                calls.append(("post", payload["offset"]))
                return 200, workday_page(payload["offset"], 2, total=2)

        with mock.patch("job_matcher.fetchers.base.time.sleep"):
            jobs = fetch_workday(self.CFG, session=FakeSession(default=FakeResponse(status=429)), browser_factory=FakeBrowser)
        self.assertEqual(len(jobs), 2)
        self.assertEqual(calls[0], ("open", "https://aveva.wd3.myworkdayjobs.com/en-GB/AVEVA_careers"))
        self.assertEqual(calls[-1], ("close",))

    def test_persistent_429_surfaces_as_failure(self):
        from unittest import mock
        with mock.patch("job_matcher.fetchers.base.time.sleep"):
            jobs, err = fetch_source_with(self.CFG, FakeSession(default=FakeResponse(status=429)))
        self.assertEqual(jobs, [])
        self.assertIn("429", err)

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


def fetch_source_with(cfg, session):
    """fetch_source's error isolation, but with an injected fake session."""
    try:
        return fetch_workday(cfg, session=session), None
    except Exception as e:  # noqa: BLE001
        return [], type(e).__name__ + ": " + str(e)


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

    CARDS = """<div class="e-con"><h3>Project Manager</h3><p>Lead geothermal projects.</p>
        <a href="/project-manager-2/">View job description</a></div>
      <div class="e-con"><h3>Business Development Analyst</h3><p>Pipeline growth.</p>
        <a href="https://kaninenergy.com/business-development-analyst/">View job description</a></div>
      <div class="e-con"><h3>Business Development Analyst</h3><a href="/business-development-analyst/">View job description</a></div>
      <a href="https://example.org/x">View job description</a>"""

    def test_falls_back_to_page_html_when_rest_api_is_not_json(self):
        class NotJson(FakeResponse):
            def json(self):
                raise ValueError("Expecting value")
        session = FakeSession(routes={"/wp-json/": NotJson(text="<html>blocked</html>")},
                              default=FakeResponse(text=self.CARDS))
        jobs = fetch_wordpress_json({"name": "kanin_energy", "company": "Kanin Energy", "base_url": "https://kaninenergy.com", "location_text": "Calgary"}, session=session)
        self.assertEqual([j["title"] for j in jobs], ["Project Manager", "Business Development Analyst"])
        self.assertEqual(jobs[0]["url"], "https://kaninenergy.com/project-manager-2/")
        self.assertIn("geothermal", jobs[0]["description"])

    def test_page_http_error_is_a_failure(self):
        class NotJson(FakeResponse):
            def json(self):
                raise ValueError("x")
        session = FakeSession(routes={"/wp-json/": NotJson()}, default=FakeResponse(status=403))
        with self.assertRaises(RuntimeError):
            fetch_wordpress_json({"name": "k", "base_url": "https://kaninenergy.com"}, session=session)


class Greenhouse(unittest.TestCase):
    def test_fetch(self):
        payload = {"jobs": [{"title": "Senior Project Manager", "absolute_url": "https://job-boards.eu.greenhouse.io/cognite/jobs/1",
                             "location": {"name": "USA (remote)"}, "content": "&lt;p&gt;Lead &amp;amp; deliver&lt;/p&gt;"},
                            {"title": "", "absolute_url": "x"}]}
        [j] = fetch_greenhouse({"name": "cognite", "company": "Cognite", "board": "cognite"}, session=FakeSession(default=FakeResponse(payload)))
        self.assertEqual(j["location_text"], "USA (remote)")
        self.assertTrue(j["location_structured"])
        self.assertIn("Lead", j["description"])

    def test_error_and_missing_board(self):
        with self.assertRaises(RuntimeError):
            fetch_greenhouse({"name": "c", "board": "c"}, session=FakeSession(default=FakeResponse(status=404)))
        self.assertIn("board", fetch_source({"name": "c", "type": "greenhouse"})[1])


class Airtable(unittest.TestCase):
    def test_rows_to_jobs(self):
        from job_matcher.fetchers.airtable import parse_airtable_rows
        headers = ["Job Title", "Company", "Location", "Remote", "Apply"]
        rows = [[("Senior Project Manager", []), ("Acme Geothermal", []), ("Calgary, AB", []), ("Onsite", []), ("Apply", ["https://boards.greenhouse.io/acme/jobs/1"])],
                [("Senior Project Manager", []), ("Acme Geothermal", []), ("Calgary, AB", []), ("Onsite", []), ("Apply", ["https://boards.greenhouse.io/acme/jobs/1"])],
                [("Remote", []), ("X", []), ("", []), ("", []), ("", [])]]
        jobs = parse_airtable_rows(headers, rows, {"name": "ctl", "company": "Climate Tech List", "company_from_posting": True}, "https://www.climatetechlist.com/jobs")
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["company"], "Acme Geothermal")
        self.assertEqual(jobs[0]["url"], "https://boards.greenhouse.io/acme/jobs/1")
        self.assertTrue(jobs[0]["location_structured"])


    def test_row_filters(self):
        from job_matcher.fetchers.airtable import row_matches
        h = ["Position Title", "Remote", "Job Location", "City"]
        cells = [("x", []), ("Onsite only", []), ("Calgary, AB", []), ("", [])]
        self.assertTrue(row_matches(h, cells, {"Job Location|City": "calgary", "Remote": "onsite"}))
        self.assertFalse(row_matches(h, cells, {"Job Location|City": "toronto"}))
        self.assertFalse(row_matches(h, cells, {"Remote": "remote only"}))


    def test_date_filter(self):
        from datetime import date
        from job_matcher.fetchers.airtable import parse_airtable_rows, parse_listed_date
        self.assertEqual(parse_listed_date("2026-12-01"), date(2026, 12, 1))
        self.assertEqual(parse_listed_date("12/05/2026"), date(2026, 12, 5))  # month first: what Climate Tech List actually shows
        self.assertEqual(parse_listed_date("25/12/2026"), date(2026, 12, 25))  # impossible as m/d: falls back to d/m
        self.assertEqual(parse_listed_date("05/12/2026", "%d/%m/%Y"), date(2026, 12, 5))  # explicit date_format wins
        self.assertEqual(parse_listed_date("Dec 1, 2026"), date(2026, 12, 1))
        self.assertIsNone(parse_listed_date("yesterday"))
        headers = ["Position Title", "Company", "Date first listed"]
        mk = lambda d: [("Senior Project Manager " + d, []), ("Acme", []), (d, [])]
        stats = {}
        jobs = parse_airtable_rows(headers, [mk("2026-12-05"), mk("2026-11-01"), mk("soon")], {"name": "ctl", "max_age_days": 14},
                                   "https://x", today=date(2026, 12, 8), stats=stats)
        self.assertEqual(len(jobs), 2)  # recent kept, old dropped, unreadable kept (and counted)
        self.assertEqual((stats["too_old"], stats["unparsed_dates"]), (1, 1))


class WorkdayConfigHelper(unittest.TestCase):
    def test_url_to_entry(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("workday_config", "scripts/workday_config.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        e = mod.workday_entry("https://aveva.wd3.myworkdayjobs.com/en-GB/AVEVA_careers?locations=ce13858e525f100c6c92e5ed60dd0000&q=x")
        self.assertEqual((e["tenant"], e["wd_host"], e["site"], e["locale"]), ("aveva", "wd3", "AVEVA_careers", "en-GB"))
        self.assertEqual(e["facets"], {"locations": ["ce13858e525f100c6c92e5ed60dd0000"]})
        e = mod.workday_entry("https://acme.wd1.myworkdayjobs.com/External?locations=a&locations=b")
        self.assertEqual((e["site"], e["locale"], e["facets"]), ("External", "en-US", {"locations": ["a", "b"]}))
        e = mod.workday_entry("https://suncor.wd1.myworkdayjobs.com/en-US/Suncor_External/jobs?locations=L&jobFamilyGroup=A&jobFamilyGroup=B")
        self.assertEqual((e["site"], e["facets"]), ("Suncor_External", {"locations": ["L"], "jobFamilyGroup": ["A", "B"]}))
        e = mod.workday_entry("https://cenovus.wd3.myworkdayjobs.com/careers?workerSubType=W&q=pm")
        self.assertEqual((e["site"], e["locale"], e["facets"]), ("careers", "en-US", {"workerSubType": ["W"]}))
        with self.assertRaises(ValueError):
            mod.workday_entry("https://example.com/jobs")


class SourceCleanup(unittest.TestCase):
    def test_icims_double_links_collapse(self):
        from job_matcher.fetchers import dedupe_within_source
        mk = lambda url: {"source": "s", "title": "Senior Manager", "url": url}
        jobs = dedupe_within_source([mk("https://x.icims.com/jobs/3072?lang=en-us"), mk("https://x.icims.com/jobs/3072/job"),
                                     {"source": "s", "title": "Other", "url": "https://x.icims.com/jobs/3073/job"}])
        self.assertEqual(len(jobs), 2)

    def test_landing_page_slogans_are_not_titles(self):
        from job_matcher.textutil import is_plausible_title
        for t in ("Find your next adventure", "Join our team", "Discover careers at Cognite"):
            self.assertFalse(is_plausible_title(t, strict=True), t)
        self.assertTrue(is_plausible_title("Business Development Director", strict=True))


if __name__ == "__main__":
    unittest.main()
