# Open-Source Text Humanizer — Model Evaluation and Local Deployment

## Objective

Evaluate locally hosted text rewriting models for natural, clear, human-like writing while preserving meaning, factual accuracy, citations and the author's voice. The intended use is editing and improving original writing, not bypassing AI detection or misrepresenting authorship.

## 1. Candidate models and tools

| Candidate | Intended use | Notes |
| --- | --- | --- |
| Humanizer 12B | Long-form prose, essays and reports | First candidate to evaluate; larger memory footprint. |
| GoHumanize 4B | Natural rewriting with lower hardware requirements | Secondary candidate; verify model availability and license. |
| Paraphase-4B | Emails and professional text | Lightweight candidate; verify model card and supported runtime. |
| TextHumanize | Text processing and API integration | Evaluate actual rewriting capabilities and API documentation. |
| LanguageTool | Grammar, spelling and style checks | Complementary validation tool, not a replacement for a rewriting model. |

**Important:** This shortlist is based on the earlier discussion, not an independent benchmark. Model availability, licenses, GGUF compatibility and reported performance must be verified before adoption. No model can be guaranteed to produce the most human-like text in every context.

## 2. References

- Humanizer model: https://huggingface.co/jialinyyzz/humanizer
- Humanizer local project: https://github.com/sgaofen/humanizer-local-model
- Online demo: https://huggingface.co/spaces/jialinyyzz/humanizer
- Candidate GGUF repository: https://huggingface.co/jialinyyzz/humanizer-GGUF
- Paraphase-4B: https://huggingface.co/chadstthomas/Paraphase-4B
- TextHumanize: https://github.com/ksanyok/TextHumanize
- LanguageTool: https://github.com/languagetool-org/languagetool
- llama.cpp: https://github.com/ggml-org/llama.cpp
- Ollama: https://github.com/ollama/ollama

Model-specific links above are candidate references carried forward from the conversation; verify that they resolve and that their licenses permit the intended use.

## 3. Recommended local deployment

Target workstation: NVIDIA RTX 3070 Ti (8 GB VRAM) and 64 GB system RAM.

- First candidate: Humanizer 12B, if a compatible model and license are available.
- Preferred quantization: Q4_K_M GGUF, if supported by the model architecture.
- Runtime: llama.cpp with CUDA acceleration.
- Alternative: a compatible 4B model for faster inference and lower VRAM usage.
- API: local OpenAI-compatible HTTP endpoint.
- Cost: no per-request hosted API fee when running locally; hardware and electricity costs still apply.

A 12B model at 4-bit quantization may require partial CPU offloading on an 8 GB GPU, particularly at longer context lengths. Actual memory usage depends on the model architecture, quantization, KV cache and context size. Start with a 4096-token context and adjust after measuring memory and latency.

### Example llama.cpp server command

After installing a CUDA-enabled llama.cpp build and obtaining a compatible, licensed GGUF file:

```bash
llama-server -m ./models/humanizer.gguf --host 127.0.0.1 --port 8080 -c 4096 -ngl 20
```

The filename is a placeholder. Adjust `-ngl` based on available VRAM and the model's layer count. Check the installed version's help for supported flags.

### Example API request

```bash
curl http://127.0.0.1:8080/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"model":"humanizer","messages":[{"role":"system","content":"Edit the supplied original text for clarity and natural flow. Preserve facts, citations, meaning and author voice. Do not invent details."},{"role":"user","content":"Insert original text here."}],"temperature":0.4,"max_tokens":1024}'
```

This example uses the chat-completions interface. A dedicated rewriting model may require its own prompt template or completion endpoint; follow its model card. On Windows PowerShell use `curl.exe` or an equivalent HTTP client.

## 4. Suggested processing pipeline

```text
Original text / DOCX / PDF
        |
        v
Text extraction (python-docx / PyMuPDF)
        |
        v
Paragraph-aware segmentation
        |
        v
Local rewriting model (llama.cpp)
        |
        v
Meaning, numbers and citation checks
        |
        v
Grammar and readability review (LanguageTool)
        |
        v
Side-by-side diff and manual approval
        |
        v
Export approved text / DOCX / PDF
```

For documents, preserve headings, numbering, tables, quotations and citations. Do not silently replace protected content. PDF extraction and re-export do not automatically preserve original layout.

## 5. Rewriting prompt

```text
Act as a copy editor. Improve the clarity and natural flow of the author's original text.

- Preserve the original meaning, claims, numbers, dates, names and references.
- Use plain English appropriate to the audience.
- Improve awkward transitions and remove unnecessary repetition.
- Preserve relevant technical terminology and the author's own perspective.
- Do not add unsupported examples, statistics, citations or personal experiences.
- Do not deliberately introduce grammar mistakes.
- Flag unclear claims for the author's review rather than guessing.
- Return the revised text and separately identify any substantive changes.
```

Use authentic writing samples, with permission, as style references when the model supports instructions. Do not submit rewritten work in violation of institutional AI-use policies.

## 6. Evaluation plan

Evaluate Humanizer 12B and the smaller alternatives on the same set of original passages, using the same task instructions wherever compatible. Include short emails, technical explanations, reports and long-form prose.

| Metric | How to evaluate |
| --- | --- |
| Naturalness | Blind human preference rating, 1–5 |
| Meaning preservation | Compare original and revised claims |
| Factual accuracy | Check numbers, dates, names and citations |
| Author voice | Compare tone with authentic writing samples |
| Grammar and readability | LanguageTool plus manual review |
| Latency | Seconds per passage and tokens per second |
| Resource usage | Peak GPU VRAM and system RAM |

Select the model that performs best on human evaluation and factual preservation while meeting the local latency and memory requirements. Do not treat AI-detector scores as a reliable measure of writing quality or authorship.

## 7. Recommendation

Start by verifying Humanizer 12B and its model card, license and compatible quantized weights. Benchmark it against a 4B alternative on the RTX 3070 Ti. If it is unavailable, incompatible or too slow, use a smaller instruction-following model with a verified open license and a copy-editing prompt.

No live model downloads, installation or benchmarks were performed in preparing this document. The deployment commands are illustrative and must be validated with the selected model and runtime.
