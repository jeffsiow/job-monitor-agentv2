import unittest

from job_matcher.textutil import html_to_text, is_plausible_title, make_job_id, normalize_url


class JobIdStability(unittest.TestCase):
    """Ids must not change: they key every interested/applied/dismissed decision in jobs_cache.json.
    Golden values were produced by the original agent.py implementation."""

    def test_golden_ids(self):
        self.assertEqual(make_job_id("seeq", "Senior Customer Success Manager", "https://apply.workable.com/seeq/j/ABC123/", "Seeq"), "d58418958d0ea0ec")
        self.assertEqual(make_job_id("aveva", "Principal Customer Success Manager",
                                     "https://aveva.wd3.myworkdayjobs.com/en-GB/AVEVA_careers/job/Calgary/X_R1?src=1#top", "AVEVA"), "e843c184740d5ed8")
        self.assertEqual(make_job_id("kanin_energy", "Project Manager", "https://kaninenergy.com/careers/", "Kanin Energy"), "8a027da824015bc3")

    def test_normalize_url(self):
        self.assertEqual(normalize_url("HTTPS://X.com/Jobs/1/?a=b#c"), "https://x.com/jobs/1")


class PlausibleTitles(unittest.TestCase):
    def test_junk_seen_in_the_real_cache_is_rejected(self):
        for junk in ["Read More", "Glen Allen", "Virginia Beach", "\U0001F449 Apply", "View job", "Skip Branding",
                     "Explore all open positions", "Search jobs by all locations", "Colorado, Denver, & Boulder jobs",
                     "Careers", "About us", "Apply Now", "X" * 200]:
            self.assertFalse(is_plausible_title(junk, strict=True), junk)

    def test_real_titles_are_accepted(self):
        for ok in ["Project Manager", "Engineer-In-Training", "Senior Project Engineer, Systems", "Leader, Strategy & Performance",
                   "Subject Matter Expert", "Sr. Project Manager - Water/Wastewater", "Working Foreperson/Leadhand",
                   "Peace Officer, Community Safety", "Calgary Police Service - Senior Legal Counsel and Director, Access and Privacy Section"]:
            self.assertTrue(is_plausible_title(ok, strict=True), ok)

    def test_non_strict_allows_short_non_role_titles(self):
        self.assertTrue(is_plausible_title("Glen Allen", strict=False))


class HtmlToText(unittest.TestCase):
    def test_strips_markup_scripts_and_whitespace(self):
        self.assertEqual(html_to_text("<p>Lead  the <b>team</b></p><script>x()</script><style>p{}</style>"), "Lead the team")
        self.assertEqual(html_to_text("", 10), "")
        self.assertEqual(html_to_text("<p>abcdefghij</p>", 4), "abcd")


if __name__ == "__main__":
    unittest.main()
