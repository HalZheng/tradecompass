# SPDX-License-Identifier: MIT
"""Deterministic shared-cash portfolio engine."""

from __future__ import annotations

import hashlib
import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from .domain import (
    AccountState,
    Bar,
    CostConfig,
    DividendEvent,
    EngineResult,
    EquityPoint,
    Fill,
    Order,
    PortfolioStateRow,
    PositionAdjustment,
    ShareConversion,
    Target,
)
from .io import read_csv_rows, read_json, sha256_file
from .report import compute_metrics
from .report import write_outputs as write_result_outputs

SCHEMA_VERSION = "0.1"
ENGINE_VERSION = "0.1.0"


def _as_bool(value: str | None, default: bool = False) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "y"}


def _as_float(value: str | None, default: float = 0.0) -> float:
    if value is None or value == "":
        return default
    return float(value)


def _as_int(value: str | None, default: int = 0) -> int:
    if value is None or value == "":
        return default
    return int(float(value))


def _resolve(root: Path, value: str | Path) -> Path:
    path = Path(value)
    return path if path.is_absolute() else root / path


@dataclass(frozen=True, slots=True)
class _PendingOrder:
    target: Target
    desired_shares: int


class PortfolioEngine:
    """Execute frozen targets against a single shared-cash account."""

    def __init__(self, data_manifest: str | Path, targets: str | Path):
        self.manifest_path = Path(data_manifest)
        self.targets_path = Path(targets)
        self.root = self.manifest_path.parent
        self.manifest: Any = read_json(self.manifest_path)
        self.data_manifest_sha256 = sha256_file(self.manifest_path)
        self.targets_sha256 = sha256_file(self.targets_path)

        costs = dict(self.manifest.get("costs", {}))
        self.cost = CostConfig(
            commission_rate=_as_float(costs.get("commission_rate"), 0.0),
            min_commission=_as_float(costs.get("min_commission"), 0.0),
            slippage=_as_float(costs.get("slippage"), 0.0),
            cash_yield=_as_float(costs.get("cash_yield"), 0.0),
        )
        self.initial_cash = _as_float(self.manifest.get("initial_cash"), 0.0)
        self.initial_positions = {
            str(symbol): int(float(shares))
            for symbol, shares in dict(self.manifest.get("initial_positions", {})).items()
        }
        self.lot_size = _as_int(self.manifest.get("lot_size"), 100)
        self.account_id = str(self.manifest.get("account_id", "DEFAULT"))

        self.target_rows = self._parse_targets(read_csv_rows(self.targets_path))
        target_accounts = {target.account_id for target in self.target_rows}
        if len(target_accounts) > 1:
            raise ValueError("Stage 1 supports exactly one shared-cash account")
        if target_accounts:
            self.account_id = next(iter(target_accounts))

        self.bars = self._load_bars(_resolve(self.root, self.manifest["price_file"]))
        self.dividend_rows = self._load_dividend_rows(self.manifest.get("dividend_file"))
        self.calendar = self._load_calendar(self.manifest.get("calendar_file"))
        self.calendar_index = {day: index for index, day in enumerate(self.calendar)}
        self.dividends = self._map_dividends(self.dividend_rows)
        self.share_conversions = self._load_share_conversions(
            self.manifest.get("share_conversions_file")
        )
        self.first_bar_date = {
            symbol: min(bar.date for (_, sym), bar in self.bars.items() if sym == symbol)
            for symbol in {bar.symbol for bar in self.bars.values()}
        }
        self.symbols = (
            {bar.symbol for bar in self.bars.values()}
            | set(self.initial_positions)
            | {target.symbol for target in self.target_rows}
        )
        self.target_by_signal: dict[str, list[Target]] = defaultdict(list)
        for target in self.target_rows:
            self.target_by_signal[target.signal_date].append(target)
        self._validate_target_dates()

    def _parse_targets(self, rows: list[dict[str, str]]) -> list[Target]:
        targets: list[Target] = []
        weight_sums: dict[tuple[str, str], float] = defaultdict(float)
        for row in rows:
            kind = row.get("target_kind", "weight").strip().lower()
            weight_text = row.get("target_weight", "")
            shares_text = row.get("target_shares", "")
            weight = float(weight_text) if weight_text else None
            shares = int(float(shares_text)) if shares_text else None
            if kind == "weight":
                if weight is None or shares is not None:
                    raise ValueError("weight targets need target_weight and no target_shares")
                if not 0 <= weight <= 1:
                    raise ValueError("absolute target_weight must be between 0 and 1")
                weight_sums[(row["account_id"], row["signal_date"])] += weight
            elif kind == "shares":
                if shares is None or weight is not None:
                    raise ValueError("shares targets need target_shares and no target_weight")
                if shares < 0 or shares % self.lot_size:
                    raise ValueError("target_shares must be non-negative and lot-aligned")
            else:
                raise ValueError(f"unsupported target_kind: {kind}")
            if row.get("price_policy", "next_open") != "next_open":
                raise ValueError("Stage 1 supports next_open only")
            if row.get("cash_policy", "available_only") != "available_only":
                raise ValueError("Stage 1 supports available_only cash policy")
            targets.append(Target(
                schema_version=row.get("schema_version", SCHEMA_VERSION),
                signal_date=row["signal_date"],
                effective_date=row["effective_date"],
                account_id=row["account_id"],
                symbol=row["symbol"],
                target_kind=kind,
                target_weight=weight,
                target_shares=shares,
                lot_size=_as_int(row.get("lot_size"), self.lot_size),
                price_policy=row.get("price_policy", "next_open"),
                cash_policy=row.get("cash_policy", "available_only"),
                allow_partial_fill=_as_bool(row.get("allow_partial_fill"), True),
                strategy_version=row.get("strategy_version", ""),
                strategy_fingerprint=row.get("strategy_fingerprint", ""),
            ))
        for key, total in weight_sums.items():
            if total > 1 + 1e-9:
                raise ValueError(f"target weights imply leverage for {key}: {total}")
        return targets

    def _load_bars(self, path: Path) -> dict[tuple[str, str], Bar]:
        bars: dict[tuple[str, str], Bar] = {}
        for row in read_csv_rows(path):
            day = row["date"]
            symbol = row["symbol"]
            bars[(day, symbol)] = Bar(
                date=day,
                symbol=symbol,
                open=_as_float(row.get("open")),
                high=_as_float(row.get("high")),
                low=_as_float(row.get("low")),
                close=_as_float(row.get("close")),
                volume=_as_float(row.get("volume")),
                tradable=_as_bool(row.get("tradable"), True),
                listed=_as_bool(row.get("listed"), True),
                limit_up=_as_bool(row.get("limit_up"), False),
                limit_down=_as_bool(row.get("limit_down"), False),
            )
        return bars

    def _load_dividend_rows(self, value: str | Path | None) -> list[dict[str, str]]:
        if not value:
            return []
        return read_csv_rows(_resolve(self.root, value))

    def _load_calendar(self, value: str | Path | None) -> list[str]:
        if value:
            rows = read_csv_rows(_resolve(self.root, value))
            return sorted({row["date"] for row in rows})
        days = {bar.date for bar in self.bars.values()}
        for target in self.target_rows:
            days.add(target.signal_date)
            days.add(target.effective_date)
        for row in self.dividend_rows:
            days.add(row["record_date"])
            days.add(row["ex_date"])
            days.add(row["cash_payment_date"])
        return sorted(days)

    def _map_dividends(self, rows: list[dict[str, str]]) -> list[DividendEvent]:
        events: list[DividendEvent] = []
        for row in rows:
            payment_date = row["cash_payment_date"]
            payment_session = next(
                (day for day in self.calendar if day >= payment_date),
                None,
            )
            if payment_session is None:
                raise ValueError(f"no calendar session for dividend payment {payment_date}")
            if row["record_date"] not in self.calendar_index:
                raise ValueError(f"dividend record date not in calendar: {row['record_date']}")
            ex_session = next(
                (day for day in self.calendar if day >= row["ex_date"]),
                None,
            )
            if ex_session is None:
                raise ValueError(f"no calendar session for dividend ex-date {row['ex_date']}")
            if row["record_date"] > ex_session:
                raise ValueError("dividend record date must not be after ex-date")
            events.append(DividendEvent(
                symbol=row["symbol"],
                record_date=row["record_date"],
                ex_date=row["ex_date"],
                ex_session=ex_session,
                cash_payment_date=payment_date,
                cash_per_share=_as_float(row.get("cash_per_share")),
                payment_session=payment_session,
            ))
        return events

    def _load_share_conversions(self, value: str | Path | None) -> list[ShareConversion]:
        if not value:
            return []
        rows = read_csv_rows(_resolve(self.root, value))
        conversions: list[ShareConversion] = []
        for index, row in enumerate(rows, start=2):
            symbol = row["symbol"]
            effective_date = row["effective_date"]
            ratio = _as_float(row.get("ratio_new_per_old"))
            if ratio <= 0:
                raise ValueError(f"conversion ratio must be positive on row {index}")
            rounding_mode = row.get("rounding_mode", "truncate").strip().lower()
            if rounding_mode not in {"truncate", "round_up", "exact"}:
                raise ValueError(f"unsupported conversion rounding mode on row {index}")
            override_text = row.get("new_shares_override", "")
            new_shares_override = int(float(override_text)) if override_text else None
            if new_shares_override is not None and new_shares_override < 0:
                raise ValueError(f"new_shares_override must be non-negative on row {index}")
            if rounding_mode == "exact" and new_shares_override is None:
                raise ValueError(f"exact rounding needs new_shares_override on row {index}")
            applied_date = next(
                (day for day in self.calendar if day >= effective_date),
                None,
            )
            if applied_date is None:
                raise ValueError(f"no calendar session for conversion {effective_date}")
            close_text = row.get("post_conversion_close", "")
            post_close = float(close_text) if close_text else None
            conversions.append(ShareConversion(
                symbol=symbol,
                effective_date=effective_date,
                applied_date=applied_date,
                ratio_new_per_old=ratio,
                rounding_mode=rounding_mode,
                new_shares_override=new_shares_override,
                cash_in_lieu=_as_float(row.get("cash_in_lieu"), 0.0),
                post_conversion_close=post_close,
                source_name=row.get("source_name", ""),
                source_url=row.get("source_url", ""),
                data_manifest_sha256=self.data_manifest_sha256,
            ))
        return sorted(conversions, key=lambda item: (item.applied_date, item.symbol))

    def _next_session(self, day: str) -> str:
        index = self.calendar_index[day]
        if index + 1 >= len(self.calendar):
            raise ValueError(f"no next session after {day}")
        return self.calendar[index + 1]

    def _validate_target_dates(self) -> None:
        for target in self.target_rows:
            if target.signal_date not in self.calendar_index:
                raise ValueError(f"signal date not in calendar: {target.signal_date}")
            if target.effective_date not in self.calendar_index:
                raise ValueError(f"effective date not in calendar: {target.effective_date}")
            expected = self._next_session(target.signal_date)
            if target.effective_date != expected:
                raise ValueError(
                    f"effective date must be next session after signal: "
                    f"{target.signal_date} -> {target.effective_date}, expected {expected}"
                )

    def _make_order(
        self,
        plan: _PendingOrder,
        side: str,
        requested_quantity: int,
    ) -> Order:
        target = plan.target
        key = "|".join([
            target.signal_date,
            target.effective_date,
            target.account_id,
            target.symbol,
            side,
            str(requested_quantity),
            str(plan.desired_shares),
            target.strategy_fingerprint,
        ])
        order_ref = hashlib.sha256(key.encode("utf-8")).hexdigest()[:20]
        return Order(
            order_ref=order_ref,
            account_id=target.account_id,
            symbol=target.symbol,
            side=side,
            requested_quantity=requested_quantity,
            desired_shares=plan.desired_shares,
            signal_date=target.signal_date,
            submission_date=target.signal_date,
            effective_date=target.effective_date,
            allow_partial_fill=target.allow_partial_fill,
            strategy_fingerprint=target.strategy_fingerprint,
            data_manifest_sha256=self.data_manifest_sha256,
        )

    def _non_fill(
        self,
        order: Order,
        day: str,
        cash: float,
        positions: dict[str, int],
        status: str,
        reason: str,
    ) -> Fill:
        return Fill(
            schema_version=SCHEMA_VERSION,
            order_ref=order.order_ref,
            signal_date=order.signal_date,
            submission_date=order.submission_date,
            effective_date=order.effective_date,
            fill_date=None,
            account_id=order.account_id,
            symbol=order.symbol,
            side=order.side,
            requested_quantity=order.requested_quantity,
            filled_quantity=0,
            price_raw=None,
            fee=0.0,
            cash_after=cash,
            position_after=positions.get(order.symbol, 0),
            status=status,
            reject_reason=reason,
            strategy_fingerprint=order.strategy_fingerprint,
            data_manifest_sha256=order.data_manifest_sha256,
        )

    def _execute_sell(
        self,
        order: Order,
        day: str,
        cash: float,
        positions: dict[str, int],
        last_buy_date: dict[str, str],
    ) -> tuple[Fill, float, bool]:
        current = positions.get(order.symbol, 0)
        if last_buy_date.get(order.symbol) == day:
            return (
                self._non_fill(order, day, cash, positions, "rejected", "t_plus_1"),
                cash,
                False,
            )
        if current <= 0 or order.requested_quantity <= 0:
            return (
                self._non_fill(order, day, cash, positions, "rejected", "invalid_target"),
                cash,
                False,
            )
        bar = self.bars.get((day, order.symbol))
        if bar is None:
            return (
                self._non_fill(order, day, cash, positions, "deferred", "missing_bar"),
                cash,
                True,
            )
        if not bar.listed:
            return (
                self._non_fill(order, day, cash, positions, "rejected", "prelisting"),
                cash,
                False,
            )
        if not bar.tradable or bar.volume <= 0:
            return (
                self._non_fill(order, day, cash, positions, "deferred", "halted"),
                cash,
                True,
            )
        if bar.limit_down:
            return (
                self._non_fill(order, day, cash, positions, "deferred", "limit_down"),
                cash,
                True,
            )
        quantity = min(order.requested_quantity, current)
        price = bar.open * (1.0 - self.cost.slippage)
        gross = quantity * price
        fee = max(self.cost.min_commission, gross * self.cost.commission_rate)
        cash += gross - fee
        positions[order.symbol] = current - quantity
        fill = Fill(
            schema_version=SCHEMA_VERSION,
            order_ref=order.order_ref,
            signal_date=order.signal_date,
            submission_date=order.submission_date,
            effective_date=order.effective_date,
            fill_date=day,
            account_id=order.account_id,
            symbol=order.symbol,
            side="sell",
            requested_quantity=order.requested_quantity,
            filled_quantity=quantity,
            price_raw=price,
            fee=fee,
            cash_after=cash,
            position_after=positions[order.symbol],
            status="filled",
            reject_reason=None,
            strategy_fingerprint=order.strategy_fingerprint,
            data_manifest_sha256=order.data_manifest_sha256,
        )
        return fill, cash, False

    def _affordable_buy_quantity(self, cash: float, price: float, requested: int) -> int:
        quantity = requested
        while quantity >= self.lot_size:
            gross = quantity * price
            fee = max(self.cost.min_commission, gross * self.cost.commission_rate)
            if gross + fee <= cash + 1e-9:
                return quantity
            quantity -= self.lot_size
        return 0

    def _execute_buy(
        self,
        order: Order,
        day: str,
        cash: float,
        positions: dict[str, int],
        last_buy_date: dict[str, str],
    ) -> tuple[Fill, float]:
        bar = self.bars.get((day, order.symbol))
        if bar is None:
            return self._non_fill(order, day, cash, positions, "rejected", "missing_bar"), cash
        if not bar.listed:
            return self._non_fill(order, day, cash, positions, "rejected", "prelisting"), cash
        if not bar.tradable or bar.volume <= 0:
            return self._non_fill(order, day, cash, positions, "rejected", "halted"), cash
        if bar.limit_up:
            return self._non_fill(order, day, cash, positions, "rejected", "limit_up"), cash
        price = bar.open * (1.0 + self.cost.slippage)
        quantity = self._affordable_buy_quantity(cash, price, order.requested_quantity)
        if quantity < self.lot_size:
            return self._non_fill(order, day, cash, positions, "rejected", "margin"), cash
        if not order.allow_partial_fill and quantity < order.requested_quantity:
            return self._non_fill(order, day, cash, positions, "rejected", "margin"), cash
        gross = quantity * price
        fee = max(self.cost.min_commission, gross * self.cost.commission_rate)
        cash -= gross + fee
        if cash < -1e-9:
            raise RuntimeError("cash became negative after buy")
        positions[order.symbol] = positions.get(order.symbol, 0) + quantity
        last_buy_date[order.symbol] = day
        fill = Fill(
            schema_version=SCHEMA_VERSION,
            order_ref=order.order_ref,
            signal_date=order.signal_date,
            submission_date=order.submission_date,
            effective_date=order.effective_date,
            fill_date=day,
            account_id=order.account_id,
            symbol=order.symbol,
            side="buy",
            requested_quantity=order.requested_quantity,
            filled_quantity=quantity,
            price_raw=price,
            fee=fee,
            cash_after=cash,
            position_after=positions[order.symbol],
            status="filled",
            reject_reason=None,
            strategy_fingerprint=order.strategy_fingerprint,
            data_manifest_sha256=order.data_manifest_sha256,
        )
        return fill, cash

    def _plan_orders(
        self,
        signal_date: str,
        equity_total: float,
        pending_by_effective: dict[str, list[_PendingOrder]],
    ) -> None:
        for target in self.target_by_signal.get(signal_date, []):
            if target.target_kind == "shares":
                desired = int(target.target_shares or 0)
            else:
                bar = self.bars.get((signal_date, target.symbol))
                if bar is None:
                    message = (
                        f"missing signal-date bar for {target.symbol} "
                        f"on {signal_date}"
                    )
                    raise ValueError(message)
                denominator = bar.close * (1.0 + self.cost.slippage)
                if denominator <= 0:
                    raise ValueError("signal close must be positive")
                weight = float(target.target_weight or 0.0)
                desired = math.floor(equity_total * weight / denominator / self.lot_size)
                desired *= self.lot_size
            pending_by_effective[target.effective_date].append(_PendingOrder(target, desired))

    def _apply_conversions(
        self,
        day: str,
        cash: float,
        positions: dict[str, int],
        last_close: dict[str, float],
        adjustments: list[PositionAdjustment],
    ) -> tuple[float, bool]:
        applied = False
        for event in self.share_conversions:
            if event.applied_date != day:
                continue
            before = positions.get(event.symbol, 0)
            raw_shares = before * event.ratio_new_per_old
            if event.new_shares_override is not None:
                after = event.new_shares_override
                fractional = 0.0
            elif event.rounding_mode == "round_up":
                after = math.ceil(raw_shares)
                fractional = after - raw_shares
            else:
                after = math.floor(raw_shares)
                fractional = raw_shares - after
            if after < 0:
                raise RuntimeError("conversion produced negative shares")
            positions[event.symbol] = after
            cash += event.cash_in_lieu
            bar = self.bars.get((day, event.symbol))
            if bar is not None:
                last_close[event.symbol] = bar.close
                valuation_method = "raw_bar_close"
                post_close = bar.close
            elif event.post_conversion_close is not None:
                last_close[event.symbol] = event.post_conversion_close
                valuation_method = "announcement_post_close"
                post_close = event.post_conversion_close
            else:
                previous_close = last_close.get(event.symbol, 0.0)
                post_close = previous_close / event.ratio_new_per_old
                last_close[event.symbol] = post_close
                valuation_method = "scaled_prev_close"
            adjustments.append(PositionAdjustment(
                schema_version=SCHEMA_VERSION,
                as_of_date=day,
                effective_date=event.effective_date,
                account_id=self.account_id,
                symbol=event.symbol,
                ratio_new_per_old=event.ratio_new_per_old,
                rounding_mode=event.rounding_mode,
                shares_before=before,
                shares_after=after,
                shares_delta=after - before,
                fractional_shares=fractional,
                new_shares_override=event.new_shares_override,
                cash_in_lieu=event.cash_in_lieu,
                cash_after=cash,
                post_conversion_close=post_close,
                valuation_method=valuation_method,
                source_name=event.source_name,
                source_url=event.source_url,
                data_manifest_sha256=event.data_manifest_sha256,
            ))
            applied = True
        return cash, applied

    def _day_flag(
        self,
        day: str,
        positions: dict[str, int],
        conversion_applied: bool = False,
    ) -> str:
        day_bars = [bar for (bar_day, _), bar in self.bars.items() if bar_day == day]
        if any((day, symbol) not in self.bars for symbol in self.symbols):
            base = "missing_bar"
        elif any((day, symbol) not in self.bars for symbol in positions):
            base = "missing_bar"
        elif not day_bars:
            base = "missing_bar"
        elif any(not bar.tradable for bar in day_bars):
            base = "halted"
        elif any(bar.volume <= 0 for bar in day_bars):
            base = "zero_volume"
        else:
            base = "ok"
        return f"conversion_adjusted_{base}" if conversion_applied else base

    def _state_rows(
        self,
        day: str,
        cash: float,
        pending_cash: float,
        equity_total: float,
        positions: dict[str, int],
        last_close: dict[str, float],
        data_quality_flag: str,
    ) -> list[PortfolioStateRow]:
        index = self.calendar_index[day]
        next_day = self.calendar[index + 1] if index + 1 < len(self.calendar) else ""
        rows: list[PortfolioStateRow] = []
        for symbol in sorted(self.symbols):
            shares = positions.get(symbol, 0)
            close = last_close.get(symbol, 0.0)
            position_value = shares * close
            listed = self.first_bar_date.get(symbol, "9999-12-31") <= day
            rows.append(PortfolioStateRow(
                schema_version=SCHEMA_VERSION,
                as_of_date=day,
                account_id=self.account_id,
                symbol=symbol,
                shares=shares,
                close_raw=close,
                position_value=position_value,
                cash_available=cash,
                cash_pending_settlement=pending_cash,
                equity_total=equity_total,
                current_weight=position_value / equity_total if equity_total > 0 else 0.0,
                listed=listed,
                tradable_next_session=bool(next_day),
                data_quality_flag=data_quality_flag,
                data_manifest_sha256=self.data_manifest_sha256,
            ))
        return rows

    def run(self) -> EngineResult:
        cash = self.initial_cash
        positions = dict(self.initial_positions)
        last_close: dict[str, float] = {}
        last_buy_date: dict[str, str] = {}
        entitlements: dict[str, float] = defaultdict(float)
        declared: dict[str, list[tuple[float, str]]] = defaultdict(list)
        pending_by_effective: dict[str, list[_PendingOrder]] = defaultdict(list)
        deferred_sells: list[Order] = []
        fills: list[Fill] = []
        position_adjustments: list[PositionAdjustment] = []
        equity: list[EquityPoint] = []
        state_rows: list[PortfolioStateRow] = []
        previous_day: date | None = None

        for day in self.calendar:
            current_day = date.fromisoformat(day)
            if previous_day is not None and self.cost.cash_yield > 0:
                elapsed = max((current_day - previous_day).days, 0)
                cash *= (1.0 + self.cost.cash_yield) ** (elapsed / 365.0)
            if day in entitlements:
                cash += entitlements.pop(day)
            pending_cash = sum(entitlements.values())
            cash, conversion_applied = self._apply_conversions(
                day,
                cash,
                positions,
                last_close,
                position_adjustments,
            )

            still_deferred: list[Order] = []
            for order in deferred_sells:
                fill, cash, deferred = self._execute_sell(
                    order, day, cash, positions, last_buy_date
                )
                fills.append(fill)
                if deferred:
                    still_deferred.append(order)
            deferred_sells = still_deferred

            deferred_symbols = {order.symbol for order in deferred_sells}
            sell_orders: list[Order] = []
            buy_orders: list[Order] = []
            for plan in pending_by_effective.pop(day, []):
                symbol = plan.target.symbol
                if symbol in deferred_symbols:
                    continue
                current = positions.get(symbol, 0)
                delta = plan.desired_shares - current
                quantity = int(abs(delta) // self.lot_size) * self.lot_size
                if delta <= -self.lot_size and quantity >= self.lot_size:
                    sell_orders.append(self._make_order(plan, "sell", quantity))
                elif delta >= self.lot_size and quantity >= self.lot_size:
                    buy_orders.append(self._make_order(plan, "buy", quantity))

            for order in sell_orders:
                fill, cash, deferred = self._execute_sell(
                    order, day, cash, positions, last_buy_date
                )
                fills.append(fill)
                if deferred:
                    deferred_sells.append(order)
            for order in buy_orders:
                fill, cash = self._execute_buy(order, day, cash, positions, last_buy_date)
                fills.append(fill)

            for event in self.dividends:
                if event.record_date == day:
                    amount = positions.get(event.symbol, 0) * event.cash_per_share
                    if amount:
                        declared[event.ex_session].append(
                            (amount, event.payment_session)
                        )
            for amount, payment_session in declared.pop(day, []):
                entitlements[payment_session] += amount
            pending_cash = sum(entitlements.values())

            for (bar_day, symbol), bar in self.bars.items():
                if bar_day == day:
                    last_close[symbol] = bar.close
            position_value = sum(
                shares * last_close.get(symbol, 0.0) for symbol, shares in positions.items()
            )
            equity_total = cash + pending_cash + position_value
            data_quality_flag = self._day_flag(day, positions, conversion_applied)
            equity.append(EquityPoint(
                date=day,
                cash_available=cash,
                cash_pending_settlement=pending_cash,
                position_value=position_value,
                equity=equity_total,
                data_quality_flag=data_quality_flag,
            ))
            state_rows.extend(self._state_rows(
                day,
                cash,
                pending_cash,
                equity_total,
                positions,
                last_close,
                data_quality_flag,
            ))
            self._plan_orders(day, equity_total, pending_by_effective)
            previous_day = current_day

        if not equity:
            raise ValueError("empty calendar; no result produced")
        last_day = self.calendar[-1]
        account_state = AccountState(
            account_id=self.account_id,
            as_of_date=last_day,
            cash_available=cash,
            cash_pending_settlement=sum(entitlements.values()),
            positions=dict(positions),
        )
        metrics = compute_metrics(equity, fills)
        return EngineResult(
            account_id=self.account_id,
            account_state=account_state,
            fills=tuple(fills),
            position_adjustments=tuple(position_adjustments),
            equity=tuple(equity),
            state_rows=tuple(state_rows),
            metrics=metrics,
            engine_version=ENGINE_VERSION,
            data_manifest_sha256=self.data_manifest_sha256,
            targets_sha256=self.targets_sha256,
        )

    def write_outputs(self, result: EngineResult, out_dir: str | Path) -> list[Path]:
        return write_result_outputs(
            result,
            out_dir,
            self.manifest_path,
            self.targets_path,
        )
