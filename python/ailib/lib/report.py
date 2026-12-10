from __future__ import annotations

import os
import sys
import io
import shutil
import traceback
from typing import Any

from ._core import _ANSI_RE, _truncate_with_log, log_err, log_section, log_warn
from .tools import copy_to_copyq

__all__ = ["_StdoutTee", "_StepContext", "Report"]


class _StdoutTee:
    def __init__(self, primary: Any, buffer: io.StringIO) -> None:
        self._primary = primary
        self._buffer = buffer

    def write(self, data: str) -> int:
        res = self._primary.write(data)
        self._buffer.write(data)
        return res if isinstance(res, int) else len(data)

    def flush(self) -> None:
        self._primary.flush()

    def isatty(self) -> bool:
        return bool(getattr(self._primary, "isatty", lambda: False)())

    @property
    def encoding(self) -> str:
        return getattr(self._primary, "encoding", "utf-8")

    def fileno(self) -> int:
        return self._primary.fileno()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._primary, name)

class _StepContext:
    def __init__(self, report: Report, title: str) -> None:
        self.report = report
        self.title = title
        self.parts: list[str] = []
        self._capture_buf = io.StringIO()
        self._orig_stdout: Any = None

    def add(self, text: str) -> None:
        if text and text.strip():
            self.parts.append(text.strip())

    def __enter__(self) -> _StepContext:
        log_section(self.title)
        self._orig_stdout = sys.stdout
        sys.stdout = _StdoutTee(self._orig_stdout, self._capture_buf)  # type: ignore[assignment]
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        if self._orig_stdout is not None:
            sys.stdout = self._orig_stdout
            self._orig_stdout = None

        captured = _ANSI_RE.sub("", self._capture_buf.getvalue()).strip()
        combined: list[str] = []
        unprinted: list[str] = []
        if captured:
            combined.append(captured)
        for p in self.parts:
            if p not in captured:
                combined.append(p)
                unprinted.append(p)

        if exc is not None:
            frames = "".join(traceback.format_tb(tb)[-4:]).strip()
            log_err(f"Step '{self.title}' failed: {exc}")
            err_msg = f"FAILED: {exc}\n{frames}"
            combined.append(err_msg)
            self.report.failed.append(self.title)

        self.report.add(self.title, "\n\n".join(combined) if combined else "ok")
        if unprinted:
            self.report.unprinted_sections.append(f"=== {self.title} ===\n" + "\n\n".join(unprinted))
        return True

class Report:
    def __init__(self) -> None:
        self.sections: list[str] = []
        self.unprinted_sections: list[str] = []
        self.failed: list[str] = []

    @property
    def all_ok(self) -> bool:
        return len(self.failed) == 0

    def has_failed(self, title: str) -> bool:
        return title in self.failed

    def step(self, title: str) -> _StepContext:
        return _StepContext(self, title)

    def add(self, title: str, body: str) -> None:
        self.sections.append(f"=== {title} ===\n{body.strip()}")

    def finish(self, clipboard: bool = True, print_report: bool = True) -> str:
        if self.failed:
            failed_sec = "=== FAILED STEPS ===\n" + "\n".join(self.failed)
            self.sections.append(failed_sec)
            self.unprinted_sections.append(failed_sec)
        full_text = "\n\n".join(self.sections)
        report_text = _truncate_with_log("report", full_text, max_chars=12000)
        if print_report and self.unprinted_sections:
            unprinted_text = _truncate_with_log(
                "report_stdout", "\n\n".join(self.unprinted_sections), max_chars=12000
            )
            print(f"\n{unprinted_text}", flush=True)
        in_bridge = bool(os.environ.get("GEMINI_BRIDGE") or os.environ.get("GEMINI_BRIDGE_NO_COPYQ"))
        if clipboard and not in_bridge and shutil.which("copyq"):
            try:
                copy_to_copyq(report_text)
            except Exception as err:
                log_warn(f"copyq unavailable: {err}")
        return report_text
