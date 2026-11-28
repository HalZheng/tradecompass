# SPDX-License-Identifier: MIT
"""Verify announcement candidates against local originals and trusted HTTPS hosts."""

from __future__ import annotations

import hashlib
import ipaddress
import socket
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .io import read_json, write_json

SCHEMA_VERSION = "0.1"
BUILTIN_TRUSTED_HOSTS = (
    "sse.com.cn",
    "szse.cn",
    "cninfo.com.cn",
    "csrc.gov.cn",
)
ALLOWED_CONTENT_TYPES = {
    "application/pdf",
    "text/html",
    "text/plain",
    "application/octet-stream",
}
DEFAULT_TIMEOUT = 20.0
DEFAULT_MAX_BYTES = 20 * 1024 * 1024
VERIFIED_STATUSES = {"verified_offline", "verified_remote"}
Fetcher = Callable[..., tuple[bytes, str]]


class SourceVerificationError(ValueError):
    """Raised when a candidate source cannot be safely verified."""


def normalize_host(value: str) -> str:
    return value.strip().lower().rstrip(".")


def host_is_trusted(host: str, trusted_hosts: Sequence[str]) -> bool:
    normalized = normalize_host(host)
    for item in trusted_hosts:
        suffix = normalize_host(item).lstrip(".")
        if normalized == suffix or normalized.endswith("." + suffix):
            return True
    return False


def validate_source_url(url: str, trusted_hosts: Sequence[str]) -> str:
    """Return the normalized host when a URL is an acceptable official source."""
    parts = urlsplit(url.strip())
    if parts.scheme != "https":
        raise SourceVerificationError("source_url must use https")
    if parts.username or parts.password:
        raise SourceVerificationError("source_url must not contain credentials")
    host = normalize_host(parts.hostname or "")
    if not host:
        raise SourceVerificationError("source_url must contain a host")
    try:
        port = parts.port
    except ValueError as exc:
        raise SourceVerificationError("source_url has an invalid port") from exc
    if port not in (None, 443):
        raise SourceVerificationError("source_url must use the default https port")
    if not host_is_trusted(host, trusted_hosts):
        raise SourceVerificationError(f"host is not trusted: {host}")
    return host


def _resolve_public_addresses(host: str) -> None:
    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise SourceVerificationError(f"cannot resolve host: {host}") from exc
    addresses = {info[4][0].split("%", 1)[0] for info in infos}
    if not addresses:
        raise SourceVerificationError(f"cannot resolve host: {host}")
    for address in addresses:
        if not ipaddress.ip_address(address).is_global:
            raise SourceVerificationError(
                f"host resolves to a non-public address: {host}"
            )


