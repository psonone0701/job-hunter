"""  uv run --no-project tests/test_tracker.py"""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "tracker.py"

class Tracker(unittest.TestCase):
    def test_remembers_profile_jobs_and_applications(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            d = Path(d)
            def run(*a):
                r = subprocess.run([sys.executable, str(SCRIPT), *a], capture_output=True, text=True, encoding="utf-8", env={**os.environ, "JOB_HUNTER_HOME": str(d)})
                self.assertEqual(r.returncode, 0, r.stderr); return r.stdout
            (d / "applications.csv").write_text("date,company,role,link,resume,status\n2026-01-02,Example,Engineer,https://example.com/1,cv.pdf,submitted\n")
            self.assertIn("Example | Engineer", run("apps"))
            fact = {"kind": "project", "title": "HelpPilot", "detail": ["Drafts replies"], "confirmed": False}
            (d / "p.json").write_text(json.dumps({"profile": {"name": "John Doe"}, "facts": [fact], "answers": {"Notice period?": "30 days"}}))
            run("import-profile", str(d / "p.json")); run("import-profile", str(d / "p.json"))
            out = run("profile")
            self.assertEqual(out.count("HelpPilot"), 1); self.assertIn("NOT CONFIRMED", out); self.assertIn("30 days", out)
            (d / "j.json").write_text(json.dumps([{"url": "https://example.com/2", "company": "Sample", "title": "Backend", "location": "Pune"},
                {"url": "https://other.example/9", "company": "example", "title": "Engineer"}]))
            self.assertIn("2 new", run("add-jobs", str(d / "j.json"))); self.assertIn("0 new", run("add-jobs", str(d / "j.json")))
            self.assertIn("other.example", run("jobs", "--status", "applied"))
            run("job", "1", "--score", "80", "--status", "shortlisted"); self.assertIn("Sample", run("jobs", "--min-score", "70"))
            run("app", "1", "--status", "interview", "--note", "Monday"); self.assertIn("Monday", run("apps", "1"))

if __name__ == "__main__":
    unittest.main()
