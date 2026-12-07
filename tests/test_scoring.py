import unittest

import numpy as np

from job_matcher.config import DEFAULTS, load_config
from job_matcher.embeddings import LexicalEmbedder
from job_matcher.scoring import (auc, chunk_experience, classify_location, feedback_raw, has_term, job_location_class,
                                 labelled_examples, percentile_rank, score_jobs, title_score)

from .helpers import job

LOC = DEFAULTS["location"]
LIBRARY = """# Master Library

## Employer: Example Corp

### Role 1: Project Management Supervisor

- Led a team of 12 project managers delivering a two billion dollar capital portfolio.
- Led a team of 12 project managers delivering a two billion dollar capital portfolio.
- `[Leadership]` tag only
- Short.

*Built Power BI dashboards that gave leadership weekly visibility of cost and schedule risk.*

> A quoted summary about reliability engineering and root cause failure analysis in oil sands.

##### Accomplishment & Responsibility Statements:

- **Skills**: [Seeq](https://seeq.com) time-series analytics, SQL and Python for production reporting.
"""


class Chunking(unittest.TestCase):
    def test_entries_context_and_cleanup(self):
        chunks = chunk_experience(LIBRARY)
        self.assertEqual(len(chunks), 4)  # duplicate, tag-only and too-short lines dropped
        self.assertTrue(chunks[0].startswith("Project Management Supervisor: Led a team of 12"))
        self.assertTrue(any("Power BI dashboards" in c and "*" not in c for c in chunks))
        self.assertTrue(any("Seeq time-series analytics" in c and "](" not in c and "**" not in c for c in chunks))
        self.assertFalse(any("Accomplishment" in c for c in chunks))  # level-5 headings are not context


class Helpers(unittest.TestCase):
    def test_percentile_rank(self):
        np.testing.assert_allclose(percentile_rank([3, 1, 2, 2]), [1.0, 0.0, 0.5, 0.5])
        np.testing.assert_allclose(percentile_rank([7]), [0.5])
        self.assertEqual(len(percentile_rank([])), 0)

    def test_auc(self):
        self.assertEqual(auc([0.9, 0.8, 0.1, 0.2], [1, 1, 0, 0]), 1.0)
        self.assertEqual(auc([0.1, 0.2, 0.9, 0.8], [1, 1, 0, 0]), 0.0)
        self.assertEqual(auc([0.5] * 4, [1, 1, 0, 0]), 0.5)
        self.assertTrue(np.isnan(auc([1, 2], [1, 1])))

    def test_whole_word_matching(self):
        self.assertTrue(has_term("Team Lead, Operations", "lead"))
        self.assertFalse(has_term("Leadership Program", "lead"))
        self.assertFalse(has_term("International Sales", "intern"))
        self.assertTrue(has_term("Sr. Project Manager - Water", "project manager"))


class Titles(unittest.TestCase):
    CFG = {"boost": ["project manager"], "avoid": ["software engineer", "intern"]}

    def test_scores(self):
        self.assertEqual(title_score("Senior Project Manager", self.CFG), 1.0)
        self.assertEqual(title_score("Software Engineer", self.CFG), 0.0)
        self.assertEqual(title_score("Software Engineer, Project Manager Tools", self.CFG), 0.5)
        self.assertEqual(title_score("Controller", self.CFG), 0.5)


class Location(unittest.TestCase):
    def test_classification(self):
        cases = [("Calgary, Alberta", True, "match"), ("2 Locations", True, "unknown"), ("", True, "unknown"),
                 ("Remote - United States", True, "mismatch"), ("Remote, Canada", True, "match"),
                 ("Houston, TX", True, "mismatch"), ("Houston, TX", False, "unknown"), ("Canada", True, "weak"),
                 ("Remote (EMEA)", False, "mismatch")]
        for text, structured, expected in cases:
            self.assertEqual(classify_location(text, structured, LOC), expected, text)

    def test_reject_list_beats_country_only_text(self):
        loc = {**LOC, "reject": ["toronto"]}
        self.assertEqual(classify_location("Toronto, ON, Canada", True, loc), "mismatch")
        self.assertEqual(classify_location("Calgary or Toronto", True, loc), "match")

    def test_title_can_decide_location(self):
        loc = {**LOC, "reject": ["toronto"]}
        self.assertEqual(job_location_class(job("Project Manager - Toronto", location="", structured=False), loc), "mismatch")
        self.assertEqual(job_location_class(job("SCADA Lead (Houston/Calgary)", location="", structured=False), loc), "match")
        # an explicit structured match is not overridden by a stray mention in the title
        self.assertEqual(job_location_class(job("Toronto-based tools PM", location="Calgary, AB", structured=True), loc), "match")


