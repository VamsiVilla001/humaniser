"""The strict requirements of the style engine, as checks that pass or fail (no neural libraries needed here)."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_humanizer  # noqa: E402,F401  (points every engine/app folder at temp directories)
from test_humanizer import Base  # noqa: E402
from texthumanizer import checks  # noqa: E402
from texthumanizer.engine import corpus  # noqa: E402
from texthumanizer.engine.guard import CopyGuard  # noqa: E402
from texthumanizer.engine.prompt import ENGINE_MODEL, ENGINE_SYSTEM  # noqa: E402
from texthumanizer.engine.store import Store  # noqa: E402
from texthumanizer.pipeline import new_job  # noqa: E402
from texthumanizer.rewrite import build_messages  # noqa: E402
from texthumanizer.voice import analyse_voice, traits_line  # noqa: E402

def FAKE_AI(system: str, user: str) -> str:
    """Stands in for the model that writes the AI-sounding input: same facts, clearly different wording."""
    return "It is important to note that, comprehensively, " + " ".join(reversed(user.split()))


MINE = ("Honestly the survey was a mess because nobody told the field team which shops to visit first. "
        "We fixed it by making one simple list and sticking to it for the whole week.")


class TestNoRetrieval(unittest.TestCase):
    """Requirement: must not retrieve and paste sentences from training documents."""

    def test_prompt_never_contains_the_authors_text(self):
        traits = traits_line(analyse_voice(MINE))
        for model in ("llama3.2:3b", ENGINE_MODEL):
            prompt = " ".join(m["content"] for m in build_messages("Some paragraph to rewrite.", traits, model))
            for w in ("survey", "field team", "shops", "Honestly", "sticking"):
                self.assertNotIn(w, prompt, f"author's word leaked into the prompt for {model}")
        self.assertNotIn("often uses", " ".join(m["content"] for m in build_messages("x", traits, "any")))

    def test_copied_phrase_is_a_hard_flag(self):
        guard = CopyGuard([MINE])
        original = "The questionnaire process was disorganised due to absent guidance for field staff."
        copied = "It was a mess because nobody told the field team which shops to visit first."
        flags = checks.check(original, copied, guard)
        self.assertTrue(any(f["level"] == "hard" and "copies wording" in f["msg"] for f in flags))
        own_words = "The survey went badly since field staff had no guidance on where to begin."
        self.assertFalse([f for f in checks.check(original, own_words, guard) if "copies" in f["msg"]])

    def test_wording_already_in_the_paragraph_is_not_a_copy(self):
        guard = CopyGuard([MINE])
        para = "We fixed it by making one simple list and sticking to it, which saved time."
        self.assertEqual(guard.copied(para + " Also it was cheap.", allow=para), [])

    def test_overlap_measure(self):
        guard = CopyGuard([MINE])
        self.assertEqual(guard.overlap("Completely different words about regression models and residual plots here."), 0.0)
        self.assertGreater(guard.overlap(MINE), 0.9)


class TestStoreAndPairs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "e.db")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def _library(self, n_docs: int) -> list:
        para = "This is my paragraph number {} about topic {} and it has more than enough words to count as prose here."
        return [(f"doc{d}.txt", f"sha{d}", [para.format(i, d) for i in range(3)]) for d in range(n_docs)]

    def test_pairs_target_is_always_the_authors_paragraph(self):
        self.store.sync_library(self._library(2))
        res = corpus.build_pairs(self.store, FAKE_AI)
        self.assertEqual(res["made"], 6)
        mine = {p["text"] for p in self.store.paragraphs()}
        for pair in self.store.pairs():
            self.assertIn(pair["my_text"], mine)
            self.assertNotEqual(pair["ai_text"], pair["my_text"])
        self.assertEqual(corpus.build_pairs(self.store, lambda s, u: "x")["made"], 0)     # nothing left to do

    def test_bad_ai_versions_are_rejected(self):
        mine = "We sold 40 units in March and the team was happy with that result overall this time around."
        self.assertEqual(corpus.pair_is_usable(mine, mine), "almost identical to the original")
        self.assertEqual(corpus.pair_is_usable("The organisation achieved sales of 45 units during March, which the "
                                               "team regarded as a satisfactory outcome overall.", mine),
                         "numbers changed")
        self.assertEqual(corpus.pair_is_usable("The organisation achieved sales of 40 units during March, which the "
                                               "team regarded as a satisfactory outcome overall.", mine), "")

    def test_whole_documents_are_held_out_for_evaluation(self):
        """Requirement: evaluate on unseen topics, do not overfit to the training subjects."""
        self.store.sync_library(self._library(3))
        self.assertFalse(self.store.eval_is_unseen_topics())           # too few documents to hold one out
        self.store.sync_library(self._library(8))
        corpus.build_pairs(self.store, FAKE_AI)
        self.assertTrue(self.store.eval_is_unseen_topics())
        train_docs = {r["doc"] for r in self.store.paragraphs() if r["split"] == "train"}
        eval_docs = {r["doc"] for r in self.store.paragraphs() if r["split"] == "eval"}
        self.assertTrue(eval_docs and not (train_docs & eval_docs))
        c = self.store.counts()
        self.assertEqual(c["train_pairs"] + c["eval_pairs"], 24)
        self.assertGreater(c["eval_pairs"], 0)

    def test_removed_document_disappears_from_training(self):
        self.store.sync_library(self._library(2))
        corpus.build_pairs(self.store, FAKE_AI)
        self.store.sync_library(self._library(1))
        self.assertEqual(self.store.counts()["paragraphs"], 3)
        self.assertEqual(self.store.counts()["pairs"], 3)

    def test_correction_becomes_training_data(self):
        self.store.add_feedback("An AI sounding input paragraph.", "The model's attempt.", "How I would say it.", {"x": 1})
        c = self.store.counts()
        self.assertEqual((c["corrections"], c["pairs"], c["new_corrections"]), (1, 1, 1))
        pair = self.store.pairs()[0]
        self.assertEqual((pair["source"], pair["ai_text"], pair["my_text"]),
                         ("correction", "An AI sounding input paragraph.", "How I would say it."))
        self.assertIn("How I would say it.", self.store.corpus())      # corrections are guarded against copying too

    def test_adapter_registry_and_rollback(self):
        a = self.store.add_adapter(Path("a1"), 60, {"score": 0.7})
        self.store.activate(a)
        b = self.store.add_adapter(Path("a2"), 80, {"score": 0.5})     # worse: registered but never activated
        self.assertEqual(self.store.active_adapter()["id"], a)
        self.assertEqual(len(self.store.adapters()), 2)
        self.store.activate(b)
        self.assertEqual(self.store.active_adapter()["id"], b)


class TestLibraryReading(unittest.TestCase):
    def test_reads_prose_only(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "a.md").write_text("# Title\n\n" + "Word " * 30 + "\n\n- a list item that is not prose at all\n\nShort one.\n",
                                    encoding="utf-8")
            (d / "notes.pdf").write_text("ignored", encoding="utf-8")
            docs = corpus.read_library(d)
            self.assertEqual([(n, len(p)) for n, _, p in docs], [("a.md", 1)])


class TestPipelineGuard(Base):
    def test_job_blocks_a_copied_paragraph(self):
        """The fake model returns its input; here the input already is the author's training text."""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            src = d / "in.md"
            src.write_text("We utilize this method in order to measure demand carefully across regions.\n",
                           encoding="utf-8")
            guard = CopyGuard(["We use this method to measure demand carefully across regions."])
            job = new_job(src, d / "w", self.opts, guard=guard)
            job.process(job.segments[0])
            self.assertEqual(job.segments[0].status, "needs_review")
            self.assertTrue(any("copies wording" in f["msg"] for f in job.segments[0].flags))


