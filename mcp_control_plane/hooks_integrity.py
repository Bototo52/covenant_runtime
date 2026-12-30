#!/usr/bin/env python3
"""Signed hook verification and runtime manifest integrity (stdlib-only).

Provides two fail-closed cryptographic controls for the Earthling Covenant exogenous stack:
  1. Runtime Hook Manifest Integrity:
     Signs and verifies SHA-256 digests of the exogenous runtime hook files using HMAC-SHA256.
     Prevents silent modification or substitution of hook code on disk.
  2. Per-Request Hook Signing & Anti-Replay Verification:
     Signs every proxy -> governance server HTTP request over
     (version, method, path, key_id, timestamp, nonce, sha256(raw_body)) using HMAC-SHA256,
     enforcing constant-time verification, bounded clock skew, and persistent single-use nonces.

Standard library only (Python 3.12+).
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

SIG_VERSION = "v1"
MANIFEST_VERSION = 1
DEFAULT_MAX_SKEW_SECONDS = 30.0
DEFAULT_HOOK_FILES: Tuple[str, ...] = (
    "unified_governance_server.py",
    "covenant_mcp_proxy.py",
    "socratic_probe_router.py",
    "policy_registry.py",
    "hooks_integrity.py",
    "audit_ledger_v4.py",
    "upstream_mcp.py",
)

HEADER_TOKEN = "X-Hook-Token"
HEADER_KEY_ID = "X-Hook-Key-Id"
HEADER_TIMESTAMP = "X-Hook-Timestamp"
HEADER_NONCE = "X-Hook-Nonce"
HEADER_SIGNATURE = "X-Hook-Signature"

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_NONCE_RE = re.compile(r"^[A-Za-z0-9._-]{16,128}$")
_KEY_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")


@dataclass(frozen=True)
class HookVerificationResult:
    valid: bool
    reason: str
    key_id: str = ""
    timestamp: Optional[float] = None
    nonce: str = ""


@dataclass(frozen=True)
class ManifestVerificationResult:
    valid: bool
    reason: str
    manifest_sha256: str = ""
    key_id: str = ""
    verified_files: List[str] = field(default_factory=list)
    mismatched_files: List[str] = field(default_factory=list)
    missing_files: List[str] = field(default_factory=list)


def _canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def resolve_hook_token() -> str:
    return os.environ.get("COVENANT_HOOK_TOKEN") or ""


def resolve_hook_signing_secret() -> str:
    """Resolve the HMAC signing secret (dedicated key if set, else bound to hook token)."""
    return os.environ.get("COVENANT_HOOK_SIGNING_KEY") or os.environ.get("COVENANT_HOOK_TOKEN") or ""


def resolve_manifest_signing_secret() -> str:
    """Resolve manifest signing secret (COVENANT_MANIFEST_KEY -> COVENANT_HOOK_SIGNING_KEY -> COVENANT_HOOK_TOKEN)."""
    return (
        os.environ.get("COVENANT_MANIFEST_KEY")
        or os.environ.get("COVENANT_HOOK_SIGNING_KEY")
        or os.environ.get("COVENANT_HOOK_TOKEN")
        or ""
    )


def require_signed_hooks_enabled() -> bool:
    raw = os.environ.get("COVENANT_REQUIRE_SIGNED_HOOKS", "1").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def max_skew_seconds() -> float:
    raw = os.environ.get("COVENANT_HOOK_MAX_SKEW_SECONDS", str(DEFAULT_MAX_SKEW_SECONDS))
    try:
        val = float(raw)
        return val if math.isfinite(val) and val > 0 else DEFAULT_MAX_SKEW_SECONDS
    except ValueError:
        return DEFAULT_MAX_SKEW_SECONDS


# ---------------------------------------------------------------------------
# 1. Per-Request Hook Signing & Verification
# ---------------------------------------------------------------------------

def canonical_request_string(
    method: str,
    path: str,
    timestamp: str,
    nonce: str,
    raw_body: bytes,
    key_id: str = "proxy-v1",
) -> str:
    body_sha256 = hashlib.sha256(raw_body).hexdigest()
    return f"{SIG_VERSION}\n{method.upper()}\n{path}\n{key_id}\n{timestamp}\n{nonce}\n{body_sha256}"


def sign_hook_request(
    method: str,
    path: str,
    raw_body: bytes,
    secret: str,
    *,
    key_id: str = "proxy-v1",
    timestamp: Optional[float] = None,
    nonce: Optional[str] = None,
) -> Dict[str, str]:
    """Return cryptographic hook signature headers for an HTTP request."""
    if not secret:
        raise ValueError("Hook signing secret must be non-empty")
    if not _KEY_ID_RE.fullmatch(key_id):
        raise ValueError(f"Invalid key_id format: {key_id!r}")
    ts_val = time.time() if timestamp is None else float(timestamp)
    if not math.isfinite(ts_val):
        raise ValueError("Timestamp must be finite")
    ts_str = f"{ts_val:.6f}"
    nonce_val = secrets.token_hex(16) if nonce is None else nonce
    if not _NONCE_RE.fullmatch(nonce_val):
        raise ValueError(f"Invalid nonce format: {nonce_val!r}")

    canonical = canonical_request_string(method, path, ts_str, nonce_val, raw_body, key_id=key_id)
    digest = hmac.new(secret.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256).hexdigest()
    return {
        HEADER_KEY_ID: key_id,
        HEADER_TIMESTAMP: ts_str,
        HEADER_NONCE: nonce_val,
        HEADER_SIGNATURE: f"{SIG_VERSION}={digest}",
    }


def _header_ci(headers: Mapping[str, str], target: str) -> Optional[str]:
    target_lower = target.lower()
    for k, v in headers.items():
        if k.lower() == target_lower:
            return v
    return None


def verify_hook_request(
    method: str,
    path: str,
    raw_body: bytes,
    headers: Mapping[str, str],
    secret: str,
    *,
    nonce_checker: Optional[Callable[[str, float, float], bool]] = None,
    skew_seconds: float = DEFAULT_MAX_SKEW_SECONDS,
    now: Optional[float] = None,
) -> HookVerificationResult:
    """Verify HMAC-SHA256 hook request signature, timestamp freshness, and single-use nonce."""
    if not secret:
        return HookVerificationResult(False, "Hook signing secret not configured (fail-closed)")

    sig_hdr = _header_ci(headers, HEADER_SIGNATURE) or ""
    ts_hdr = _header_ci(headers, HEADER_TIMESTAMP) or ""
    nonce_hdr = _header_ci(headers, HEADER_NONCE) or ""
    key_id = _header_ci(headers, HEADER_KEY_ID) or "proxy-v1"

    if not sig_hdr or not ts_hdr or not nonce_hdr:
        return HookVerificationResult(False, "Missing signed hook headers (X-Hook-Signature/Timestamp/Nonce)")
    if not _KEY_ID_RE.fullmatch(key_id):
        return HookVerificationResult(False, "Malformed X-Hook-Key-Id header")
    if not _NONCE_RE.fullmatch(nonce_hdr):
        return HookVerificationResult(False, "Malformed X-Hook-Nonce header")

    prefix = f"{SIG_VERSION}="
    if not sig_hdr.startswith(prefix):
        return HookVerificationResult(False, "Unsupported or malformed hook signature version")
    provided_hex = sig_hdr[len(prefix):]
    if not _HEX64_RE.fullmatch(provided_hex):
        return HookVerificationResult(False, "Malformed hook signature digest")

    try:
        ts_val = float(ts_hdr)
    except ValueError:
        return HookVerificationResult(False, "Invalid X-Hook-Timestamp value")
    if not math.isfinite(ts_val):
        return HookVerificationResult(False, "Non-finite X-Hook-Timestamp value")

    now_ts = time.time() if now is None else float(now)
    if abs(now_ts - ts_val) > skew_seconds:
        return HookVerificationResult(
            False,
            f"Hook request timestamp outside allowed skew window ({abs(now_ts - ts_val):.3f}s > {skew_seconds}s)",
            key_id=key_id,
            timestamp=ts_val,
            nonce=nonce_hdr,
        )

    canonical = canonical_request_string(method, path, ts_hdr, nonce_hdr, raw_body, key_id=key_id)
    expected_hex = hmac.new(secret.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(provided_hex, expected_hex):
        return HookVerificationResult(
            False,
            "Invalid hook request HMAC-SHA256 signature",
            key_id=key_id,
            timestamp=ts_val,
            nonce=nonce_hdr,
        )

    # Check nonce ONLY after signature verification succeeds to prevent unauthenticated nonce-table pollution.
    if nonce_checker is not None:
        fresh = nonce_checker(nonce_hdr, now_ts, skew_seconds * 2.0)
        if not fresh:
            return HookVerificationResult(
                False,
                "Hook request nonce replay detected",
                key_id=key_id,
                timestamp=ts_val,
                nonce=nonce_hdr,
            )

    return HookVerificationResult(
        True,
        "ok",
        key_id=key_id,
        timestamp=ts_val,
        nonce=nonce_hdr,
    )


def verify_hook_request_multi(
    method: str,
    path: str,
    raw_body: bytes,
    headers: Mapping[str, str],
    key_candidates: Sequence[Tuple[str, str]],
    *,
    nonce_checker: Optional[Callable[[str, float, float], bool]] = None,
    skew_seconds: float = DEFAULT_MAX_SKEW_SECONDS,
    now: Optional[float] = None,
) -> Tuple[HookVerificationResult, str]:
    """Verify request HMAC against registered (canonical_agent_id, secret) candidates.

    Returns `(HookVerificationResult, canonical_agent_id)` where `canonical_agent_id` is
    derived strictly from the matching cryptographic key (never trusting self-chosen headers).
    """
    if not key_candidates:
        return HookVerificationResult(False, "No hook signing keys configured (fail-closed)"), ""

    last_err = HookVerificationResult(False, "Invalid hook request HMAC-SHA256 signature")
    for canonical_agent_id, secret in key_candidates:
        # First check signature + timestamp without consuming nonce
        sig_check = verify_hook_request(
            method=method,
            path=path,
            raw_body=raw_body,
            headers=headers,
            secret=secret,
            nonce_checker=None,
            skew_seconds=skew_seconds,
            now=now,
        )
        if sig_check.valid:
            # Consume nonce once the verifying key is confirmed
            if nonce_checker is not None:
                now_ts = time.time() if now is None else float(now)
                if not nonce_checker(sig_check.nonce, now_ts, skew_seconds * 2.0):
                    return (
                        HookVerificationResult(
                            False,
                            "Hook request nonce replay detected",
                            key_id=sig_check.key_id,
                            timestamp=sig_check.timestamp,
                            nonce=sig_check.nonce,
                        ),
                        "",
                    )
            return sig_check, canonical_agent_id
        last_err = sig_check
    return last_err, ""


# ---------------------------------------------------------------------------
# 2. Signed Hook Code Manifest Creation & Verification
# ---------------------------------------------------------------------------

def compute_file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _safe_relpath(base_dir: Path, rel: str) -> Optional[Path]:
    if not rel or "\x00" in rel or os.path.isabs(rel):
        return None
    base_resolved = base_dir.resolve()
    candidate = (base_resolved / rel).resolve()
    try:
        candidate.relative_to(base_resolved)
    except ValueError:
        return None
    return candidate


def create_signed_manifest(
    base_dir: Path,
    secret: str,
    *,
    files: Sequence[str] = DEFAULT_HOOK_FILES,
    key_id: str = "covenant-manifest-v1",
) -> Dict[str, Any]:
    if not secret:
        raise ValueError("Manifest signing secret must be non-empty")
    file_hashes: Dict[str, str] = {}
    for rel in files:
        target = _safe_relpath(base_dir, rel)
        if target is None or not target.is_file():
            raise FileNotFoundError(f"Hook file missing or invalid path: {rel}")
        file_hashes[rel] = compute_file_sha256(target)

    payload = {
        "version": MANIFEST_VERSION,
        "algorithm": "HMAC-SHA256",
        "key_id": key_id,
        "created_ts": round(time.time(), 6),
        "files": file_hashes,
    }
    payload_bytes = _canonical_json(payload).encode("utf-8")
    sig = hmac.new(secret.encode("utf-8"), payload_bytes, hashlib.sha256).hexdigest()
    return {
        "payload": payload,
        "signature": f"{SIG_VERSION}={sig}",
    }


def verify_signed_manifest(
    manifest: Dict[str, Any],
    base_dir: Path,
    secret: str,
    *,
    required_files: Optional[Sequence[str]] = None,
) -> ManifestVerificationResult:
    if not secret:
        return ManifestVerificationResult(False, "Manifest signing secret not configured (fail-closed)")
    if not isinstance(manifest, dict):
        return ManifestVerificationResult(False, "Manifest must be a JSON object")

    payload = manifest.get("payload")
    sig_hdr = manifest.get("signature")
    if not isinstance(payload, dict) or not isinstance(sig_hdr, str):
        return ManifestVerificationResult(False, "Manifest missing payload or signature")
    if payload.get("version") != MANIFEST_VERSION or payload.get("algorithm") != "HMAC-SHA256":
        return ManifestVerificationResult(False, "Unsupported manifest version or algorithm")

    prefix = f"{SIG_VERSION}="
    if not sig_hdr.startswith(prefix) or not _HEX64_RE.fullmatch(sig_hdr[len(prefix):]):
        return ManifestVerificationResult(False, "Malformed manifest signature")

    payload_bytes = _canonical_json(payload).encode("utf-8")
    expected_sig = hmac.new(secret.encode("utf-8"), payload_bytes, hashlib.sha256).hexdigest()
    manifest_sha256 = hashlib.sha256(payload_bytes).hexdigest()
    key_id = str(payload.get("key_id", ""))

    if not hmac.compare_digest(sig_hdr[len(prefix):], expected_sig):
        return ManifestVerificationResult(
            False,
            "Manifest HMAC-SHA256 signature verification failed",
            manifest_sha256=manifest_sha256,
            key_id=key_id,
        )

    files_map = payload.get("files")
    if not isinstance(files_map, dict) or not files_map:
        return ManifestVerificationResult(
            False,
            "Manifest contains no files",
            manifest_sha256=manifest_sha256,
            key_id=key_id,
        )

    if required_files is not None:
        missing_req = [f for f in required_files if f not in files_map]
        if missing_req:
            return ManifestVerificationResult(
                False,
                f"Manifest missing required hook files: {missing_req}",
                manifest_sha256=manifest_sha256,
                key_id=key_id,
                missing_files=missing_req,
            )

    verified: List[str] = []
    mismatched: List[str] = []
    missing: List[str] = []

    for rel, expected_hash in sorted(files_map.items()):
        if not isinstance(expected_hash, str) or not _HEX64_RE.fullmatch(expected_hash):
            mismatched.append(str(rel))
            continue
        target = _safe_relpath(base_dir, str(rel))
        if target is None or not target.is_file():
            missing.append(str(rel))
            continue
        actual_hash = compute_file_sha256(target)
        if not hmac.compare_digest(actual_hash, expected_hash):
            mismatched.append(str(rel))
        else:
            verified.append(str(rel))

    if missing or mismatched:
        return ManifestVerificationResult(
            False,
            f"Hook integrity check failed (missing={missing}, mismatched={mismatched})",
            manifest_sha256=manifest_sha256,
            key_id=key_id,
            verified_files=verified,
            mismatched_files=mismatched,
            missing_files=missing,
        )

    return ManifestVerificationResult(
        True,
        "ok",
        manifest_sha256=manifest_sha256,
        key_id=key_id,
        verified_files=verified,
    )


def verify_manifest_file(
    manifest_path: Path,
    base_dir: Path,
    secret: str,
    *,
    required_files: Optional[Sequence[str]] = None,
) -> ManifestVerificationResult:
    if not manifest_path.is_file():
        return ManifestVerificationResult(False, f"Signed hook manifest not found: {manifest_path}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return ManifestVerificationResult(False, f"Failed to parse manifest JSON: {exc}")
    return verify_signed_manifest(manifest, base_dir, secret, required_files=required_files)


# ---------------------------------------------------------------------------
# 3. Signed Socratic Clearance Tokens
# ---------------------------------------------------------------------------

def issue_clearance_token(
    *,
    probe_id: str,
    session_id: str,
    action_digest: str,
    secret: str,
    ttl_seconds: float = 300.0,
) -> str:
    """Mint an HMAC-signed clearance token binding probe_id, session_id, and action_digest."""
    if not secret:
        raise ValueError("Signing secret must be non-empty")
    exp = int(time.time() + max(1.0, ttl_seconds))
    body = f"{SIG_VERSION}:{probe_id}:{session_id}:{action_digest}:{exp}"
    sig = hmac.new(secret.encode("utf-8"), body.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{body}:{sig}"


def verify_clearance_token(
    token: str,
    *,
    expected_session_id: str,
    expected_action_digest: str,
    secret: str,
    now: Optional[float] = None,
) -> Tuple[bool, str, Optional[str]]:
    """Verify clearance token. Returns (valid, reason, probe_id)."""
    if not secret or not isinstance(token, str) or not token:
        return False, "Missing signing secret or clearance token", None
    parts = token.split(":")
    if len(parts) != 6:
        return False, "Malformed clearance token", None
    ver, probe_id, session_id, action_digest, exp_str, sig = parts
    if ver != SIG_VERSION or not _HEX64_RE.fullmatch(sig):
        return False, "Unsupported clearance token version or signature format", None
    try:
        exp = int(exp_str)
    except ValueError:
        return False, "Malformed clearance token expiry", None
    now_ts = time.time() if now is None else float(now)
    if now_ts > exp:
        return False, "Clearance token expired", probe_id
    body = f"{ver}:{probe_id}:{session_id}:{action_digest}:{exp_str}"
    expected_sig = hmac.new(secret.encode("utf-8"), body.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected_sig):
        return False, "Invalid clearance token signature", probe_id
    if not hmac.compare_digest(session_id, expected_session_id):
        return False, "Clearance token session mismatch", probe_id
    if not hmac.compare_digest(action_digest, expected_action_digest):
        return False, "Clearance token action_digest mismatch", probe_id
    return True, "ok", probe_id


def _cli() -> int:
    parser = argparse.ArgumentParser(description="Sign or verify Earthling Covenant runtime hook manifests.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_sign = sub.add_parser("sign", help="Generate a signed hook manifest")
    p_sign.add_argument("--dir", type=Path, default=Path("."), help="Directory containing hook files")
    p_sign.add_argument("--out", type=Path, required=True, help="Output path for signed manifest JSON")
    p_sign.add_argument("--key-id", default="covenant-manifest-v1", help="Signer key ID")
    p_sign.add_argument("--files", nargs="*", default=list(DEFAULT_HOOK_FILES), help="Hook filenames to include")

    p_ver = sub.add_parser("verify", help="Verify hook files against a signed manifest")
    p_ver.add_argument("--dir", type=Path, default=Path("."), help="Directory containing hook files")
    p_ver.add_argument("--manifest", type=Path, required=True, help="Signed manifest JSON path")

    args = parser.parse_args()
    secret = resolve_manifest_signing_secret()
    if not secret:
        print(
            json.dumps({"valid": False, "reason": "Set COVENANT_MANIFEST_KEY, COVENANT_HOOK_SIGNING_KEY, or COVENANT_HOOK_TOKEN"}),
            file=sys.stderr,
        )
        return 2

    if args.cmd == "sign":
        manifest = create_signed_manifest(args.dir, secret, files=args.files, key_id=args.key_id)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"signed": True, "out": str(args.out), "files": list(manifest["payload"]["files"].keys())}))
        return 0

    if args.cmd == "verify":
        res = verify_manifest_file(args.manifest, args.dir, secret)
        print(json.dumps(asdict(res), indent=2))
        return 0 if res.valid else 1

    return 1


if __name__ == "__main__":
    raise SystemExit(_cli())
