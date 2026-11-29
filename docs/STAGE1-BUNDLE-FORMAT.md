# Stage 1 frozen bundle format

Date: 2026-11-27  
Scope: input and output files consumed by `PortfolioEngine`. This document does
not change `docs/interface.md` v0.1; it gives the Stage 1 on-disk layout.

## 1. `data_manifest.json`

Required fields:

- `schema_version`: currently `0.1`.
- `price_file`: path to `prices.csv`, relative to the manifest directory.
- `initial_cash`: starting available cash.
- `costs`: `commission_rate`, `min_commission`, `slippage`, `cash_yield`.
- `lot_size`: integer lot size, normally `100`.

Optional fields:

- `account_id`: opaque account id; otherwise taken from `targets.csv`.
- `initial_positions`: symbol-to-share map at the first calendar date.
- `dividend_file`: path to `dividends.csv`; a header-only file is valid.
- `calendar_file`: path to `calendar.csv`; if absent, the union of bar dates,
  target dates and dividend dates is used.

All monetary values are decimals, not localized strings.

## 2. `prices.csv`

One row per date and symbol:

| Field | Meaning |
|---|---|
| `date` | ISO trading date |
| `symbol` | 6-digit ETF code |
| `open`, `high`, `low`, `close` | unadjusted prices |
| `volume` | reported volume; zero means no trades |
| `tradable` | `true`/`false`; false means halted or not executable |
| `listed` | `true`/`false`; false means pre-listing |
| `limit_up`, `limit_down` | `true`/`false`; block the corresponding side |

No row means missing data. The engine never fabricates a fill price for a
missing row. Last available close may be carried forward only for valuation.

## 3. `calendar.csv`

One `date` column. It may include dates with no price rows to represent a
long holiday or source gap. Those dates are marked `missing_bar` and cannot
produce executable prices.

If supplied, the first calendar date after a signal date must equal the
target's `effective_date`; otherwise the engine rejects the target as
look-ahead-inconsistent.

## 4. `dividends.csv`

One row per cash dividend event:

| Field | Meaning |
|---|---|
| `symbol` | ETF code |
| `record_date` | shares held at this close determine entitlement |
| `ex_date` | informational; raw price is used for fills |
| `cash_payment_date` | announced payment date |
| `cash_per_share` | cash per held share |

Entitlement is fixed at the record-date close (shares held at that close).
Cash enters `cash_pending_settlement` on the ex-date close and moves to
`cash_available` on the first calendar session on or after the payment date.
It is never also counted through an adjusted-price series.

## 5. `targets.csv`

Uses the frozen `docs/interface.md` v0.1 fields. Stage 1 supports:

- `target_kind=weight` or `target_kind=shares`;
- `price_policy=next_open`;
- `cash_policy=available_only`;
- one shared-cash account;
- absolute target weights with sum `≤ 1`, never silently normalized;
- one or more target rows per signal date.

For `weight` targets, desired shares are computed from signal-date equity and
that date's unadjusted close, floored to the configured lot size. For `shares`
targets, the supplied share count is used directly. Target shares are frozen
at signal-date close and executed at the next session's open.

## 6. Output files

`PortfolioEngine.write_outputs()` writes:

| File | Meaning |
|---|---|
| `targets.csv` | byte-for-byte copy of the supplied target table for offline verification |
| `fills.csv` | one row per order terminal state, including rejected and deferred rows |
| `position-adjustments.csv` | one row per in-life share conversion applied to held positions |
| `equity.csv` | daily cash, pending cash, position value, equity, exposure, drawdown and data-quality flag |
| `portfolio_state.csv` | daily account/symbol snapshot in the frozen interface shape |
| `metrics.json` | deterministic performance and execution metrics |
| `result_manifest.json` | input hashes, output hashes, engine version and metrics |

The result manifest has no timestamp and no absolute input paths, so identical
inputs produce identical output hashes. It does not include itself. Whether the
copied `targets.csv` is published follows `docs/DECISION.md`; it is required for
offline verification but need not be public during a live observation period.

## 7. Execution guarantees

- Sells are submitted before buys; buys can use only cash actually released by
  filled sells.
- Cash never becomes negative; insufficient funds produce `rejected/margin`.
- Missing bars, zero volume, halted sessions, one-word limit-up/limit-down and
  pre-listing states are explicit; no synthetic fill price is created.
- Deferred sells keep the same `order_ref` and are retried on later sessions;
  new orders for that symbol are skipped while a deferred sell is pending.
- Dividends, cash interest and fills are applied in a fixed daily order.
- No strategy rules, parameters or signal formulas are loaded by the engine.

## 8. Stage 2 additions and remaining gaps

Stage 2 adds network data freezing in `freeze-data` and full `run` / `verify`
CLI commands; see `docs/STAGE2-CLI.md`. The engine itself still does not
implement:

- Multi-account portfolios.
- Real-market volume participation and intraday partial fills.
- Cross-border FX/NAV/IOPV alignment.
- Automatic corporate-action announcement retrieval.
