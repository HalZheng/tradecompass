# SPDX-License-Identifier: MIT
"""Synthetic tests for announcement source verification."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from tradecompass.announcement_sources import (
    BUILTIN_TRUSTED_HOSTS,
    SourceVerificationError,
    _resolve_public_addresses,
    _TrustedRedirectHandler,
    candidate_list,
    validate_source_url,
    verify_candidate,
    verify_candidates,
    verify_candidates_file,
)
from tradecompass.cli import main

PDF_BYTES = b"%PDF-1.7\nsynthetic announcement\n"


def make_candidate(
    tmp_path: Path,
    *,
    content: bytes = PDF_BYTES,
    url: str = "https://www.sse.com.cn/disclosure/a.pdf",
    name: str = "a.pdf",
) -> dict[str, str]:
    (tmp_path / name).write_bytes(content)
    return {
        "source_file": name,
        "source_url": url,
        "source_sha256": hashlib.sha256(content).hexdigest(),
    }


def fake_fetcher(payload: bytes, content_type: str = "application/pdf"):
    def fetch(url, trusted_hosts, *, timeout, max_bytes):
        return payload, content_type

    return fetch


def test_offline_verification_passes(tmp_path: Path) -> None:
    candidate = make_candidate(tmp_path)
    result = verify_candidate(
        candidate, source_dir=tmp_path, trusted_hosts=BUILTIN_TRUSTED_HOSTS
    )
    assert result["status"] == "verified_offline"
    assert result["host"] == "www.sse.com.cn"
    assert result["host_trusted"] is True
    assert result["local_file_status"] == "ok"
    assert result["remote_status"] == "not_requested"
    assert result["reasons"] == []


def test_local_hash_mismatch_fails(tmp_path: Path) -> None:
    candidate = make_candidate(tmp_path)
    candidate["source_sha256"] = "0" * 64
    result = verify_candidate(
        candidate, source_dir=tmp_path, trusted_hosts=BUILTIN_TRUSTED_HOSTS
    )
    assert result["status"] == "failed"
    assert result["local_file_status"] == "hash_mismatch"
    assert "local source hash does not match source_sha256" in result["reasons"]


def test_untrusted_host_fails(tmp_path: Path) -> None:
    candidate = make_candidate(tmp_path, url="https://example.com/a.pdf")
    result = verify_candidate(
        candidate, source_dir=tmp_path, trusted_hosts=BUILTIN_TRUSTED_HOSTS
    )
    assert result["status"] == "failed"
    assert result["host_trusted"] is False
    assert "host is not trusted: example.com" in result["reasons"]


def test_fetch_remote_match(tmp_path: Path) -> None:
    candidate = make_candidate(tmp_path)
    result = verify_candidate(
        candidate,
        source_dir=tmp_path,
        trusted_hosts=BUILTIN_TRUSTED_HOSTS,
        fetch=True,
        fetcher=fake_fetcher(PDF_BYTES),
    )
    assert result["status"] == "verified_remote"
    assert result["remote_status"] == "ok"
    assert result["remote_sha256"] == hashlib.sha256(PDF_BYTES).hexdigest()
    assert result["remote_bytes"] == len(PDF_BYTES)
    assert result["remote_content_type"] == "application/pdf"


def test_fetch_remote_mismatch(tmp_path: Path) -> None:
    candidate = make_candidate(tmp_path)
    result = verify_candidate(
        candidate,
        source_dir=tmp_path,
        trusted_hosts=BUILTIN_TRUSTED_HOSTS,
        fetch=True,
        fetcher=fake_fetcher(b"different bytes"),
    )
    assert result["status"] == "failed"
    assert result["remote_status"] == "hash_mismatch"
    assert "remote source hash does not match source_sha256" in result["reasons"]


def test_fetch_skipped_for_untrusted_host(tmp_path: Path) -> None:
    candidate = make_candidate(tmp_path, url="https://example.com/a.pdf")

    def fail_fetcher(*args, **kwargs):
        raise AssertionError("untrusted hosts must not be fetched")

    result = verify_candidate(
        candidate,
        source_dir=tmp_path,
        trusted_hosts=BUILTIN_TRUSTED_HOSTS,
        fetch=True,
        fetcher=fail_fetcher,
    )
    assert result["status"] == "failed"
    assert result["remote_status"] == "skipped"
    assert "remote fetch skipped: source_url is not trusted" in result["reasons"]


@pytest.mark.parametrize(
    "url",
    [
        "http://www.sse.com.cn/a.pdf",
        "https://user:pass@www.sse.com.cn/a.pdf",
        "https://www.sse.com.cn:8443/a.pdf",
        "https://example.com/a.pdf",
        "https://sse.com.cn.evil.example/a.pdf",
    ],
)
def test_validate_source_url_rejects(url: str) -> None:
    with pytest.raises(SourceVerificationError):
        validate_source_url(url, BUILTIN_TRUSTED_HOSTS)


def test_validate_source_url_accepts_subdomain() -> None:
    host = validate_source_url("https://sub.sse.com.cn/a.pdf", BUILTIN_TRUSTED_HOSTS)
    assert host == "sub.sse.com.cn"


def test_source_file_traversal_rejected(tmp_path: Path) -> None:
    candidate = make_candidate(tmp_path)
    candidate["source_file"] = "../a.pdf"
    result = verify_candidate(
        candidate, source_dir=tmp_path, trusted_hosts=BUILTIN_TRUSTED_HOSTS
    )
    assert result["status"] == "failed"
    assert result["local_file_status"] == "invalid"


def test_candidate_list_accepts_wrapped_and_single() -> None:
    assert candidate_list({"candidates": [{"a": 1}]}) == [{"a": 1}]
    assert candidate_list({"a": 1}) == [{"a": 1}]
    with pytest.raises(SourceVerificationError):
        candidate_list([])


def test_report_summary_is_deterministic(tmp_path: Path) -> None:
    candidate = make_candidate(tmp_path)
    report = verify_candidates(
        [candidate], source_dir=tmp_path, trusted_hosts=BUILTIN_TRUSTED_HOSTS
    )
    assert report["status"] == "PASS"
    assert report["candidate_count"] == 1
    assert report["summary"] == {"verified": 1, "failed": 0}
    assert report["trusted_hosts"] == sorted(BUILTIN_TRUSTED_HOSTS)
    assert report["fetch_enabled"] is False


def test_verify_candidates_file_accepts_single_candidate(tmp_path: Path) -> None:
    candidate = make_candidate(tmp_path)
    path = tmp_path / "single.json"
    path.write_text(json.dumps(candidate), encoding="utf-8")
    report = verify_candidates_file(
        path, source_dir=tmp_path, trusted_hosts=BUILTIN_TRUSTED_HOSTS
    )
    assert report["candidate_count"] == 1
    assert report["status"] == "PASS"


def test_cli_writes_report_and_exit_codes(tmp_path: Path, capsys) -> None:
    candidate = make_candidate(tmp_path)
    candidates_path = tmp_path / "candidates.json"
    candidates_path.write_text(
        json.dumps({"schema_version": "0.1", "candidates": [candidate]}),
        encoding="utf-8",
    )
    out = tmp_path / "report.json"
    argv = [
        "verify-announcement-source",
        "--candidates",
        str(candidates_path),
        "--source-dir",
        str(tmp_path),
        "--out",
        str(out),
    ]
    assert main(argv) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["status"] == "PASS"
    assert str(tmp_path) not in out.read_text(encoding="utf-8")

    candidate["source_url"] = "https://example.com/a.pdf"
    candidates_path.write_text(
        json.dumps({"schema_version": "0.1", "candidates": [candidate]}),
        encoding="utf-8",
    )
    assert main(argv) == 1
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["status"] == "FAIL"
    assert '"status": "FAIL"' in capsys.readouterr().out


def test_redirect_handler_blocks_untrusted_host() -> None:
    handler = _TrustedRedirectHandler(BUILTIN_TRUSTED_HOSTS)
    with pytest.raises(SourceVerificationError):
        handler.redirect_request(
            None, None, 302, "Found", {}, "https://example.com/a.pdf"
        )


def test_resolve_public_addresses_rejects_loopback() -> None:
    with pytest.raises(SourceVerificationError):
        _resolve_public_addresses("localhost")