class TestEnginePrompt(unittest.TestCase):
    def test_engine_mode_uses_only_the_fixed_instruction(self):
        msgs = build_messages("Paragraph.", "sentences average about 9 words", ENGINE_MODEL)
        self.assertEqual(msgs[0]["content"], ENGINE_SYSTEM)
        self.assertEqual(msgs[1]["content"], "Paragraph.")



class TestEvaluationAndRollback(unittest.TestCase):
    """Requirements: evaluate on held-out text, and roll back when rewriting quality decreases."""

    def setUp(self):
        from texthumanizer.engine import evaluate
        self.ev = evaluate
        self.own = ["I keep it short. We test it first, then we ship it. It's simple and it works for us."] * 3
        self.guard = CopyGuard(self.own)

    def test_score_counts_facts_meaning_and_copying(self):
        inputs = ["The organisation sold 40 units in 2024.", "Sampling facilitates insight into a population.",
                  "The process is comprehensive in scope."]
        outputs = ["We sold 40 units in 2024.",                               # fine
                   "Sampling helps us see a population with 9 people.",       # number added -> fact failure
                   "We test it first, then we ship it, the process says."]    # copied from the training writing
        m = self.ev.score(inputs, outputs, [0.9, 0.9, 0.9], self.own, self.guard)
        self.assertEqual((m["n"], m["copied"]), (3, 1))
        self.assertEqual(m["facts_ok"], round(2 / 3, 3))
        self.assertEqual(m["pass_rate"], round(1 / 3, 3))
        low = self.ev.score(inputs[:1], outputs[:1], [0.2], self.own, self.guard)
        self.assertEqual(low["pass_rate"], 0.0)                               # meaning drifted too far

    def test_style_distance_prefers_the_authors_manner(self):
        mine_like = ["We keep it short. It's simple, and I check it twice before we send it."]
        ai_like = ["The comprehensive methodology facilitates systematic organisational measurement, whereby "
                   "stakeholders are consulted extensively throughout the implementation process undertaken."]
        self.assertLess(self.ev.style_distance(mine_like, self.own), self.ev.style_distance(ai_like, self.own))

    def test_rollback_rules(self):
        ref = {"pass_rate": 0.80, "style_distance": 0.30, "copied": 0}
        ok, why = self.ev.should_activate({"pass_rate": 0.82, "style_distance": 0.20, "copied": 0}, ref)
        self.assertTrue(ok, why)
        for worse in ({"pass_rate": 0.60, "style_distance": 0.10, "copied": 0},     # breaks meaning / facts
                      {"pass_rate": 0.85, "style_distance": 0.35, "copied": 0},     # no closer to the author
                      {"pass_rate": 0.90, "style_distance": 0.10, "copied": 1}):    # memorised the training text
            ok, why = self.ev.should_activate(worse, ref)
            self.assertFalse(ok, why)
            self.assertTrue(why.startswith("rejected"))



