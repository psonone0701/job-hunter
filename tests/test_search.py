"""  uv run --no-project --with fastembed tests/test_search.py"""
import os, sys, tempfile, unittest
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import search, tracker

class Search(unittest.TestCase):
    def test_meaning_keywords_gaps_and_unconfirmed(self):
        model = search.load_model()   # from the real folder, so the model is downloaded once
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            os.environ["JOB_HUNTER_HOME"] = d
            with closing(tracker.connect()) as db, db:
                tracker.put_fact(db, dict(kind="experience", title="Engineer", org="Example", detail=[
                    "Stopped runaway programs with memory limits and timeouts", "Wrote onboarding guides for new teammates", "Built REST services with FastAPI"]))
                tracker.put_fact(db, dict(kind="gap", title="Kafka"))
                tracker.put_fact(db, dict(kind="skill", title="Temporal", detail="workflow engine", confirmed=False))
                top = lambda q, **k: search.search(db, [q], model=model, **k)[0][1]
                self.assertIn("FastAPI", top("FastAPI")[0][2])
                self.assertIn("GAP | Kafka", top("Kafka event streaming")[0][2])
                self.assertFalse(any("Temporal" in h[2] for h in top("Temporal", limit=9)))
                self.assertTrue(any("Temporal" in h[2] for h in top("Temporal", limit=9, unconfirmed=True)))
                if model: self.assertIn("runaway", top("sandboxing untrusted code safely")[0][2])   # no shared words
                else: print("fastembed missing: meaning not tested")

if __name__ == "__main__":
    unittest.main()