class Feedback(unittest.TestCase):
    def setUp(self):
        self.emb = LexicalEmbedder()

    def test_job_never_votes_on_itself_and_needs_enough_labels(self):
        texts = ["project manager water", "project manager wastewater", "project manager power", "sales executive retail",
                 "sales executive grocery", "sales executive banking"]
        vecs = self.emb.embed(texts)
        ids = ["a", "b", "c", "d", "e", "f"]
        labels = [-1, -1, -1, 1, 1, 1]
        raw, active = feedback_raw(ids, vecs, ids, vecs, labels, 2, 3, 3)
        self.assertTrue(active)
        self.assertTrue((raw[:3] < 0).all() and (raw[3:] > 0).all())  # each sits nearer its own class
        _, active = feedback_raw(ids, vecs, ids, vecs, labels, 2, 4, 4)
        self.assertFalse(active)

    def test_labelled_examples_skip_junk_and_new(self):
        cache = {"1": {"title": "Read More", "status": "dismissed"}, "2": {"title": "Project Manager", "status": "applied", "company": "X"},
                 "3": {"title": "Project Engineer", "status": "new"}, "4": {"title": "Senior Analyst", "status": "dismissed", "company": "Y"}}
        self.assertEqual([(i, l) for i, _, l in labelled_examples(cache)], [("2", 1), ("4", -1)])


class EndToEnd(unittest.TestCase):
    CFG = load_config("/nonexistent")  # defaults
    EXPERIENCE = LIBRARY

    def test_relevant_beats_irrelevant_and_scores_are_bounded(self):
        cfg = load_config("/nonexistent")
        cfg["semantic"]["backend"] = "lexical"
        jobs = [
            job("Project Manager", description="Lead a team of project managers delivering a capital portfolio of projects."),
            job("Pastry Chef", description="Bake croissants and sourdough in a busy cafe kitchen."),
            job("Reliability Engineer", description="Root cause failure analysis and reliability engineering for oil sands facilities."),
        ]
        info = score_jobs(jobs, {}, LexicalEmbedder(), self.EXPERIENCE, cfg)
        self.assertFalse(info["feedback_active"])
        by = {j["title"]: j["score"] for j in jobs}
        self.assertGreater(by["Project Manager"], by["Pastry Chef"])
        self.assertGreater(by["Reliability Engineer"], by["Pastry Chef"])
        self.assertTrue(all(0.0 <= s <= 1.0 for s in by.values()))
        self.assertIn("semantic", jobs[0]["score_detail"])

    def test_wrong_location_is_penalised_not_deleted(self):
        cfg = load_config("/nonexistent")
        cfg["location"]["reject"] = ["toronto"]
        a = job("Project Manager", description="capital projects", location="Calgary, AB", url="https://x.com/job/a")
        b = job("Project Manager", description="capital projects", location="Toronto, ON, Canada", url="https://x.com/job/b")
        score_jobs([a, b], {}, LexicalEmbedder(), self.EXPERIENCE, cfg)
        self.assertGreater(a["score"], b["score"])
        self.assertEqual(b["score_detail"]["location"], "mismatch")

    def test_empty_library_is_a_clear_error(self):
        with self.assertRaises(ValueError):
            score_jobs([job()], {}, LexicalEmbedder(), "# nothing here", load_config("/nonexistent"))

    def test_no_jobs_is_fine(self):
        self.assertEqual(score_jobs([], {}, LexicalEmbedder(), self.EXPERIENCE, load_config("/nonexistent"))["chunks"], 0)


if __name__ == "__main__":
    unittest.main()