class TestJevReview(unittest.TestCase):
    """Jev is advice only, and its scores count only when it passes both controls."""

    def setUp(self):
        from texthumanizer.engine import jev
        self.jev = jev
        self.samples = [{"input": "The organisation facilitates comprehensive outcomes.", "output": "We get it done.",
                         "target": "We get the whole job done."}]

    def fake(self, discriminates: bool):
        def ask(state, questions=None):
            if questions and set(questions) == {"meaning"}:          # control: the author's own paragraph
                return {"meaning": 0.9 if discriminates else 0.2}
            if questions and set(questions) == {"plain"}:            # control: input echoed back unchanged
                return {"plain": 0.1 if discriminates else 0.8}
            return {"meaning": 0.8, "plain": 0.9, "style": 0.7}
        return ask

    def test_trusted_when_controls_pass(self):
        r = self.jev.review(self.samples, "short sentences", ask_fn=self.fake(True))
        self.assertTrue(r["trusted"])
        self.assertEqual((r["meaning"], r["plain"], r["style"], r["controls_ok"]), (0.8, 0.9, 0.7, "1/1"))

    def test_not_trusted_when_controls_fail(self):
        self.assertFalse(self.jev.review(self.samples, "x", ask_fn=self.fake(False))["trusted"])

    def test_errors_make_it_untrusted(self):
        r = self.jev.review(self.samples, "x", ask_fn=lambda s, q=None: {"error": "offline"})
        self.assertFalse(r["trusted"])
        self.assertEqual(r["errors"], ["offline"])

    def test_only_measurements_of_the_author_are_sent(self):
        sent = []
        self.jev.review(self.samples, "sentences average about 9 words",
                        ask_fn=lambda s, q=None: sent.append(s) or {})
        self.assertTrue(all(set(s) == {"input", "rewrite", "author_style"} for s in sent))
        self.assertTrue(all(s["author_style"] == "sentences average about 9 words" for s in sent))



