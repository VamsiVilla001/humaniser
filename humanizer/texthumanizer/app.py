"""Desktop app. The flow follows the author's own order:

  1 My writing -> 2 Source (.md) -> 3 Reference format -> 4 Humanise & review -> 5 Output (DOCX + PDF)
"""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import threading
import time
import tkinter as tk
import urllib.request
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from . import checks
from .pipeline import Job, new_job
from .reference import StyleProfile, analyse
from .review import diff_ops
from .segments import load_segments
from .engine import PROFILE_MIN, TRAIN_MIN, claude, engine_home, library_dir
from .engine.corpus import build_pairs, read_library
from .engine.guard import CopyGuard
from .engine.prompt import ENGINE_MODEL
from .engine.store import Store
from .rewrite import chat
from .voice import MIN_WORDS, PROMPTS, analyse_voice, describe, length_advice, traits_line

APP_HOME = Path(os.environ.get("TEXTHUMANIZER_HOME") or Path.home() / ".texthumanizer")
SETTINGS = APP_HOME / "settings.json"
DEFAULTS = {"endpoint": "http://127.0.0.1:11434/v1", "model": "llama3.2:3b", "temperature": "0.4",
            "auto_accept": True, "rewrite_lists": False, "use_engine": False, "claude_pairs": False, "reference_pdf": "", "profile": None}
STATUS_COLOURS = {"accepted": "#e3f4e3", "needs_review": "#fbdcdc", "pending": "#fff4d6", "rejected": "#e6e6e6",
                  "unchanged": "#ffffff", "protected": "#f3f3f3", "error": "#fbdcdc", "todo": "#ffffff"}
STEPS = ("1  My writing", "2  Source", "3  Reference format", "4  Humanise & review", "5  Output")

APP_DIR = Path(__file__).resolve().parents[1]
VENV_PY = APP_DIR / ".venv" / "Scripts" / "python.exe"      # the training / serving environment
ENGINE_URL = "http://127.0.0.1:8765/v1"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Workspace folders that sit next to the application folder:
#   gen_md/ (drafts to humanise)   reference/ (layouts + your writing sample)   output/ (finished files)
WORKSPACE = Path(os.environ.get("TEXTHUMANIZER_WORKSPACE") or Path(__file__).resolve().parents[2])
DIR_SOURCE, DIR_REFERENCE, DIR_OUTPUT = (WORKSPACE / n for n in ("gen_md", "reference", "output"))


def _inside(path: str, folder: Path) -> bool:
    try:
        Path(path).resolve().relative_to(folder.resolve())
        return True
    except (ValueError, OSError):
        return False


