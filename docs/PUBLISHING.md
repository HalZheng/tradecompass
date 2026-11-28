# Clean release procedure

Date: 2026-11-27

This directory is an allowlist-generated clean release tree. It is **not** a copy of the old working directory and does not contain old git history.

## Inclusion rule

Include only:

- `LICENSE`, `NOTICE`, `THIRD_PARTY_LICENSES.md`, `README.md`, `pyproject.toml`, `.gitignore`
- `docs/DECISION.md`, `docs/interface.md`, `docs/SPEC-OPEN-ETF-ENGINE-v0.1.md`, `docs/MULTI-ASSET-RESEARCH-ROADMAP.md`, `docs/STAGE1-BUNDLE-FORMAT.md`, `docs/STAGE2-CLI.md`, `docs/STAGE3-CORPORATE-ACTIONS.md`, `docs/STAGE3B-IN-LIFE-CONVERSION.md`, `docs/STAGE3C-ANNOUNCEMENT-PARSER.md`, `docs/STAGE4-RESULT-SEAL.md`, `docs/STAGE5-ANNOUNCEMENT-SOURCE-VERIFICATION.md`, `docs/STAGE5B-ANNOUNCEMENT-DISCOVERY.md`, `docs/HANDOFF.md`, `docs/HANDOFF-PROMPT.md`, `docs/PUBLISHING.md`, `docs/dependency-audit.json`, `docs/RELEASE-MANIFEST.json`
- `src/tradecompass/` minimal scaffold
- `tests/` synthetic and static verification tests

Exclude:

- old strategy, signal, research, reminder, account/statement, notification and broker modules
- old configuration examples and research reports
- private paths, private repository names, real holdings, real amounts and credentials
- ignored workspace directories and old git objects

## Release steps

1. Run `pytest` and the static clean-tree checks.
2. Verify every Python file has `# SPDX-License-Identifier: MIT`.
3. Verify `pyproject.toml` contains only approved dependencies.
4. Verify no GPLv3 backtest core, private import or private path exists.
5. Generate `docs/RELEASE-MANIFEST.json` after all files are final.
6. Seal result bundles with `seal-results` and verify with `verify-seal` before any release.
7. Use `prepare-public` with an explicit embargo policy; never publish the whole `results/` directory.
8. Initialize a new clean root commit in a separate publish repository, or use `git archive` from that clean commit.
9. Do not push the old history.
10. Do not package the current legacy working directory.

## Important

Project data directories such as `.workbuddy/` are not part of this release tree. They must not be deleted from the legacy workspace, and they must not be included in the public artifact.
