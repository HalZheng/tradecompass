# SPDX-License-Identifier: MIT
"""Deterministic metrics, CSV outputs and result manifest helpers."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from .io import sha256_file, write_csv_rows, write_json

FILL_FIELDS = [
    "schema_version",
    "order_ref",
    "signal_date",
    "submission_date",
    "effective_date",
    "fill_date",
    "account_id",
    "symbol",
    "side",
    "requested_quantity",
    "filled_quantity",
    "price_raw",
    "fee",
    "cash_after",
    "position_after",
    "status",
    "reject_reason",
    "strategy_fingerprint",
    "data_manifest_sha256",
]
EQUITY_FIELDS = [
    "date",
    "cash_available",
    "cash_pending_settlement",
    "position_value",
    "equity",
    "exposure",
    "drawdown",
    "data_quality_flag",
]
STATE_FIELDS = [
    "schema_version",
    "as_of_date",
    "account_id",
    "symbol",
    "shares",
    "close_raw",
    "position_value",
    "cash_available",
    "cash_pending_settlement",
    "equity_total",
    "current_weight",
    "listed",
    "tradable_next_session",
    "data_quality_flag",
    "data_manifest_sha256",
]
POSITION_ADJUSTMENT_FIELDS = [
    "schema_version",
    "as_of_date",
    "effective_date",
    "account_id",
    "symbol",
    "ratio_new_per_old",
    "rounding_mode",
    "shares_before",
    "shares_after",
    "shares_delta",
    "fractional_shares",
    "new_shares_override",
    "cash_in_lieu",
    "cash_after",
    "post_conversion_close",
    "valuation_method",
    "source_name",
    "source_url",
    "data_manifest_sha256",
]


def file_manifest(root: str | Path, files: list[str | Path]) -> dict[str, Any]:
    root_path = Path(root)
    records = []
    for item in sorted(files, key=lambda value: str(value)):
        path = Path(item)
        absolute = path if path.is_absolute() else root_path / path
        records.append({
            "path": str(path).replace("\\", "/"),
            "bytes": absolute.stat().st_size,
            "sha256": sha256_file(absolute),
        })
    return {"schema_version": "0.1", "files": records}


def compute_metrics(equity_points: list[Any], fills: list[Any]) -> dict[str, float | int]:
    if not equity_points:
        raise ValueError("equity_points must not be empty")
    first = equity_points[0]
    last = equity_points[-1]
    start_value = float(first.equity)
    end_value = float(last.equity)
    start_day = date.fromisoformat(first.date)
    end_day = date.fromisoformat(last.date)
    years = max((end_day - start_day).days, 1) / 365.25
    annualized = (end_value / start_value) ** (1 / years) - 1 if start_value > 0 else 0.0

    peak = -float("inf")
    peak_day = start_day
    max_drawdown = 0.0
    longest_recovery = 0
    for point in equity_points:
        current_day = date.fromisoformat(point.date)
        value = float(point.equity)
        drawdown = value / peak - 1 if peak > 0 else 0.0
        max_drawdown = min(max_drawdown, drawdown)
        if value >= peak:
            if peak > -float("inf"):
                longest_recovery = max(longest_recovery, (current_day - peak_day).days)
            peak = value
            peak_day = current_day
    final_underwater_days = max((end_day - peak_day).days, 0) if end_value < peak else 0

    mean_equity = sum(float(point.equity) for point in equity_points) / len(equity_points)
    traded_value = sum(
        float(fill.filled_quantity) * float(fill.price_raw or 0.0) for fill in fills
    )
    annual_turnover = traded_value / 2 / mean_equity / years if mean_equity > 0 else 0.0
    fees = sum(float(fill.fee) for fill in fills)
    filled_orders = sum(1 for fill in fills if fill.status == "filled")
    average_exposure = sum(
        float(point.position_value) / float(point.equity)
        for point in equity_points
        if float(point.equity) > 0
    ) / len(equity_points)
    average_cash_weight = sum(
        (float(point.cash_available) + float(point.cash_pending_settlement))
        / float(point.equity)
        for point in equity_points
        if float(point.equity) > 0
    ) / len(equity_points)

    return {
        "start": first.date,
        "end": last.date,
        "years": round(years, 6),
        "start_value": round(start_value, 6),
        "end_value": round(end_value, 6),
        "total_return": round(end_value / start_value - 1, 6),
        "annualized_return": round(annualized, 6),
        "max_drawdown": round(max_drawdown, 6),
        "longest_recovery_days": longest_recovery,
        "final_underwater_days": final_underwater_days,
        "annual_turnover": round(annual_turnover, 6),
        "fees": round(fees, 6),
        "filled_orders": filled_orders,
        "average_exposure": round(average_exposure, 6),
        "average_cash_weight": round(average_cash_weight, 6),
    }


def _fill_rows(fills: list[Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for fill in fills:
        rows.append({
            "schema_version": fill.schema_version,
            "order_ref": fill.order_ref,
            "signal_date": fill.signal_date,
            "submission_date": fill.submission_date,
            "effective_date": fill.effective_date,
            "fill_date": fill.fill_date or "",
            "account_id": fill.account_id,
            "symbol": fill.symbol,
            "side": fill.side,
            "requested_quantity": fill.requested_quantity,
            "filled_quantity": fill.filled_quantity,
            "price_raw": fill.price_raw if fill.price_raw is not None else "",
            "fee": fill.fee,
            "cash_after": fill.cash_after,
            "position_after": fill.position_after,
            "status": fill.status,
            "reject_reason": fill.reject_reason or "",
            "strategy_fingerprint": fill.strategy_fingerprint,
            "data_manifest_sha256": fill.data_manifest_sha256,
        })
    return rows


def _equity_rows(equity_points: list[Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    peak = -float("inf")
    for point in equity_points:
        peak = max(peak, float(point.equity))
        drawdown = float(point.equity) / peak - 1 if peak > 0 else 0.0
        exposure = float(point.position_value) / float(point.equity) if point.equity else 0.0
        rows.append({
            "date": point.date,
            "cash_available": point.cash_available,
            "cash_pending_settlement": point.cash_pending_settlement,
            "position_value": point.position_value,
            "equity": point.equity,
            "exposure": exposure,
            "drawdown": drawdown,
            "data_quality_flag": point.data_quality_flag,
        })
    return rows


def _state_rows(state_rows: list[Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for row in state_rows:
        rows.append({
            "schema_version": row.schema_version,
            "as_of_date": row.as_of_date,
            "account_id": row.account_id,
            "symbol": row.symbol,
            "shares": row.shares,
            "close_raw": row.close_raw,
            "position_value": row.position_value,
            "cash_available": row.cash_available,
            "cash_pending_settlement": row.cash_pending_settlement,
            "equity_total": row.equity_total,
            "current_weight": row.current_weight,
            "listed": str(bool(row.listed)).lower(),
            "tradable_next_session": str(bool(row.tradable_next_session)).lower(),
            "data_quality_flag": row.data_quality_flag,
            "data_manifest_sha256": row.data_manifest_sha256,
        })
    return rows


def _position_adjustment_rows(rows: list[Any]) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    for row in rows:
        output.append({
            "schema_version": row.schema_version,
            "as_of_date": row.as_of_date,
            "effective_date": row.effective_date,
            "account_id": row.account_id,
            "symbol": row.symbol,
            "ratio_new_per_old": row.ratio_new_per_old,
            "rounding_mode": row.rounding_mode,
            "shares_before": row.shares_before,
            "shares_after": row.shares_after,
            "shares_delta": row.shares_delta,
            "fractional_shares": row.fractional_shares,
            "new_shares_override": (
                row.new_shares_override if row.new_shares_override is not None else ""
            ),
            "cash_in_lieu": row.cash_in_lieu,
            "cash_after": row.cash_after,
            "post_conversion_close": (
                row.post_conversion_close if row.post_conversion_close is not None else ""
            ),
            "valuation_method": row.valuation_method,
            "source_name": row.source_name,
            "source_url": row.source_url,
            "data_manifest_sha256": row.data_manifest_sha256,
        })
    return output


def write_outputs(
    result: Any,
    out_dir: str | Path,
    data_manifest_path: str | Path,
    targets_path: str | Path,
) -> list[Path]:
    target_dir = Path(out_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    targets_copy = target_dir / "targets.csv"
    fills_path = target_dir / "fills.csv"
    adjustments_path = target_dir / "position-adjustments.csv"
    equity_path = target_dir / "equity.csv"
    state_path = target_dir / "portfolio_state.csv"
    metrics_path = target_dir / "metrics.json"

    targets_copy.write_bytes(Path(targets_path).read_bytes())
    write_csv_rows(fills_path, _fill_rows(list(result.fills)), FILL_FIELDS)
    write_csv_rows(
        adjustments_path,
        _position_adjustment_rows(list(result.position_adjustments)),
        POSITION_ADJUSTMENT_FIELDS,
    )
    write_csv_rows(equity_path, _equity_rows(list(result.equity)), EQUITY_FIELDS)
    write_csv_rows(state_path, _state_rows(list(result.state_rows)), STATE_FIELDS)
    write_json(metrics_path, result.metrics)

    output_names = [
        "targets.csv",
        "fills.csv",
        "position-adjustments.csv",
        "equity.csv",
        "portfolio_state.csv",
        "metrics.json",
    ]
    manifest = {
        "schema_version": "0.1",
        "engine_version": result.engine_version,
        "inputs": {
            "data_manifest": {
                "path": "data_manifest.json",
                "sha256": sha256_file(data_manifest_path),
            },
            "targets": {
                "path": "targets.csv",
                "sha256": sha256_file(targets_path),
            },
        },
        "declared_hashes": {
            "data_manifest": result.data_manifest_sha256,
            "targets": result.targets_sha256,
        },
        "outputs": file_manifest(target_dir, output_names),
        "metrics": result.metrics,
    }
    write_json(target_dir / "result_manifest.json", manifest)
    output_names.append("result_manifest.json")
    return [target_dir / name for name in output_names]


def write_result_manifest(path: str | Path, payload: dict[str, Any]) -> None:
    write_json(path, payload)
