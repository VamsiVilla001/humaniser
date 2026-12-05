"""Local server for the trained style engine. Speaks the same OpenAI-style API the app already uses.

Run with the engine environment:   .venv\\Scripts\\python -m texthumanizer.engine.serve
"""
from __future__ import annotations

import sys

from .prompt import ENGINE_MODEL
from .store import Store

PORT = 8765


def build_app():
    from fastapi import FastAPI
    from pydantic import BaseModel

    from .model import generate, load

    store = Store()
    active = store.active_adapter()
    store.close()
    if active is None:
        raise SystemExit("No trained adapter is in use yet. Train the style engine first.")
    model, tok = load(active["path"])
    app = FastAPI(title="Style engine")

    class ChatRequest(BaseModel):
        messages: list[dict]
        temperature: float = 0.4
        max_tokens: int = 512
        model: str = ENGINE_MODEL

    @app.get("/v1/models")
    def models():
        return {"data": [{"id": ENGINE_MODEL, "adapter": active["path"], "trained": active["created"]}]}

    @app.post("/v1/chat/completions")
    def chat(req: ChatRequest):
        # The adapter was trained with one fixed instruction, so only the user's text is taken from the request.
        text = next((m["content"] for m in reversed(req.messages) if m.get("role") == "user"), "")
        out = generate(model, tok, text, max_new_tokens=req.max_tokens, temperature=req.temperature)
        return {"model": ENGINE_MODEL, "choices": [{"index": 0, "message": {"role": "assistant", "content": out}}]}

    return app


def main() -> int:
    import uvicorn
    uvicorn.run(build_app(), host="127.0.0.1", port=PORT, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
