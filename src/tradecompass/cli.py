# SPDX-License-Identifier: MIT
"""Command-line entry point for freezing, running, verifying and release preparation."""

from __future__ import annotations

import argparse
import json
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .announcement_discovery import DEFAULT_DELAY, DEFAULT_MAX_ITEMS, run_discovery
from .announcement_parser import parse_announcement_file, write_candidate_outputs
from .announcement_sources import (
    BUILTIN_TRUSTED_HOSTS,
    DEFAULT_MAX_BYTES,
    DEFAULT_TIMEOUT,
    verify_candidates_file,
)
from .data import freeze_bundle
from .engine import PortfolioEngine
from .io import read_json, sha256_file, write_json
from .release import prepare_public, seal_results, verify_seal


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tradecompass",
        description="Clean, reproducible ETF daily backtest tool.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    freeze = subparsers.add_parser("freeze-data", help="freeze public daily data")
    freeze.add_argument("--symbols", required=True, help="comma-separated ETF codes")
    freeze.add_argument("--start", required=True, help="YYYY-MM-DD")
    freeze.add_argument("--end", required=True, help="YYYY-MM-DD")
    freeze.add_argument("--out", required=True, help="output bundle directory")
    freeze.add_argument("--dividends", help="optional dividend CSV to copy into bundle")
    freeze.add_argument(
        "--corporate-actions",
        help="optional official-announcement event CSV; mutually exclusive with --dividends",
    )
    freeze.add_argument("--no-verify", action="store_true", help="skip Eastmoney check")
    freeze.add_argument("--initial-cash", type=float, default=100000.0)
    freeze.add_argument("--account-id", default="DEFAULT")
    freeze.add_argument("--lot-size", type=int, default=100)
    freeze.add_argument("--commission-rate", type=float, default=0.0)
    freeze.add_argument("--min-commission", type=float, default=0.0)
    freeze.add_argument("--slippage", type=float, default=0.0)
    freeze.add_argument("--cash-yield", type=float, default=0.0)

    run = subparsers.add_parser("run", help="run a frozen backtest")
    run.add_argument("--data-manifest", required=True)
    run.add_argument("--targets", required=True)
    run.add_argument("--out", required=True)

    verify = subparsers.add_parser("verify", help="verify a result bundle")
    verify.add_argument("--bundle", required=True)
    verify.add_argument("--results", required=True)

    parse = subparsers.add_parser(
        "parse-announcements",
        help="extract candidate corporate-action fields from a local PDF/HTML file",
    )
    parse.add_argument("--input", required=True, help="local PDF, HTML or TXT file")
    parse.add_argument("--out", required=True, help="candidate output directory")
    parse.add_argument("--source-name", required=True, help="announcement source name")
    parse.add_argument("--source-url", required=True, help="announcement source URL")
    parse.add_argument("--symbol", help="optional 6-digit ETF code override")

    verify_source = subparsers.add_parser(
        "verify-announcement-source",
        help="verify announcement candidates against local originals and trusted hosts",
    )
    verify_source.add_argument("--candidates", required=True, help="candidate JSON file")
    verify_source.add_argument(
        "--source-dir",
        required=True,
        help="directory containing the local announcement files",
    )
    verify_source.add_argument(
        "--trusted-host",
        action="append",
        default=[],
        help="additional trusted host suffix; repeatable",
    )
    verify_source.add_argument(
        "--fetch",
        action="store_true",
        help="download trusted HTTPS sources and compare remote hashes",
    )
    verify_source.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    verify_source.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES)
    verify_source.add_argument("--out", required=True, help="verification report JSON")

    discover = subparsers.add_parser(
        "discover-announcements",
        help="discover announcement links from a local or trusted HTTPS index page",
    )
    discover.add_argument("--index", required=True, help="local HTML file or https index URL")
    discover.add_argument(
        "--base-url",
        help="base URL for relative links; required when --index is a local file",
    )
    discover.add_argument("--symbol", required=True, help="6-digit ETF code")
    discover.add_argument(
        "--keyword",
        action="append",
        default=[],
        help="additional title/URL keyword; repeatable",
    )
    discover.add_argument(
        "--trusted-host",
        action="append",
        default=[],
        help="additional trusted host suffix; repeatable",
    )
    discover.add_argument("--max-items", type=int, default=DEFAULT_MAX_ITEMS)
    discover.add_argument(
        "--max-pages",
        type=int,
        default=1,
        help="maximum index pages to request; --index must contain {page}",
    )
    discover.add_argument(
        "--page-start",
        type=int,
        default=1,
        help="first page number when --index contains {page}",
    )
    discover.add_argument(
        "--fetch",
        action="store_true",
        help="download discovered links through the trusted HTTPS fetcher",
    )
    discover.add_argument(
        "--source-dir",
        help="download directory; required with --fetch",
    )
    discover.add_argument("--delay", type=float, default=DEFAULT_DELAY)
    discover.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    discover.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES)
    discover.add_argument("--out", required=True, help="discovery report JSON")

    seal = subparsers.add_parser("seal-results", help="seal a result directory")
    seal.add_argument("--results", required=True)
    seal.add_argument("--key-file", required=True, help="local HMAC key file")
    seal.add_argument("--key-id", required=True, help="opaque key identifier")

    check_seal = subparsers.add_parser("verify-seal", help="verify a result seal")
    check_seal.add_argument("--results", required=True)
    check_seal.add_argument("--key-file", required=True, help="local HMAC key file")

    public = subparsers.add_parser(
        "prepare-public",
        help="prepare a policy-filtered public directory",
    )
    public.add_argument("--results", required=True)
    public.add_argument("--policy", required=True, help="release policy JSON")
    public.add_argument("--as-of", required=True, help="YYYY-MM-DD decision date")
    public.add_argument("--out", required=True, help="public output directory")
    return parser


