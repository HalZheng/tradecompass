# SPDX-License-Identifier: MIT
"""Tests for HMAC result sealing and delayed public-release preparation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from tradecompass.io import read_json, sha256_file, write_json
from tradecompass.report import file_manifest

from tradecompass.cli import main

OUTPUT_NAMES = [
    "targets.csv",
    "fills.csv",
    "position-adjustments.csv",
    "equity.csv",
    "portfolio_state.csv",
    "metrics.json",
]


def _make_results(root: Path) -> None:
    root.mkdir()
    (root / "targets.csv").write_text("schema_version\n0.1\n", encoding="utf-8")
    (root / "fills.csv").write_text("order_ref\nnone\n", encoding="utf-8")
    (root / "position-adjustments.csv").write_text(
        "schema_version\n0.1\n", encoding="utf-8"
    )
    (root / "equity.csv").write_text("date,equity\n2026-01-05,10000\n", encoding="utf-8")
    (root / "portfolio_state.csv").write_text(
        "as_of_date,symbol\n2026-01-05,510300\n", encoding="utf-8"
    )
    write_json(root / "metrics.json", {
        "annualized_return": 0.1234,
        "max_drawdown": -0.05,
        "fees": 0.0,
    })
    manifest = {
        "schema_version": "0.1",
        "engine_version": "0.1.0",
        "inputs": {
            "data_manifest": {
                "path": "data_manifest.json",
                "sha256": "0" * 64,
            },
            "targets": {
                "path": "targets.csv",
                "sha256": sha256_file(root / "targets.csv"),
            },
        },
        "declared_hashes": {
            "data_manifest": "0" * 64,
            "targets": sha256_file(root / "targets.csv"),
        },
        "outputs": file_manifest(root, OUTPUT_NAMES),
        "metrics": read_json(root / "metrics.json"),
    }
    write_json(root / "result_manifest.json", manifest)


def _policy(path: Path, **overrides: Any) -> None:
    payload: dict[str, Any] = {
        "schema_version": "0.1",
        "policy_id": "SYNTHETIC-POLICY",
        "visibility": "public",
        "embargo_until": "2026-12-31",
        "public_files": ["metrics.json", "targets.csv"],
        "aggregate_fields": ["annualized_return", "max_drawdown"],
        "allow_target_table": False,
    }
    payload.update(overrides)
    write_json(path, payload)


def test_seal_verify_and_tamper_detection(tmp_path: Path) -> None:
    results = tmp_path / "results"
    _make_results(results)
    key = tmp_path / "hmac.key"
    key.write_bytes(b"synthetic-key")
    seal_code = main([
        "seal-results",
        "--results", str(results),
        "--key-file", str(key),
        "--key-id", "KEY-SYNTH",
    ])
    assert seal_code == 0
    assert (results / "RESULT-SEAL.json").is_file()
    verify_code = main([
        "verify-seal",
        "--results", str(results),
        "--key-file", str(key),
    ])
    assert verify_code == 0

    with (results / "metrics.json").open("a", encoding="utf-8") as handle:
        handle.write("\n")
    tamper_code = main([
        "verify-seal",
        "--results", str(results),
        "--key-file", str(key),
    ])
    assert tamper_code == 1


def test_prepare_public_withholds_before_embargo(tmp_path: Path) -> None:
    results = tmp_path / "results"
    _make_results(results)
    policy = tmp_path / "policy.json"
    _policy(policy, embargo_until="2026-12-31")
    out = tmp_path / "public-before"
    code = main([
        "prepare-public",
        "--results", str(results),
        "--policy", str(policy),
        "--as-of", "2026-11-27",
        "--out", str(out),
    ])
    assert code == 0
    payload = read_json(out / "public-manifest.json")
    assert payload["release_status"] == "withheld"
    assert payload["published_files"]["files"] == []
    assert "targets.csv" in payload["withheld_files"]
    assert not (out / "metrics.json").exists()
    assert not (out / "targets.csv").exists()


def test_prepare_public_aggregate_only_after_embargo(tmp_path: Path) -> None:
    results = tmp_path / "results"
    _make_results(results)
    policy = tmp_path / "policy.json"
    _policy(
        policy,
        visibility="aggregate_only",
        embargo_until="2026-01-01",
        public_files=["metrics.json", "fills.csv"],
    )
    out = tmp_path / "public-aggregate"
    code = main([
        "prepare-public",
        "--results", str(results),
        "--policy", str(policy),
        "--as-of", "2026-11-27",
        "--out", str(out),
    ])
    assert code == 0
    payload = read_json(out / "public-manifest.json")
    assert payload["release_status"] == "aggregate_only"
    assert payload["aggregate_metrics"]["annualized_return"] == 0.1234
    assert payload["published_files"]["files"] == []
    assert not (out / "fills.csv").exists()
    assert not (out / "targets.csv").exists()


def test_prepare_public_filters_targets_and_path_traversal(tmp_path: Path) -> None:
    results = tmp_path / "results"
    _make_results(results)
    policy = tmp_path / "policy.json"
    _policy(
        policy,
        visibility="public",
        embargo_until="2026-01-01",
        public_files=["metrics.json", "result_manifest.json", "targets.csv", "../private"],
    )
    out = tmp_path / "public-after"
    code = main([
        "prepare-public",
        "--results", str(results),
        "--policy", str(policy),
        "--as-of", "2026-11-27",
        "--out", str(out),
    ])
    assert code == 0
    payload = read_json(out / "public-manifest.json")
    assert payload["release_status"] == "public"
    assert (out / "metrics.json").is_file()
    assert (out / "result_manifest.json").is_file()
    assert not (out / "targets.csv").exists()
    assert "targets.csv" in payload["withheld_files"]
    assert "../private" in payload["withheld_files"]
