import http.server
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["TEXTHUMANIZER_HOME"] = tempfile.mkdtemp(prefix="th-test-")   # never touch the real settings
os.environ["STYLE_ENGINE_HOME"] = tempfile.mkdtemp(prefix="th-engine-")     # nor the real engine data
os.environ["STYLE_ENGINE_LIBRARY"] = tempfile.mkdtemp(prefix="th-library-")  # nor the real writing library

from texthumanizer import checks
from texthumanizer.pipeline import new_job
from texthumanizer.reference import StyleProfile
from texthumanizer.rewrite import parse_reply
from texthumanizer.segments import split_text


class FakeModel(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        text = body["messages"][-1]["content"]
        out = text.replace("utilize", "use").replace("in order to", "to")
        if "100 customers" in text:
            out = out.replace("100", "a hundred")          # simulates a model changing a number
        reply = f"REVISED:\n{out}\nCHANGES:\nnone"
        data = json.dumps({"choices": [{"message": {"content": reply}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = http.server.HTTPServer(("127.0.0.1", 0), FakeModel)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.opts = {"endpoint": f"http://127.0.0.1:{cls.srv.server_port}/v1", "model": "x",
                    "temperature": 0.4, "max_tokens": 256, "api_key": "", "style_traits": ""}

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()


class TestChecks(unittest.TestCase):
    def test_number_and_citation_flags(self):
        f = checks.check("Sales rose 12% in 2024 (Smith, 2020).", "Sales rose 15% in 2024.")
        msgs = " ".join(x["msg"] for x in f)
        self.assertIn("12%", msgs)
        self.assertIn("(Smith, 2020)", msgs)
        self.assertTrue(all(x["level"] == "hard" for x in f if "12%" in x["msg"]))

    def test_clean_rewrite_has_no_hard_flags(self):
        f = checks.check("We utilize 3 tools in order to test.", "We use 3 tools to test.")
        self.assertFalse([x for x in f if x["level"] == "hard"])

    def test_quote_must_be_verbatim(self):
        f = checks.check('He said "we may leave soon" today.', "He said they might leave soon today.")
        self.assertTrue(any("quoted" in x["msg"] for x in f))

    def test_added_contrast_word_is_flagged(self):
        f = checks.check("We surveyed 100 customers in 2024 and the results need care.",
                         "We surveyed 100 customers in 2024, but the results need care.")
        self.assertTrue(any("contrast word" in x["msg"] for x in f))
        self.assertFalse([x for x in f if x["level"] == "hard"])          # a warning, not a block
        f = checks.check("It works, but slowly.", "It works, but slowly today.")
        self.assertFalse(any("contrast word" in x["msg"] for x in f))      # an existing "but" is fine

    def test_parse_reply(self):
        self.assertEqual(parse_reply("<think>x</think>REVISED:\nHello there.\nCHANGES:\nnone"), ("Hello there.", ""))
        self.assertEqual(parse_reply("Here is the text:\nHello there.")[0], "Hello there.")


class TestSegmenting(unittest.TestCase):
    def test_protects_structure_and_roundtrips(self):
        md = ("# Title\n\nThis is a normal paragraph with enough words to rewrite.\n\n"
              "| a | b |\n|---|---|\n| 1 | 2 |\n\n```py\nx = 1\n\ny = 2\n```\n\n- item one here\n\n"
              "<!-- pagebreak -->\n\nLast paragraph has plenty of words too.\n")
        segs = split_text(md)
        kinds = {s.original.split("\n")[0][:6]: s.kind for s in segs}
        for protected in ("# Titl", "| a | ", "```py", "- item", "<!-- p"):
            self.assertEqual(kinds[protected], "protected", protected)
        self.assertEqual(kinds["This i"], "text")
        self.assertEqual("".join(s.original + s.sep for s in segs), md)


class TestPipeline(Base):
    def test_markdown_to_docx_and_pdf(self):
        import docx
        import pymupdf
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            src = d / "in.md"
            src.write_text(
                "# Heading\n\nWe utilize this method in order to measure demand carefully.\n\n"
                "We surveyed 100 customers about price and loyalty last year.\n\n"
                "| a | b |\n|---|---|\n| 1 | 2 |\n", encoding="utf-8")
            job = new_job(src, d / "w", self.opts)
            for seg in job.segments:
                if seg.kind == "text":
                    job.process(seg)
            st = {s.id: s.status for s in job.segments}
            self.assertEqual(st[0], "protected")
            self.assertEqual(st[1], "pending")
            self.assertEqual(st[2], "needs_review")          # number changed: never auto-accepted
            job.segments[1].status = "accepted"
            res = job.export_documents(StyleProfile(), d / "out", "in")
            self.assertTrue(res["docx"].is_file() and res["pdf"].is_file())
            texts = [p.text for p in docx.Document(str(res["docx"])).paragraphs]
            self.assertIn("We use this method to measure demand carefully.", texts)
            self.assertIn("We surveyed 100 customers about price and loyalty last year.", texts)   # original kept
            pdf_text = "".join(pg.get_text() for pg in pymupdf.open(str(res["pdf"])))
            self.assertIn("We use this method to measure demand", pdf_text)
            self.assertIn("We surveyed 100 customers", pdf_text)
            self.assertTrue((job.dir / "report.md").exists())


class TestAppSmoke(unittest.TestCase):
    def test_window_builds(self):
        try:
            import tkinter as tk
            root = tk.Tk()
        except Exception as e:
            self.skipTest(f"no display: {e}")
        from texthumanizer.app import STEPS, App
        app = App(root)
        root.update()
        self.assertTrue(app.btn_go.winfo_exists())
        self.assertEqual(app.steps.index("end"), 5)
        self.assertEqual(STEPS[0], "1  My writing")           # the flow starts with the author's own writing
        app._profile_from_ui()                                # default layout values parse
        root.destroy()


if __name__ == "__main__":
    unittest.main()
