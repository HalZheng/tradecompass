# SPDX-License-Identifier: MIT
"""Fund-announcement corporate-action ingestion and deterministic checks."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

from .io import read_csv_rows

CORPORATE_ACTION_FIELDS = [
    "symbol",
    "event_type",
    "announcement_date",
    "source_name",
    "source_url",
    "record_date",
    "ex_date",
    "cash_payment_date",
    "cash_per_share",
    "conversion_date",
    "registration_date",
    "listing_date",
    "ratio_new_per_old",
    "nav_before",
    "nav_after",
    "notes",
    "effective_date",
    "rounding_mode",
    "new_shares_override",
    "cash_in_lieu",
    "post_conversion_close",
]
DIVIDEND_FIELDS = [
    "symbol",
    "record_date",
    "ex_date",
    "cash_payment_date",
    "cash_per_share",
]
SHARE_CONVERSION_FIELDS = [
    "symbol",
    "effective_date",
    "ratio_new_per_old",
    "rounding_mode",
    "new_shares_override",
    "cash_in_lieu",
    "post_conversion_close",
    "source_name",
    "source_url",
]
CHECK_FIELDS = [
    "symbol",
    "event_type",
    "announcement_date",
    "source_name",
    "source_url",
    "status",
    "reason",
    "prev_price_date",
    "ex_date",
    "prev_close",
    "ex_close",
    "expected_dividend",
    "observed_raw_drop",
    "drop_diff",
    "raw_return",
    "cash_adjusted_return",
    "qfq_return",
    "qfq_vs_cash_diff",
    "conversion_date",
    "registration_date",
    "listing_date",
    "ratio_new_per_old",
    "nav_before",
    "nav_after",
    "implied_nav_after",
    "nav_diff",
    "prelisting_price_rows",
    "effective_date",
    "rounding_mode",
    "new_shares_override",
    "cash_in_lieu",
    "post_conversion_close",
    "ratio_from_price",
    "conversion_adjusted_return",
    "qfq_vs_conversion_diff",
]
QFQ_RETURN_TOLERANCE = 0.002
NAV_TOLERANCE = 0.01
TENCENT_QFQ_URL = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
QfqFetcher = Callable[[str, str, str], list[dict[str, Any]]]
Opener = Callable[..., Any]


def _get_json(url: str, opener: Opener = urlopen) -> Any:
    request = Request(url, headers={"User-Agent": "TradeCompassOpenETF/0.1"})
    with opener(request, timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))


def _qfq_bar(symbol: str, row: list[Any]) -> dict[str, Any]:
    return {
        "date": row[0],
        "symbol": symbol,
        "open": float(row[1]),
        "close": float(row[2]),
        "high": float(row[3]),
        "low": float(row[4]),
        "volume": float(row[5]),
    }


def fetch_tencent_qfq(
    symbol: str,
    start: str,
    end: str,
    *,
    opener: Opener = urlopen,
) -> list[dict[str, Any]]:
    """Fetch Tencent forward-adjusted daily close series for event checks."""

    seen: dict[str, dict[str, Any]] = {}
    cursor = end
    for _ in range(20):
        param = f"sh{symbol},day,,{cursor},640,qfq"
        payload = _get_json(f"{TENCENT_QFQ_URL}?param={param}", opener)
        if payload.get("code") != 0:
            raise RuntimeError(f"Tencent qfq API returned code {payload.get('code')}")
        series = payload["data"][f"sh{symbol}"].get("qfqday", [])
        fresh = [item for item in series if item[0] not in seen]
        if not fresh:
            break
        for item in fresh:
            seen[item[0]] = _qfq_bar(symbol, item)
        earliest = min(item[0] for item in fresh)
        if earliest <= start:
            break
        cursor = (date.fromisoformat(earliest) - timedelta(days=1)).isoformat()
    return [seen[day] for day in sorted(seen) if start <= day <= end]


def _required(row: dict[str, str], field: str) -> str:
    value = row.get(field, "").strip()
    if not value:
        raise ValueError(f"missing corporate-action field: {field}")
    return value


def load_corporate_actions(path: str | Path) -> list[dict[str, str]]:
    rows = read_csv_rows(path)
    actions: list[dict[str, str]] = []
    supported = {"cash_dividend", "share_conversion", "in_life_conversion"}
    for index, row in enumerate(rows, start=2):
        event_type = _required(row, "event_type")
        if event_type not in supported:
            raise ValueError(f"unsupported corporate action type on row {index}")
        for field in ["symbol", "event_type", "announcement_date", "source_name", "source_url"]:
            _required(row, field)
        if event_type == "cash_dividend":
            for field in ["record_date", "ex_date", "cash_payment_date", "cash_per_share"]:
                _required(row, field)
            cash_per_share = float(row["cash_per_share"])
            if cash_per_share <= 0:
                raise ValueError(f"cash_per_share must be positive on row {index}")
            if not row["record_date"] <= row["ex_date"] <= row["cash_payment_date"]:
                raise ValueError(f"invalid dividend date order on row {index}")
        elif event_type == "share_conversion":
            for field in [
                "conversion_date",
                "registration_date",
                "listing_date",
                "ratio_new_per_old",
                "nav_before",
                "nav_after",
            ]:
                _required(row, field)
            ratio = float(row["ratio_new_per_old"])
            if ratio <= 0:
                raise ValueError(f"ratio_new_per_old must be positive on row {index}")
            if not row["conversion_date"] <= row["registration_date"] <= row["listing_date"]:
                raise ValueError(f"invalid conversion date order on row {index}")
        else:
            for field in [
                "effective_date",
                "ratio_new_per_old",
                "rounding_mode",
            ]:
                _required(row, field)
            ratio = float(row["ratio_new_per_old"])
            if ratio <= 0:
                raise ValueError(f"ratio_new_per_old must be positive on row {index}")
            rounding_mode = row["rounding_mode"].strip().lower()
            if rounding_mode not in {"truncate", "round_up", "exact"}:
                raise ValueError(f"unsupported rounding mode on row {index}")
            override_text = row.get("new_shares_override", "")
            if rounding_mode == "exact" and not override_text:
                raise ValueError(f"exact rounding needs new_shares_override on row {index}")
            if override_text and int(float(override_text)) < 0:
                raise ValueError(f"new_shares_override must be non-negative on row {index}")
            if row["announcement_date"] > row["effective_date"]:
                raise ValueError(f"in-life conversion effective date precedes announcement {index}")
        actions.append({field: row.get(field, "") for field in CORPORATE_ACTION_FIELDS})
    return actions


def dividends_from_actions(actions: list[dict[str, str]]) -> list[dict[str, Any]]:
    dividends = []
    for action in actions:
        if action["event_type"] != "cash_dividend":
            continue
        dividends.append({
            "symbol": action["symbol"],
            "record_date": action["record_date"],
            "ex_date": action["ex_date"],
            "cash_payment_date": action["cash_payment_date"],
            "cash_per_share": float(action["cash_per_share"]),
        })
    return dividends


def share_conversions_from_actions(actions: list[dict[str, str]]) -> list[dict[str, Any]]:
    conversions = []
    for action in actions:
        if action["event_type"] != "in_life_conversion":
            continue
        conversions.append({
            "symbol": action["symbol"],
            "effective_date": action["effective_date"],
            "ratio_new_per_old": float(action["ratio_new_per_old"]),
            "rounding_mode": action["rounding_mode"],
            "new_shares_override": action.get("new_shares_override", ""),
            "cash_in_lieu": float(action.get("cash_in_lieu") or 0.0),
            "post_conversion_close": action.get("post_conversion_close", ""),
            "source_name": action["source_name"],
            "source_url": action["source_url"],
        })
    return conversions


def _close_map(rows: list[dict[str, Any]], symbol: str) -> dict[str, float]:
    return {
        row["date"]: float(row["close"])
        for row in rows
        if row.get("symbol") == symbol and row.get("close") not in (None, "")
    }


def _base_check(action: dict[str, str]) -> dict[str, Any]:
    return {field: "" for field in CHECK_FIELDS} | {
        "symbol": action["symbol"],
        "event_type": action["event_type"],
        "announcement_date": action["announcement_date"],
        "source_name": action["source_name"],
        "source_url": action["source_url"],
    }


def _qfq_dates(qfq_close: dict[str, float], event_date: str) -> tuple[str | None, str | None]:
    previous_dates = [day for day in qfq_close if day < event_date]
    if event_date not in qfq_close or not previous_dates:
        return None, None
    return max(previous_dates), event_date


def _check_dividend(
    action: dict[str, str],
    raw_rows: list[dict[str, Any]],
    qfq_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    check = _base_check(action)
    ex_date = action["ex_date"]
    dividend = float(action["cash_per_share"])
    raw_close = _close_map(raw_rows, action["symbol"])
    qfq_close = _close_map(qfq_rows, action["symbol"])
    previous_dates = [day for day in raw_close if day < ex_date]
    check["ex_date"] = ex_date
    check["expected_dividend"] = dividend
    if ex_date not in raw_close or not previous_dates:
        check["status"] = "price_unavailable"
        check["reason"] = "missing raw close on ex-date or prior session"
        return check
    prev_date = max(previous_dates)
    prev_close = raw_close[prev_date]
    ex_close = raw_close[ex_date]
    raw_return = ex_close / prev_close - 1
    cash_adjusted_return = (ex_close + dividend) / prev_close - 1
    check.update({
        "prev_price_date": prev_date,
        "prev_close": prev_close,
        "ex_close": ex_close,
        "observed_raw_drop": prev_close - ex_close,
        "drop_diff": prev_close - ex_close - dividend,
        "raw_return": raw_return,
        "cash_adjusted_return": cash_adjusted_return,
    })
    qfq_prev_date, qfq_event_date = _qfq_dates(qfq_close, ex_date)
    if qfq_prev_date is None or qfq_event_date is None:
        check["status"] = "qfq_unavailable"
        check["reason"] = "missing qfq close on ex-date or prior session"
        return check
    qfq_return = qfq_close[qfq_event_date] / qfq_close[qfq_prev_date] - 1
    diff = qfq_return - cash_adjusted_return
    check.update({
        "qfq_return": qfq_return,
        "qfq_vs_cash_diff": diff,
        "status": "ok" if abs(diff) <= QFQ_RETURN_TOLERANCE else "mismatch",
        "reason": "qfq return compared with cash-adjusted raw return",
    })
    return check


def _check_in_life_conversion(
    action: dict[str, str],
    raw_rows: list[dict[str, Any]],
    qfq_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    check = _base_check(action)
    event_date = action["effective_date"]
    ratio = float(action["ratio_new_per_old"])
    raw_close = _close_map(raw_rows, action["symbol"])
    qfq_close = _close_map(qfq_rows, action["symbol"])
    check.update({
        "effective_date": event_date,
        "ratio_new_per_old": ratio,
        "rounding_mode": action["rounding_mode"],
        "new_shares_override": action.get("new_shares_override", ""),
        "cash_in_lieu": float(action.get("cash_in_lieu") or 0.0),
        "post_conversion_close": action.get("post_conversion_close", ""),
    })
    previous_dates = [day for day in raw_close if day < event_date]
    if event_date not in raw_close or not previous_dates:
        check["status"] = "price_unavailable"
        check["reason"] = "missing raw close on conversion effective date"
        return check
    prev_date = max(previous_dates)
    prev_close = raw_close[prev_date]
    event_close = raw_close[event_date]
    ratio_from_price = prev_close / event_close if event_close else 0.0
    conversion_adjusted_return = event_close * ratio / prev_close - 1
    check.update({
        "prev_price_date": prev_date,
        "prev_close": prev_close,
        "ex_close": event_close,
        "raw_return": event_close / prev_close - 1,
        "ratio_from_price": ratio_from_price,
        "conversion_adjusted_return": conversion_adjusted_return,
    })
    qfq_prev_date, qfq_event_date = _qfq_dates(qfq_close, event_date)
    if qfq_prev_date is None or qfq_event_date is None:
        check["status"] = "qfq_unavailable"
        check["reason"] = "missing qfq close on conversion effective date"
        return check
    qfq_return = qfq_close[qfq_event_date] / qfq_close[qfq_prev_date] - 1
    diff = qfq_return - conversion_adjusted_return
    check.update({
        "qfq_return": qfq_return,
        "qfq_vs_conversion_diff": diff,
        "status": "ok" if abs(diff) <= QFQ_RETURN_TOLERANCE else "mismatch",
        "reason": "qfq return compared with conversion-adjusted raw return",
    })
    return check


def _check_conversion(
    action: dict[str, str],
    raw_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    check = _base_check(action)
    ratio = float(action["ratio_new_per_old"])
    nav_before = float(action["nav_before"])
    nav_after = float(action["nav_after"])
    implied = nav_before / ratio
    nav_diff = implied - nav_after
    prelisting_rows = [
        row for row in raw_rows
        if row.get("symbol") == action["symbol"]
        and row.get("date", "") < action["listing_date"]
    ]
    check.update({
        "conversion_date": action["conversion_date"],
        "registration_date": action["registration_date"],
        "listing_date": action["listing_date"],
        "ratio_new_per_old": ratio,
        "nav_before": nav_before,
        "nav_after": nav_after,
        "implied_nav_after": implied,
        "nav_diff": nav_diff,
        "prelisting_price_rows": len(prelisting_rows),
    })
    if abs(nav_diff) > NAV_TOLERANCE:
        check["status"] = "mismatch"
        check["reason"] = "declared nav_after differs from nav_before / ratio"
    elif prelisting_rows:
        check["status"] = "mismatch"
        check["reason"] = "price rows exist before listing date in frozen range"
    else:
        check["status"] = "ok"
        check["reason"] = "prelisting conversion formula and no prelisting price rows"
    return check


def verify_corporate_actions(
    actions: list[dict[str, str]],
    raw_rows: list[dict[str, Any]],
    qfq_by_symbol: dict[str, list[dict[str, Any]]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    checks = []
    for action in actions:
        if action["event_type"] == "cash_dividend":
            checks.append(_check_dividend(
                action,
                raw_rows,
                qfq_by_symbol.get(action["symbol"], []),
            ))
        elif action["event_type"] == "in_life_conversion":
            checks.append(_check_in_life_conversion(
                action,
                raw_rows,
                qfq_by_symbol.get(action["symbol"], []),
            ))
        else:
            checks.append(_check_conversion(action, raw_rows))
    status_counts: dict[str, int] = {}
    for check in checks:
        status_counts[check["status"]] = status_counts.get(check["status"], 0) + 1
    summary = {
        "event_count": len(actions),
        "cash_dividend_count": sum(
            1 for action in actions if action["event_type"] == "cash_dividend"
        ),
        "share_conversion_count": sum(
            1 for action in actions if action["event_type"] == "share_conversion"
        ),
        "in_life_conversion_count": sum(
            1 for action in actions if action["event_type"] == "in_life_conversion"
        ),
        "status_counts": status_counts,
        "qfq_return_tolerance": QFQ_RETURN_TOLERANCE,
        "nav_tolerance": NAV_TOLERANCE,
        "note": (
            "qfq series is a source-derived diagnostic; "
            "official fields come from the supplied announcement table."
        ),
    }
    return checks, summary
