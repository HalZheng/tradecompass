# SPDX-License-Identifier: MIT
"""Synthetic tests for Stage 3b in-life share conversion handling."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from tradecompass.io import read_json, write_csv_rows, write_json

from tradecompass import corporate_actions as ca
from tradecompass.cli import main
from tradecompass.data import freeze_bundle

DAYS = ["2026-01-05", "2026-01-06", "2026-01-07"]
TARGET_FIELDS = [
    "schema_version",
    "signal_date",
    "effective_date",
    "account_id",
    "symbol",
    "target_kind",
    "target_weight",
    "target_shares",
    "lot_size",
    "price_policy",
    "cash_policy",
    "allow_partial_fill",
    "strategy_version",
    "strategy_fingerprint",
]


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
    close_by_day = {
        "2026-01-05": 10.0,
        "2026-01-06": 5.0,
        "2026-01-07": 5.0,
    }
    return [
        _price(symbol, day, close_by_day[day])
        for day in DAYS
        if start <= day <= end
    ]


def _fake_verification(symbol: str, start: str, end: str) -> list[dict[str, Any]]:
    return _fake_primary(symbol, start, end)


def _fake_qfq(symbol: str, start: str, end: str) -> list[dict[str, Any]]:
    return [_price(symbol, day, 10.0) for day in DAYS if start <= day <= end]


def _conversion_action() -> dict[str, Any]:
    row: dict[str, Any] = {field: "" for field in ca.CORPORATE_ACTION_FIELDS}
    row.update({
        "symbol": "510300",
        "event_type": "in_life_conversion",
        "announcement_date": "2026-01-05",
        "source_name": "synthetic fixture",
        "source_url": "https://example.invalid/in-life-conversion",
        "effective_date": "2026-01-06",
        "ratio_new_per_old": "2.0",
        "rounding_mode": "truncate",
        "cash_in_lieu": "10.0",
        "post_conversion_close": "5.0",
        "notes": "synthetic 1:2 split",
    })
    return row


def test_in_life_conversion_adjusts_positions_and_verifies(tmp_path: Path) -> None:
    actions = tmp_path / "corporate_actions.csv"
    write_csv_rows(actions, [_conversion_action()], ca.CORPORATE_ACTION_FIELDS)
    targets = tmp_path / "targets.csv"
    write_csv_rows(targets, [], TARGET_FIELDS)
    bundle = tmp_path / "bundle"
    summary = freeze_bundle(
        ["510300"],
        "2026-01-05",
        "2026-01-07",
        bundle,
        initial_cash=100.0,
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
    assert summary["in_life_conversion_count"] == 1
    manifest_path = bundle / "data_manifest.json"
    payload = read_json(manifest_path)
    payload["initial_positions"] = {"510300": 100}
    write_json(manifest_path, payload)
    manifest = read_json(manifest_path)
    assert manifest["share_conversions_file"] == "share_conversions.csv"
    checks = read_json(bundle / "corporate-action-checks.json")
    assert checks["summary"]["in_life_conversion_count"] == 1
    assert checks["checks"][0]["status"] == "ok"
    assert "in_life_conversion" in (
        bundle / "corporate_actions.csv"
    ).read_text(encoding="utf-8")

    results = tmp_path / "results"
    run_code = main([
        "run",
        "--data-manifest", str(bundle / "data_manifest.json"),
        "--targets", str(targets),
        "--out", str(results),
    ])
    assert run_code == 0
    adjustment_text = (results / "position-adjustments.csv").read_text(encoding="utf-8")
    assert "shares_before" in adjustment_text
    assert "100" in adjustment_text
    assert "200" in adjustment_text
    assert "10.0" in adjustment_text
    result_manifest = read_json(results / "result_manifest.json")
    output_paths = [item["path"] for item in result_manifest["outputs"]["files"]]
    assert "position-adjustments.csv" in output_paths

    verify_code = main([
        "verify",
        "--bundle", str(bundle),
        "--results", str(results),
    ])
    assert verify_code == 0

    with (results / "position-adjustments.csv").open("a", encoding="utf-8") as handle:
        handle.write("tamper\n")
    tamper_code = main([
        "verify",
        "--bundle", str(bundle),
        "--results", str(results),
    ])
    assert tamper_code == 1
