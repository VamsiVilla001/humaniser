import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_humanizer  # noqa: E402,F401  (points every engine/app folder at temp directories)
from texthumanizer.engine import PROFILE_MIN, library_dir  # noqa: E402
from texthumanizer.rewrite import build_messages  # noqa: E402
from texthumanizer.voice import analyse_voice, describe, length_advice, traits_line  # noqa: E402

CASUAL = ("I don't like long reports. We tried reports last year and the reports didn't work. It's simple: keep reports "
          "short, keep them clear, but also keep the data honest because data matters. However, data without context "
          "misleads. So I keep context. Why bother with more? We can't afford to waste time.")
FORMAL = ("The organisation evaluated numerous methodological alternatives, subsequently implementing a comprehensive "
          "framework that facilitated systematic measurement of organisational performance across departments, "
          "whereby stakeholders were consulted extensively throughout the implementation process.")


class TestVoice(unittest.TestCase):
    def test_casual_vs_formal(self):
        c, f = analyse_voice(CASUAL), analyse_voice(FORMAL)
        self.assertGreater(c["contractions_per100"], 3)
        self.assertEqual(f["contractions_per100"], 0)
        self.assertGreater(c["first_person_per100"], f["first_person_per100"])
        self.assertLess(c["avg_sentence"], f["avg_sentence"])
        self.assertIn("uses contractions", traits_line(c))
        self.assertIn("avoids contractions", traits_line(f))
        self.assertTrue(any("Contractions" in line for line in describe(c)))

    def test_length_advice(self):
        self.assertIn("Too short", length_advice(40))
        self.assertIn("Good length", length_advice(300))

    def test_only_measurements_reach_the_prompt(self):
        system = build_messages("Some text to edit here today.", traits_line(analyse_voice(CASUAL)))[0]["content"]
        self.assertIn("uses contractions", system)
        self.assertNotIn("reports", system)                 # none of the author's words
        self.assertNotIn("Measured traits", build_messages("x", "")[0]["content"])


class TestAppWritingStep(unittest.TestCase):
    def setUp(self):
        try:
            import tkinter as tk
            self.root = tk.Tk()
        except Exception as e:
            self.skipTest(f"no display: {e}")
        for f in library_dir().glob("*.txt"):
            f.unlink()
        from texthumanizer.app import App
        self.app = App(self.root)

    def tearDown(self):
        self.app._close()

    def test_saved_writing_goes_to_the_library_and_is_counted(self):
        app = self.app
        self.assertEqual(app.style_traits, "")                       # nothing to learn from yet
        self.assertIn("not trained", app.e_info.get())
        self.assertEqual(str(app.btn_train.cget("state")), "disabled")    # too little data: training refused
        app.w_text.insert("1.0", (CASUAL + " ") * 3)
        app._save_sample()
        files = list(library_dir().glob("written-*.txt"))
        self.assertEqual(len(files), 1)
        self.assertIn("1 document(s), 1 paragraph(s)", app.e_info.get())
        self.assertIn(f"Needs {PROFILE_MIN}+ paragraphs", app.e_info.get())
        self.assertEqual(app.style_traits, "")                       # below the profiling minimum: no style applied

    def test_profile_appears_with_enough_paragraphs(self):
        text = "\n\n".join(f"Part {i}. {CASUAL}" for i in range(PROFILE_MIN))
        library_dir().mkdir(parents=True, exist_ok=True)
        (library_dir() / "essay.txt").write_text(text, encoding="utf-8")
        self.app._engine_refresh()
        self.assertIn("uses contractions", self.app.style_traits)
        self.assertNotIn("reports", self.app.style_traits)           # measurements, not words

    def test_edited_revision_is_stored_as_feedback(self):
        from texthumanizer.pipeline import Job
        from texthumanizer.segments import Segment
        app = self.app
        seg = Segment(id=0, kind="text", original="An AI sounding input paragraph for the test.",
                      revised="The model's attempt at a rewrite.", status="pending")
        app.job = Job(Path(tempfile.mkdtemp(prefix="th-job-")), Path("x.md"), {}, [seg])
        app._fill()
        app.tree.selection_set("0")
        app._select()
        app.t_rev.delete("1.0", "end")
        app.t_rev.insert("1.0", "How I would actually say it myself.")
        before = app.store.counts()["corrections"]
        app._accept()
        self.assertEqual(app.store.counts()["corrections"], before + 1)
        fb = app.store.feedback()[-1]
        self.assertEqual((fb["input"], fb["generated"], fb["corrected"]),
                         ("An AI sounding input paragraph for the test.", "The model's attempt at a rewrite.",
                          "How I would actually say it myself."))
        self.assertEqual(seg.status, "accepted")


if __name__ == "__main__":
    unittest.main()
