from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from ._core import log_ok, log_section, log_warn

# ------------------------------- Groq ----------------------------------------
# Server-side Groq chat + a self-contained "subagent" loop so the model can be
# handed a long task and iterate (run commands -> observe -> continue) until it
# reports done. Uses stdlib urllib only (no third-party deps).

GROQ_DEFAULT_MODEL = "openai/gpt-oss-120b"
GROQ_SECRETS_PATH = Path.home() / ".dotfiles" / "secrets" / "groq-key.env"
_GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"

_GROQ_LANG_ALIASES = {
    "python": "python", "py": "python", "python3": "python",
    "bash": "bash", "sh": "bash", "shell": "bash", "zsh": "bash",
    "bun": "bun", "ts": "bun", "typescript": "bun",
    "js": "bun", "javascript": "bun",
    "node": "node", "nodejs": "node",
}


def _read_env_file(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        if "=" not in line:
            # tolerate a bare key line
            if line.startswith("gsk_"):
                out["GROQ_API_KEY"] = line
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def groq_key() -> str:
    """Resolve the Groq API key from the env or the secrets file."""
    key = os.environ.get("GROQ_API_KEY", "").strip()
    if key:
        return key
    vals = _read_env_file(GROQ_SECRETS_PATH)
    for name in ("GROQ_API_KEY", "GROQ_KEY", "GROQ_API_TOKEN"):
        if vals.get(name):
            return vals[name]
    for v in vals.values():
        if v.startswith("gsk_"):
            return v
    raise RuntimeError(
        f"Groq API key not found. Set GROQ_API_KEY or add it to {GROQ_SECRETS_PATH}"
    )


def _strip_think(text: str) -> str:
    return re.sub(r"<think(?:ing)?>.*?</think(?:ing)?>", "", text, flags=re.S | re.I).strip()


def groq_chat(
    messages: list[dict[str, Any]],
    model: str = GROQ_DEFAULT_MODEL,
    *,
    temperature: float = 0.6,
    max_tokens: int = 4096,
    top_p: float = 0.95,
    reasoning_effort: str | None = None,
    timeout: int = 300,
    quiet: bool = False,
) -> str:
    """Send one streaming chat completion to Groq and return the reply text.

    Appends `choices[0].delta.content`; ignores the `delta.reasoning` /
    `delta.reasoning_content` trace emitted by reasoning models, and strips any
    inline `<think>...</think>` block defensively (same class of bug as the
    DeepSeek THINK leak, but here it's a distinct field).
    """
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_completion_tokens": max_tokens,
        "top_p": top_p,
        "stream": True,
    }
    if reasoning_effort:
        payload["reasoning_effort"] = reasoning_effort
    req = urllib.request.Request(
        _GROQ_API_URL,
        data=json.dumps(payload).encode(),
        headers={
            "Authorization": f"Bearer {groq_key()}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        },
        method="POST",
    )
    chunks: list[str] = []
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                body = line[5:].strip()
                if not body or body == "[DONE]":
                    continue
                try:
                    obj = json.loads(body)
                except json.JSONDecodeError:
                    continue
                choices = obj.get("choices") or []
                if not choices:
                    continue
                delta = (choices[0] or {}).get("delta") or {}
                piece = delta.get("content")
                if isinstance(piece, str) and piece:
                    chunks.append(piece)
                    if not quiet:
                        sys.stdout.write(piece)
                        sys.stdout.flush()
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", "replace")[:800]
        raise RuntimeError(f"Groq HTTP {err.code}: {detail}") from err
    if not quiet:
        sys.stdout.write("\n")
    return _strip_think("".join(chunks))


def _groq_parse_timeout(token: str | None) -> int:
    if not token:
        return 300
    m = re.fullmatch(r"([0-9.]+)([smhd]?)", token.strip())
    if not m:
        return 300
    val, unit = float(m.group(1)), m.group(2) or "s"
    return int(val * {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit])


def _groq_extract_execute(text: str) -> list[dict[str, Any]]:
    """Parse EXECUTE-triggered fenced blocks into command dicts."""
    commands: list[dict[str, Any]] = []
    in_fence = False
    fence_lang = ""
    fence_lines: list[str] = []
    pending: int | None = None
    for line in text.replace("\r\n", "\n").split("\n"):
        stripped = line.strip()
        if in_fence:
            if stripped == "```":
                code = "\n".join(fence_lines).strip()
                if pending is not None and code:
                    lang = _GROQ_LANG_ALIASES.get(fence_lang, "python")
                    commands.append({"lang": lang, "code": code, "timeout": pending})
                in_fence = False
                fence_lang = ""
                fence_lines = []
                pending = None
            else:
                fence_lines.append(line)
            continue
        if stripped.startswith("```"):
            in_fence = True
            fence_lang = stripped[3:].strip().lower()
            fence_lines = []
            continue
        if not stripped:
            continue
        m = re.match(r"^EXECUTE(?:\(timeout=([0-9.]+[smhd]?)\))?$", stripped, re.I)
        pending = _groq_parse_timeout(m.group(1)) if m else None
    return commands


def _groq_run(lang: str, code: str, cwd: str, timeout: int) -> tuple[int, str]:
    if lang == "bash":
        argv = ["bash", "-lc", code]
    elif lang == "bun":
        argv = ["bun", "-e", code]
    elif lang == "node":
        argv = ["node", "-e", code]
    else:
        argv = [sys.executable, "-c", code]
    try:
        proc = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, f"[timed out after {timeout}s]"
    except OSError as err:
        return 127, f"[failed to start {lang}: {err}]"
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


_GROQ_AGENT_SYSTEM = """You are an autonomous coding subagent operating in a shell at {cwd}.

You work in a loop: each turn you may run commands, observe their combined
output, and continue until the task is done. To run a command, emit exactly:

EXECUTE
```bash
<shell command>
```

Use a `python`, `node`, or `bun` fence to run code in that language instead.
You may emit several EXECUTE blocks in one reply; they run in order. Default
timeout is 300s; override with `EXECUTE(timeout=10m)`.

Rules:
- Inspect before changing: read files (`cat`, `rg`), list (`ls`, `fd`).
- After each round you receive the commands' output; use it to decide the next step.
- Prefer small, verifiable steps over one giant command.
- When finished, reply with a short final summary and NO EXECUTE block.
"""


def groq_agent(
    task: str,
    *,
    model: str = GROQ_DEFAULT_MODEL,
    cwd: str | Path | None = None,
    max_steps: int = 20,
    command_timeout: int = 300,
    system: str | None = None,
    quiet: bool = False,
) -> str:
    """Hand a long task to a Groq model that loops until it reports done.

    The model runs commands (via EXECUTE blocks) in `cwd`, sees their output,
    and iterates up to `max_steps` rounds. Returns the model's final message
    (the first reply that contains no EXECUTE block), or the last reply if the
    step budget is exhausted.
    """
    workdir = str(Path(cwd).expanduser().resolve()) if cwd else os.getcwd()
    sys_prompt = system or _GROQ_AGENT_SYSTEM.format(cwd=workdir)
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": sys_prompt},
        {"role": "user", "content": task},
    ]
    last_reply = ""
    for step in range(1, max_steps + 1):
        if not quiet:
            log_section(f"groq_agent step {step}/{max_steps}")
        reply = groq_chat(messages, model=model, quiet=quiet)
        last_reply = reply
        messages.append({"role": "assistant", "content": reply})
        commands = _groq_extract_execute(reply)
        if not commands:
            return reply
        results: list[str] = []
        for cmd in commands:
            to = int(cmd["timeout"]) if cmd.get("timeout") else command_timeout
            if not quiet:
                log_ok(f"  run {cmd['lang']} (timeout {to}s)")
            rc, out = _groq_run(cmd["lang"], cmd["code"], workdir, to)
            if len(out) > 6000:
                out = out[:3500] + "\n... [truncated] ...\n" + out[-2500:]
            results.append(f"[{cmd['lang']} exit {rc}]\n{out.strip()}")
        messages.append({
            "role": "user",
            "content": "Command output:\n\n" + "\n\n---\n\n".join(results),
        })
    if not quiet:
        log_warn(f"groq_agent hit max_steps={max_steps} without a final reply")
    return last_reply

