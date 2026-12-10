from __future__ import annotations

import os
import json
import subprocess
import tempfile
import time
import hashlib
import shutil
import asyncio
from pathlib import Path
from typing import Any

from .run import run

__all__ = ["_resolve_lean_beam", "lean_beam", "_is_beam_live", "lean_beam_ensure", "lean_beam_stop", "_resolve_lean_lsp_cmd", "lean_lsp"]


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
