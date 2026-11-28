# SPDX-License-Identifier: MIT
"""Discover official announcement links from an index page or local snapshot."""

from __future__ import annotations

import hashlib
import re
import time
from collections.abc import Callable, Sequence
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit, urlunsplit

from .announcement_sources import (
    DEFAULT_MAX_BYTES,
    DEFAULT_TIMEOUT,
    Fetcher,
    SourceVerificationError,
    fetch_source_bytes,
    validate_source_url,
)
from .io import write_json

SCHEMA_VERSION = "0.1"
DEFAULT_MAX_ITEMS = 50
DEFAULT_DELAY = 1.0
INDEX_CONTENT_TYPES = {"", "text/html", "text/plain"}
DATE_PATTERN = re.compile(r"(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})")


class _LinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[dict[str, str]] = []
        self.skip_depth = 0
        self.href: str | None = None
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        name = tag.lower()
        if name in {"script", "style"}:
            self.skip_depth += 1
        elif name == "a" and self.skip_depth == 0:
            self.href = dict(attrs).get("href")
            self.parts = []

    def handle_endtag(self, tag: str) -> None:
        name = tag.lower()
        if name in {"script", "style"} and self.skip_depth > 0:
            self.skip_depth -= 1
        elif name == "a" and self.href is not None and self.skip_depth == 0:
            title = " ".join("".join(self.parts).split())
            self.links.append({"href": self.href, "title": title})
            self.href = None
            self.parts = []

    def handle_data(self, data: str) -> None:
        if self.href is not None and self.skip_depth == 0:
            self.parts.append(data)


def _clean_url(url: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, ""))


def extract_links(html: str, base_url: str) -> list[dict[str, str]]:
    parser = _LinkParser()
    parser.feed(html)
    links: list[dict[str, str]] = []
    seen: set[str] = set()
    for link in parser.links:
        href = link["href"].strip()
        if not href or href.lower().startswith(("javascript:", "mailto:", "tel:", "#")):
            continue
        url = _clean_url(urljoin(base_url, href))
        if url in seen:
            continue
        seen.add(url)
        links.append({"url": url, "title": link["title"]})
    return links


def _date_from_title(text: str) -> str:
    match = DATE_PATTERN.search(text)
    if not match:
        return ""
    return f"{int(match.group(1)):04d}-{int(match.group(2)):02d}-{int(match.group(3)):02d}"


def _match_reasons(
    item: dict[str, str],
    symbol: str,
    keywords: Sequence[str],
) -> list[str]:
    text = f"{item['title']} {item['url']}".lower()
    reasons: list[str] = []
    if symbol.lower() in text:
        reasons.append("symbol")
    for keyword in keywords:
        value = keyword.strip().lower()
        if value and value in text:
            reasons.append(f"keyword:{keyword.strip()}")
    return reasons


def _discover_items(
    html: str,
    *,
    base_url: str,
    symbol: str,
    keywords: Sequence[str],
    trusted_hosts: Sequence[str],
) -> tuple[list[dict[str, Any]], int, str]:
    base_host = validate_source_url(base_url, trusted_hosts)
    items: list[dict[str, Any]] = []
    ignored = 0
    for link in extract_links(html, base_url):
        try:
            host = validate_source_url(link["url"], trusted_hosts)
        except SourceVerificationError:
            ignored += 1
            continue
        reasons = _match_reasons(link, symbol, keywords)
        if not reasons:
            ignored += 1
            continue
        items.append({
            "title": link["title"],
            "source_url": link["url"],
            "host": host,
            "announcement_date": _date_from_title(link["title"]),
            "matched_by": reasons,
        })
    items.sort(
        key=lambda item: (
            item["announcement_date"],
            item["title"],
            item["source_url"],
        ),
        reverse=True,
    )
    return items, ignored, base_host


def discover_from_html(
    html: str,
    *,
    index_source_type: str,
    index_label: str,
    base_url: str,
    symbol: str,
    keywords: Sequence[str] = (),
    trusted_hosts: Sequence[str],
    max_items: int = DEFAULT_MAX_ITEMS,
) -> dict[str, Any]:
    if index_source_type not in {"local", "url"}:
        raise ValueError("index_source_type must be 'local' or 'url'")
    if not index_label:
        raise ValueError("index_label must not be empty")
    if max_items < 1:
        raise ValueError("max_items must be positive")
    items, ignored, base_host = _discover_items(
        html,
        base_url=base_url,
        symbol=symbol,
        keywords=keywords,
        trusted_hosts=trusted_hosts,
    )
    total_matched = len(items)
    truncated = total_matched > max_items
    items = items[:max_items]
    return {
        "schema_version": SCHEMA_VERSION,
        "index_source_type": index_source_type,
        "index_label": index_label,
        "index_template": "",
        "base_url": base_url,
        "base_host": base_host,
        "symbol": symbol,
        "keywords": [keyword.strip() for keyword in keywords if keyword.strip()],
        "discovered_count": len(items),
        "total_matched": total_matched,
        "truncated": truncated,
        "ignored_count": ignored,
        "pages_requested": 1,
        "pages_fetched": 1,
        "page_start": 1,
        "page_summaries": [],
        "page_errors": [],
        "items": items,
    }


