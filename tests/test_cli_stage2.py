# SPDX-License-Identifier: MIT
"""Offline integration tests for Stage 2 freeze/run/verify commands."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from tradecompass.io import read_json, write_csv_rows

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


def _price(day: str, symbol: str, price: float) -> dict[str, Any]:
    return {
        "date": day,
        "symbol": symbol,
        "open": price,
        "high": price,
        "low": price,
        "close": price,
        "volume": 1000.0,
        "tradable": "true",
        "listed": "true",
        "limit_up": "false",
        "limit_down": "false",
    }


def _fake_tencent(symbol: str, start: str, end: str) -> list[dict[str, Any]]:
    return [
        _price(day, symbol, 10.0) for day in DAYS if start <= day <= end
    ]


def _fake_eastmoney(symbol: str, start: str, end: str) -> list[dict[str, Any]]:
    rows = []
    for day in DAYS:
        if not start <= day <= end:
            continue
        price = 10.002 if day == "2026-01-06" else 10.0
        rows.append(_price(day, symbol, price))
    return rows


def _target(signal_date: str, effective_date: str, symbol: str) -> dict[str, Any]:
    return {
        "schema_version": "0.1",
        "signal_date": signal_date,
        "effective_date": effective_date,
        "account_id": "DEMO",
        "symbol": symbol,
        "target_kind": "shares",
        "target_weight": "",
        "target_shares": 100,
        "lot_size": 100,
        "price_policy": "next_open",
        "cash_policy": "available_only",
        "allow_partial_fill": "true",
        "strategy_version": "SYNTH",
        "strategy_fingerprint": "SYNTH-FP",
    }


def test_freeze_run_verify_and_tamper_detection(tmp_path: Path) -> None:
    bundle = tmp_path / "bundle"
    results = tmp_path / "results"
    targets = tmp_path / "targets.csv"
    write_csv_rows(
        targets,
        [_target("2026-01-05", "2026-01-06", "510300")],
        TARGET_FIELDS,
    )

    summary = freeze_bundle(
        ["510300"],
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
        verify=True,
        tencent_fetcher=_fake_tencent,
        eastmoney_fetcher=_fake_eastmoney,
    )
    assert summary["verification_status"] == "mismatch_recorded"
    assert (bundle / "data_manifest.json").is_file()
    assert (bundle / "prices.csv").is_file()
    assert (bundle / "calendar.csv").is_file()
    quality = read_json(bundle / "data-quality.json")
    assert quality["verification"]["status"] == "mismatch_recorded"
    assert quality["symbols"][0]["overlap_dates"] == 3

    run_code = main([
        "run",
        "--data-manifest", str(bundle / "data_manifest.json"),
        "--targets", str(targets),
        "--out", str(results),
    ])
    assert run_code == 0
    assert (results / "targets.csv").is_file()
    assert (results / "result_manifest.json").is_file()

    verify_code = main([
        "verify",
        "--bundle", str(bundle),
        "--results", str(results),
    ])
    assert verify_code == 0

    with (results / "fills.csv").open("a", encoding="utf-8") as handle:
        handle.write("tamper\n")
    tamper_code = main([
        "verify",
        "--bundle", str(bundle),
        "--results", str(results),
    ])
    assert tamper_code == 1
