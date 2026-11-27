# SPDX-License-Identifier: MIT
"""Synthetic tests for Stage 3 corporate-action announcement checks."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from tradecompass.io import read_json, write_csv_rows

from tradecompass import corporate_actions as ca
from tradecompass.data import freeze_bundle

DAYS = ["2026-01-05", "2026-01-06", "2026-01-07"]
ACTION_FIELDS = ca.CORPORATE_ACTION_FIELDS


def _price(symbol: str, day: str, close: float) -> dict[str, Any]:
    return {
        "date": day,
        "symbol": symbol,
        "open": close,
        "high": close,
        "low": close,
        "close": close,
        "volume": 1000.0,
        "tradable": "true",
        "listed": "true",
        "limit_up": "false",
        "limit_down": "false",
    }


def _fake_primary(symbol: str, start: str, end: str) -> list[dict[str, Any]]:
    rows = []
    for day in DAYS:
        if not start <= day <= end:
            continue
        close = 2.0 if symbol == "518880" else 9.9 if day == "2026-01-06" else 10.0
        rows.append(_price(symbol, day, close))
    return rows


def _fake_verification(symbol: str, start: str, end: str) -> list[dict[str, Any]]:
    return _fake_primary(symbol, start, end)


def _fake_qfq(symbol: str, start: str, end: str) -> list[dict[str, Any]]:
    return [_price(symbol, day, 10.0) for day in DAYS if start <= day <= end]


def _action(event_type: str, symbol: str, **overrides: Any) -> dict[str, Any]:
    row: dict[str, Any] = {field: "" for field in ACTION_FIELDS}
    row.update({
        "symbol": symbol,
        "event_type": event_type,
        "announcement_date": "2026-01-05",
        "source_name": "synthetic fixture",
        "source_url": "https://example.invalid/announcement",
        "notes": "synthetic event for tests",
    })
    if event_type == "cash_dividend":
        row.update({
            "record_date": "2026-01-05",
            "ex_date": "2026-01-06",
            "cash_payment_date": "2026-01-07",
            "cash_per_share": "0.1",
        })
    else:
        row.update({
            "conversion_date": "2026-01-05",
            "registration_date": "2026-01-05",
            "listing_date": "2026-01-05",
            "ratio_new_per_old": "0.5",
            "nav_before": "1.0",
            "nav_after": "2.0",
        })
    row.update(overrides)
    return row


def test_freeze_bundle_builds_corporate_action_outputs(tmp_path: Path) -> None:
    actions = tmp_path / "corporate_actions.csv"
    write_csv_rows(
        actions,
        [
            _action("cash_dividend", "510300"),
            _action("share_conversion", "518880"),
        ],
        ACTION_FIELDS,
    )
    bundle = tmp_path / "bundle"
    summary = freeze_bundle(
        ["510300", "518880"],
        "2026-01-05",
        "2026-01-07",
        bundle,
        initial_cash=10000.0,
        account_id="DEMO",
        lot_size=100,
        commission_rate=0.0,
        min_commission=5.0,
        slippage=0.0,
        cash_yield=0.0,
        corporate_actions_file=actions,
        tencent_fetcher=_fake_primary,
        eastmoney_fetcher=_fake_verification,
        qfq_fetcher=_fake_qfq,
    )
    assert summary["corporate_action_status"] == "ok"
    assert summary["corporate_action_event_count"] == 2
    assert (bundle / "corporate_actions.csv").is_file()
    assert (bundle / "corporate-action-checks.csv").is_file()
    assert (bundle / "corporate-action-checks.json").is_file()
    checks = read_json(bundle / "corporate-action-checks.json")
    assert checks["summary"]["status"] == "ok"
    assert [item["status"] for item in checks["checks"]] == ["ok", "ok"]
    quality = read_json(bundle / "data-quality.json")
    assert quality["dividend_source"] == "corporate_actions"
    manifest = read_json(bundle / "data_manifest.json")
    assert manifest["corporate_action_status"] == "ok"
    assert manifest["dividend_source"] == "corporate_actions"
    dividends = (bundle / "dividends.csv").read_text(encoding="utf-8")
    assert "cash_per_share" in dividends
    assert "0.1" in dividends


def test_dividend_mismatch_and_conversion_formula_are_detected(tmp_path: Path) -> None:
    raw_rows = [
        _price("510300", "2026-01-05", 10.0),
        _price("510300", "2026-01-06", 9.9),
    ]
    qfq_rows = [
        _price("510300", "2026-01-05", 10.0),
        _price("510300", "2026-01-06", 10.0),
    ]
    actions = [
        _action("cash_dividend", "510300", cash_per_share="0.2"),
        _action("share_conversion", "518880", nav_after="2.5"),
    ]
    checks, summary = ca.verify_corporate_actions(
        actions,
        raw_rows,
        {"510300": qfq_rows},
    )
    assert summary["status_counts"]["mismatch"] == 2
    assert checks[0]["status"] == "mismatch"
    assert checks[1]["status"] == "mismatch"
    assert checks[0]["qfq_vs_cash_diff"] != 0
    assert checks[1]["nav_diff"] != 0
