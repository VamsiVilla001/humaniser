"""Claude as a layer, through the Claude Code CLI signed in with the user's subscription (not an API key).

Opt-in, because the text goes to Anthropic's cloud. It is used only to write the AI-sounding side of training
pairs (the author's paragraph is still the target) and never at writing time, so drafts stay on this PC.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
MODEL = os.environ.get("CLAUDE_MODEL", "sonnet")


def cli() -> str | None:
    return shutil.which("claude")


def available() -> bool:
    return cli() is not None


def complete(system: str, user: str, model: str = "", timeout: int = 180) -> str:
    """One headless call: no tools, no saved session, no project files. user goes in on stdin."""
    exe = cli()
    if not exe:
        raise RuntimeError("The Claude Code CLI ('claude') was not found. Install it and sign in with your subscription.")
    # An API key in the environment would switch billing from the subscription to the API: drop it.
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    cmd = [exe, "-p", "--model", model or MODEL, "--tools", "", "--no-session-persistence",
           "--disable-slash-commands", "--system-prompt", system]
    with tempfile.TemporaryDirectory(prefix="claude-layer-") as cwd:       # a neutral folder: no CLAUDE.md is read
        r = subprocess.run(cmd, input=user, capture_output=True, text=True, encoding="utf-8", env=env, cwd=cwd,
                           timeout=timeout, creationflags=NO_WINDOW)
    if r.returncode != 0:
        raise RuntimeError(f"claude exited with {r.returncode}: {(r.stderr or r.stdout).strip()[:300]}")
    return r.stdout.strip()
