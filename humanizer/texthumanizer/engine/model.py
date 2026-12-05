"""Load the base model (4-bit) with or without a LoRA adapter, and generate a rewrite.

Needs the engine environment (torch, transformers, peft, bitsandbytes). Heavy imports stay inside functions
so the rest of the app never loads them.
"""
from __future__ import annotations

import os
from pathlib import Path

from . import BASE_MODEL, engine_home
from .prompt import ENGINE_SYSTEM

os.environ.setdefault("HF_HOME", str(engine_home() / "hf"))        # model cache next to the engine data (D:)
os.environ.setdefault("USE_HUB_KERNELS", "NO")      # optional Hub speed-up kernels: not built for Windows, need network


def chat_messages(ai_text: str, my_text: str | None = None) -> list[dict]:
    """The exact conversation the adapter is trained on and served with."""
    msgs = [{"role": "system", "content": ENGINE_SYSTEM}, {"role": "user", "content": ai_text}]
    if my_text is not None:
        msgs.append({"role": "assistant", "content": my_text})
    return msgs


def load(adapter: Path | None = None, for_training: bool = False):
    """Return (model, tokenizer). adapter=None gives the plain base model."""
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

    tok = AutoTokenizer.from_pretrained(BASE_MODEL)
    quant = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True,
                               bnb_4bit_compute_dtype=torch.bfloat16)      # RTX 30xx (Ampere) supports bf16
    model = AutoModelForCausalLM.from_pretrained(BASE_MODEL, quantization_config=quant, device_map={"": 0},
                                                 dtype=torch.bfloat16)
    if adapter is not None:
        from peft import PeftModel
        model = PeftModel.from_pretrained(model, str(adapter))
    if not for_training:
        model.eval()
    return model, tok


def generate(model, tok, text: str, max_new_tokens: int = 512, temperature: float = 0.4) -> str:
    import torch

    prompt = tok.apply_chat_template(chat_messages(text), tokenize=False, add_generation_prompt=True)
    inputs = tok(prompt, return_tensors="pt").to(model.device)
    with torch.no_grad():
        out = model.generate(**inputs, max_new_tokens=max_new_tokens, do_sample=temperature > 0,
                             temperature=max(temperature, 1e-5), top_p=0.9, repetition_penalty=1.05,
                             pad_token_id=tok.eos_token_id)
    return tok.decode(out[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True).strip()


def complete(model, tok, system: str, user: str, temperature: float = 0.2, max_new_tokens: int = 400) -> str:
    """Plain chat completion with any instruction (used to write the AI-sounding side of training pairs)."""
    import torch

    prompt = tok.apply_chat_template([{"role": "system", "content": system}, {"role": "user", "content": user}],
                                     tokenize=False, add_generation_prompt=True)
    inputs = tok(prompt, return_tensors="pt").to(model.device)
    with torch.no_grad():
        out = model.generate(**inputs, max_new_tokens=max_new_tokens, do_sample=temperature > 0,
                             temperature=max(temperature, 1e-5), top_p=0.9, pad_token_id=tok.eos_token_id)
    return tok.decode(out[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True).strip()


JUDGE_PROMPT = ("Text A:\n{a}\n\nSentence: {s}\n\nIs everything this sentence says also stated or clearly implied by "
                "text A? Differences in wording and tone do not matter. Answer with one word: yes or no.")


def _p_yes(model, tok, question: str) -> float:
    import torch

    prompt = tok.apply_chat_template([{"role": "user", "content": question}], tokenize=False,
                                     add_generation_prompt=True)
    inputs = tok(prompt, return_tensors="pt").to(model.device)
    with torch.no_grad():
        logits = model(**inputs).logits[0, -1].float()
    ids = [tok.encode(w, add_special_tokens=False)[0] for w in ("yes", "Yes", "no", "No")]
    p = torch.softmax(logits[ids], dim=0).tolist()
    return p[0] + p[1]


def adds_claims(model, tok, original: str, rewrite: str) -> float:
    """Probability that `rewrite` states something `original` does not: the least-supported sentence decides."""
    import re

    sentences = [s for s in re.split(r"(?<=[.!?])\s+", rewrite.strip()) if len(s.split()) >= 3]
    if not sentences:
        return 0.0
    return round(max(1 - _p_yes(model, tok, JUDGE_PROMPT.format(a=original, s=s)) for s in sentences), 4)
