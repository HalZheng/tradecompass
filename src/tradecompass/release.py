# SPDX-License-Identifier: MIT
"""Deterministic result sealing and delayed public-release preparation."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import date
from pathlib import Path
from typing import Any

from .io import read_json, sha256_file, write_json
from .report import file_manifest

ALLOWED_PUBLIC_FILES = {
    "targets.csv",
    "fills.csv",
    "position-adjustments.csv",
    "equity.csv",
    "portfolio_state.csv",
    "metrics.json",
    "result_manifest.json",
    "RESULT-SEAL.json",
}
POLICY_FIELDS = [
    "schema_version",
    "policy_id",
    "visibility",
    "embargo_until",
    "public_files",
    "aggregate_fields",
    "allow_target_table",
]


def _canonical_bytes(payload: dict[str, Any]) -> bytes:
    return json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _hmac_hex(key: bytes, payload: dict[str, Any]) -> str:
    return hmac.new(key, _canonical_bytes(payload), hashlib.sha256).hexdigest()


def _key_bytes(key_file: str | Path) -> bytes:
    key = Path(key_file).read_bytes()
    if not key:
        raise ValueError("key file must not be empty")
    return key


def _result_outputs(results: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    manifest = read_json(results / "result_manifest.json")
    outputs = sorted(manifest["outputs"]["files"], key=lambda item: item["path"])
    for item in outputs:
        path = results / item["path"]
        if not path.is_file() or sha256_file(path) != item["sha256"]:
            raise ValueError(f"result hash mismatch: {item['path']}")
    return manifest, outputs


def _seal_payload(
    seal: dict[str, Any],
    outputs: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "schema_version": seal["schema_version"],
        "seal_type": seal["seal_type"],
        "key_id": seal["key_id"],
        "engine_version": seal["engine_version"],
        "data_manifest_sha256": seal["data_manifest_sha256"],
        "targets_sha256": seal["targets_sha256"],
        "result_manifest_sha256": seal["result_manifest_sha256"],
        "outputs": outputs,
    }


def seal_results(
    results_dir: str | Path,
    key_file: str | Path,
    key_id: str,
) -> dict[str, Any]:
    """Create an HMAC-SHA256 result seal from the current result manifest."""

    if not key_id.strip():
        raise ValueError("key_id must not be empty")
    results = Path(results_dir)
    manifest, outputs = _result_outputs(results)
    inputs = manifest["inputs"]
    payload = {
        "schema_version": "0.1",
        "seal_type": "hmac-sha256",
        "key_id": key_id.strip(),
        "engine_version": manifest["engine_version"],
        "data_manifest_sha256": inputs["data_manifest"]["sha256"],
        "targets_sha256": inputs["targets"]["sha256"],
        "result_manifest_sha256": sha256_file(results / "result_manifest.json"),
        "outputs": outputs,
    }
    key = _key_bytes(key_file)
    seal = dict(payload)
    seal["signed_payload_sha256"] = hashlib.sha256(_canonical_bytes(payload)).hexdigest()
    seal["seal"] = _hmac_hex(key, payload)
    seal_path = results / "RESULT-SEAL.json"
    write_json(seal_path, seal)
    return {
        "status": "PASS",
        "command": "seal-results",
        "seal_file": seal_path.name,
        "key_id": seal["key_id"],
        "sealed_outputs": len(outputs),
        "result_manifest_sha256": seal["result_manifest_sha256"],
    }


def verify_seal(results_dir: str | Path, key_file: str | Path) -> dict[str, Any]:
    """Verify output hashes and recompute the HMAC-SHA256 result seal."""

    results = Path(results_dir)
    seal_path = results / "RESULT-SEAL.json"
    seal = read_json(seal_path)
    manifest, outputs = _result_outputs(results)
    if seal["result_manifest_sha256"] != sha256_file(results / "result_manifest.json"):
        raise ValueError("result_manifest.json hash does not match seal")
    if seal["engine_version"] != manifest["engine_version"]:
        raise ValueError("engine version does not match seal")
    inputs = manifest["inputs"]
    if seal["data_manifest_sha256"] != inputs["data_manifest"]["sha256"]:
        raise ValueError("data manifest hash does not match seal")
    if seal["targets_sha256"] != inputs["targets"]["sha256"]:
        raise ValueError("targets hash does not match seal")
    if seal["outputs"] != outputs:
        raise ValueError("current output manifest does not match seal")
    payload = _seal_payload(seal, outputs)
    expected = _hmac_hex(_key_bytes(key_file), payload)
    if not hmac.compare_digest(expected, seal["seal"]):
        raise ValueError("seal verification failed")
    return {
        "status": "PASS",
        "command": "verify-seal",
        "key_id": seal["key_id"],
        "verified_outputs": len(outputs),
        "result_manifest_sha256": seal["result_manifest_sha256"],
    }


def _load_policy(path: str | Path) -> dict[str, Any]:
    policy = read_json(path)
    missing = [field for field in POLICY_FIELDS if field not in policy]
    if missing:
        raise ValueError(f"release policy missing fields: {', '.join(missing)}")
    if policy["visibility"] not in {"private", "aggregate_only", "public"}:
        raise ValueError(f"unsupported visibility: {policy['visibility']}")
    if not isinstance(policy["public_files"], list):
        raise ValueError("public_files must be a list")
    if not isinstance(policy["aggregate_fields"], list):
        raise ValueError("aggregate_fields must be a list")
    date.fromisoformat(policy["embargo_until"])
    return policy


def _safe_public_name(name: str) -> bool:
    return (
        isinstance(name, str)
        and name in ALLOWED_PUBLIC_FILES
        and Path(name).name == name
        and "/" not in name
        and "\\" not in name
    )


def prepare_public(
    results_dir: str | Path,
    policy_file: str | Path,
    as_of: str,
    out_dir: str | Path,
) -> dict[str, Any]:
    """Create a policy-filtered public directory with no absolute paths."""

    results = Path(results_dir)
    target_dir = Path(out_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    policy = _load_policy(policy_file)
    as_of_day = date.fromisoformat(as_of)
    embargo_day = date.fromisoformat(policy["embargo_until"])
    manifest, _ = _result_outputs(results)
    metrics_path = results / "metrics.json"
    metrics = read_json(metrics_path) if metrics_path.is_file() else {}
    requested = list(policy["public_files"])
    published: list[str] = []
    withheld: list[str] = []
    aggregate_metrics: dict[str, Any] = {}
    if policy["visibility"] == "private" or as_of_day < embargo_day:
        release_status = "withheld"
        withheld = [name for name in requested if isinstance(name, str)]
    elif policy["visibility"] == "aggregate_only":
        release_status = "aggregate_only"
        aggregate_metrics = {
            field: metrics[field]
            for field in policy["aggregate_fields"]
            if field in metrics
        }
        withheld = [name for name in requested if isinstance(name, str)]
    else:
        release_status = "public"
        for name in requested:
            if not _safe_public_name(name):
                withheld.append(str(name))
                continue
            if name == "targets.csv" and not policy["allow_target_table"]:
                withheld.append(name)
                continue
            source = results / name
            if not source.is_file():
                withheld.append(name)
                continue
            (target_dir / name).write_bytes(source.read_bytes())
            published.append(name)

    inputs = manifest["inputs"]
    public_manifest = {
        "schema_version": "0.1",
        "policy_id": policy["policy_id"],
        "visibility": policy["visibility"],
        "embargo_until": policy["embargo_until"],
        "as_of": as_of,
        "release_status": release_status,
        "engine_version": manifest["engine_version"],
        "data_manifest_sha256": inputs["data_manifest"]["sha256"],
        "targets_sha256": inputs["targets"]["sha256"],
        "result_manifest_sha256": sha256_file(results / "result_manifest.json"),
        "published_files": file_manifest(target_dir, published),
        "withheld_files": sorted(set(withheld)),
        "aggregate_metrics": aggregate_metrics,
    }
    write_json(target_dir / "public-manifest.json", public_manifest)
    return {
        "status": "PASS",
        "command": "prepare-public",
        "release_status": release_status,
        "out": str(target_dir),
        "published_files": published,
        "withheld_files": sorted(set(withheld)),
        "aggregate_metric_fields": sorted(aggregate_metrics),
    }
