# TradeCompass Open ETF Backtest Tool

A clean, MIT-licensed scaffold for a reproducible China-listed ETF daily backtest tool.

## Repository map

This repository is the **public execution engine only**. It contains no strategy
rules, parameters, holdings, account data or reminders. The companion private
repository (`main`, access controlled by the owner) contains the account data and
the `research/` research project. Clone the two repositories as siblings:

```text
Documents\
├── tradecompass\   this repository, main: execution engine
└── <private-repo>\ private clone, main: account data + research\
```

The research code imports this engine as the `tradecompass` package, so the
sibling layout is required. Start with the private repository README and its
`research/docs/BOOTSTRAP-AGENT.md` for the full setup.

Status: **Stage 5b clean release tree**. The shared-cash engine, hand-calculated regressions, `freeze-data / run / verify` CLI, official announcement checks, in-life share conversion position adjustments, local PDF/HTML announcement candidate extraction, official announcement index discovery, announcement source verification and HMAC result sealing / delayed public-release preparation are implemented. Cross-border ETF alignment and automatic announcement discovery are still later stages. This repository contains no strategy rules, strategy parameters, private data, reminders, broker integrations or AI decision code.

## Intended workflow

1. Freeze public daily market data and corporate actions into a manifest.
2. An external strategy program writes a plain `targets.csv`.
3. The tool executes target weights against a shared cash account at the next available session open.
4. The tool writes `fills.csv`, equity, metrics, position adjustments and a result manifest.
5. A verifier recomputes the result from the frozen bundle.
6. A local HMAC seal and delayed-release policy control what may be published.

See:

- `docs/DECISION.md` — open tool / closed strategy boundary
- `docs/interface.md` — CSV and JSON data contract
- `docs/SPEC-OPEN-ETF-ENGINE-v0.1.md` — implementation specification
- `docs/PUBLISHING.md` — clean release procedure
- `docs/MULTI-ASSET-RESEARCH-ROADMAP.md` — non-breaking research extension boundary
- `docs/STAGE1-BUNDLE-FORMAT.md` — frozen input/output bundle layout
- `docs/STAGE2-CLI.md` — freeze/run/verify commands and source policy
- `docs/STAGE3-CORPORATE-ACTIONS.md` — official announcement event checks
- `docs/STAGE3B-IN-LIFE-CONVERSION.md` — in-life conversion position adjustments
- `docs/STAGE3C-ANNOUNCEMENT-PARSER.md` — local PDF/HTML announcement structuring
- `docs/STAGE4-RESULT-SEAL.md` — result sealing and delayed public release
- `docs/STAGE5-ANNOUNCEMENT-SOURCE-VERIFICATION.md` — announcement source verification
- `docs/STAGE5B-ANNOUNCEMENT-DISCOVERY.md` — official announcement index discovery
- `docs/HANDOFF.md` — repository and branch handoff notes
- `docs/HANDOFF-PROMPT.md` — paste-ready prompt for continuing on another computer

## Commands

```text
tradecompass freeze-data --symbols 510300,518880 --start YYYY-MM-DD --end YYYY-MM-DD --out bundle/
tradecompass run --data-manifest bundle/data_manifest.json --targets targets.csv --out results/
tradecompass verify --bundle bundle/ --results results/
tradecompass parse-announcements --input local.pdf --out candidates/ --source-name "..." --source-url "..."
tradecompass verify-announcement-source --candidates candidates/announcement-candidates.json --source-dir candidates/ --trusted-host FUND_COMPANY_HOST --out candidates/source-verification.json
tradecompass discover-announcements --index https://www.sse.com.cn/disclosure/index.html --symbol 510300 --out candidates/discovery.json
tradecompass seal-results --results results/ --key-file local.key --key-id KEY-ID
tradecompass verify-seal --results results/ --key-file local.key
tradecompass prepare-public --results results/ --policy policy.json --as-of YYYY-MM-DD --out public/
```

`--index` may contain a `{page}` placeholder; combine it with `--max-pages` and `--page-start` to walk a paginated official index, with cross-page deduplication.

`freeze-data` is network-enabled. `verify-announcement-source --fetch` and `discover-announcements` (HTTPS index or `--fetch`) also access the network, only through the trusted HTTPS fetcher, which enforces redirect, address, content-type and size guards and never executes downloaded content. Local-index discovery without `--fetch` is offline. All other commands are offline. `verify` checks current result hashes and recomputes outputs from the frozen bundle and the copied `targets.csv`. `parse-announcements` only produces candidates for manual review. `discover-announcements` only lists or downloads index links; run `verify-announcement-source` before parsing downloaded files. `verify-announcement-source` writes a deterministic report and never modifies candidates. `seal-results` uses a local key and never writes key material into the result seal; `prepare-public` only copies files allowed by the release policy.

## Non-goals

No account holdings, statement parsing, alert pushing, automatic order placement, minute-level matching, full-market stock selection, parameter optimization, LLM decisions, or paid market-data requirement.

## License

MIT. See `LICENSE`, `NOTICE` and `THIRD_PARTY_LICENSES.md`.
