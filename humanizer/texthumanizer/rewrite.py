"""Stage 3: call a local OpenAI-compatible server (llama.cpp llama-server, Ollama, ...)."""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request

from .engine.prompt import ENGINE_MODEL, ENGINE_SYSTEM
from .prompts import STYLE_BLOCK, SYSTEM_PROMPT


def build_messages(text: str, style_traits: str = "", model: str = "") -> list[dict]:
    """style_traits is a line of measurements (see voice.traits_line), never the author's text."""
    if model == ENGINE_MODEL:              # the trained style engine: it learned the style, so no description
        return [{"role": "system", "content": ENGINE_SYSTEM}, {"role": "user", "content": text}]
    system = SYSTEM_PROMPT
    if style_traits.strip():
        system += STYLE_BLOCK.format(traits=style_traits.strip())
    return [{"role": "system", "content": system}, {"role": "user", "content": text}]


def chat(endpoint: str, model: str, messages: list[dict], temperature=0.4, max_tokens=1024,
         api_key: str = "", timeout=300, retries=2) -> str:
    url = endpoint.rstrip("/") + "/chat/completions"
    body = json.dumps({"model": model, "messages": messages,
                       "temperature": temperature, "max_tokens": max_tokens}).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    last: Exception | None = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, data=body, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = json.loads(r.read().decode("utf-8"))
            return data["choices"][0]["message"]["content"]
        except (urllib.error.URLError, TimeoutError, KeyError, json.JSONDecodeError) as e:
            last = e
            if attempt < retries:
                time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"model request failed: {last}")


_THINK = re.compile(r"<think>.*?</think>", re.S | re.I)
_PREAMBLE = re.compile(r"^(here(?:'s| is)|sure|certainly|of course)[^\n]*:\s*\n", re.I)


def parse_reply(reply: str) -> tuple[str, str]:
    """Split the model reply into (revised text, change notes)."""
    reply = _THINK.sub("", reply).strip()
    m = re.search(r"^\s*REVISED:\s*", reply, re.I | re.M)
    body = reply[m.end():] if m else _PREAMBLE.sub("", reply)
    c = re.search(r"^\s*CHANGES:\s*", body, re.I | re.M)
    revised, note = (body[:c.start()], body[c.end():]) if c else (body, "")
    revised = revised.strip()
    if revised.startswith("```") and revised.endswith("```"):
        revised = revised.strip("`").strip()
    note = note.strip()
    return revised, ("" if note.lower().strip(" .") == "none" else note)


def rewrite(text: str, *, endpoint: str, model: str, temperature=0.4, max_tokens=1024,
            api_key: str = "", style_traits: str = "") -> tuple[str, str]:
    reply = chat(endpoint, model, build_messages(text, style_traits, model),
                 temperature=temperature, max_tokens=max_tokens, api_key=api_key)
    revised, note = parse_reply(reply)
    if not revised:
        raise RuntimeError("model returned an empty revision")
    return revised, note
