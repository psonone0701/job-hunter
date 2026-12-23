"""End-to-end test on a local fake form. Nothing leaves this computer.

  uv run --no-project --with playwright tests/test_fill_form.py
"""
import json, os, re, subprocess, sys, tempfile, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT, FORM = HERE.parent / "scripts" / "fill_form.py", (HERE / "form.html").as_uri()

class FillForm(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.home = Path(self.tmp.name)
        (self.home / "cv.pdf").write_bytes(b"%PDF-1.4 fake")

    def tearDown(self):
        self.run_cmd("close"); self.tmp.cleanup()

    def run_cmd(self, *args):
        r = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, encoding="utf-8",
                           env={**os.environ, "JOB_HUNTER_HOME": str(self.home)})
        return r.returncode, r.stdout + r.stderr

    def fill(self, salary):
        f = self.home / "a.json"
        f.write_text(json.dumps({"first_name": "John", "phone": "5550100100", "resume": str(self.home / "cv.pdf"), "rem": "Yes", "sal": salary}))
        return self.run_cmd("fill", str(f))

    def test_review_then_submit_once(self):
        self.assertEqual(self.run_cmd("open", FORM, "--headless")[0], 0)
        code, out = self.fill("1")
        self.assertEqual(code, 2); self.assertIn("SENSITIVE", out)
        self.assertEqual(self.fill({"value": "1", "approved": True})[0], 0)
        self.assertEqual(self.run_cmd("submit", "--code", "wrong", "--company", "C", "--role", "R")[0], 1)
        review = re.search(r"Review code: (\w+)", self.run_cmd("check")[1]).group(1)
        self.assertIn("SUBMITTED", self.run_cmd("submit", "--code", review, "--company", "C", "--role", "R")[1])
        self.run_cmd("open", FORM)
        self.assertIn("Not sending twice", self.run_cmd("submit", "--code", review, "--company", "C", "--role", "R")[1])

    def test_auto_submit_is_off_until_turned_on(self):
        self.run_cmd("open", FORM, "--headless"); self.fill({"value": "1", "approved": True})
        self.assertIn("auto-submit is off", self.run_cmd("submit", "--auto", "--company", "C", "--role", "R")[1])
        (self.home / "settings.json").write_text('{"auto_submit": true}')
        self.assertIn("SUBMITTED", self.run_cmd("submit", "--auto", "--company", "C", "--role", "R")[1])

if __name__ == "__main__":
    unittest.main()