def _freeze(args: argparse.Namespace) -> dict[str, Any]:
    symbols = list(dict.fromkeys(
        item.strip() for item in args.symbols.split(",") if item.strip()
    ))
    if not symbols:
        raise ValueError("no symbols supplied")
    return freeze_bundle(
        symbols,
        args.start,
        args.end,
        args.out,
        initial_cash=args.initial_cash,
        account_id=args.account_id,
        lot_size=args.lot_size,
        commission_rate=args.commission_rate,
        min_commission=args.min_commission,
        slippage=args.slippage,
        cash_yield=args.cash_yield,
        dividends_file=args.dividends,
        corporate_actions_file=args.corporate_actions,
        verify=not args.no_verify,
    )


def _run(args: argparse.Namespace) -> dict[str, Any]:
    engine = PortfolioEngine(args.data_manifest, args.targets)
    result = engine.run()
    paths = engine.write_outputs(result, args.out)
    return {
        "status": "PASS",
        "command": "run",
        "out": str(Path(args.out)),
        "files": [path.name for path in paths],
        "fills": len(result.fills),
        "final_equity": result.equity[-1].equity,
        "engine_version": result.engine_version,
    }


def _verify(args: argparse.Namespace) -> dict[str, Any]:
    bundle = Path(args.bundle)
    results = Path(args.results)
    manifest = read_json(results / "result_manifest.json")
    inputs = manifest["inputs"]
    expected_data_manifest = inputs["data_manifest"]["sha256"]
    expected_targets = inputs["targets"]["sha256"]
    if sha256_file(bundle / "data_manifest.json") != expected_data_manifest:
        raise ValueError("bundle data_manifest.json hash does not match result manifest")
    if sha256_file(results / "targets.csv") != expected_targets:
        raise ValueError("results/targets.csv hash does not match result manifest")

    original_outputs = {
        item["path"]: item["sha256"] for item in manifest["outputs"]["files"]
    }
    current_mismatches = sorted(
        path for path, digest in original_outputs.items()
        if not (results / path).exists() or sha256_file(results / path) != digest
    )
    if current_mismatches:
        raise ValueError(f"current result hash mismatch: {', '.join(current_mismatches)}")
    with tempfile.TemporaryDirectory() as temp_dir:
        engine = PortfolioEngine(bundle / "data_manifest.json", results / "targets.csv")
        result = engine.run()
        engine.write_outputs(result, temp_dir)
        recomputed = read_json(Path(temp_dir) / "result_manifest.json")
        recomputed_outputs = {
            item["path"]: item["sha256"] for item in recomputed["outputs"]["files"]
        }
        mismatches = sorted(
            path for path, digest in original_outputs.items()
            if recomputed_outputs.get(path) != digest
        )
        mismatches.extend(sorted(set(recomputed_outputs) - set(original_outputs)))
        if mismatches:
            raise ValueError(f"output hash mismatch: {', '.join(mismatches)}")
    return {
        "status": "PASS",
        "command": "verify",
        "bundle": str(bundle),
        "results": str(results),
        "verified_files": len(original_outputs),
        "engine_version": recomputed["engine_version"],
    }


