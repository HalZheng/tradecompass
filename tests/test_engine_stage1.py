# SPDX-License-Identifier: MIT
"""Hand-calculated regressions for the Stage 1 shared-cash engine."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from tradecompass.engine import PortfolioEngine
from tradecompass.io import write_csv_rows, write_json

PRICE_FIELDS = [
    "date",
    "symbol",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "tradable",
    "listed",
    "limit_up",
    "limit_down",
]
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
DIVIDEND_FIELDS = [
    "symbol",
    "record_date",
    "ex_date",
    "cash_payment_date",
    "cash_per_share",
]
CALENDAR_FIELDS = ["date"]


def price_row(
    day: str,
    symbol: str,
    price: float,
    *,
    volume: float = 1000.0,
    tradable: bool = True,
    listed: bool = True,
    limit_up: bool = False,
    limit_down: bool = False,
) -> dict[str, Any]:
    return {
        "date": day,
        "symbol": symbol,
        "open": price,
        "high": price * 1.01,
        "low": price * 0.99,
        "close": price,
        "volume": volume,
        "tradable": str(tradable).lower(),
        "listed": str(listed).lower(),
        "limit_up": str(limit_up).lower(),
        "limit_down": str(limit_down).lower(),
    }


def target_row(
    signal_date: str,
    effective_date: str,
    symbol: str,
    shares: int,
) -> dict[str, Any]:
    return {
        "schema_version": "0.1",
        "signal_date": signal_date,
        "effective_date": effective_date,
        "account_id": "DEMO",
        "symbol": symbol,
        "target_kind": "shares",
        "target_weight": "",
        "target_shares": shares,
        "lot_size": 100,
        "price_policy": "next_open",
        "cash_policy": "available_only",
        "allow_partial_fill": "true",
        "strategy_version": "SYNTH",
        "strategy_fingerprint": "SYNTH-FP",
    }


def write_bundle(
    tmp_path: Path,
    prices: list[dict[str, Any]],
    targets: list[dict[str, Any]],
    *,
    manifest: dict[str, Any] | None = None,
    dividends: list[dict[str, Any]] | None = None,
    calendar: list[str] | None = None,
) -> tuple[Path, Path]:
    root = tmp_path / "bundle"
    root.mkdir()
    write_csv_rows(root / "prices.csv", prices, PRICE_FIELDS)
    write_csv_rows(root / "targets.csv", targets, TARGET_FIELDS)
    write_csv_rows(root / "dividends.csv", dividends or [], DIVIDEND_FIELDS)
    if calendar is not None:
        write_csv_rows(
            root / "calendar.csv",
            [{"date": day} for day in calendar],
            CALENDAR_FIELDS,
        )
    payload: dict[str, Any] = {
        "schema_version": "0.1",
        "price_file": "prices.csv",
        "dividend_file": "dividends.csv",
        "initial_cash": 10000.0,
        "initial_positions": {},
        "lot_size": 100,
        "account_id": "DEMO",
        "costs": {
            "commission_rate": 0.0,
            "min_commission": 5.0,
            "slippage": 0.0,
            "cash_yield": 0.0,
        },
    }
    if calendar is not None:
        payload["calendar_file"] = "calendar.csv"
    payload.update(manifest or {})
    manifest_path = root / "data_manifest.json"
    write_json(manifest_path, payload)
    return manifest_path, root / "targets.csv"


def test_single_etf_buy_hold_matches_hand_calculation(tmp_path: Path) -> None:
    prices = [
        price_row("2026-01-05", "510300", 10.0),
        price_row("2026-01-06", "510300", 10.0),
        price_row("2026-01-07", "510300", 12.0),
    ]
    targets = [target_row("2026-01-05", "2026-01-06", "510300", 500)]
    manifest_path, targets_path = write_bundle(tmp_path, prices, targets)
    result = PortfolioEngine(manifest_path, targets_path).run()

    assert len(result.fills) == 1
    fill = result.fills[0]
    assert fill.fill_date == "2026-01-06"
    assert fill.side == "buy"
    assert fill.filled_quantity == 500
    assert fill.price_raw == 10.0
    assert fill.fee == 5.0
    assert fill.cash_after == 4995.0
    assert result.account_state.positions == {"510300": 500}
    assert result.account_state.cash_available == 4995.0
    assert result.equity[-1].equity == 10995.0


def test_double_etf_shared_cash_rebalance_matches_hand_calculation(tmp_path: Path) -> None:
    prices = [
        price_row("2026-01-05", "510300", 10.0),
        price_row("2026-01-05", "518880", 20.0),
        price_row("2026-01-06", "510300", 10.0),
        price_row("2026-01-06", "518880", 20.0),
        price_row("2026-01-07", "510300", 10.0),
        price_row("2026-01-07", "518880", 20.0),
    ]
    targets = [
        target_row("2026-01-06", "2026-01-07", "510300", 400),
        target_row("2026-01-06", "2026-01-07", "518880", 200),
    ]
    manifest = {
        "initial_cash": 20.0,
        "initial_positions": {"510300": 600, "518880": 100},
    }
    manifest_path, targets_path = write_bundle(
        tmp_path, prices, targets, manifest=manifest
    )
    result = PortfolioEngine(manifest_path, targets_path).run()

    assert [fill.side for fill in result.fills] == ["sell", "buy"]
    assert [fill.filled_quantity for fill in result.fills] == [200, 100]
    assert [fill.cash_after for fill in result.fills] == [2015.0, 10.0]
    assert result.account_state.positions == {"510300": 400, "518880": 200}
    assert result.account_state.cash_available == 10.0
    assert result.equity[-1].equity == 8010.0


def test_next_day_gap_rejects_unaffordable_buy(tmp_path: Path) -> None:
    prices = [
        price_row("2026-01-05", "510300", 10.0),
        price_row("2026-01-05", "518880", 20.0),
        price_row("2026-01-06", "510300", 10.0),
        price_row("2026-01-06", "518880", 20.0),
        price_row("2026-01-07", "510300", 10.0),
        price_row("2026-01-07", "518880", 25.0),
    ]
    targets = [
        target_row("2026-01-06", "2026-01-07", "510300", 400),
        target_row("2026-01-06", "2026-01-07", "518880", 200),
    ]
    manifest = {
        "initial_cash": 20.0,
        "initial_positions": {"510300": 600, "518880": 100},
    }
    manifest_path, targets_path = write_bundle(
        tmp_path, prices, targets, manifest=manifest
    )
    result = PortfolioEngine(manifest_path, targets_path).run()

    assert [fill.status for fill in result.fills] == ["filled", "rejected"]
    assert result.fills[1].reject_reason == "margin"
    assert result.fills[1].cash_after == 2015.0
    assert result.account_state.positions == {"510300": 400, "518880": 100}
    assert result.equity[-1].equity == 8515.0


def test_one_word_limit_up_blocks_buy(tmp_path: Path) -> None:
    prices = [
        price_row("2026-01-05", "510300", 10.0),
        price_row("2026-01-05", "518880", 20.0),
        price_row("2026-01-06", "510300", 10.0),
        price_row("2026-01-06", "518880", 20.0),
        price_row("2026-01-07", "510300", 10.0),
        price_row("2026-01-07", "518880", 22.0, limit_up=True),
    ]
    targets = [
        target_row("2026-01-06", "2026-01-07", "510300", 400),
        target_row("2026-01-06", "2026-01-07", "518880", 200),
    ]
    manifest = {
        "initial_cash": 20.0,
        "initial_positions": {"510300": 600, "518880": 100},
    }
    manifest_path, targets_path = write_bundle(
        tmp_path, prices, targets, manifest=manifest
    )
    result = PortfolioEngine(manifest_path, targets_path).run()

    assert result.fills[1].status == "rejected"
    assert result.fills[1].reject_reason == "limit_up"
    assert result.account_state.cash_available == 2015.0
    assert result.equity[-1].equity == 8215.0


def test_dividend_cash_moves_from_pending_to_available(tmp_path: Path) -> None:
    prices = [
        price_row("2026-01-05", "510300", 10.0),
        price_row("2026-01-06", "510300", 9.5),
        price_row("2026-01-07", "510300", 9.5),
    ]
    dividends = [{
        "symbol": "510300",
        "record_date": "2026-01-05",
        "ex_date": "2026-01-06",
        "cash_payment_date": "2026-01-07",
        "cash_per_share": 0.5,
    }]
    manifest = {
        "initial_cash": 100.0,
        "initial_positions": {"510300": 100},
    }
    manifest_path, targets_path = write_bundle(
        tmp_path, prices, [], manifest=manifest, dividends=dividends
    )
    result = PortfolioEngine(manifest_path, targets_path).run()

    assert result.fills == ()
    assert result.equity[0].equity == 1100.0
    assert result.equity[0].cash_pending_settlement == 0.0
    assert result.equity[1].cash_available == 100.0
    assert result.equity[1].cash_pending_settlement == 50.0
    assert result.equity[1].equity == 1100.0
    assert result.equity[2].cash_available == 150.0
    assert result.equity[2].cash_pending_settlement == 0.0
    assert result.equity[2].equity == 1100.0


def test_calendar_gap_has_no_fabricated_fill(tmp_path: Path) -> None:
    prices = [
        price_row("2026-01-05", "510300", 10.0),
        price_row("2026-01-06", "510300", 10.0),
    ]
    targets = [target_row("2026-01-06", "2026-01-08", "510300", 100)]
    calendar = ["2026-01-05", "2026-01-06", "2026-01-08"]
    manifest_path, targets_path = write_bundle(
        tmp_path, prices, targets, calendar=calendar
    )
    result = PortfolioEngine(manifest_path, targets_path).run()

    assert len(result.fills) == 1
    assert result.fills[0].status == "rejected"
    assert result.fills[0].reject_reason == "missing_bar"
    assert result.equity[-1].data_quality_flag == "missing_bar"
    assert result.account_state.positions == {}


def test_outputs_are_deterministic(tmp_path: Path) -> None:
    prices = [
        price_row("2026-01-05", "510300", 10.0),
        price_row("2026-01-05", "518880", 20.0),
        price_row("2026-01-06", "510300", 10.0),
        price_row("2026-01-06", "518880", 20.0),
        price_row("2026-01-07", "510300", 10.0),
        price_row("2026-01-07", "518880", 20.0),
    ]
    targets = [
        target_row("2026-01-06", "2026-01-07", "510300", 400),
        target_row("2026-01-06", "2026-01-07", "518880", 200),
    ]
    manifest = {
        "initial_cash": 20.0,
        "initial_positions": {"510300": 600, "518880": 100},
    }
    manifest_path, targets_path = write_bundle(
        tmp_path, prices, targets, manifest=manifest
    )
    engine = PortfolioEngine(manifest_path, targets_path)
    first = engine.run()
    second = PortfolioEngine(manifest_path, targets_path).run()
    out_one = tmp_path / "out_one"
    out_two = tmp_path / "out_two"
    engine.write_outputs(first, out_one)
    PortfolioEngine(manifest_path, targets_path).write_outputs(second, out_two)

    for name in [
        "targets.csv",
        "fills.csv",
        "position-adjustments.csv",
        "equity.csv",
        "portfolio_state.csv",
        "metrics.json",
        "result_manifest.json",
    ]:
        assert (out_one / name).read_bytes() == (out_two / name).read_bytes()
    assert "annualized_return" in first.metrics
