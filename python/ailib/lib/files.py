from __future__ import annotations

import re
import difflib
from pathlib import Path
from itertools import islice
from collections.abc import Iterable, Iterator

from ._core import DIM, RESET, _shorten_home, log_ok, log_warn

__all__ = ["_read_lines", "_write_and_diff", "find_lines", "find_line", "replace_lines", "remove_lines", "rm", "replace_between", "replace_text", "ensure_text", "replace_regex", "insert_before", "insert_after", "write_new_file", "_numbering_interval", "_format_line", "_format_lines", "show_lines", "show_match"]


def _read_lines(path: str | Path) -> list[str]:
    return Path(path).read_text(encoding="utf-8").splitlines(keepends=True)

def _write_and_diff(path: Path, old_lines: list[str], new_lines: list[str], label: str) -> str:
    if old_lines == new_lines:
        log_warn(f"{path}: no changes ({label})")
        return f"{path}: no changes ({label})"
    path.write_text("".join(new_lines), encoding="utf-8")
    diff = "".join(
        difflib.unified_diff(
            old_lines,
            new_lines,
            fromfile=f"a/{path}",
            tofile=f"b/{path}",
            n=2,
        )
    )
    print(f"{DIM}{diff}{RESET}", end="" if diff.endswith("\n") else "\n", flush=True)
    log_ok(f"Updated {path} ({label})")
    return diff.strip()

def find_lines(path: str | Path, pattern: str, regex: bool = False) -> list[int]:
    rx = re.compile(pattern) if regex else None
    hits: list[int] = []
    for idx, line in enumerate(_read_lines(path), start=1):
        if rx.search(line) if rx else (pattern in line):
            hits.append(idx)
    return hits

def find_line(path: str | Path, pattern: str, regex: bool = False, unique: bool = True) -> int:
    hits = find_lines(path, pattern, regex=regex)
    if not hits or (unique and len(hits) != 1):
        raise AssertionError(
            f"{path}: expected {'1' if unique else '>=1'} match for {pattern!r}, found {hits}"
        )
    return hits[0]

def replace_lines(
    path: str | Path,
    from_line: int,
    to_line: int,
    new_text: str,
    expect_start: str | None = None,
    expect_end: str | None = None,
) -> str:
    p = Path(path)
    lines = _read_lines(p)
    if from_line < 1 or to_line < from_line or to_line > len(lines):
        raise ValueError(f"{p}: invalid line range {from_line}..={to_line} (total {len(lines)})")
    if expect_start is not None and expect_start not in lines[from_line - 1]:
        raise AssertionError(
            f"{p}:{from_line} mismatch: got {lines[from_line - 1]!r}, expected {expect_start!r}"
        )
    if expect_end is not None and expect_end not in lines[to_line - 1]:
        raise AssertionError(
            f"{p}:{to_line} mismatch: got {lines[to_line - 1]!r}, expected {expect_end!r}"
        )
    replacement = new_text.splitlines(keepends=True)
    if new_text and not new_text.endswith("\n"):
        replacement[-1] += "\n"
    new_lines = lines[: from_line - 1] + replacement + lines[to_line:]
    return _write_and_diff(p, lines, new_lines, f"lines {from_line}..={to_line}")

def remove_lines(
    path: str | Path,
    from_line: int,
    to_line: int,
    expect_start: str | None = None,
    expect_end: str | None = None,
) -> str:
    return replace_lines(path, from_line, to_line, "", expect_start, expect_end)

def rm(path: str | Path) -> str:
    p = Path(path)
    if not p.exists() and not p.is_symlink():
        log_warn(f"{p}: does not exist")
        return f"{p}: does not exist"
    if p.is_dir() and not p.is_symlink():
        raise IsADirectoryError(f"{p} is a directory; refusing directory removal")
    p.unlink()
    log_ok(f"Removed {p}")
    return f"Removed {p}"

def replace_between(
    path: str | Path,
    start_anchor: str,
    end_anchor: str,
    new_text: str,
    inclusive: bool = True,
) -> str:
    start_ln = find_line(path, start_anchor, unique=True)
    end_hits = [ln for ln in find_lines(path, end_anchor) if ln > start_ln]
    if len(end_hits) != 1:
        raise AssertionError(
            f"{path}: expected 1 match for {end_anchor!r} after line {start_ln}, found {end_hits}"
        )
    end_ln = end_hits[0]
    from_ln, to_ln = (start_ln, end_ln) if inclusive else (start_ln + 1, end_ln - 1)
    if to_ln < from_ln:
        raise ValueError(f"{path}: empty inner range between {start_ln} and {end_ln}")
    return replace_lines(path, from_ln, to_ln, new_text)

