# Text Humanizer (local)

A desktop app that rewrites your Markdown drafts in **your own way of writing**, then writes a Word document and
a PDF in the layout of a reference document. A small neural **style engine** learns how you write from your own
documents. Nothing leaves your PC.

## Folders

```
Assignments/
  reference/
    my_writing/   YOUR own writing (.txt .md .docx): what the style engine learns from
    ...           layout references (PDF or Word), questions/, notes/
  gen_md/         Markdown drafts to humanise
  output/         finished .docx and .pdf files
  humanizer/      this application
    engine_data/  engine database, trained adapters, model cache, logs
    .venv/        the training / serving environment (PyTorch etc.)
```

## The style engine

It learns patterns, not sentences: sentence length and shape, vocabulary level, grammar habits, tone, flow, and
how you connect ideas.

| Rule | How it is enforced |
|---|---|
| Never paste your sentences | Your text is never put in a prompt. Any 5-word run shared with your writing blocks the paragraph (red row). Held-out rewrites that copy make training roll back. |
| Not limited to your vocabulary | No word list is used anywhere. The model chooses its own words. |
| Facts, numbers, terms unchanged | Changed numbers, citations, URLs or quotations block the paragraph. Training pairs with changed numbers are rejected. |
| No fake mistakes, no replacement rules | It is a trained language model (LoRA adapter), not a rule table. |
| No overfitting to your topics | Whole documents are held out and the adapter is scored on them. A worse adapter is not put into use. |

**How it learns**

1. For each paragraph you wrote, the local model writes an "AI-sounding" version of it.
2. The pair (AI-sounding version -> your paragraph) is training data. Your paragraph is always the target.
3. QLoRA fine-tunes a small adapter on `Qwen/Qwen2.5-3B-Instruct` (4-bit) with Hugging Face TRL.
4. The new adapter is scored on held-out pairs: meaning (Sentence Transformers), facts, copying, and distance
   from your measured style. It replaces the current one only if it is better; otherwise the old one stays.
5. When you edit a rewrite in the app and accept it, the input, the model's attempt and your version are stored
   (SQLite) and become a training pair. The app shows how many new corrections there are; press Train to update.

**How much writing it needs** (paragraphs of at least 25 words)

| You have | What works |
|---|---|
| under 10 paragraphs | Nothing personal yet. The rewrite is a plain edit. |
| 10+ paragraphs | Style profile: measurements steer the general model. |
| 50+ training pairs | First (experimental) neural adapter can be trained. |
| 200-500 | More substantial style learning. |
| 1,000+ | Better coverage across topics. |

Put in writing of the kind you want out. Chat messages teach it to write like chat; past assignments and essays
you wrote yourself teach it your assignment voice.

Licence note: Qwen2.5-3B-Instruct is released under the Qwen Research License (non-commercial). Check it suits
your use.

## Start

1. Ollama is the general model server (starts with Windows; models in `D:\OllamaModels`, default `llama3.2:3b`).
   It also writes the AI-sounding side of the training pairs.
2. Double-click `run_app.pyw`.
3. Work through the five steps:
   1. **My writing**: add your documents or write from a prompt. The panel shows what the engine has and what it
      still needs. **Build training pairs**, then **Train my style engine** (enabled at 50+ pairs).
   2. **Source**: pick a `.md` file from `gen_md/`.
   3. **Reference format**: pick a PDF or Word file; the output copies its layout. Every value can be adjusted.
   4. **Humanise & review**: tick **Use my trained style engine** once an adapter exists, then **Humanise**.
      Check amber and red rows. Editing a rewrite before accepting it teaches the engine.
   5. **Output**: **Create DOCX + PDF** writes both into `output/`.

The app needs Python 3.10+ with `tkinter` and `pip install -r requirements.txt` (3.14 on this PC).
The engine needs its own environment: `bash engine_data/setup_env.sh` creates `.venv` (Python 3.13, PyTorch with
CUDA, transformers, peft, trl, bitsandbytes, sentence-transformers, fastapi).

By hand:
```
.venv\Scripts\python -m texthumanizer.engine.train      train + evaluate + activate or roll back
.venv\Scripts\python -m texthumanizer.engine.serve      serve the adapter at http://127.0.0.1:8765/v1 (model "my-style")
```

## Output rules

- Headings, tables, lists, code blocks, quotations and `<!-- pagebreak -->` lines are never sent to a model.
- Paragraphs you have not approved keep your original wording.
- Bold only: no italics, no monospace fonts. With **Cover page** ticked, a page break follows the first table.

## Limits (please read)

- It cannot guarantee text will read as 100% human, and it does not try to beat AI detectors, whose scores are
  not a reliable measure of quality or authorship.
- A 3B model makes mistakes, including changing the logic between ideas. Review every changed paragraph.
- The layout reader takes a PDF with selectable text (not a scan) or a Word file. Word is the more exact source.
- Use it on writing that is yours, and follow your institution's AI-use rules before submitting anything.

Tests: `python -m unittest discover -s tests` (a fake model server stands in; no GPU needed).