def discover_from_file(
    path: str | Path,
    *,
    base_url: str,
    symbol: str,
    keywords: Sequence[str] = (),
    trusted_hosts: Sequence[str],
    max_items: int = DEFAULT_MAX_ITEMS,
) -> dict[str, Any]:
    return discover_pages(
        str(path),
        base_url=base_url,
        symbol=symbol,
        keywords=keywords,
        trusted_hosts=trusted_hosts,
        max_items=max_items,
        max_pages=1,
        page_start=1,
        raise_on_error=True,
    )


def discover_from_url(
    url: str,
    *,
    symbol: str,
    keywords: Sequence[str] = (),
    trusted_hosts: Sequence[str],
    max_items: int = DEFAULT_MAX_ITEMS,
    fetcher: Fetcher | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> dict[str, Any]:
    return discover_pages(
        url,
        base_url=url,
        symbol=symbol,
        keywords=keywords,
        trusted_hosts=trusted_hosts,
        max_items=max_items,
        max_pages=1,
        page_start=1,
        raise_on_error=True,
        fetcher=fetcher,
        timeout=timeout,
        max_bytes=max_bytes,
    )


def _report_host(url: str, trusted_hosts: Sequence[str]) -> str:
    try:
        return validate_source_url(url, trusted_hosts)
    except SourceVerificationError:
        return ""


def discover_pages(
    index: str,
    *,
    base_url: str | None,
    symbol: str,
    keywords: Sequence[str] = (),
    trusted_hosts: Sequence[str],
    max_items: int = DEFAULT_MAX_ITEMS,
    max_pages: int = 1,
    page_start: int = 1,
    raise_on_error: bool = False,
    fetcher: Fetcher | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> dict[str, Any]:
    if max_items < 1:
        raise ValueError("max_items must be positive")
    if max_pages < 1:
        raise ValueError("max_pages must be positive")
    if page_start < 1:
        raise ValueError("page_start must be positive")
    is_url = urlsplit(index).scheme in {"http", "https"}
    has_page = "{page}" in index
    if max_pages > 1 and not has_page:
        raise ValueError("index must contain '{page}' when max_pages > 1")
    if not is_url and not base_url:
        raise ValueError("base_url is required when the index is a local file")

    merged: dict[str, dict[str, Any]] = {}
    summaries: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    pages_fetched = 0
    ignored_total = 0
    for offset in range(max_pages):
        page = page_start + offset
        page_ref = index.replace("{page}", str(page)) if has_page else index
        page_base = base_url
        if page_base and "{page}" in page_base:
            page_base = page_base.replace("{page}", str(page))
        try:
            if is_url:
                payload, content_type = (fetcher or fetch_source_bytes)(
                    page_ref,
                    trusted_hosts,
                    timeout=timeout,
                    max_bytes=max_bytes,
                )
                if content_type not in INDEX_CONTENT_TYPES:
                    raise SourceVerificationError(
                        f"index content type is not HTML or text: {content_type}"
                    )
                html = payload.decode("utf-8", errors="ignore")
                effective_base = page_base or page_ref
            else:
                html = Path(page_ref).read_text(encoding="utf-8", errors="ignore")
                effective_base = page_base
            items, ignored, _ = _discover_items(
                html,
                base_url=effective_base,
                symbol=symbol,
                keywords=keywords,
                trusted_hosts=trusted_hosts,
            )
        except Exception as exc:  # noqa: BLE001
            if raise_on_error:
                raise
            if is_url:
                message = str(exc)
            else:
                message = f"cannot read local index page: {Path(page_ref).name}"
            errors.append({"page": page, "error": message})
            break
        pages_fetched += 1
        ignored_total += ignored
        summaries.append({
            "page": page,
            "discovered_count": len(items),
            "ignored_count": ignored,
        })
        for item in items:
            existing = merged.get(item["source_url"])
            if existing is None or (
                not existing["announcement_date"] and item["announcement_date"]
            ):
                merged[item["source_url"]] = item

    all_items = list(merged.values())
    all_items.sort(
        key=lambda item: (
            item["announcement_date"],
            item["title"],
            item["source_url"],
        ),
        reverse=True,
    )
    total_matched = len(all_items)
    truncated = total_matched > max_items
    items = all_items[:max_items]
    report_base = base_url or (
        index.replace("{page}", str(page_start)) if is_url else ""
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "index_source_type": "url" if is_url else "local",
        "index_label": index if is_url else Path(index).name,
        "index_template": (index if is_url else Path(index).name) if has_page else "",
        "base_url": report_base,
        "base_host": _report_host(report_base, trusted_hosts) if report_base else "",
        "symbol": symbol,
        "keywords": [keyword.strip() for keyword in keywords if keyword.strip()],
        "discovered_count": len(items),
        "total_matched": total_matched,
        "truncated": truncated,
        "ignored_count": ignored_total,
        "pages_requested": max_pages,
        "pages_fetched": pages_fetched,
        "page_start": page_start,
        "page_summaries": summaries,
        "page_errors": errors,
        "items": items,
    }


def discover(
    index: str,
    *,
    base_url: str | None,
    symbol: str,
    keywords: Sequence[str] = (),
    trusted_hosts: Sequence[str],
    max_items: int = DEFAULT_MAX_ITEMS,
    max_pages: int = 1,
    page_start: int = 1,
    fetcher: Fetcher | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> dict[str, Any]:
    return discover_pages(
        index,
        base_url=base_url,
        symbol=symbol,
        keywords=keywords,
        trusted_hosts=trusted_hosts,
        max_items=max_items,
        max_pages=max_pages,
        page_start=page_start,
        fetcher=fetcher,
        timeout=timeout,
        max_bytes=max_bytes,
    )


def _safe_filename(url: str, digest: str) -> str:
    name = Path(urlsplit(url).path).name
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")
    if not name:
        name = "announcement"
    if len(name) > 80:
        name = name[:80]
    return f"{digest[:12]}-{name}"


def download_discovered(
    items: Sequence[dict[str, Any]],
    *,
    out_dir: str | Path,
    trusted_hosts: Sequence[str],
    fetcher: Fetcher | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    max_bytes: int = DEFAULT_MAX_BYTES,
    delay: float = DEFAULT_DELAY,
    sleeper: Callable[[float], None] = time.sleep,
) -> list[dict[str, Any]]:
    target = Path(out_dir)
    target.mkdir(parents=True, exist_ok=True)
    downloaded: list[dict[str, Any]] = []
    for index, item in enumerate(items):
        if index and delay > 0:
            sleeper(delay)
        try:
            payload, content_type = (fetcher or fetch_source_bytes)(
                str(item["source_url"]),
                trusted_hosts,
                timeout=timeout,
                max_bytes=max_bytes,
            )
            digest = hashlib.sha256(payload).hexdigest()
            name = _safe_filename(str(item["source_url"]), digest)
            (target / name).write_bytes(payload)
            downloaded.append({
                **item,
                "source_file": name,
                "source_sha256": digest,
                "bytes": len(payload),
                "content_type": content_type,
                "download_status": "ok",
                "download_error": "",
            })
        except Exception as exc:  # noqa: BLE001
            downloaded.append({
                **item,
                "source_file": "",
                "source_sha256": "",
                "bytes": None,
                "content_type": "",
                "download_status": "failed",
                "download_error": str(exc),
            })
    return downloaded


def run_discovery(
    index: str,
    *,
    base_url: str | None,
    symbol: str,
    keywords: Sequence[str] = (),
    trusted_hosts: Sequence[str],
    max_items: int = DEFAULT_MAX_ITEMS,
    max_pages: int = 1,
    page_start: int = 1,
    fetch: bool = False,
    source_dir: str | Path | None = None,
    fetcher: Fetcher | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    max_bytes: int = DEFAULT_MAX_BYTES,
    delay: float = DEFAULT_DELAY,
    sleeper: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    report = discover(
        index,
        base_url=base_url,
        symbol=symbol,
        keywords=keywords,
        trusted_hosts=trusted_hosts,
        max_items=max_items,
        max_pages=max_pages,
        page_start=page_start,
        fetcher=fetcher,
        timeout=timeout,
        max_bytes=max_bytes,
    )
    report["fetch_enabled"] = fetch
    report["download_failures"] = 0
    if fetch:
        if source_dir is None:
            raise ValueError("source_dir is required when fetch is enabled")
        report["items"] = download_discovered(
            report["items"],
            out_dir=source_dir,
            trusted_hosts=trusted_hosts,
            fetcher=fetcher,
            timeout=timeout,
            max_bytes=max_bytes,
            delay=delay,
            sleeper=sleeper,
        )
        report["download_failures"] = sum(
            1 for item in report["items"] if item["download_status"] == "failed"
        )
    else:
        for item in report["items"]:
            item.update({
                "source_file": "",
                "source_sha256": "",
                "bytes": None,
                "content_type": "",
                "download_status": "not_requested",
                "download_error": "",
            })
    report["status"] = (
        "PASS"
        if not report["page_errors"] and report["download_failures"] == 0
        else "FAIL"
    )
    return report


def write_discovery_report(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)
