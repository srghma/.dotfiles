from __future__ import annotations

from pathlib import Path
from collections.abc import Iterable, Iterator

from ._core import _save_tmp_log
from .run import run

__all__ = ["compress_cargo_output", "_cargo", "cargo_test", "cargo_build", "cargo_check", "cargo_clippy", "rustfmt_check"]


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
