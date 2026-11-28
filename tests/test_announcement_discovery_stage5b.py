# SPDX-License-Identifier: MIT
"""Synthetic tests for official announcement index discovery."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tradecompass.announcement_discovery import (
    discover,
    discover_from_file,
    discover_from_html,
    discover_from_url,
    discover_pages,
    download_discovered,
    extract_links,
    run_discovery,
)
from tradecompass.announcement_sources import (
    BUILTIN_TRUSTED_HOSTS,
    SourceVerificationError,
    verify_candidate,
)
from tradecompass.cli import main

BASE_URL = "https://www.sse.com.cn/disclosure/index.html"
INDEX_HTML = """
<html><body>
<script>var hidden = '<a href="/hidden.pdf">510300 hidden</a>';</script>
<a href="/disclosure/510300-2026-01-12.pdf">510300 分红公告 2026-01-12</a>
<a href="https://www.sse.com.cn/disclosure/510300-2026-01-19.pdf">510300 分红公告 2026-01-19</a>
<a href="/disclosure/510300-2026-01-12.pdf">510300 duplicate</a>
<a href="/disclosure/159915-2026-01-12.pdf">159915 其他基金</a>
<a href="https://example.com/510300-2026-01-12.pdf">510300 mirror</a>
<a href="javascript:void(0)">510300 script</a>
</body></html>
"""


def fake_fetcher(payload: bytes, content_type: str = "text/html"):
    def fetch(url, trusted_hosts, *, timeout, max_bytes):
        return payload, content_type

    return fetch


def payload_fetcher(prefix: bytes = b"payload:"):
    def fetch(url, trusted_hosts, *, timeout, max_bytes):
        return prefix + url.encode(), "application/pdf"

    return fetch


def write_pages(tmp_path: Path, pages: dict[int, str]) -> str:
    for page, html in pages.items():
        (tmp_path / f"index-{page}.html").write_text(html, encoding="utf-8")
    return str(tmp_path / "index-{page}.html")


def page_fetcher(pages: dict[str, str]):
    def fetch(url, trusted_hosts, *, timeout, max_bytes):
        for marker, html in pages.items():
            if marker in url:
                return html.encode("utf-8"), "text/html"
        raise OSError("synthetic missing page")

    return fetch


def test_extract_links_resolves_and_deduplicates() -> None:
    links = extract_links(INDEX_HTML, BASE_URL)
    urls = [link["url"] for link in links]
    assert "https://www.sse.com.cn/disclosure/510300-2026-01-12.pdf" in urls
    assert "https://www.sse.com.cn/disclosure/510300-2026-01-19.pdf" in urls
    assert len(urls) == len(set(urls))
    assert not any("hidden.pdf" in url for url in urls)
    assert not any(url.startswith("javascript:") for url in urls)


def test_discover_filters_symbol_and_untrusted_hosts() -> None:
    report = discover_from_html(
        INDEX_HTML,
        index_source_type="local",
        index_label="index.html",
        base_url=BASE_URL,
        symbol="510300",
        trusted_hosts=BUILTIN_TRUSTED_HOSTS,
    )
    assert report["discovered_count"] == 2
    assert report["ignored_count"] == 2
    assert report["truncated"] is False
    assert [item["announcement_date"] for item in report["items"]] == [
        "2026-01-19",
        "2026-01-12",
    ]
    assert all(item["matched_by"] == ["symbol"] for item in report["items"])
    assert all(item["host"] == "www.sse.com.cn" for item in report["items"])


def test_discover_supports_keyword_filter() -> None:
    report = discover_from_html(
        INDEX_HTML,
        index_source_type="local",
        index_label="index.html",
        base_url=BASE_URL,
        symbol="000000",
        keywords=["其他基金"],
        trusted_hosts=BUILTIN_TRUSTED_HOSTS,
    )
    assert report["discovered_count"] == 1
    assert report["items"][0]["source_url"].endswith("159915-2026-01-12.pdf")
    assert report["items"][0]["matched_by"] == ["keyword:其他基金"]


def test_discover_truncates_to_max_items() -> None:
    report = discover_from_html(
        INDEX_HTML,
        index_source_type="local",
        index_label="index.html",
        base_url=BASE_URL,
        symbol="510300",
        trusted_hosts=BUILTIN_TRUSTED_HOSTS,
        max_items=1,
    )
    assert report["discovered_count"] == 1
    assert report["truncated"] is True
    assert report["items"][0]["announcement_date"] == "2026-01-19"


def test_discover_from_file_uses_filename_label(tmp_path: Path) -> None:
    index = tmp_path / "index.html"
    index.write_text(INDEX_HTML, encoding="utf-8")
    report = discover_from_file(
        index,
        base_url=BASE_URL,
        symbol="510300",
        trusted_hosts=BUILTIN_TRUSTED_HOSTS,
    )
    assert report["index_source_type"] == "local"
    assert report["index_label"] == "index.html"
    assert report["discovered_count"] == 2
    assert str(tmp_path) not in json.dumps(report)


def test_discover_from_url_uses_fetcher() -> None:
    report = discover_from_url(
        BASE_URL,
        symbol="510300",
        trusted_hosts=BUILTIN_TRUSTED_HOSTS,
        fetcher=fake_fetcher(INDEX_HTML.encode("utf-8")),
    )
    assert report["index_source_type"] == "url"
    assert report["index_label"] == BASE_URL
    assert report["discovered_count"] == 2


def test_discover_from_url_rejects_non_html_index() -> None:
    with pytest.raises(SourceVerificationError):
        discover_from_url(
            BASE_URL,
            symbol="510300",
            trusted_hosts=BUILTIN_TRUSTED_HOSTS,
            fetcher=fake_fetcher(b"%PDF-1.7", "application/pdf"),
        )


def test_discover_requires_base_url_for_local_index(tmp_path: Path) -> None:
    index = tmp_path / "index.html"
    index.write_text(INDEX_HTML, encoding="utf-8")
    with pytest.raises(ValueError):
        discover(
            str(index),
            base_url=None,
            symbol="510300",
            trusted_hosts=BUILTIN_TRUSTED_HOSTS,
        )


def test_discover_rejects_untrusted_base_url() -> None:
    with pytest.raises(SourceVerificationError):
        discover_from_html(
            INDEX_HTML,
            index_source_type="local",
            index_label="index.html",
            base_url="https://example.com/index.html",
            symbol="510300",
            trusted_hosts=BUILTIN_TRUSTED_HOSTS,
        )


def test_download_discovered_writes_verifiable_files(tmp_path: Path) -> None:
    report = discover_from_html(
        INDEX_HTML,
        index_source_type="local",
        index_label="index.html",
        base_url=BASE_URL,
        symbol="510300",
        trusted_hosts=BUILTIN_TRUSTED_HOSTS,
    )
    out_dir = tmp_path / "sources"
    items = download_discovered(
        report["items"],
        out_dir=out_dir,
        trusted_hosts=BUILTIN_TRUSTED_HOSTS,
        fetcher=payload_fetcher(),
        delay=0,
    )
    assert len(items) == 2
    for item in items:
        assert item["download_status"] == "ok"
        assert len(item["source_sha256"]) == 64
        assert (out_dir / item["source_file"]).is_file()
        verified = verify_candidate(
            item, source_dir=out_dir, trusted_hosts=BUILTIN_TRUSTED_HOSTS
        )
        assert verified["status"] == "verified_offline"


def test_run_discovery_reports_partial_download_failure(tmp_path: Path) -> None:
    index = tmp_path / "index.html"
    index.write_text(INDEX_HTML, encoding="utf-8")

    def flaky_fetcher(url, trusted_hosts, *, timeout, max_bytes):
        if "2026-01-19" in url:
            raise OSError("synthetic download failure")
        return b"payload", "application/pdf"

    report = run_discovery(
        str(index),
        base_url=BASE_URL,
        symbol="510300",
        trusted_hosts=BUILTIN_TRUSTED_HOSTS,
        fetch=True,
        source_dir=tmp_path / "sources",
        fetcher=flaky_fetcher,
        delay=0,
        sleeper=lambda _: None,
    )
    assert report["status"] == "FAIL"
    assert report["download_failures"] == 1
    assert [item["download_status"] for item in report["items"]] == ["failed", "ok"]
    assert "synthetic download failure" in report["items"][0]["download_error"]


def test_run_discovery_without_fetch_marks_not_requested(tmp_path: Path) -> None:
    index = tmp_path / "index.html"
    index.write_text(INDEX_HTML, encoding="utf-8")
    report = run_discovery(
        str(index),
        base_url=BASE_URL,
        symbol="510300",
        trusted_hosts=BUILTIN_TRUSTED_HOSTS,
    )
    assert report["status"] == "PASS"
    assert report["fetch_enabled"] is False
    assert all(item["download_status"] == "not_requested" for item in report["items"])


def test_cli_discover_writes_report(tmp_path: Path) -> None:
    index = tmp_path / "index.html"
    index.write_text(INDEX_HTML, encoding="utf-8")
    out = tmp_path / "discovery.json"
    code = main([
        "discover-announcements",
        "--index",
        str(index),
        "--base-url",
        BASE_URL,
        "--symbol",
        "510300",
        "--out",
        str(out),
    ])
    assert code == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["status"] == "PASS"
    assert report["discovered_count"] == 2
    assert report["fetch_enabled"] is False


def test_cli_discover_requires_base_url_and_source_dir(tmp_path: Path, capsys) -> None:
    index = tmp_path / "index.html"
    index.write_text(INDEX_HTML, encoding="utf-8")
    out = tmp_path / "discovery.json"
    code = main([
        "discover-announcements",
        "--index",
        str(index),
        "--symbol",
        "510300",
        "--out",
        str(out),
    ])
    assert code == 1
    assert "base_url is required" in capsys.readouterr().out

    code = main([
        "discover-announcements",
        "--index",
        str(index),
        "--base-url",
        BASE_URL,
        "--symbol",
        "510300",
        "--fetch",
        "--out",
        str(out),
    ])
    assert code == 1
    assert "--source-dir is required" in capsys.readouterr().out


PAGE_1 = """
<a href="/disclosure/510300-2026-01-12.pdf">510300 分红公告 2026-01-12</a>
<a href="/disclosure/510300-2026-01-10.pdf">510300 分红公告 2026-01-10</a>
"""
PAGE_2 = """
<a href="https://www.sse.com.cn/disclosure/510300-2026-01-12.pdf">510300 duplicate</a>
<a href="/disclosure/510300-2026-01-19.pdf">510300 分红公告 2026-01-19</a>
"""
PAGE_BASE = "https://www.sse.com.cn/disclosure/index-{page}.html"


def test_discover_pages_merges_and_deduplicates(tmp_path: Path) -> None:
    index = write_pages(tmp_path, {1: PAGE_1, 2: PAGE_2})
    report = discover_pages(
        index,
        base_url=PAGE_BASE,
        symbol="510300",
        trusted_hosts=BUILTIN_TRUSTED_HOSTS,
        max_pages=2,
    )
    assert report["pages_requested"] == 2
    assert report["pages_fetched"] == 2
    assert report["page_errors"] == []
    assert report["total_matched"] == 3
    assert report["discovered_count"] == 3
    assert [item["announcement_date"] for item in report["items"]] == [
        "2026-01-19",
        "2026-01-12",
        "2026-01-10",
    ]
    assert report["index_label"] == "index-{page}.html"
    assert report["index_template"] == "index-{page}.html"
    assert str(tmp_path) not in json.dumps(report)


def test_discover_pages_stops_on_missing_page(tmp_path: Path) -> None:
    index = write_pages(tmp_path, {1: PAGE_1})
    report = discover_pages(
        index,
        base_url=PAGE_BASE,
        symbol="510300",
        trusted_hosts=BUILTIN_TRUSTED_HOSTS,
        max_pages=3,
    )
    assert report["pages_fetched"] == 1
    assert len(report["page_errors"]) == 1
    assert report["page_errors"][0]["page"] == 2
    assert "cannot read local index page: index-2.html" in report["page_errors"][0]["error"]
    assert report["total_matched"] == 2
    assert str(tmp_path) not in json.dumps(report)


def test_discover_pages_requires_page_placeholder(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match=r"\{page\}"):
        discover_pages(
            str(tmp_path / "index.html"),
            base_url=PAGE_BASE,
            symbol="510300",
            trusted_hosts=BUILTIN_TRUSTED_HOSTS,
            max_pages=2,
        )


def test_discover_pages_url_template_with_fetcher() -> None:
    report = discover_pages(
        "https://www.sse.com.cn/disclosure/index-{page}.html",
        base_url=None,
        symbol="510300",
        trusted_hosts=BUILTIN_TRUSTED_HOSTS,
        max_pages=2,
        fetcher=page_fetcher({"index-1": PAGE_1, "index-2": PAGE_2}),
    )
    assert report["index_source_type"] == "url"
    assert report["pages_fetched"] == 2
    assert report["total_matched"] == 3
    assert report["base_url"] == "https://www.sse.com.cn/disclosure/index-1.html"
    assert report["base_host"] == "www.sse.com.cn"


def test_discover_pages_truncates_across_pages(tmp_path: Path) -> None:
    index = write_pages(tmp_path, {1: PAGE_1, 2: PAGE_2})
    report = discover_pages(
        index,
        base_url=PAGE_BASE,
        symbol="510300",
        trusted_hosts=BUILTIN_TRUSTED_HOSTS,
        max_pages=2,
        max_items=2,
    )
    assert report["total_matched"] == 3
    assert report["discovered_count"] == 2
    assert report["truncated"] is True


def test_discover_pages_prefers_dated_duplicate(tmp_path: Path) -> None:
    index = write_pages(
        tmp_path,
        {
            1: '<a href="/disclosure/510300.pdf">510300 公告</a>',
            2: (
                '<a href="https://www.sse.com.cn/disclosure/510300.pdf">'
                "510300 公告 2026-01-12</a>"
            ),
        },
    )
    report = discover_pages(
        index,
        base_url=PAGE_BASE,
        symbol="510300",
        trusted_hosts=BUILTIN_TRUSTED_HOSTS,
        max_pages=2,
    )
    assert report["total_matched"] == 1
    assert report["items"][0]["announcement_date"] == "2026-01-12"


def test_run_discovery_status_fails_on_page_error(tmp_path: Path) -> None:
    index = write_pages(tmp_path, {1: PAGE_1})
    report = run_discovery(
        index,
        base_url=PAGE_BASE,
        symbol="510300",
        trusted_hosts=BUILTIN_TRUSTED_HOSTS,
        max_pages=2,
    )
    assert report["status"] == "FAIL"
    assert len(report["page_errors"]) == 1
    assert report["discovered_count"] == 2


def test_cli_discover_pages(tmp_path: Path) -> None:
    index = write_pages(tmp_path, {1: PAGE_1, 2: PAGE_2})
    out = tmp_path / "discovery.json"
    code = main([
        "discover-announcements",
        "--index",
        index,
        "--base-url",
        PAGE_BASE,
        "--symbol",
        "510300",
        "--max-pages",
        "2",
        "--out",
        str(out),
    ])
    assert code == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["status"] == "PASS"
    assert report["pages_fetched"] == 2
    assert report["discovered_count"] == 3
