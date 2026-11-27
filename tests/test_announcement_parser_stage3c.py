# SPDX-License-Identifier: MIT
"""Synthetic tests for local fund-announcement text structuring."""

from __future__ import annotations

from pathlib import Path

from tradecompass.io import read_json

from tradecompass import announcement_parser as ap
from tradecompass.cli import main

DIVIDEND_HTML = """
<html><body>
<p>基金主代码 510300</p>
<p>公告送出日期：2026年1月12日</p>
<p>本次分红方案（单位：元/10份基金份额） 1.2300</p>
<p>权益登记日 2026年1月16日</p>
<p>除息日 2026年1月19日</p>
<p>现金红利发放日 2026年1月27日</p>
</body></html>
"""
IN_LIFE_HTML = """
<html><body>
<p>基金代码：515580</p>
<p>公告日期：2021年10月20日</p>
<p>份额拆分日：2021年10月29日</p>
<p>按1:2的拆分比例进行拆分，采用截位法保留整数位。</p>
</body></html>
"""


def test_cash_dividend_html_candidate_is_complete(tmp_path: Path) -> None:
    path = tmp_path / "dividend.html"
    path.write_text(DIVIDEND_HTML, encoding="utf-8")
    candidate = ap.parse_announcement_file(
        path,
        source_name="synthetic fixture",
        source_url="https://example.invalid/dividend",
    )
    assert candidate["source_type"] == "html"
    assert candidate["symbol"] == "510300"
    assert candidate["event_type"] == "cash_dividend"
    assert candidate["status"] == "complete"
    assert candidate["announcement_date"] == "2026-01-12"
    assert candidate["record_date"] == "2026-01-16"
    assert candidate["ex_date"] == "2026-01-19"
    assert candidate["cash_payment_date"] == "2026-01-27"
    assert candidate["cash_per_share"] == "0.123"
    assert "元/10份" in candidate["parser_notes"]


def test_in_life_conversion_candidate_marks_unconfirmed_fields(tmp_path: Path) -> None:
    path = tmp_path / "split.html"
    path.write_text(IN_LIFE_HTML, encoding="utf-8")
    candidate = ap.parse_announcement_file(
        path,
        source_name="synthetic fixture",
        source_url="https://example.invalid/split",
    )
    assert candidate["event_type"] == "in_life_conversion"
    assert candidate["effective_date"] == "2021-10-29"
    assert candidate["ratio_new_per_old"] == "2.0"
    assert candidate["rounding_mode"] == "truncate"
    assert candidate["status"] == "incomplete"
    assert "cash_in_lieu" in candidate["missing_fields"]
    assert "需人工确认" in candidate["parser_notes"]


def test_parse_announcements_cli_writes_candidate_outputs(tmp_path: Path) -> None:
    path = tmp_path / "dividend.html"
    path.write_text(DIVIDEND_HTML, encoding="utf-8")
    out = tmp_path / "candidates"
    code = main([
        "parse-announcements",
        "--input", str(path),
        "--out", str(out),
        "--source-name", "synthetic fixture",
        "--source-url", "https://example.invalid/dividend",
    ])
    assert code == 0
    assert (out / "announcement-candidates.csv").is_file()
    payload = read_json(out / "announcement-candidates.json")
    assert payload["candidate_count"] == 1
    assert payload["candidates"][0]["status"] == "complete"
    assert payload["candidates"][0]["source_sha256"]


def test_unsupported_text_is_not_guessed(tmp_path: Path) -> None:
    path = tmp_path / "notice.txt"
    path.write_text(
        "This is a generic notice without structured fund action fields.",
        encoding="utf-8",
    )
    candidate = ap.parse_announcement_file(
        path,
        source_name="synthetic fixture",
        source_url="https://example.invalid/notice",
        symbol_override="510300",
    )
    assert candidate["event_type"] == "unsupported"
    assert candidate["status"] == "unsupported"
    assert candidate["confidence"] == 0.0