def _parse_announcements(args: argparse.Namespace) -> dict[str, Any]:
    if args.symbol and not args.symbol.isdigit():
        raise ValueError("--symbol must be a 6-digit ETF code")
    if args.symbol and len(args.symbol) != 6:
        raise ValueError("--symbol must be a 6-digit ETF code")
    candidate = parse_announcement_file(
        args.input,
        source_name=args.source_name,
        source_url=args.source_url,
        symbol_override=args.symbol,
    )
    paths = write_candidate_outputs([candidate], args.out)
    return {
        "status": "PASS",
        "command": "parse-announcements",
        "source_file": candidate["source_file"],
        "source_type": candidate["source_type"],
        "event_type": candidate["event_type"],
        "candidate_status": candidate["status"],
        "confidence": candidate["confidence"],
        "missing_fields": candidate["missing_fields"],
        "out": str(Path(args.out)),
        "files": [path.name for path in paths],
    }


def _verify_announcement_source(args: argparse.Namespace) -> dict[str, Any]:
    trusted_hosts = tuple(dict.fromkeys([*BUILTIN_TRUSTED_HOSTS, *args.trusted_host]))
    report = verify_candidates_file(
        args.candidates,
        source_dir=args.source_dir,
        trusted_hosts=trusted_hosts,
        fetch=args.fetch,
        timeout=args.timeout,
        max_bytes=args.max_bytes,
    )
    write_json(args.out, report)
    return {
        "status": report["status"],
        "command": "verify-announcement-source",
        "candidate_count": report["candidate_count"],
        "summary": report["summary"],
        "fetch_enabled": report["fetch_enabled"],
        "out": str(Path(args.out)),
    }


def _discover_announcements(args: argparse.Namespace) -> dict[str, Any]:
    if not args.symbol.isdigit() or len(args.symbol) != 6:
        raise ValueError("--symbol must be a 6-digit ETF code")
    if args.fetch and not args.source_dir:
        raise ValueError("--source-dir is required with --fetch")
    trusted_hosts = tuple(dict.fromkeys([*BUILTIN_TRUSTED_HOSTS, *args.trusted_host]))
    report = run_discovery(
        args.index,
        base_url=args.base_url,
        symbol=args.symbol,
        keywords=tuple(args.keyword),
        trusted_hosts=trusted_hosts,
        max_items=args.max_items,
        max_pages=args.max_pages,
        page_start=args.page_start,
        fetch=args.fetch,
        source_dir=args.source_dir,
        timeout=args.timeout,
        max_bytes=args.max_bytes,
        delay=args.delay,
    )
    write_json(args.out, report)
    return {
        "status": report["status"],
        "command": "discover-announcements",
        "discovered_count": report["discovered_count"],
        "pages_fetched": report["pages_fetched"],
        "page_error_count": len(report["page_errors"]),
        "truncated": report["truncated"],
        "fetch_enabled": report["fetch_enabled"],
        "download_failures": report["download_failures"],
        "out": str(Path(args.out)),
    }


def _seal_results(args: argparse.Namespace) -> dict[str, Any]:
    return seal_results(args.results, args.key_file, args.key_id)


def _verify_seal(args: argparse.Namespace) -> dict[str, Any]:
    return verify_seal(args.results, args.key_file)


def _prepare_public(args: argparse.Namespace) -> dict[str, Any]:
    return prepare_public(args.results, args.policy, args.as_of, args.out)


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "freeze-data":
            payload = _freeze(args)
        elif args.command == "run":
            payload = _run(args)
        elif args.command == "verify":
            payload = _verify(args)
        elif args.command == "parse-announcements":
            payload = _parse_announcements(args)
        elif args.command == "verify-announcement-source":
            payload = _verify_announcement_source(args)
        elif args.command == "discover-announcements":
            payload = _discover_announcements(args)
        elif args.command == "seal-results":
            payload = _seal_results(args)
        elif args.command == "verify-seal":
            payload = _verify_seal(args)
        elif args.command == "prepare-public":
            payload = _prepare_public(args)
        else:
            raise ValueError(f"unsupported command: {args.command}")
    except Exception as exc:  # noqa: BLE001
        print(json.dumps(
            {"status": "ERROR", "command": args.command, "error": str(exc)},
            ensure_ascii=False,
            sort_keys=True,
        ))
        return 1
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    return 0 if payload.get("status") == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
