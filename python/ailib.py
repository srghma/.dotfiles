from __future__ import annotations

from itertools import islice
import asyncio
import difflib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.request
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

_USE_COLOR = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
RESET = "\033[0m" if _USE_COLOR else ""
BOLD = "\033[1m" if _USE_COLOR else ""
CYAN = "\033[36m" if _USE_COLOR else ""
GREEN = "\033[32m" if _USE_COLOR else ""
YELLOW = "\033[33m" if _USE_COLOR else ""
RED = "\033[31m" if _USE_COLOR else ""
DIM = "\033[2m" if _USE_COLOR else ""

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_RTK_GIT_CMDS = {"status", "log", "diff", "commit", "push", "pull", "fetch"}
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
    if p.exists():
        if skip_if_exists:
            log_warn(f"{p}: already exists, skipping")
            return f"{p}: already exists (skipped)"
        raise FileExistsError(f"{p} already exists; refusing full-file overwrite")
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


def run(
    cmd: list[str] | str,
    timeout: int | None = 300,
    tail: int = 30,
    env: dict[str, str] | None = None,
    check: bool = False,
    strip_ansi: bool = True,
    quiet: bool = False,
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


def compress_cargo_output(raw: str, tail: int = 40) -> str:
    lines = raw.splitlines()
    kept: list[str] = []
    skip_block = False
    for line in lines:
        if line.startswith("warning: unused dependency "):
            skip_block = True
            continue
        if skip_block:
            if line.startswith("warning: `") and "generated" in line:
                skip_block = False
            continue
        kept.append(line)
    if tail > 0 and len(kept) > tail:
        saved_log = _save_tmp_log("cargo", "\n".join(kept))
        loc = f" (full output is at: {saved_log})" if saved_log else ""
        return f"... ({len(kept) - tail} lines omitted{loc})\n" + "\n".join(kept[-tail:])
    return "\n".join(kept)


def _cargo(
    subcmd: str,
    packages: Iterable[str],
    extra: list[str] | None = None,
    release: bool = False,
    timeout: int = 600,
    tail: int = 40,
) -> tuple[int, str]:
    cmd = ["rtk", "cargo", subcmd, "-j", "3"]
    if release:
        cmd.append("--release")
    for p in packages:
        cmd.extend(["-p", p])
    if extra:
        cmd.extend(extra)
    rc, raw = run(cmd, timeout=timeout, tail=0)
    return rc, compress_cargo_output(raw, tail=tail)


def cargo_test(
    packages: Iterable[str], extra: list[str] | None = None, timeout: int = 600
) -> tuple[int, str]:
    return _cargo("test", packages, extra=extra, timeout=timeout, tail=50)


def cargo_build(
    release: bool = True,
    packages: Iterable[str] = (),
    extra: list[str] | None = None,
    timeout: int = 900,
) -> tuple[int, str]:
    return _cargo("build", packages, extra=extra, release=release, timeout=timeout, tail=35)


def cargo_check(
    packages: Iterable[str], extra: list[str] | None = None, timeout: int = 600
) -> tuple[int, str]:
    return _cargo("check", packages, extra=extra, timeout=timeout, tail=35)


def cargo_clippy(
    packages: Iterable[str], extra: list[str] | None = None, timeout: int = 600
) -> tuple[int, str]:
    return _cargo("clippy", packages, extra=extra, timeout=timeout, tail=40)


def rustfmt_check(*paths: str | Path) -> tuple[int, str]:
    return run(["rustfmt", "--check", *(str(p) for p in paths)], check=True, tail=30)


def git(
    *args: str,
    tail: int = 30,
    check: bool = False,
    rtk: bool | None = None,
    quiet: bool = False,
) -> tuple[int, str]:
    use_rtk = (
        bool(args)
        and args[0] in _RTK_GIT_CMDS
        and tail != 0
        and "--graph" not in args
        if rtk is None
        else rtk
    )
    cmd = (["rtk", "git"] if use_rtk else ["git"]) + list(args)
    return run(cmd, tail=tail, check=check, quiet=quiet)


def git_branch() -> str:
    _, out = git("rev-parse", "--abbrev-ref", "HEAD", tail=0, check=True, rtk=False, quiet=True)
    return out


def git_rev(ref: str = "HEAD") -> str:
    _, out = git("rev-parse", ref, tail=0, check=True, rtk=False, quiet=True)
    return out


def git_is_clean() -> bool:
    rc, out = git("status", "--porcelain", tail=0, rtk=False, quiet=True)
    return rc == 0 and out == ""


def git_is_ancestor(ancestor: str, descendant: str) -> bool:
    rc, _ = git("merge-base", "--is-ancestor", ancestor, descendant, tail=0, rtk=False, quiet=True)
    return rc == 0


@contextmanager
def temp_checkout(ref: str) -> Iterator[None]:
    orig = git_branch()
    if orig == "HEAD":
        orig = git_rev("HEAD")
    changed = orig != ref
    if changed:
        git("checkout", ref, check=True, rtk=False)
    try:
        yield
    finally:
        if changed:
            git("checkout", orig, check=True, rtk=False)


def rg(*args: str, tail: int = 30, check: bool = False) -> tuple[int, str]:
    return run(["rtk", "rg", *args], tail=tail, check=check)


def fd(*args: str, tail: int = 30, check: bool = False) -> tuple[int, str]:
    cmd = ["fd", *args]
    display = " ".join(_shorten_home(a) for a in cmd)
    print(f"{BOLD}$ {display}{RESET}", flush=True)
    rc, out = run(cmd, tail=tail, check=False, quiet=True)
    out = _shorten_home(out)
    if out:
        print(out, flush=True)
    (log_ok if rc == 0 else log_err)(f"exit {rc}: {display}")
    if check and rc != 0:
        raise subprocess.CalledProcessError(rc, display, output=out)
    return rc, out


def gh(
    *args: str,
    tail: int = 30,
    check: bool = False,
    rtk: bool | None = None,
    json_out: bool = False,
) -> Any:
    use_rtk = (not json_out and "--json" not in args) if rtk is None else rtk
    cmd = (["rtk", "gh"] if use_rtk else ["gh"]) + list(args)
    rc, out = run(cmd, tail=0 if json_out else tail, check=check, quiet=json_out)
    return json.loads(out) if json_out else (rc, out)


def patchelf_gui(binary: str | Path = "target/release/wezterm-gui") -> str:
    lib_dirs = [Path(d) for d in os.environ.get("LD_LIBRARY_PATH", "").split(":") if d]
    egl = next((str(d / "libEGL.so.1") for d in lib_dirs if (d / "libEGL.so.1").exists()), None)
    vk = next((str(d / "libvulkan.so.1") for d in lib_dirs if (d / "libvulkan.so.1").exists()), None)
    if not egl or not vk:
        raise RuntimeError(f"Missing libEGL.so.1 ({egl}) or libvulkan.so.1 ({vk}) in LD_LIBRARY_PATH")
    run(["patchelf", "--add-needed", egl, "--add-needed", vk, str(binary)], check=True)
    _, needed = run(["patchelf", "--print-needed", str(binary)], tail=30)
    return needed


def _resolve_lean_beam() -> str:
    found = shutil.which("lean-beam")
    if found:
        return found
    fallback = Path.home() / ".local" / "bin" / "lean-beam"
    if fallback.is_file():
        return str(fallback)
    raise FileNotFoundError("lean-beam executable not found on PATH or in ~/.local/bin")


def lean_beam(
    *args: str,
    root: str | Path = ".",
    tail: int = 40,
    check: bool = False,
) -> tuple[int, str]:
    cmd = [_resolve_lean_beam(), "--root", str(Path(root).resolve()), *args]
    return run(cmd, tail=tail, check=check)


def _is_beam_live(raw: str) -> bool:
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return False
    if not isinstance(payload, dict) or not payload.get("ok"):
        return False
    result = payload.get("result") or payload
    if isinstance(result, dict):
        state = str(result.get("status") or result.get("state") or "").lower()
        return state in {"ready", "live", "running", "active"} or bool(result.get("pid"))
    return True


def lean_beam_ensure(root: str | Path = ".", timeout: float = 15.0) -> dict[str, Any]:
    resolved_root = Path(root).resolve()
    code, raw = lean_beam("status", root=resolved_root, tail=0)
    if code == 0 and _is_beam_live(raw):
        return {"ok": True, "action": "already_running", "status": json.loads(raw)}

    root_hash = hashlib.sha256(str(resolved_root).encode("utf-8")).hexdigest()[:12]
    log_path = Path(tempfile.gettempdir()) / f"lean-beam-serve-{root_hash}.log"
    env = dict(os.environ)
    env.setdefault("LEAN_NUM_THREADS", "3")

    with open(log_path, "ab") as log_file:
        proc = subprocess.Popen(
            [_resolve_lean_beam(), "--root", str(resolved_root), "serve"],
            cwd=str(resolved_root),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
        )

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            tail = log_path.read_text(encoding="utf-8", errors="replace")[-1500:]
            raise RuntimeError(f"lean-beam serve exited early ({proc.returncode}):\n{tail}")
        code, raw = lean_beam("status", root=resolved_root, tail=0)
        if code == 0 and _is_beam_live(raw):
            return {"ok": True, "action": "started", "pid": proc.pid, "log": str(log_path)}
        time.sleep(0.25)

    raise TimeoutError(f"Timed out waiting {timeout}s for lean-beam serve")


def lean_beam_stop(root: str | Path = ".") -> tuple[int, str]:
    return lean_beam("stop", root=root, tail=20)


def _resolve_lean_lsp_cmd(root: str | Path | None) -> list[str]:
    override = os.environ.get("LEAN_LSP_MCP_DIR")
    repo_dir = Path(override).expanduser() if override else (Path.home() / "projects" / "lean-lsp-mcp")
    venv_bin = repo_dir / ".venv" / "bin" / "lean-lsp-mcp"
    if venv_bin.is_file():
        cmd = [str(venv_bin)]
    elif repo_dir.is_dir() and shutil.which("uv"):
        cmd = ["uv", "--project", str(repo_dir), "run", "--quiet", "lean-lsp-mcp"]
    elif shutil.which("lean-lsp-mcp"):
        cmd = ["lean-lsp-mcp"]
    else:
        raise FileNotFoundError(f"lean-lsp-mcp not found (checked {venv_bin} and PATH)")
    if root is not None:
        cmd.extend(["--lean-project-path", str(Path(root).resolve())])
    return cmd


def lean_lsp(
    tool: str | None = None,
    arguments: dict[str, Any] | None = None,
    root: str | Path | None = ".",
    timeout: float = 60.0,
) -> tuple[int, str]:
    cmd = _resolve_lean_lsp_cmd(root)

    async def _rpc() -> dict[str, Any]:
        env = dict(os.environ)
        env.setdefault("LEAN_NUM_THREADS", "3")
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
            limit=10 * 1024 * 1024,
        )
        assert proc.stdin is not None and proc.stdout is not None

        async def send(msg: dict[str, Any]) -> None:
            proc.stdin.write((json.dumps(msg, separators=(",", ":")) + "\n").encode("utf-8"))
            await proc.stdin.drain()

        async def read_resp(req_id: int) -> dict[str, Any]:
            while True:
                raw = await proc.stdout.readline()
                if not raw:
                    err = (await proc.stderr.read()).decode("utf-8", errors="replace") if proc.stderr else ""
                    raise RuntimeError(f"lean-lsp-mcp closed stdout unexpectedly.\n{err}")
                msg = json.loads(raw.decode("utf-8"))
                if msg.get("id") == req_id:
                    return msg

        try:
            async def _run() -> dict[str, Any]:
                await send({
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "ailib", "version": "1.0"}},
                })
                init_resp = await read_resp(1)
                if "error" in init_resp:
                    return init_resp
                await send({"jsonrpc": "2.0", "method": "notifications/initialized"})
                method = "tools/list" if tool is None else "tools/call"
                params = {} if tool is None else {"name": tool, "arguments": arguments or {}}
                await send({"jsonrpc": "2.0", "id": 2, "method": method, "params": params})
                return await read_resp(2)

            return await asyncio.wait_for(_run(), timeout=timeout)
        finally:
            try:
                if proc.stdin and not proc.stdin.is_closing():
                    proc.stdin.close()
                if proc.returncode is None:
                    proc.terminate()
                    await asyncio.wait_for(proc.wait(), timeout=2.0)
            except Exception:
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()

    resp = asyncio.run(_rpc())
    if "error" in resp:
        return 1, json.dumps(resp["error"], indent=2)
    result = resp.get("result", {})
    if tool is None:
        tools = [t.get("name", "") for t in result.get("tools", []) if isinstance(t, dict)]
        return 0, "\n".join(tools)
    if isinstance(result, dict):
        is_err = bool(result.get("isError"))
        if result.get("structuredContent") is not None:
            return (1 if is_err else 0), json.dumps(result["structuredContent"], indent=2)
        content = result.get("content")
        if isinstance(content, list):
            texts = [c.get("text", "") for c in content if isinstance(c, dict) and "text" in c]
            if texts:
                return (1 if is_err else 0), "\n".join(texts)
    return 0, json.dumps(result, indent=2)


def copy_to_copyq(text: str) -> None:
    subprocess.run(["copyq", "add", "-"], input=text, text=True, check=True)
    subprocess.run(["copyq", "select", "0"], check=True)
    log_ok("Copied compressed report to copyq (slot 0)")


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

