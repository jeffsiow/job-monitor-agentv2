import json
import os
import unittest
from pathlib import Path
from unittest import mock

from job_matcher.config import Paths, load_experience
from job_matcher.embeddings import LexicalEmbedder
from job_matcher.pipeline import prune_reports, run

from .helpers import job, temp_project

EXPERIENCE = "# Me\n\n### Project Manager\n\n- Led a team of project managers delivering a capital portfolio of industrial projects.\n"


def fake_fetch(jobs_by_source, errors=None):
    errors = errors or {}

    def fetch(cfg):
        name = cfg["name"]
        return list(jobs_by_source.get(name, [])), errors.get(name)
    return fetch


class Pipeline(unittest.TestCase):
    def test_full_run_preserves_decisions_and_writes_outputs(self):
        pm, other = job("Project Manager", url="https://x.com/job/1"), job("Pastry Chef", url="https://x.com/job/2")
        paths, cfg = temp_project(experience=EXPERIENCE, sources=[{"name": "src", "type": "t"}],
                                  cache={pm["id"]: {"title": "Project Manager", "company": "Acme", "status": "applied", "first_seen": "2026-01-01"},
                                         "junk": {"title": "Read More", "company": "X", "status": "dismissed"}})
        ranked = run(paths, cfg, fetch=fake_fetch({"src": [pm, other, pm]}), embedder=LexicalEmbedder())
        self.assertEqual(len(ranked), 2)  # duplicate id collapsed
        cache = json.loads(paths.cache.read_text())
        self.assertNotIn("junk", cache)
        self.assertEqual(cache[pm["id"]]["status"], "applied")
        self.assertEqual(cache[pm["id"]]["first_seen"], "2026-01-01")
        self.assertEqual(cache[other["id"]]["status"], "new")
        html = (paths.docs / "index.html").read_text()
        self.assertIn("Project Manager", html)
        self.assertEqual(len(list(paths.reports.glob("report-*.html"))), 1)
        self.assertEqual(json.loads(paths.source_stats.read_text())["src"]["count"], 3)

    def test_failing_source_is_isolated_and_reported(self):
        paths, cfg = temp_project(experience=EXPERIENCE, sources=[{"name": "good", "type": "t"}, {"name": "bad", "type": "t"}])
        run(paths, cfg, fetch=fake_fetch({"good": [job()]}, errors={"bad": "TimeoutError: x"}), embedder=LexicalEmbedder())
        self.assertIn("Source check", (paths.docs / "index.html").read_text())

    def test_no_postings_anywhere_fails_loudly_and_keeps_old_dashboard(self):
        paths, cfg = temp_project(experience=EXPERIENCE)
        paths.docs.mkdir()
        (paths.docs / "index.html").write_text("yesterday")
        with self.assertRaises(SystemExit):
            run(paths, cfg, fetch=fake_fetch({}), embedder=LexicalEmbedder())
        self.assertEqual((paths.docs / "index.html").read_text(), "yesterday")

    def test_missing_experience_library_explains_what_to_do(self):
        paths, cfg = temp_project()
        paths.experience.unlink()
        with self.assertRaises(SystemExit) as ctx:
            run(paths, cfg, fetch=fake_fetch({"src": [job()]}), embedder=LexicalEmbedder())
        self.assertIn("EXPERIENCE_LIBRARY", str(ctx.exception))
        self.assertIn("experience_library.example.md", str(ctx.exception))

    def test_experience_library_can_come_from_a_secret_instead_of_a_file(self):
        paths, cfg = temp_project(experience=EXPERIENCE, sources=[{"name": "src", "type": "t"}])
        paths.experience.unlink()  # nothing on disk: the repo never contains it
        secret = "# Me\n\n### Project Manager\n\n- Delivered a secret-only accomplishment about reliability engineering programs.\n"
        with mock.patch.dict(os.environ, {"EXPERIENCE_LIBRARY": secret}):
            self.assertEqual(load_experience(paths), secret)
            run(paths, cfg, fetch=fake_fetch({"src": [job()]}), embedder=LexicalEmbedder())
        self.assertFalse(paths.experience.exists())
        self.assertNotIn("secret-only", (paths.docs / "index.html").read_text())  # never leaks into the public page

    def test_blank_secret_falls_back_to_the_file(self):
        paths, _ = temp_project(experience=EXPERIENCE)
        with mock.patch.dict(os.environ, {"EXPERIENCE_LIBRARY": "  \n"}):
            self.assertEqual(load_experience(paths), EXPERIENCE)

    def test_data_dir_is_separate_from_code_dir(self):
        code, data = temp_project()[0].root, temp_project()[0].root
        (code / "sources.yaml").write_text("sources: []")           # fallback location
        (data / "config.yaml").write_text("reports: {keep: 3}")
        with mock.patch.dict(os.environ, {"JOB_MATCHER_DATA": str(data)}):
            p = Paths(root=code)
        self.assertEqual((p.cache, p.docs, p.reports), (data / "jobs_cache.json", data / "docs", data / "reports"))
        self.assertEqual(p.config, data / "config.yaml")
        self.assertEqual(p.sources, data / "sources.yaml")  # data copy preferred when present (temp_project wrote one)
        (data / "sources.yaml").unlink()
        self.assertEqual(Paths(root=code, data=data).sources, code / "sources.yaml")

    def test_old_reports_are_pruned(self):
        paths, _ = temp_project()
        paths.reports.mkdir()
        for d in range(1, 6):
            (paths.reports / ("report-2026-11-%02d.html" % d)).write_text("x")
        (paths.reports / "notes.txt").write_text("keep me")
        self.assertEqual(prune_reports(paths.reports, 2), 3)
        self.assertEqual(sorted(p.name for p in paths.reports.iterdir()), ["notes.txt", "report-2026-11-04.html", "report-2026-11-05.html"])


if __name__ == "__main__":
    unittest.main()


class OutsideRegionFilter(unittest.TestCase):
    CFG = {"exclude_outside_canada_us": True}

    def test_drops_and_keeps(self):
        from job_matcher.regions import outside_canada_us
        mk = lambda title, loc="": {"title": title, "location_text": loc}
        drop = [mk("PM", "Bangalore, India"), mk("PM", "Remote - Europe"), mk("PM", "Norway (remote)"),
                mk("Machine Learning Engineer Mumbai Full-time"), mk("PM", "Germany")]
        keep = [mk("PM", "Calgary, AB"), mk("PM", "Albuquerque, New Mexico"), mk("PM", "London, ON, Canada"),
                mk("PM", "USA (remote)"), mk("PM", "Calgary or London, UK"), mk("PM", ""), mk("Indiana Plant Manager", "Indiana")]
        for j in drop:
            self.assertTrue(outside_canada_us(j, self.CFG), j)
        for j in keep:
            self.assertFalse(outside_canada_us(j, self.CFG), j)
        self.assertFalse(outside_canada_us(drop[0], {}))  # off by default