class _TrustedRedirectHandler(HTTPRedirectHandler):
    def __init__(self, trusted_hosts: Sequence[str]) -> None:
        super().__init__()
        self.trusted_hosts = tuple(trusted_hosts)

    def redirect_request(
        self,
        req: Any,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> Any:
        host = validate_source_url(newurl, self.trusted_hosts)
        _resolve_public_addresses(host)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _content_type(value: str) -> str:
    content_type = value.split(";", 1)[0].strip().lower()
    if content_type and content_type not in ALLOWED_CONTENT_TYPES:
        raise SourceVerificationError(f"unsupported content type: {content_type}")
    return content_type


def fetch_source_bytes(
    url: str,
    trusted_hosts: Sequence[str],
    *,
    timeout: float = DEFAULT_TIMEOUT,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> tuple[bytes, str]:
    """Download a trusted HTTPS source with redirect, size and type guards."""
    host = validate_source_url(url, trusted_hosts)
    _resolve_public_addresses(host)
    request = Request(url, headers={"User-Agent": "tradecompass-open-etf/0.1"})
    opener = build_opener(_TrustedRedirectHandler(trusted_hosts))
    with opener.open(request, timeout=timeout) as response:
        final_host = validate_source_url(response.geturl(), trusted_hosts)
        _resolve_public_addresses(final_host)
        content_type = _content_type(response.headers.get("Content-Type", ""))
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = response.read(64 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise SourceVerificationError(f"source exceeds max_bytes ({max_bytes})")
            chunks.append(chunk)
    return b"".join(chunks), content_type


def candidate_list(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, dict) and isinstance(payload.get("candidates"), list):
        items = payload["candidates"]
    elif isinstance(payload, dict):
        items = [payload]
    else:
        raise SourceVerificationError("candidates JSON must be an object")
    candidates = [item for item in items if isinstance(item, dict)]
    if not candidates:
        raise SourceVerificationError("candidates JSON contains no candidate objects")
    return candidates


def _host_from_url(url: str) -> str:
    try:
        return normalize_host(urlsplit(url).hostname or "")
    except ValueError:
        return ""


def _local_source_status(
    candidate: dict[str, Any],
    source_dir: Path,
) -> tuple[str, list[str], Path | None]:
    source_file = str(candidate.get("source_file") or "").strip()
    expected = str(candidate.get("source_sha256") or "").strip().lower()
    if not source_file:
        return "missing", ["source_file is empty"], None
    relative = Path(source_file)
    if relative.is_absolute() or ".." in relative.parts:
        return "invalid", ["source_file must be a relative path without '..'"], None
    path = source_dir / relative
    if not path.is_file():
        return "missing", ["local source file is missing"], None
    if not expected:
        return "missing_hash", ["source_sha256 is empty"], path
    actual = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual != expected:
        return "hash_mismatch", ["local source hash does not match source_sha256"], path
    return "ok", [], path


def verify_candidate(
    candidate: dict[str, Any],
    *,
    source_dir: str | Path,
    trusted_hosts: Sequence[str],
    fetch: bool = False,
    fetcher: Fetcher | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> dict[str, Any]:
    """Verify one candidate without modifying it or the source file."""
    source_url = str(candidate.get("source_url") or "").strip()
    source_file = str(candidate.get("source_file") or "").strip()
    expected_sha = str(candidate.get("source_sha256") or "").strip().lower()
    local_status, reasons, local_path = _local_source_status(candidate, Path(source_dir))

    host = _host_from_url(source_url)
    host_trusted = False
    if not source_url:
        reasons.append("source_url is empty")
    else:
        try:
            host = validate_source_url(source_url, trusted_hosts)
            host_trusted = True
        except SourceVerificationError as exc:
            reasons.append(str(exc))

    remote_status = "not_requested"
    remote_sha = ""
    remote_bytes: int | None = None
    remote_content_type = ""
    if fetch:
        if not host_trusted:
            remote_status = "skipped"
            reasons.append("remote fetch skipped: source_url is not trusted")
        else:
            try:
                payload, remote_content_type = (fetcher or fetch_source_bytes)(
                    source_url,
                    trusted_hosts,
                    timeout=timeout,
                    max_bytes=max_bytes,
                )
                remote_bytes = len(payload)
                remote_sha = hashlib.sha256(payload).hexdigest()
                local_sha = (
                    hashlib.sha256(local_path.read_bytes()).hexdigest()
                    if local_path is not None
                    else ""
                )
                if expected_sha and remote_sha != expected_sha:
                    remote_status = "hash_mismatch"
                    reasons.append("remote source hash does not match source_sha256")
                elif local_status == "ok" and local_sha and remote_sha != local_sha:
                    remote_status = "hash_mismatch"
                    reasons.append("remote source differs from local source")
                elif local_status != "ok":
                    remote_status = "local_unavailable"
                    reasons.append("remote source fetched but local source is not usable")
                else:
                    remote_status = "ok"
            except Exception as exc:  # noqa: BLE001
                remote_status = "fetch_failed"
                reasons.append(f"remote fetch failed: {exc}")

    verified = local_status == "ok" and host_trusted
    if fetch:
        verified = verified and remote_status == "ok"
    status = "failed"
    if verified:
        status = "verified_remote" if fetch else "verified_offline"

    return {
        "source_file": source_file,
        "source_url": source_url,
        "source_sha256": expected_sha,
        "host": host,
        "host_trusted": host_trusted,
        "local_file_status": local_status,
        "remote_status": remote_status,
        "remote_sha256": remote_sha,
        "remote_bytes": remote_bytes,
        "remote_content_type": remote_content_type,
        "status": status,
        "reasons": reasons,
    }


def verify_candidates(
    candidates: Sequence[dict[str, Any]],
    *,
    source_dir: str | Path,
    trusted_hosts: Sequence[str],
    fetch: bool = False,
    fetcher: Fetcher | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> dict[str, Any]:
    results = [
        verify_candidate(
            candidate,
            source_dir=source_dir,
            trusted_hosts=trusted_hosts,
            fetch=fetch,
            fetcher=fetcher,
            timeout=timeout,
            max_bytes=max_bytes,
        )
        for candidate in candidates
    ]
    verified = sum(1 for item in results if item["status"] in VERIFIED_STATUSES)
    failed = len(results) - verified
    return {
        "schema_version": SCHEMA_VERSION,
        "candidate_count": len(results),
        "fetch_enabled": fetch,
        "trusted_hosts": sorted({normalize_host(host) for host in trusted_hosts}),
        "summary": {"verified": verified, "failed": failed},
        "status": "PASS" if failed == 0 else "FAIL",
        "results": results,
    }


def verify_candidates_file(
    candidates_path: str | Path,
    *,
    source_dir: str | Path,
    trusted_hosts: Sequence[str],
    fetch: bool = False,
    fetcher: Fetcher | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> dict[str, Any]:
    return verify_candidates(
        candidate_list(read_json(candidates_path)),
        source_dir=source_dir,
        trusted_hosts=trusted_hosts,
        fetch=fetch,
        fetcher=fetcher,
        timeout=timeout,
        max_bytes=max_bytes,
    )


def write_verification_report(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)
