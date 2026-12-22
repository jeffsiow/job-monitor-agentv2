import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "job_matcher" / "assets" / "dashboard.js"
HARNESS = ROOT / "tests" / "dashboard_harness.js"


def run(scenario):
    out = subprocess.run(["node", str(HARNESS), str(JS), scenario], capture_output=True, text=True, timeout=30, check=True)
    return json.loads(out.stdout.strip().splitlines()[-1])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class DashboardSync(unittest.TestCase):
    def test_two_syncs_in_a_row_and_button_resets(self):
        r = run("sync_twice")
        self.assertEqual((r["first"], r["second"]), ("new", "interested"))
        self.assertEqual(r["btnAfterChange"], {"disabled": False, "text": "Sync Now"})
        self.assertEqual(r["alerts"], [])
        self.assertTrue(r["getsUnique"])  # every read busts the cache

    def test_synced_status_survives_reload_until_page_is_rebuilt(self):
        self.assertEqual(run("reload_before_rebuild"), {"rowStatus": "new", "syncedLeft": 1})
        self.assertEqual(run("reload_after_rebuild"), {"rowStatus": "dismissed", "syncedLeft": 0})

    def test_page_embeds_build_time(self):
        from job_matcher.config import DEFAULTS
        from job_matcher.dashboard import render_dashboard
        import copy
        cfg = copy.deepcopy(DEFAULTS)
        self.assertRegex(render_dashboard([], {}, "2026-12-22", cfg), r'const BUILT_AT = "\d{4}-\d\d-\d\dT')


if __name__ == "__main__":
    unittest.main()
