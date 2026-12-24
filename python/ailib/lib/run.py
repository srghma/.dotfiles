from __future__ import annotations

import sys
import re
import subprocess
import threading
from pathlib import Path

from ._core import BOLD, RESET, _ANSI_RE, _MAX_OUTPUT_CHARS, _save_tmp_log, _truncate_with_log, log_err, log_ok

__all__ = ["run"]


def run(
    cmd: list[str] | str,
    timeout: int | None = 300,
    tail: int = 30,
    env: dict[str, str] | None = None,
    check: bool = False,
    strip_ansi: bool = True,
    quiet: bool = False,
    cwd: str | Path | None = None,
) -> tuple[int, str]:
    shell = isinstance(cmd, str)
    display = cmd if isinstance(cmd, str) else " ".join(cmd)
    if not quiet:
        print(f"{BOLD}$ {display}{RESET}", flush=True)

    proc = subprocess.Popen(
        cmd,
        shell=shell,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        env=env,
        cwd=cwd,
    )
    timed_out = False

    def _kill() -> None:
        nonlocal timed_out
        timed_out = True
        proc.kill()

    timer = threading.Timer(timeout, _kill) if timeout is not None else None
    if timer is not None:
        timer.start()

    captured: list[str] = []
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            if not quiet:
                sys.stdout.write(line)
                sys.stdout.flush()
            captured.append(line)
        rc = proc.wait()
    finally:
        if timer is not None:
            timer.cancel()

    if timed_out:
        log_err(f"Command timed out after {timeout}s: {display}")
        rc = 124
    elif not quiet:
        (log_ok if rc == 0 else log_err)(f"exit {rc}: {display}")

    text = "".join(captured)
    if strip_ansi:
        text = _ANSI_RE.sub("", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()

    saved_log: Path | None = None
    lines = text.splitlines()
    if tail > 0 and len(lines) > tail:
        saved_log = _save_tmp_log("run", f"$ {display}\n\n{text}")
        loc = f" (full output is at: {saved_log})" if saved_log else ""
        text = f"... ({len(lines) - tail} earlier lines omitted{loc})\n" + "\n".join(lines[-tail:])

    if len(text) > _MAX_OUTPUT_CHARS:
        text = _truncate_with_log("run", f"$ {display}\n\n{text}")

    if check and rc != 0:
        raise subprocess.CalledProcessError(rc, display, output=text)
    return rc, text.strip()
