# SPDX-License-Identifier: MIT
"""Core data types shared by the IO, engine, report and research contracts."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Instrument:
    symbol: str
    name: str
    lot_size: int = 100


@dataclass(frozen=True, slots=True)
class Bar:
    date: str
    symbol: str
    open: float
    high: float
    low: float
    close: float
    volume: float
    tradable: bool = True
    listed: bool = True
    limit_up: bool = False
    limit_down: bool = False


@dataclass(frozen=True, slots=True)
class CostConfig:
    commission_rate: float = 0.0
    min_commission: float = 0.0
    slippage: float = 0.0
    cash_yield: float = 0.0


@dataclass(frozen=True, slots=True)
class DividendEvent:
    symbol: str
    record_date: str
    ex_date: str
    ex_session: str
    cash_payment_date: str
    cash_per_share: float
    payment_session: str


@dataclass(frozen=True, slots=True)
class ShareConversion:
    symbol: str
    effective_date: str
    applied_date: str
    ratio_new_per_old: float
    rounding_mode: str
    new_shares_override: int | None
    cash_in_lieu: float
    post_conversion_close: float | None
    source_name: str
    source_url: str
    data_manifest_sha256: str


@dataclass(frozen=True, slots=True)
class Target:
    schema_version: str = "0.1"
    signal_date: str = ""
    effective_date: str = ""
    account_id: str = ""
    symbol: str = ""
    target_kind: str = "weight"
    target_weight: float | None = None
    target_shares: int | None = None
    lot_size: int = 100
    price_policy: str = "next_open"
    cash_policy: str = "available_only"
    allow_partial_fill: bool = True
    strategy_version: str = ""
    strategy_fingerprint: str = ""


@dataclass(frozen=True, slots=True)
class Order:
    order_ref: str
    account_id: str
    symbol: str
    side: str
    requested_quantity: int
    desired_shares: int
    signal_date: str
    submission_date: str
    effective_date: str
    allow_partial_fill: bool
    strategy_fingerprint: str
    data_manifest_sha256: str


@dataclass(frozen=True, slots=True)
class Fill:
    schema_version: str
    order_ref: str
    signal_date: str
    submission_date: str
    effective_date: str
    fill_date: str | None
    account_id: str
    symbol: str
    side: str
    requested_quantity: int
    filled_quantity: int
    price_raw: float | None
    fee: float
    cash_after: float
    position_after: int
    status: str
    reject_reason: str | None
    strategy_fingerprint: str
    data_manifest_sha256: str


@dataclass(frozen=True, slots=True)
class PositionAdjustment:
    schema_version: str
    as_of_date: str
    effective_date: str
    account_id: str
    symbol: str
    ratio_new_per_old: float
    rounding_mode: str
    shares_before: int
    shares_after: int
    shares_delta: int
    fractional_shares: float
    new_shares_override: int | None
    cash_in_lieu: float
    cash_after: float
    post_conversion_close: float | None
    valuation_method: str
    source_name: str
    source_url: str
    data_manifest_sha256: str


@dataclass(slots=True)
class AccountState:
    account_id: str
    as_of_date: str
    cash_available: float
    cash_pending_settlement: float = 0.0
    positions: dict[str, int] | None = None

    def __post_init__(self) -> None:
        if self.cash_available < 0:
            raise ValueError("cash_available must be non-negative")
        if self.cash_pending_settlement < 0:
            raise ValueError("cash_pending_settlement must be non-negative")
        if self.positions is None:
            self.positions = {}


@dataclass(frozen=True, slots=True)
class EquityPoint:
    date: str
    cash_available: float
    cash_pending_settlement: float
    position_value: float
    equity: float
    data_quality_flag: str


@dataclass(frozen=True, slots=True)
class PortfolioStateRow:
    schema_version: str
    as_of_date: str
    account_id: str
    symbol: str
    shares: int
    close_raw: float
    position_value: float
    cash_available: float
    cash_pending_settlement: float
    equity_total: float
    current_weight: float
    listed: bool
    tradable_next_session: bool
    data_quality_flag: str
    data_manifest_sha256: str


@dataclass(frozen=True, slots=True)
class EngineResult:
    account_id: str
    account_state: AccountState
    fills: tuple[Fill, ...]
    position_adjustments: tuple[PositionAdjustment, ...]
    equity: tuple[EquityPoint, ...]
    state_rows: tuple[PortfolioStateRow, ...]
    metrics: dict[str, float | int]
    engine_version: str
    data_manifest_sha256: str
    targets_sha256: str
