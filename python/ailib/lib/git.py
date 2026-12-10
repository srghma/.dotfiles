from __future__ import annotations

from collections.abc import Iterable, Iterator

from .run import run

__all__ = ["_RTK_GIT_CMDS", "git", "git_branch", "git_rev", "git_is_clean", "git_is_ancestor", "temp_checkout"]


_RTK_GIT_CMDS = {"status", "log", "diff", "commit", "push", "pull", "fetch"}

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
