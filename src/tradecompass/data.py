# SPDX-License-Identifier: MIT
"""Public daily-data freezing and cross-source quality checks."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from . import corporate_actions as ca
from .io import sha256_file, write_csv_rows, write_json
from .report import file_manifest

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
CALENDAR_FIELDS = ["date"]
DIVIDEND_FIELDS = [
    "symbol",
    "record_date",
    "ex_date",
    "cash_payment_date",
    "cash_per_share",
]
MISMATCH_FIELDS = [
    "symbol",
    "date",
    "field",
    "primary_value",
    "verification_value",
    "absdiff",
]
PRICE_COMPARE_FIELDS = ["open", "high", "low", "close"]
PRICE_TOLERANCE = 0.0011
TENCENT_KLINE_URL = "https://web.ifzq.gtimg.cn/appstock/app/kline/kline"
EASTMONEY_KLINE_URL = "https://push2his.eastmoney.com/api/qt/stock/kline/get"

Fetcher = Callable[[str, str, str], list[dict[str, Any]]]
Opener = Callable[..., Any]


def _get_json(url: str, opener: Opener = urlopen) -> Any:
    request = Request(url, headers={"User-Agent": "TradeCompassOpenETF/0.1"})
    with opener(request, timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))


def _bar(
    day: str,
    symbol: str,
    open_price: float,
    high: float,
    low: float,
    close: float,
    volume: float,
) -> dict[str, Any]:
    return {
        "date": day,
        "symbol": symbol,
        "open": open_price,
        "high": high,
        "low": low,
        "close": close,
        "volume": volume,
        "tradable": "true",
        "listed": "true",
        "limit_up": "false",
        "limit_down": "false",
    }


def fetch_tencent_raw(
    symbol: str,
    start: str,
    end: str,
    *,
    opener: Opener = urlopen,
) -> list[dict[str, Any]]:
    """Fetch unadjusted daily OHLCV from Tencent, paginating backwards."""

    seen: dict[str, dict[str, Any]] = {}
    cursor = end
    for _ in range(20):
        param = f"sh{symbol},day,,{cursor},640"
        url = f"{TENCENT_KLINE_URL}?param={param}"
        payload = _get_json(url, opener)
        if payload.get("code") != 0:
            raise RuntimeError(f"Tencent API returned code {payload.get('code')}")
        series = payload["data"][f"sh{symbol}"].get("day", [])
        fresh = [row for row in series if row[0] not in seen]
        if not fresh:
            break
        for row in fresh:
            seen[row[0]] = _bar(
                row[0],
                symbol,
                float(row[1]),
                float(row[3]),
                float(row[4]),
                float(row[2]),
                float(row[5]),
            )
        earliest = min(row[0] for row in fresh)
        if earliest <= start:
            break
        cursor = (date.fromisoformat(earliest) - timedelta(days=1)).isoformat()
    return [seen[day] for day in sorted(seen) if start <= day <= end]


def fetch_eastmoney_raw(
    symbol: str,
    start: str,
    end: str,
    *,
    opener: Opener = urlopen,
) -> list[dict[str, Any]]:
    """Fetch unadjusted daily OHLCV from Eastmoney for independent checking."""

    secid = f"1.{symbol}" if symbol.startswith(("5", "6", "9")) else f"0.{symbol}"
    params = {
        "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f116",
        "ut": "7eea3edcaed734bea9cbfc24409ed989",
        "klt": "101",
        "fqt": "0",
        "beg": start.replace("-", ""),
        "end": end.replace("-", ""),
        "secid": secid,
    }
    url = f"{EASTMONEY_KLINE_URL}?{urlencode(params)}"
    payload = _get_json(url, opener)
    data = payload.get("data") or {}
    rows: list[dict[str, Any]] = []
    for line in data.get("klines", []):
        parts = line.split(",")
        if len(parts) < 6:
            continue
        rows.append(_bar(
            parts[0],
            symbol,
            float(parts[1]),
            float(parts[3]),
            float(parts[4]),
            float(parts[2]),
            float(parts[5]),
        ))
    return [row for row in rows if start <= row["date"] <= end]


def _compare_sources(
    symbol: str,
    primary: list[dict[str, Any]],
    verification: list[dict[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    primary_by_date = {row["date"]: row for row in primary}
    verification_by_date = {row["date"]: row for row in verification}
    common = sorted(primary_by_date.keys() & verification_by_date.keys())
    mismatch_rows: list[dict[str, Any]] = []
    max_diff = 0.0
    for day in common:
        for field in PRICE_COMPARE_FIELDS:
            left = float(primary_by_date[day][field])
            right = float(verification_by_date[day][field])
            diff = abs(left - right)
            max_diff = max(max_diff, diff)
            if diff > PRICE_TOLERANCE:
                mismatch_rows.append({
                    "symbol": symbol,
                    "date": day,
                    "field": field,
                    "primary_value": left,
                    "verification_value": right,
                    "absdiff": diff,
                })
    summary = {
        "symbol": symbol,
        "primary_rows": len(primary),
        "verification_rows": len(verification),
        "overlap_dates": len(common),
        "price_mismatch_rows": sum(
            1 for row in mismatch_rows if row["field"] == "close"
        ),
        "max_price_absdiff": max_diff,
        "coverage": [
            primary[0]["date"] if primary else None,
            primary[-1]["date"] if primary else None,
        ],
    }
    return summary, mismatch_rows


def _calendar(start: str, end: str, price_rows: list[dict[str, Any]]) -> tuple[list[str], str, str]:
    try:
        import exchange_calendars as xcals

        sessions = xcals.get_calendar("XSHG", start=start, end=end).sessions
        return [item.date().isoformat() for item in sessions], "exchange_calendars/XSHG", ""
    except Exception as exc:  # noqa: BLE001
        fallback = sorted({row["date"] for row in price_rows})
        return fallback, "union(price_dates)", str(exc)


def freeze_bundle(
    symbols: list[str],
    start: str,
    end: str,
    out_dir: str | Path,
    *,
    initial_cash: float,
    account_id: str,
    lot_size: int,
    commission_rate: float,
    min_commission: float,
    slippage: float,
    cash_yield: float,
    dividends_file: str | Path | None = None,
    corporate_actions_file: str | Path | None = None,
    verify: bool = True,
    tencent_fetcher: Fetcher | None = None,
    eastmoney_fetcher: Fetcher | None = None,
    qfq_fetcher: ca.QfqFetcher | None = None,
) -> dict[str, Any]:
    """Create a frozen offline bundle from public daily sources."""

    root = Path(out_dir)
    root.mkdir(parents=True, exist_ok=True)
    fetched_at = datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")
    primary_fetcher = tencent_fetcher or fetch_tencent_raw
    verification_fetcher = eastmoney_fetcher or fetch_eastmoney_raw

    primary_by_symbol: dict[str, list[dict[str, Any]]] = {}
    verification_by_symbol: dict[str, list[dict[str, Any]]] = {}
    verification_errors: dict[str, str] = {}
    for symbol in symbols:
        rows = primary_fetcher(symbol, start, end)
        if not rows:
            raise RuntimeError(f"no primary daily rows for {symbol}")
        primary_by_symbol[symbol] = rows
        if not verify:
            continue
        try:
            verification_by_symbol[symbol] = verification_fetcher(symbol, start, end)
        except Exception as exc:  # noqa: BLE001
            verification_errors[symbol] = str(exc)

    price_rows = sorted(
        (row for rows in primary_by_symbol.values() for row in rows),
        key=lambda row: (row["date"], row["symbol"]),
    )
    calendar, calendar_source, calendar_warning = _calendar(start, end, price_rows)

    symbol_reports: list[dict[str, Any]] = []
    mismatch_rows: list[dict[str, Any]] = []
    for symbol in symbols:
        primary = primary_by_symbol[symbol]
        if not verify:
            status = "disabled"
            summary = {
                "symbol": symbol,
                "primary_rows": len(primary),
                "verification_rows": 0,
                "overlap_dates": 0,
                "price_mismatch_rows": 0,
                "max_price_absdiff": 0.0,
                "coverage": [primary[0]["date"], primary[-1]["date"]],
            }
        elif symbol in verification_errors:
            status = "unavailable"
            summary = {
                "symbol": symbol,
                "primary_rows": len(primary),
                "verification_rows": 0,
                "overlap_dates": 0,
                "price_mismatch_rows": 0,
                "max_price_absdiff": 0.0,
                "coverage": [primary[0]["date"], primary[-1]["date"]],
                "error": verification_errors[symbol],
            }
        else:
            summary, rows = _compare_sources(
                symbol, primary, verification_by_symbol[symbol]
            )
            mismatch_rows.extend(rows)
            status = "mismatch_recorded" if rows else "ok"
        summary["status"] = status
        symbol_reports.append(summary)

    if not verify:
        verification_status = "disabled"
    elif verification_errors and len(verification_errors) == len(symbols):
        verification_status = "unavailable"
    elif any(report["status"] == "mismatch_recorded" for report in symbol_reports):
        verification_status = "mismatch_recorded"
    else:
        verification_status = "ok"

    if corporate_actions_file and dividends_file:
        raise ValueError("use either --corporate-actions or --dividends, not both")
    corporate_actions: list[dict[str, str]] = []
    corporate_checks: list[dict[str, Any]] = []
    corporate_qfq_errors: dict[str, str] = {}
    corporate_status = "disabled"
    corporate_summary: dict[str, Any] = {
        "status": "disabled",
        "event_count": 0,
        "status_counts": {},
        "qfq_source": ca.TENCENT_QFQ_URL,
        "note": "No corporate-action announcement table supplied.",
    }
    if corporate_actions_file:
        corporate_actions = ca.load_corporate_actions(corporate_actions_file)
        for action in corporate_actions:
            if action["symbol"] not in symbols:
                raise ValueError(f"corporate action symbol not frozen: {action['symbol']}")
        qfq_by_symbol: dict[str, list[dict[str, Any]]] = {}
        adjustment_symbols = sorted({
            action["symbol"] for action in corporate_actions
            if action["event_type"] in {"cash_dividend", "in_life_conversion"}
        })
        qfq_fetch = qfq_fetcher or ca.fetch_tencent_qfq
        for symbol in adjustment_symbols:
            try:
                qfq_by_symbol[symbol] = qfq_fetch(symbol, start, end)
            except Exception as exc:  # noqa: BLE001
                qfq_by_symbol[symbol] = []
                corporate_qfq_errors[symbol] = str(exc)
        corporate_checks, check_summary = ca.verify_corporate_actions(
            corporate_actions,
            price_rows,
            qfq_by_symbol,
        )
        status_counts = check_summary["status_counts"]
        if "mismatch" in status_counts:
            corporate_status = "mismatch"
        elif any(key in status_counts for key in ["qfq_unavailable", "price_unavailable"]):
            corporate_status = "partial"
        else:
            corporate_status = "ok"
        corporate_summary = {
            "status": corporate_status,
            "event_count": check_summary["event_count"],
            "cash_dividend_count": check_summary["cash_dividend_count"],
            "share_conversion_count": check_summary["share_conversion_count"],
            "in_life_conversion_count": check_summary["in_life_conversion_count"],
            "status_counts": status_counts,
            "qfq_return_tolerance": check_summary["qfq_return_tolerance"],
            "nav_tolerance": check_summary["nav_tolerance"],
            "qfq_source": {
                "name": "Tencent forward-adjusted daily close",
                "url": ca.TENCENT_QFQ_URL,
                "adjustment": "qfq",
                "errors": corporate_qfq_errors,
                "note": "Source-derived diagnostic, not an independent announcement source.",
            },
            "announcement_sources": [
                {
                    "symbol": action["symbol"],
                    "event_type": action["event_type"],
                    "announcement_date": action["announcement_date"],
                    "source_name": action["source_name"],
                    "source_url": action["source_url"],
                }
                for action in corporate_actions
            ],
        }

    prices_path = root / "prices.csv"
    calendar_path = root / "calendar.csv"
    dividends_path = root / "dividends.csv"
    share_conversions_path = root / "share_conversions.csv"
    quality_path = root / "data-quality.json"
    mismatches_path = root / "price-mismatches.csv"
    corporate_actions_path = root / "corporate_actions.csv"
    corporate_checks_csv_path = root / "corporate-action-checks.csv"
    corporate_checks_json_path = root / "corporate-action-checks.json"
    manifest_path = root / "data_manifest.json"

    write_csv_rows(prices_path, price_rows, PRICE_FIELDS)
    write_csv_rows(
        calendar_path,
        [{"date": day} for day in calendar],
        CALENDAR_FIELDS,
    )
    if corporate_actions_file:
        write_csv_rows(
            dividends_path,
            ca.dividends_from_actions(corporate_actions),
            ca.DIVIDEND_FIELDS,
        )
        write_csv_rows(
            corporate_actions_path, corporate_actions, ca.CORPORATE_ACTION_FIELDS
        )
        write_csv_rows(
            corporate_checks_csv_path, corporate_checks, ca.CHECK_FIELDS
        )
        write_json(corporate_checks_json_path, {
            "schema_version": "0.1",
            "fetched_at": fetched_at,
            "coverage": {"start": start, "end": end},
            "summary": corporate_summary,
            "checks": corporate_checks,
        })
    elif dividends_file:
        dividends_path.write_bytes(Path(dividends_file).read_bytes())
    else:
        write_csv_rows(dividends_path, [], DIVIDEND_FIELDS)
    if corporate_actions_file:
        write_csv_rows(
            share_conversions_path,
            ca.share_conversions_from_actions(corporate_actions),
            ca.SHARE_CONVERSION_FIELDS,
        )
    else:
        write_csv_rows(share_conversions_path, [], ca.SHARE_CONVERSION_FIELDS)
    write_csv_rows(mismatches_path, mismatch_rows, MISMATCH_FIELDS)

    quality = {
        "schema_version": "0.1",
        "fetched_at": fetched_at,
        "coverage": {"start": start, "end": end},
        "primary_source": {
            "name": "Tencent unadjusted daily OHLCV",
            "url_template": f"{TENCENT_KLINE_URL}?param=sh{{symbol}},day,,{{end}},640",
            "adjustment": "none",
        },
        "verification_source": {
            "name": "Eastmoney unadjusted daily OHLCV",
            "url": EASTMONEY_KLINE_URL,
            "adjustment": "none",
        },
        "verification": {
            "status": verification_status,
            "price_tolerance": PRICE_TOLERANCE,
            "errors": verification_errors,
            "note": "Verification failure is recorded, never replaced with fabricated data.",
        },
        "calendar": {
            "source": calendar_source,
            "sessions": len(calendar),
            "warning": calendar_warning,
        },
        "symbols": symbol_reports,
        "corporate_actions": corporate_summary,
        "dividend_source": (
            "corporate_actions" if corporate_actions_file
            else "user_file" if dividends_file
            else "empty_default"
        ),
    }
    write_json(quality_path, quality)

    file_names = [
        "prices.csv",
        "calendar.csv",
        "dividends.csv",
        "share_conversions.csv",
        "data-quality.json",
        "price-mismatches.csv",
    ]
    if corporate_actions_file:
        file_names.extend([
            "corporate_actions.csv",
            "corporate-action-checks.csv",
            "corporate-action-checks.json",
        ])
    manifest = {
        "schema_version": "0.1",
        "price_file": "prices.csv",
        "calendar_file": "calendar.csv",
        "dividend_file": "dividends.csv",
        "share_conversions_file": "share_conversions.csv",
        "data_quality_file": "data-quality.json",
        "price_mismatches_file": "price-mismatches.csv",
        "initial_cash": initial_cash,
        "initial_positions": {},
        "lot_size": lot_size,
        "account_id": account_id,
        "costs": {
            "commission_rate": commission_rate,
            "min_commission": min_commission,
            "slippage": slippage,
            "cash_yield": cash_yield,
        },
        "source": {
            "primary": "Tencent unadjusted daily OHLCV",
            "verification": "Eastmoney unadjusted daily OHLCV",
            "verification_status": verification_status,
        },
        "coverage": {"start": start, "end": end},
        "fetched_at": fetched_at,
        "symbols": symbols,
        "files": file_manifest(root, file_names),
    }
    if corporate_actions_file:
        manifest["corporate_actions_file"] = "corporate_actions.csv"
        manifest["corporate_action_checks_file"] = "corporate-action-checks.csv"
        manifest["corporate_action_checks_json_file"] = "corporate-action-checks.json"
        manifest["corporate_action_status"] = corporate_status
        manifest["dividend_source"] = "corporate_actions"
    write_json(manifest_path, manifest)

    return {
        "status": "PASS",
        "bundle": str(root),
        "data_manifest": str(manifest_path),
        "files": file_names + ["data_manifest.json"],
        "symbols": symbols,
        "coverage": {"start": start, "end": end},
        "calendar_sessions": len(calendar),
        "verification_status": verification_status,
        "price_mismatch_rows": len(mismatch_rows),
        "corporate_action_status": corporate_status,
        "corporate_action_event_count": len(corporate_actions),
        "corporate_action_check_count": len(corporate_checks),
        "in_life_conversion_count": sum(
            1 for action in corporate_actions
            if action["event_type"] == "in_life_conversion"
        ),
        "fetched_at": fetched_at,
        "data_manifest_sha256": sha256_file(manifest_path),
    }

