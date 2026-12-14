from __future__ import annotations

import re
import shutil
import site
import sys
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from ._core import log_warn

__all__ = ["web_search", "web_search_many", "format_web_search"]

_DEFAULT_BACKENDS: tuple[str, ...] = (
    "yahoo",
    "auto",
    "brave,startpage,duckduckgo,mojeek,wikipedia",
)


def _ensure_ddgs() -> Any:
    try:
        from ddgs import DDGS  # type: ignore[import-not-found]

        return DDGS
    except ImportError:
        pass

    ddgs_bin = shutil.which("ddgs") or str(Path.home() / ".nix-profile/bin/ddgs")
    resolved = Path(ddgs_bin).resolve()
    candidates = [resolved.parent / ".ddgs-wrapped", resolved]
    for candidate in candidates:
        if not candidate.is_file():
            continue
        text = candidate.read_text(encoding="utf-8", errors="replace")
        for pkg_dir in re.findall(r"'(/[^']+/site-packages)'", text):
            if pkg_dir not in sys.path and Path(pkg_dir).is_dir():
                site.addsitedir(pkg_dir)

    try:
        from ddgs import DDGS  # type: ignore[import-not-found]

        return DDGS
    except ImportError as exc:
        raise RuntimeError(
            "ddgs is not installed; install with: nix profile add nixpkgs#python314Packages.ddgs"
        ) from exc


def _normalize_href(href: str) -> str:
    trimmed = href.strip()
    if trimmed.startswith("/go/"):
        return f"https://www.mojeek.com{trimmed}"
    return trimmed


def _normalize_item(item: Mapping[str, Any]) -> dict[str, str]:
    return {
        "title": str(item.get("title", "")).strip(),
        "href": _normalize_href(str(item.get("href", ""))),
        "body": str(item.get("body", "")).strip(),
    }


def _search_with_fallbacks(
    client: Any,
    query: str,
    *,
    max_results: int,
    region: str,
    safesearch: str,
    timelimit: str | None,
    backends: Sequence[str],
    quiet: bool,
) -> list[dict[str, str]]:
    last_err: Exception | None = None
    for backend in backends:
        try:
            raw = client.text(
                query,
                region=region,
                safesearch=safesearch,
                timelimit=timelimit,
                max_results=max_results,
                backend=backend,
            )
            items = [_normalize_item(r) for r in raw if isinstance(r, Mapping)]
            if items:
                return items
        except Exception as exc:  # noqa: BLE001
            last_err = exc
    if last_err is not None and not quiet:
        log_warn(f"web_search failed for {query!r}: {last_err}")
    return []


def web_search_many(
    queries: Sequence[str],
    *,
    max_results: int = 5,
    region: str = "us-en",
    safesearch: str = "moderate",
    timelimit: str | None = None,
    backend: str | None = None,
    timeout: int = 10,
    delay_s: float = 0.2,
    quiet: bool = False,
) -> dict[str, list[dict[str, str]]]:
    cleaned = [q.strip() for q in queries if isinstance(q, str) and q.strip()]
    if not cleaned:
        return {}

    ddgs_cls = _ensure_ddgs()
    client = ddgs_cls(timeout=timeout)
    backends: tuple[str, ...] = (backend,) if backend else _DEFAULT_BACKENDS

    out: dict[str, list[dict[str, str]]] = {}
    for idx, query in enumerate(cleaned):
        if idx > 0 and delay_s > 0:
            time.sleep(delay_s)
        out[query] = _search_with_fallbacks(
            client,
            query,
            max_results=max_results,
            region=region,
            safesearch=safesearch,
            timelimit=timelimit,
            backends=backends,
            quiet=quiet,
        )
    return out


def web_search(
    query: str,
    *,
    max_results: int = 5,
    region: str = "us-en",
    safesearch: str = "moderate",
    timelimit: str | None = None,
    backend: str | None = None,
    timeout: int = 10,
    quiet: bool = False,
) -> list[dict[str, str]]:
    results = web_search_many(
        [query],
        max_results=max_results,
        region=region,
        safesearch=safesearch,
        timelimit=timelimit,
        backend=backend,
        timeout=timeout,
        delay_s=0.0,
        quiet=quiet,
    )
    return results.get(query.strip(), [])


def format_web_search(results: Mapping[str, Sequence[Mapping[str, Any]]]) -> str:
    blocks: list[str] = []
    for query, items in results.items():
        lines = [f"=== {query} ({len(items)} results) ==="]
        if not items:
            lines.append("(no results)")
        for idx, item in enumerate(items, 1):
            title = str(item.get("title", "")).strip() or "(untitled)"
            href = str(item.get("href", "")).strip()
            body = str(item.get("body", "")).strip()
            lines.append(f"{idx}. {title}")
            if href:
                lines.append(f"   {href}")
            if body:
                lines.append(f"   {body}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)