def _last_line(path: Path) -> str:
    try:
        lines = [ln.strip() for ln in path.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
        return lines[-1][-160:] if lines else ""
    except OSError:
        return ""


def _start_dir(folder: Path) -> str | None:
    return str(folder) if folder.is_dir() else None


def _relocate(saved: str, folder: Path) -> str:
    """A saved path that no longer exists: look for the same file name in its workspace folder."""
    if not saved or Path(saved).is_file() or not folder.is_dir():
        return saved
    hit = next(iter(folder.rglob(Path(saved).name)), None)
    return str(hit) if hit else saved


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title("Text Humanizer (local)")
        root.geometry("1180x800")
        root.minsize(1000, 660)
        self.q: queue.Queue = queue.Queue()
        self.stop = threading.Event()
        self.job: Job | None = None
        self.source: Path | None = None
        self.result: dict | None = None
        self.cfg = dict(DEFAULTS)
        try:
            self.cfg.update(json.loads(SETTINGS.read_text(encoding="utf-8")))
        except Exception:
            pass
        self.cfg["reference_pdf"] = _relocate(self.cfg["reference_pdf"], DIR_REFERENCE)
        self.store = Store()
        self.style_traits = ""            # measurements only; the author's text never goes in a prompt
        self.train_proc = None
        self.server_proc = None
        try:
            self.profile = StyleProfile.from_dict(self.cfg["profile"]) if self.cfg.get("profile") else StyleProfile()
        except Exception:
            self.profile = StyleProfile()
        self._build()
        self._profile_to_ui()
        self._engine_refresh()
        root.protocol("WM_DELETE_WINDOW", self._close)
        root.after(100, self._poll)

    # ================================================================== layout
    def _build(self) -> None:
        r = self.root
        self.steps = ttk.Notebook(r)
        self.steps.pack(fill="both", expand=True, padx=8, pady=(8, 0))
        frames = [ttk.Frame(self.steps, padding=10) for _ in STEPS]
        for f, name in zip(frames, STEPS):
            self.steps.add(f, text=f"  {name}  ")
        self._step_writing(frames[0])
        self._step_source(frames[1])
        self._step_reference(frames[2])
        self._step_humanise(frames[3])
        self._step_output(frames[4])

        foot = ttk.Frame(r, padding=(8, 4))
        foot.pack(fill="x")
        self.status = tk.StringVar(value="Step 1: add your own writing so the engine can learn your style.")
        ttk.Label(foot, textvariable=self.status).pack(side="left")
        self.progress = ttk.Progressbar(foot, length=220)
        self.progress.pack(side="right")

    def _next(self, parent, to: int) -> None:
        ttk.Button(parent, text="Next  >", command=lambda: self.steps.select(to)).pack(side="right")

    # ---- step 1: my writing -> the style engine learns from it
    def _step_writing(self, f) -> None:
        ttk.Label(f, text="The style engine learns HOW you write (sentence shape, vocabulary level, tone, flow) from your "
                          "own documents. It never reuses your sentences: your text is a training target only,\nand any "
                          "output that repeats your wording is blocked. Add writing in the register you want to come out "
                          "(for assignments: past assignments or essays you wrote yourself).", justify="left").pack(anchor="w")
        row = ttk.Frame(f)
        row.pack(fill="x", pady=(8, 2))
        self.prompt_i = 0
        ttk.Label(row, text="Write something now (optional):").pack(side="left")
        ttk.Button(row, text="Another prompt", command=self._next_prompt).pack(side="right")
        self.prompt_var = tk.StringVar(value=PROMPTS[0])
        ttk.Label(f, textvariable=self.prompt_var, wraplength=1050, justify="left",
                  font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(0, 6))
        self.w_text = ScrolledText(f, height=7, wrap="word")
        self.w_text.pack(fill="both", expand=True)
        self.w_text.bind("<KeyRelease>", self._count_words)
        self.w_count = tk.StringVar(value=length_advice(0))
        ttk.Label(f, textvariable=self.w_count).pack(anchor="w", pady=2)
        bar = ttk.Frame(f)
        bar.pack(fill="x", pady=4)
        ttk.Button(bar, text="Save to my writing library", command=self._save_sample).pack(side="left")
        ttk.Button(bar, text="Add my documents...", command=self._add_files).pack(side="left", padx=6)
        ttk.Button(bar, text="Open library folder", command=self._open_library).pack(side="left")
        self._next(bar, 1)

        box = ttk.LabelFrame(f, text="Style engine", padding=8)
        box.pack(fill="x", pady=(6, 0))
        self.e_info = tk.StringVar()
        ttk.Label(box, textvariable=self.e_info, justify="left", wraplength=1040).pack(anchor="w")
        ebar = ttk.Frame(box)
        ebar.pack(fill="x", pady=(6, 0))
        self.btn_pairs = ttk.Button(ebar, text="1. Build training pairs", command=self._build_pairs)
        self.btn_pairs.pack(side="left")
        self.claude_pairs = tk.BooleanVar(value=self.cfg["claude_pairs"] and claude.available())
        self.claude_box = ttk.Checkbutton(
            ebar, variable=self.claude_pairs, state="normal" if claude.available() else "disabled",
            text="Write the AI-sounding side with Claude (my subscription). Sends my paragraphs to Anthropic.")
        self.claude_box.pack(side="left", padx=(12, 0))
        self.btn_train = ttk.Button(ebar, text="2. Train my style engine", command=self._train)
        self.btn_train.pack(side="left", padx=6)
        ttk.Button(ebar, text="Refresh", command=self._engine_refresh).pack(side="left")

    def _next_prompt(self) -> None:
        self.prompt_i = (self.prompt_i + 1) % len(PROMPTS)
        self.prompt_var.set(PROMPTS[self.prompt_i])

    def _count_words(self, _=None) -> None:
        self.w_count.set(length_advice(len(self.w_text.get("1.0", "end").split())))

    def _save_sample(self) -> None:
        text = self.w_text.get("1.0", "end").strip()
        n = len(text.split())
        if n < MIN_WORDS:
            return messagebox.showinfo("My writing", f"{n} words. Write at least {MIN_WORDS} so there is something "
                                       "to learn from.")
        folder = library_dir()
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / time.strftime("written-%Y%m%d-%H%M%S.txt")
        dest.write_text(text + "\n", encoding="utf-8")
        self.w_text.delete("1.0", "end")
        self._count_words()
        self._engine_refresh()
        self.status.set(f"Saved {dest.name} to your writing library.")

    def _add_files(self) -> None:
        files = filedialog.askopenfilenames(filetypes=[("My own writing", "*.txt *.md *.docx")])
        if not files:
            return
        folder = library_dir()
        folder.mkdir(parents=True, exist_ok=True)
        for f in files:
            src = Path(f)
            if _inside(f, DIR_SOURCE) or _inside(f, DIR_OUTPUT):
                messagebox.showwarning("Not your own writing", f"{src.name} is in gen_md/ or output/. Those folders "
                                       "hold generated text, so it was skipped.")
                continue
            shutil.copyfile(src, folder / src.name)
        self._engine_refresh()

    def _open_library(self) -> None:
        library_dir().mkdir(parents=True, exist_ok=True)
        os.startfile(str(library_dir()))

    def _engine_refresh(self) -> None:
        """Re-read the library folder and show what the engine has and what it still needs."""
        try:
            self.store.sync_library(read_library())
        except Exception as e:
            return self.e_info.set(f"Could not read the writing library: {e}")
        c = self.store.counts()
        own = "\n\n".join(r["text"] for r in self.store.paragraphs())
        lines = [f"Your writing: {c['docs']} document(s), {c['paragraphs']} paragraph(s).  "
                 f"Training pairs: {c['pairs']} ({c['corrections']} from your corrections)."]
        if c["paragraphs"] < PROFILE_MIN:
            self.style_traits = ""
            lines.append(f"Style profile: not yet. Needs {PROFILE_MIN}+ paragraphs (you have {c['paragraphs']}). "
                         "Until then the rewrite is a plain edit, not your style.")
        else:
            v = analyse_voice(own)
            self.style_traits = traits_line(v)
            lines.append("Style profile: " + " ".join(describe(v)))
        active = self.store.active_adapter()
        if active:
            lines.append(f"Neural adapter: trained {active['created']} on {active['n_train']} pairs (in use). "
                         f"{c['new_corrections']} new correction(s) since then.")
        elif c["train_pairs"] < TRAIN_MIN:
            lines.append(f"Neural adapter: not trained. Needs {TRAIN_MIN}+ training pairs (you have "
                         f"{c['train_pairs']}); with fewer it would memorise your text instead of learning your style.")
        else:
            lines.append("Neural adapter: ready to train.")
        last = (self.store.adapters() or [None])[-1]
        if last is not None and not last["active"]:
            lines.append(f"Last training run ({last['created']}): {last['note']}")
        if self.train_proc is not None and self.train_proc.poll() is None:
            lines.append("Training is running... (log: engine_data/train.log)")
        self.e_info.set("\n".join(lines))
        self.btn_pairs.config(state="normal" if self.store.paras_without_pair() else "disabled")
        can_train = c["train_pairs"] >= TRAIN_MIN and self.train_proc is None and VENV_PY.exists()
        self.btn_train.config(state="normal" if can_train else "disabled")
        self.use_engine_box.config(state="normal" if active else "disabled")
        if not active:
            self.use_engine.set(False)

    def _build_pairs(self) -> None:
        """For each of your paragraphs, make an AI-sounding version (the training input; your paragraph is the target)."""
        use_claude = self.claude_pairs.get()
        endpoint, model = self.vars["endpoint"].get().strip(), self.vars["model"].get().strip()
        if use_claude and not messagebox.askyesno(
                "Send to Claude?", "Your own paragraphs will be sent to Anthropic through your Claude subscription "
                "to write the AI-sounding versions.\n\nDrafts you humanise later are not sent: the engine runs on "
                "this PC.\n\nContinue?"):
            return
        self.btn_pairs.config(state="disabled")
        self.status.set("Building training pairs with " + ("Claude..." if use_claude else "the local model..."))

        def work() -> None:
            store = Store()                      # SQLite connections stay in the thread that made them
            try:
                def local_chat(system: str, user: str) -> str:
                    return chat(endpoint, model, [{"role": "system", "content": system},
                                                  {"role": "user", "content": user}], temperature=0.7)
                res = build_pairs(store, claude.complete if use_claude else local_chat,
                                  lambda n, t: self.q.put(("progress", n - 1, t)), workers=3 if use_claude else 1)
                self.q.put(("pairs", res))
            except Exception as e:
                self.q.put(("fatal", str(e)))
            finally:
                store.close()
        threading.Thread(target=work, daemon=True).start()

    def _train(self) -> None:
        if not messagebox.askyesno("Train", "Training uses the GPU for several minutes and downloads the base model "
                                   "(about 6 GB) the first time.\n\nStart training now?"):
            return
        log = open(engine_home() / "train.log", "w", encoding="utf-8")
        self.train_proc = subprocess.Popen([str(VENV_PY), "-m", "texthumanizer.engine.train"], cwd=str(APP_DIR),
                                           stdout=log, stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
        self._engine_refresh()
        self.root.after(3000, self._watch_training)

    def _watch_training(self) -> None:
        if self.train_proc is None:
            return
        if self.train_proc.poll() is None:
            self.status.set("Training... " + _last_line(engine_home() / "train.log"))
            return self.root.after(3000, self._watch_training)
        code, self.train_proc = self.train_proc.returncode, None
        self._engine_refresh()
        self.status.set(("Training finished: " if code == 0 else "Training failed: ") +
                        _last_line(engine_home() / "train.log"))

    # ---- step 2: source
    def _step_source(self, f) -> None:
        ttk.Label(f, text="Pick the Markdown file (.md) to humanise. It comes out in your style, as a Word document and a "
                          "PDF in the reference layout.", justify="left").pack(anchor="w")
        row = ttk.Frame(f)
        row.pack(fill="x", pady=8)
        self.path_var = tk.StringVar()
        ttk.Entry(row, textvariable=self.path_var).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="Browse...", command=self._browse).pack(side="left", padx=(6, 0))
        self.src_info = tk.StringVar(value="No file picked yet.")
        ttk.Label(f, textvariable=self.src_info, justify="left").pack(anchor="w", pady=6)
        self._next(f, 2)

    def _browse(self) -> None:
        p = filedialog.askopenfilename(filetypes=[("Markdown / text", "*.md *.markdown *.txt")],
                                       initialdir=_start_dir(DIR_SOURCE))
        if not p:
            return
        self.path_var.set(p)
        segs = load_segments(Path(p), include_lists=self.lists.get())
        text = [s for s in segs if s.kind == "text"]
        self.src_info.set(f"{len(text)} paragraph(s) will be humanised ({sum(len(s.original.split()) for s in text)} words). "
                          f"{len(segs) - len(text)} block(s) are kept as written: headings, tables, lists, code.")
        self.status.set("Source picked. Next: the reference layout (step 3).")

    # ---- step 3: reference layout
    def _step_reference(self, f) -> None:
        ttk.Label(f, text="Pick a reference PDF or Word file and the output copies its layout (page size, margins, font, "
                          "spacing, alignment, page numbers, cover page).\nNo reference? Leave it empty to use the "
                          "default (A4, 1 inch margins, Times New Roman 12, justified).", justify="left").pack(anchor="w")
        row = ttk.Frame(f)
        row.pack(fill="x", pady=8)
        self.ref_var = tk.StringVar(value=self.cfg["reference_pdf"])
        ttk.Entry(row, textvariable=self.ref_var).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="Browse...", command=self._browse_ref).pack(side="left", padx=4)
        ttk.Button(row, text="Read layout", command=self._analyse).pack(side="left")
        ttk.Button(row, text="Reset to default", command=self._reset_profile).pack(side="left", padx=4)

        box = ttk.LabelFrame(f, text="Layout used for the output (you can adjust any value)", padding=10)
        box.pack(fill="x", pady=6)
        self.pv: dict[str, tk.Variable] = {}
        fields = (("body_font", "Body font", 22), ("body_size", "Size (pt)", 6), ("line_ratio", "Line spacing x", 6),
                  ("space_after", "Space after (pt)", 6), ("margin_l", "Left (in)", 6), ("margin_r", "Right (in)", 6),
                  ("margin_t", "Top (in)", 6), ("margin_b", "Bottom (in)", 6))
        for i, (k, label, w) in enumerate(fields):
            ttk.Label(box, text=label).grid(row=i // 4, column=(i % 4) * 2, sticky="e", padx=(8, 4), pady=3)
            self.pv[k] = tk.StringVar()
            ttk.Entry(box, textvariable=self.pv[k], width=w).grid(row=i // 4, column=(i % 4) * 2 + 1, sticky="w")
        for k in ("justified", "cover_page", "heading_centered"):
            self.pv[k] = tk.BooleanVar()
        self.pv["page_numbers"] = tk.StringVar()
        ttk.Checkbutton(box, text="Justified", variable=self.pv["justified"]).grid(row=2, column=0, columnspan=2, sticky="w", padx=8, pady=3)
        ttk.Checkbutton(box, text="Cover page", variable=self.pv["cover_page"]).grid(row=2, column=2, columnspan=2, sticky="w")
        ttk.Checkbutton(box, text="Centred headings", variable=self.pv["heading_centered"]).grid(row=2, column=4, columnspan=2, sticky="w")
        ttk.Label(box, text="Page numbers").grid(row=2, column=6, sticky="e")
        ttk.Combobox(box, textvariable=self.pv["page_numbers"], width=14, state="readonly",
                     values=("", "bottom-center", "bottom-right", "bottom-left", "top-center", "top-right", "top-left")
                     ).grid(row=2, column=7, sticky="w")
        self.profile_info = tk.StringVar()
        ttk.Label(f, textvariable=self.profile_info, justify="left", foreground="#444").pack(anchor="w", pady=8)
        self._next(f, 3)

    def _profile_to_ui(self) -> None:
        p = self.profile
        for k in ("body_font", "body_size", "line_ratio", "space_after"):
            self.pv[k].set(str(getattr(p, k)))
        for k in ("margin_l", "margin_r", "margin_t", "margin_b"):
            self.pv[k].set(f"{getattr(p, k) / 72:.2f}")
        for k in ("justified", "cover_page", "heading_centered"):
            self.pv[k].set(bool(getattr(p, k)))
        self.pv["page_numbers"].set(p.page_numbers)
        self.profile_info.set(p.summary())

    def _profile_from_ui(self) -> StyleProfile:
        p = StyleProfile.from_dict(self.profile.to_dict())
        try:
            p.body_font = self.pv["body_font"].get().strip() or p.body_font
            for k in ("body_size", "line_ratio", "space_after"):
                setattr(p, k, float(self.pv[k].get()))
            for k in ("margin_l", "margin_r", "margin_t", "margin_b"):
                setattr(p, k, float(self.pv[k].get()) * 72)
        except ValueError:
            raise ValueError("Layout values must be numbers.") from None
        for k in ("justified", "cover_page", "heading_centered"):
            setattr(p, k, bool(self.pv[k].get()))
        p.page_numbers = self.pv["page_numbers"].get()
        return p

    def _browse_ref(self) -> None:
        f = filedialog.askopenfilename(filetypes=[("Reference (PDF or Word)", "*.pdf *.docx"), ("All files", "*.*")],
                                       initialdir=_start_dir(DIR_REFERENCE))
        if f:
            self.ref_var.set(f)
            self._analyse()

    def _analyse(self) -> None:
        path = Path(self.ref_var.get().strip().strip('"'))
        if not path.is_file():
            return messagebox.showwarning("Reference", "Choose a reference .pdf or .docx file first.")
        try:
            self.profile = analyse(path)
        except Exception as e:
            return messagebox.showerror("Could not read the reference", str(e))
        self._profile_to_ui()
        self.status.set(f"Layout read from {path.name}. Adjust any value if needed.")

    def _reset_profile(self) -> None:
        self.profile = StyleProfile()
        self.ref_var.set("")
        self._profile_to_ui()

    # ---- step 4: humanise & review
    def _step_humanise(self, f) -> None:
        cfg = ttk.LabelFrame(f, text="Local model (Ollama / llama.cpp, OpenAI-compatible)", padding=8)
        cfg.pack(fill="x")
        self.vars: dict[str, tk.StringVar] = {}
        for i, (k, label, w) in enumerate((("endpoint", "Endpoint", 32), ("model", "Model", 16), ("temperature", "Temp", 5))):
            ttk.Label(cfg, text=label).grid(row=0, column=2 * i, sticky="w", padx=(0, 4))
            self.vars[k] = tk.StringVar(value=str(self.cfg[k]))
            ttk.Entry(cfg, textvariable=self.vars[k], width=w).grid(row=0, column=2 * i + 1, padx=(0, 10))
        ttk.Button(cfg, text="Test connection", command=self._test).grid(row=0, column=6)
        self.auto = tk.BooleanVar(value=self.cfg["auto_accept"])
        self.lists = tk.BooleanVar(value=self.cfg["rewrite_lists"])
        ttk.Checkbutton(cfg, text="Auto-accept revisions that keep every number, citation and quote",
                        variable=self.auto).grid(row=1, column=0, columnspan=5, sticky="w", pady=(6, 0))
        ttk.Checkbutton(cfg, text="Rewrite lists", variable=self.lists).grid(row=1, column=5, columnspan=2, sticky="w", pady=(6, 0))
        self.use_engine = tk.BooleanVar(value=self.cfg["use_engine"])
        self.use_engine_box = ttk.Checkbutton(cfg, text="Use my trained style engine (instead of the model above)",
                                              variable=self.use_engine)
        self.use_engine_box.grid(row=2, column=0, columnspan=6, sticky="w", pady=(6, 0))

        bar = ttk.Frame(f)
        bar.pack(fill="x", pady=6)
        self.btn_go = ttk.Button(bar, text="Humanise", command=self._start)
        self.btn_go.pack(side="left")
        self.btn_stop = ttk.Button(bar, text="Stop", command=self.stop.set, state="disabled")
        self.btn_stop.pack(side="left", padx=4)
        self._next(bar, 4)

        pan = ttk.PanedWindow(f, orient="horizontal")
        pan.pack(fill="both", expand=True)
        left = ttk.Frame(pan)
        pan.add(left, weight=2)
        self.tree = ttk.Treeview(left, columns=("id", "status", "flags", "text"), show="headings", selectmode="browse")
        for c, w, t in (("id", 40, "#"), ("status", 90, "Status"), ("flags", 45, "Flags"), ("text", 300, "Text")):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor="w", stretch=(c == "text"))
        for st, col in STATUS_COLOURS.items():
            self.tree.tag_configure(st, background=col)
        sb = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", self._select)

        right = ttk.Frame(pan, padding=(8, 0, 0, 0))
        pan.add(right, weight=3)
        ttk.Label(right, text="Original  (removed words highlighted)").pack(anchor="w")
        self.t_orig = ScrolledText(right, height=8, wrap="word", state="disabled")
        self.t_orig.pack(fill="both", expand=True)
        ttk.Label(right, text="Revised  (editable; added words highlighted)").pack(anchor="w", pady=(6, 0))
        self.t_rev = ScrolledText(right, height=8, wrap="word")
        self.t_rev.pack(fill="both", expand=True)
        for w in (self.t_orig, self.t_rev):
            w.tag_configure("del", background="#f8c9c9", overstrike=True)
            w.tag_configure("ins", background="#c9f0c9")
        self.flags = tk.StringVar()
        ttk.Label(right, textvariable=self.flags, wraplength=520, foreground="#9a3b00", justify="left").pack(anchor="w", pady=4)
        row = ttk.Frame(right)
        row.pack(fill="x")
        ttk.Button(row, text="Accept revised text", command=self._accept).pack(side="left")
        ttk.Button(row, text="Keep original", command=self._reject).pack(side="left", padx=6)

    def _test(self) -> None:
        url = self.vars["endpoint"].get().strip().rstrip("/") + "/models"
        try:
            with urllib.request.urlopen(url, timeout=5) as r:
                r.read()
            messagebox.showinfo("Connection", "The model server answered.")
        except Exception as e:
            messagebox.showerror("Connection failed", f"No model server at {url}\n\n{e}\n\n"
                                 "Start Ollama or llama-server first (see README).")

    def _opts(self) -> dict:
        try:
            temp = float(self.vars["temperature"].get())
        except ValueError:
            temp = 0.4
        engine = self.use_engine.get()
        return {"endpoint": ENGINE_URL if engine else self.vars["endpoint"].get().strip(),
                "model": ENGINE_MODEL if engine else self.vars["model"].get().strip(),
                "temperature": temp, "max_tokens": 1024, "api_key": "", "style_traits": self.style_traits}

    def _start(self) -> None:
        src = Path(self.path_var.get().strip().strip('"'))
        if not src.is_file():
            self.steps.select(1)
            return messagebox.showwarning("No source", "Pick a Markdown (.md) file in step 2.")
        self._save_settings()
        self.source = src
        work = APP_HOME / "jobs" / time.strftime(f"{src.stem}-%Y%m%d-%H%M%S")
        self.btn_go.config(state="disabled")
        self.btn_stop.config(state="normal")
        self.stop.clear()
        self.tree.delete(*self.tree.get_children())
        self.status.set("Splitting the draft...")
        threading.Thread(target=self._worker, args=(src, work, self._opts(), self.auto.get(), self.lists.get(),
                                                       self.store.corpus(), self.use_engine.get()),
                         daemon=True).start()

    def _worker(self, src: Path, work: Path, opts: dict, auto: bool, lists: bool, corpus: list,
                engine: bool) -> None:
        try:
            if engine:
                self.q.put(("status", "Starting your style engine (loading the model)..."))
                self._ensure_server()
            job = new_job(src, work, opts, include_lists=lists, guard=CopyGuard(corpus))
            todo = [s for s in job.segments if s.kind == "text"]
            for n, seg in enumerate(todo, 1):
                if self.stop.is_set():
                    break
                self.q.put(("progress", n - 1, len(todo)))
                job.process(seg)
                if seg.status == "error" and n == 1:      # server down: fail fast
                    self.q.put(("fatal", seg.note))
                    break
                if auto and seg.status == "pending":
                    seg.status = "accepted"
                job.save()
            self.q.put(("done", job))
        except Exception as e:
            self.q.put(("fatal", str(e)))

    def _ensure_server(self) -> None:
        """Start the local style-engine server (base model + your adapter) unless it is already answering."""
        def up() -> bool:
            try:
                with urllib.request.urlopen(ENGINE_URL + "/models", timeout=2) as r:
                    return r.status == 200
            except Exception:
                return False
        if up():
            return
        log = open(engine_home() / "serve.log", "w", encoding="utf-8")
        self.server_proc = subprocess.Popen([str(VENV_PY), "-m", "texthumanizer.engine.serve"], cwd=str(APP_DIR),
                                            stdout=log, stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
        for _ in range(180):                         # loading a 3B model takes a while the first time
            if up():
                return
            if self.server_proc.poll() is not None:
                break
            time.sleep(2)
        raise RuntimeError("The style engine server did not start: " + _last_line(engine_home() / "serve.log"))

    def _poll(self) -> None:
        try:
            while True:
                msg = self.q.get_nowait()
                if msg[0] == "progress":
                    self.progress.config(maximum=max(msg[2], 1), value=msg[1])
                    self.status.set(f"Rewriting paragraph {msg[1] + 1} of {msg[2]}...")
                elif msg[0] == "status":
                    self.status.set(msg[1])
                elif msg[0] == "pairs":
                    self.progress.config(value=0)
                    self._engine_refresh()
                    self.status.set(f"Built {msg[1]['made']} training pair(s); "
                                    f"{len(msg[1]['rejected'])} rejected by the quality checks.")
                elif msg[0] == "fatal":
                    self._finish()
                    self.status.set("Failed.")
                    self._engine_refresh()
                    messagebox.showerror("Failed", f"{msg[1]}\n\nIs the local model server running? "
                                         "Use 'Test connection'.")
                elif msg[0] == "done":
                    self.job = msg[1]
                    self._finish()
                    self._fill()
                    self.status.set("Done. " + self.job.summary() + ".  Check red/amber rows, then go to step 5.")
        except queue.Empty:
            pass
        self.root.after(100, self._poll)

    def _finish(self) -> None:
        self.btn_go.config(state="normal")
        self.btn_stop.config(state="disabled")
        self.progress.config(value=0)

    def _row(self, s) -> tuple:
        return (s.id, s.status, len(s.flags) or "", " ".join((s.revised or s.original).split())[:90])

    def _fill(self) -> None:
        self.tree.delete(*self.tree.get_children())
        for s in self.job.segments:
            if s.kind == "protected" and not s.original.strip():
                continue
            self.tree.insert("", "end", iid=str(s.id), tags=(s.status,), values=self._row(s))
        first = next((s for s in self.job.segments if s.status in ("needs_review", "pending", "error")), None)
        if first:
            self.tree.selection_set(str(first.id))
            self.tree.see(str(first.id))

    def _seg(self):
        sel = self.tree.selection()
        if not (sel and self.job):
            return None
        return next((s for s in self.job.segments if str(s.id) == sel[0]), None)

    def _select(self, _=None) -> None:
        s = self._seg()
        if not s:
            return
        self.t_orig.config(state="normal")
        self.t_orig.delete("1.0", "end")
        self.t_rev.delete("1.0", "end")
        if s.kind == "protected":
            self.t_orig.insert("end", s.original)
            self.t_rev.insert("end", f"(protected: {s.reason}. Never sent to the model.)")
            self.flags.set("")
        else:
            for tag, a, b in diff_ops(s.original, s.revised or s.original):
                self.t_orig.insert("end", a, "del" if tag != "equal" and a else "")
                self.t_rev.insert("end", b, "ins" if tag != "equal" and b else "")
            lines = [("!! " if f["level"] == "hard" else "- ") + f["msg"] for f in s.flags]
            if s.status == "error":
                lines.append("error: " + s.note)
            elif s.note:
                lines.append("model notes: " + s.note)
            self.flags.set("\n".join(lines))
        self.t_orig.config(state="disabled")

    def _set(self, s, status: str) -> None:
        s.status = status
        self.job.save()
        self.tree.item(str(s.id), tags=(status,), values=self._row(s))
        nxt = self.tree.next(str(s.id))
        if nxt:
            self.tree.selection_set(nxt)
            self.tree.see(nxt)
        self.status.set(self.job.summary())

    def _accept(self) -> None:
        s = self._seg()
        if not s or s.kind != "text":
            return
        text = self.t_rev.get("1.0", "end").strip()
        if not text:
            return
        if text != s.revised.strip():        # your correction: checked again, and kept as training data
            before, after = analyse_voice(s.revised), analyse_voice(text)
            delta = {k: round(after[k] - before[k], 2) for k in
                     ("avg_sentence", "avg_word_len", "contractions_per100", "first_person_per100", "passive_per100")}
            self.store.add_feedback(s.original, s.revised, text, delta)
            s.revised = text
            s.flags = checks.check(s.original, text, self.job.guard)
        self._set(s, "accepted")

    def _reject(self) -> None:
        s = self._seg()
        if s and s.kind == "text":
            self._set(s, "rejected")

    # ---- step 5: output
    def _step_output(self, f) -> None:
        ttk.Label(f, text="Create the final Word document and PDF from the approved text, in the reference layout.\n"
                          "Paragraphs you have not approved keep your original wording.", justify="left").pack(anchor="w")
        row = ttk.Frame(f)
        row.pack(anchor="w", pady=14)
        ttk.Button(row, text="Create DOCX + PDF", command=self._create).pack(side="left")
        ttk.Button(row, text="Open PDF", command=lambda: self._open("pdf")).pack(side="left", padx=6)
        ttk.Button(row, text="Open DOCX", command=lambda: self._open("docx")).pack(side="left")
        ttk.Button(row, text="Open output folder", command=self._open_folder).pack(side="left", padx=6)
        self.out_info = tk.StringVar()
        ttk.Label(f, textvariable=self.out_info, justify="left", wraplength=900).pack(anchor="w")

    def _create(self) -> None:
        if not self.job:
            self.steps.select(3)
            return messagebox.showinfo("Nothing yet", "Humanise a source first (step 4).")
        left = [s for s in self.job.segments if s.status in ("pending", "needs_review", "error")]
        if left and not messagebox.askyesno(
                "Unapproved paragraphs", f"{len(left)} paragraph(s) are not approved. Their original text will be "
                "kept.\n\nCreate the output anyway?"):
            return
        try:
            profile = self._profile_from_ui()
        except ValueError as e:
            self.steps.select(2)
            return messagebox.showwarning("Layout", str(e))
        base = self.source.stem
        existing = [DIR_OUTPUT / f"{base}.docx", DIR_OUTPUT / f"{base}.pdf"]
        if any(p.exists() for p in existing) and not messagebox.askyesno(
                "Replace files", f"{base}.docx / {base}.pdf already exist in the output folder. Replace them?"):
            return
        try:
            self.result = self.job.export_documents(profile, DIR_OUTPUT, base)
        except Exception as e:
            return messagebox.showerror("Could not create the output", str(e))
        self._save_settings()
        r = self.result
        self.out_info.set(f"Saved to {DIR_OUTPUT}:\n  {r['docx'].name}\n  {r['pdf'].name}  ({r['pages']} page(s))\n"
                          f"Layout from: {profile.source}." + (f"\nNote: {r['note']}" if r["note"] else ""))
        self.status.set(f"Created {r['docx'].name} and {r['pdf'].name}")

    def _open(self, kind: str) -> None:
        if self.result and self.result[kind].exists():
            os.startfile(str(self.result[kind]))      # Windows

    def _open_folder(self) -> None:
        DIR_OUTPUT.mkdir(parents=True, exist_ok=True)
        os.startfile(str(DIR_OUTPUT))

    # ================================================================== settings
    def _save_settings(self) -> None:
        cfg = {k: v.get() for k, v in self.vars.items()}
        try:
            self.profile = self._profile_from_ui()
        except ValueError:
            pass
        cfg.update(use_engine=self.use_engine.get(), claude_pairs=self.claude_pairs.get(), auto_accept=self.auto.get(), rewrite_lists=self.lists.get(),
                   reference_pdf=self.ref_var.get(), profile=self.profile.to_dict())
        try:
            APP_HOME.mkdir(parents=True, exist_ok=True)
            SETTINGS.write_text(json.dumps(cfg, indent=1), encoding="utf-8")
        except OSError:
            pass

    def _close(self) -> None:
        self._save_settings()
        if self.server_proc is not None and self.server_proc.poll() is None:
            self.server_proc.terminate()         # training, if running, is left to finish on its own
        self.store.close()
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
