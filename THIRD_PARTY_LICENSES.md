# Third-party license audit — clean release tree

Date: 2026-11-27  
Status: **preliminary; manual upstream SPDX verification required before public release**  
Machine-readable evidence: `docs/dependency-audit.json`  
This is an engineering audit, not legal advice.

## Runtime dependencies

| Package | Declared range | Observed version | License metadata | Notes |
|---|---|---:|---|---|
| pandas | `>=2,<3` | 2.3.3 | BSD 3-Clause | Legacy `License` field contains full BSD text; verify upstream SPDX. |
| numpy | `>=1.26` | 2.5.5 | `BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0` | Modern SPDX expression. |
| exchange-calendars | `>=4.5` | 4.13.3 | Apache-2.0 | Modern SPDX expression. |

## Development dependencies

| Package | Declared range | Observed version | License metadata | Notes |
|---|---|---:|---|---|
| pytest | `>=8` | 9.2.0 | MIT | Test runner only. |
| ruff | `>=0.5` | 0.17.6 | MIT | Linter only. |

## Optional announcement parsing dependencies

Installed only with `pip install -e '.[announcements]'`. Core runtime does not
import these packages.

| Package | Declared range | Observed version | License metadata | Notes |
|---|---|---:|---|---|
| pdfplumber | `>=0.11,<1` | 0.11.11 | MIT classifier | Local PDF text extraction only; verify upstream SPDX. |
| pdfminer.six | transitive | 20260107 | `License-Expression: MIT` | pdfplumber text-extraction backend. |

## Excluded from this clean tree

- SimpleQuant / Backtrader and any GPLv3 backtest core.
- AKShare, BaoStock, efinance, optional TDX packages and old data-source wrappers.
- Legacy broker/statement PDF parsing, notification, scheduler, plotting, broker mapping and GUI packages; local fund-announcement text extraction is optional and separately audited above.
- Any vendored third-party JavaScript or copied source file.
- Any private repository submodule, dependency or import.

## Remaining publication checks

1. Verify upstream SPDX for pandas and any dependency whose metadata uses a legacy `License` field or classifier only.
2. Add `# SPDX-License-Identifier: MIT` to every retained Python source file.
3. Re-run the dependency audit after any `pyproject.toml` change.
4. Publish from a clean root commit; do not include old git history or ignored workspace directories.
