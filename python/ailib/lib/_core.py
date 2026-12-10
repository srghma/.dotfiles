from __future__ import annotations

import os
import sys
import re
import time
from pathlib import Path

__all__ = ["_USE_COLOR", "RESET", "BOLD", "CYAN", "GREEN", "YELLOW", "RED", "DIM", "_ANSI_RE", "_AILIB_LOGS_DIR", "_MAX_OUTPUT_CHARS", "_MAX_KEPT_LOGS", "_shorten_home", "log_section", "log_ok", "log_warn", "log_err", "_save_tmp_log", "_truncate_with_log"]


_USE_COLOR = sys.stdout.isatty() and not os.environ.get("NO_COLOR")

RESET = "\033[0m" if _USE_COLOR else ""

BOLD = "\033[1m" if _USE_COLOR else ""

CYAN = "\033[36m" if _USE_COLOR else ""

GREEN = "\033[32m" if _USE_COLOR else ""

YELLOW = "\033[33m" if _USE_COLOR else ""

RED = "\033[31m" if _USE_COLOR else ""

DIM = "\033[2m" if _USE_COLOR else ""

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")

_AILIB_LOGS_DIR = Path("/tmp/ailib_logs")

_MAX_OUTPUT_CHARS = 8000

_MAX_KEPT_LOGS = 30

def _shorten_home(text: str) -> str:
    home = str(Path.home())
    if not home:
        return text
    return text.replace(home + "/", "~/").replace(home, "~")

def log_section(title: str) -> None:
    print(f"\n{BOLD}{CYAN}=== {title} ==={RESET}", flush=True)

def log_ok(msg: str) -> None:
    print(f"{GREEN}✓ {msg}{RESET}", flush=True)

def log_warn(msg: str) -> None:
    print(f"{YELLOW}! {msg}{RESET}", flush=True)

def log_err(msg: str) -> None:
    print(f"{RED}✗ {msg}{RESET}", flush=True)

def _save_tmp_log(prefix: str, text: str) -> Path | None:
    try:
        _AILIB_LOGS_DIR.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y%m%d_%H%M%S")
        ms = int((time.time() % 1) * 1000)
        log_path = _AILIB_LOGS_DIR / f"{prefix}_{ts}_{ms:03d}.log"
        log_path.write_text(text, encoding="utf-8")
        files = sorted(
            (p for p in _AILIB_LOGS_DIR.glob("*.log") if p.is_file()),
            key=lambda p: p.stat().st_mtime,
        )
        while len(files) > _MAX_KEPT_LOGS:
            files.pop(0).unlink(missing_ok=True)
        return log_path
    except Exception:
        return None

def _truncate_with_log(prefix: str, text: str, max_chars: int = _MAX_OUTPUT_CHARS) -> str:
    if len(text) <= max_chars:
        return text
    log_path = _save_tmp_log(prefix, text)
    head = text[:3500]
    tail = text[-3500:]
    loc = f"Full output is at: {log_path}" if log_path else "Full output could not be saved"
    return (
        f"{head}\n\n"
        f"... [TRUNCATED: {len(text)} chars total. {loc}] ...\n\n"
        f"{tail}"
    )
