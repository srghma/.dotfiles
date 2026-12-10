from __future__ import annotations

import os
import json
import subprocess
from pathlib import Path
from typing import Any

from ._core import BOLD, RESET, _shorten_home, log_err, log_ok
from .run import run

__all__ = ["rg", "fd", "gh", "patchelf_gui", "copy_to_copyq"]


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

def copy_to_copyq(text: str) -> None:
    subprocess.run(["copyq", "add", "-"], input=text, text=True, check=True)
    subprocess.run(["copyq", "select", "0"], check=True)
    log_ok("Copied compressed report to copyq (slot 0)")