def replace_text(path: str | Path, old: str, new: str, count: int = 1) -> str:
    if len(old.splitlines()) > 5 or len(old) > 200:
        raise ValueError(
            "replace_text: old text is too large (>5 lines or >200 chars); "
            "prefer replace_lines or replace_between"
        )
    p = Path(path)
    content = p.read_text(encoding="utf-8")
    hits = content.count(old)
    if hits != count:
        raise AssertionError(f"{p}: expected {count} match(es) for snippet, found {hits}")
    updated = content.replace(old, new, count)
    return _write_and_diff(
        p,
        content.splitlines(keepends=True),
        updated.splitlines(keepends=True),
        f"replace_text x{count}",
    )

def ensure_text(path: str | Path, old: str, new: str, count: int = 1) -> str:
    content = Path(path).read_text(encoding="utf-8")
    if old not in content and new in content:
        log_ok(f"{path}: already applied")
        return f"{path}: already applied"
    return replace_text(path, old, new, count=count)

def replace_regex(path: str | Path, pattern: str, repl: str, count: int = 1) -> str:
    p = Path(path)
    content = p.read_text(encoding="utf-8")
    updated, hits = re.subn(pattern, repl, content, count=count, flags=re.MULTILINE)
    if hits != count:
        raise AssertionError(f"{p}: expected {count} regex match(es), found {hits}")
    return _write_and_diff(
        p,
        content.splitlines(keepends=True),
        updated.splitlines(keepends=True),
        f"replace_regex x{count}",
    )

def insert_before(path: str | Path, anchor: str, text: str) -> str:
    insert = text if text.endswith("\n") else text + "\n"
    return replace_text(path, anchor, insert + anchor, count=1)

def insert_after(path: str | Path, anchor: str, text: str) -> str:
    insert = text if text.endswith("\n") else text + "\n"
    return replace_text(path, anchor, anchor + insert, count=1)

def write_new_file(path: str | Path, content: str, skip_if_exists: bool = False) -> str:
    p = Path(path)
    # if p.exists():
    #     if skip_if_exists:
    #         log_warn(f"{p}: already exists, skipping")
    #         return f"{p}: already exists (skipped)"
    #     raise FileExistsError(f"{p} already exists; refusing full-file overwrite")
    p.parent.mkdir(parents=True, exist_ok=True)
    text = content if content.endswith("\n") else content + "\n"
    p.write_text(text, encoding="utf-8")
    log_ok(f"Created {p} ({len(text.splitlines())} lines)")
    return f"Created {p}"

def _numbering_interval(numbered: bool | int) -> int:
    if numbered is True:
        return 5
    if numbered is False:
        return 0
    if isinstance(numbered, int) and numbered > 0:
        return numbered
    raise ValueError("numbered must be bool or a positive integer")

def _format_line(line: str, number: int, interval: int) -> str:
    line = line.rstrip()
    if interval and (number - 1) % interval == 0:
        return f"{number}: {line}"
    return line

def _format_lines(
    lines: Iterable[str],
    start: int,
    interval: int,
) -> str:
    return "\n".join(
        _format_line(line, number, interval)
        for number, line in enumerate(lines, start)
    )

def show_lines(
    path: str | Path,
    from_line: int,
    to_line: int,
    numbered: bool | int = 5,
) -> str:
    p = Path(path)
    start = max(1, from_line)
    end = to_line

    body = _format_lines(
        islice(_read_lines(p), start - 1, end),
        start,
        _numbering_interval(numbered),
    )

    result = f"[{_shorten_home(str(p))}:{start}..{end}]\n{body}"
    print(result, flush=True)
    return result

def show_match(
    path: str | Path,
    pattern: str,
    before: int = 2,
    after: int = 10,
    regex: bool = False,
    numbered: bool = False,
) -> str:
    hits = find_lines(path, pattern, regex=regex)
    if not hits:
        msg = f"[{_shorten_home(str(path))}: no matches for {pattern!r}]"
        print(msg, flush=True)
        return msg
    windows: list[list[int]] = []
    for ln in hits:
        s, e = max(1, ln - before), ln + after
        if windows and s <= windows[-1][1] + 1:
            windows[-1][1] = max(windows[-1][1], e)
        else:
            windows.append([s, e])
    return "\n\n".join(show_lines(path, s, e, numbered=numbered) for s, e in windows)