class TestClaudeLayer(unittest.TestCase):
    """Claude is reached through the CLI (subscription), opt-in, for training pairs only."""

    def test_call_uses_subscription_and_no_tools(self):
        import os
        import subprocess
        from unittest import mock
        from texthumanizer.engine import claude
        seen = {}

        def fake_run(cmd, **kw):
            seen.update(cmd=cmd, **kw)
            return subprocess.CompletedProcess(cmd, 0, stdout="  rewritten text \n", stderr="")
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-secret", "KEEP_ME": "1"}), \
                mock.patch.object(claude, "cli", return_value="claude"), \
                mock.patch.object(subprocess, "run", fake_run):
            out = claude.complete("SYSTEM", "the author's paragraph")
        self.assertEqual(out, "rewritten text")
        self.assertNotIn("ANTHROPIC_API_KEY", seen["env"])           # an API key would bill the API, not the subscription
        self.assertEqual(seen["env"]["KEEP_ME"], "1")
        self.assertEqual(seen["input"], "the author's paragraph")    # text goes on stdin, not on the command line
        cmd = seen["cmd"]
        self.assertIn("-p", cmd)
        self.assertEqual(cmd[cmd.index("--tools") + 1], "")          # no tools: it can only answer
        self.assertIn("--no-session-persistence", cmd)
        self.assertNotIn("the author's paragraph", " ".join(cmd))

    def test_failure_is_reported_not_swallowed(self):
        import subprocess
        from unittest import mock
        from texthumanizer.engine import claude
        bad = subprocess.CompletedProcess([], 1, stdout="", stderr="Not logged in")
        with mock.patch.object(claude, "cli", return_value="claude"), mock.patch.object(subprocess, "run", return_value=bad):
            with self.assertRaisesRegex(RuntimeError, "Not logged in"):
                claude.complete("s", "u")
        with mock.patch.object(claude, "cli", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "not found"):
                claude.complete("s", "u")

    def test_parallel_pair_building_keeps_order_and_rejects_bad_pairs(self):
        import threading
        store = Store(Path(tempfile.mkdtemp()) / "e.db")
        para = "This is my paragraph number {} and it has more than enough words to count as prose in the test."
        store.sync_library([("d.txt", "sha", [para.format(i) for i in range(6)])])
        threads = set()

        def chat(system, user):
            threads.add(threading.current_thread().name)
            if "number 3" in user:
                return user                                          # identical to the original: must be rejected
            return "Formally speaking, " + " ".join(reversed(user.split()))
        res = corpus.build_pairs(store, chat, workers=3)
        self.assertEqual((res["made"], [why for _, why in res["rejected"]]), (5, ["almost identical to the original"]))
        self.assertTrue(len(threads) > 1)                            # the calls really ran side by side
        self.assertEqual([p["my_text"] for p in store.pairs()], [para.format(i) for i in (0, 1, 2, 4, 5)])
        store.close()


if __name__ == "__main__":
    unittest.main()
