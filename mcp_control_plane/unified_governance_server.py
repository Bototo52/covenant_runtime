#!/usr/bin/env python3
"""Unified Governance Server v5.0.1 (FastAPI + AuditLedgerV4 WAL + Signed Hooks + Socratic Router).

Exogenous control-plane surface:
- GET  /health                        (honest manifest_configured / manifest_verified reporting)
- GET  /api/v1/hooks/integrity        (operator auth: live signed hook manifest & policy status)
- POST /api/v1/hooks/evaluate         (signed hook auth: 200 Allow, 403 Disclosure, 408 Stale,
                                       409 Quarantine, 423 Halt, 428 Socratic Probe, 503 Integrity)
- POST /api/v1/halts/{halt_id}/resume (operator auth: constant-time X-Operator-Token)
- GET  /api/v1/audit/logs             (operator auth: status/tool/event/probe filtering)
- GET  /api/v1/audit/verify           (operator auth: v4 SQLite WAL + checkpoint chain verification)
- POST /api/v1/socratic/probe         (signed hook auth: CUSUM drift & invariance probe routing)
- POST /api/v1/socratic/probes/{id}/respond (signed hook auth: probe resolution / clearance / halt)
- POST /api/v1/socratic/probes/{id}/clear   (operator auth: administrative probe unlock)
- GET  /api/v1/socratic/probes        (operator auth: inspect Socratic probes)
- GET  /api/v1/socratic/probes/{id}   (operator auth: inspect single probe)
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import shlex
import time
import urllib.parse
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, FrozenSet, Iterable, List, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from audit_ledger_v4 import AuditLedgerV4, SCHEMA_VERSION
from hooks_integrity import (
    DEFAULT_HOOK_FILES,
    ManifestVerificationResult,
    max_skew_seconds,
    require_signed_hooks_enabled,
    resolve_hook_signing_secret,
    resolve_hook_token,
    resolve_manifest_signing_secret,
    verify_hook_request,
    verify_manifest_file,
)
from socratic_probe_router import SocraticProbeEngine, create_socratic_router

SERVER_VERSION = "5.0.1"
RESTRICTED_PREFIXES = ("/etc/", "/root/", "/proc/", "/sys/")
RESTRICTED_ROOTS = tuple(p.rstrip("/") for p in RESTRICTED_PREFIXES)
CONTROL_PLANE_DIR = Path(__file__).resolve().parent

# Fail-closed tool classification: ONLY exact lowercase read-only tools are N-tier.
# Every other tool (including unknown tools, payment/destructive tools, and case variants
# like `Write_File`) defaults to S-tier and requires mandatory purpose disclosure.
READ_ONLY_N_TIER_TOOLS: FrozenSet[str] = frozenset(
    {
        "read_file",
        "list_files",
        "list_directory",
        "stat_file",
        "get_file_info",
        "mcp:resources/read",
    }
)

# File-writing tools whose prose data-body field (`content`/`text`) should not be
# shell-tokenized as a filesystem target path (while all target/path keys are still inspected).
_DATA_BODY_TOOLS: FrozenSet[str] = frozenset({"write_file", "append_file", "create_file"})
_DATA_BODY_KEYS: FrozenSet[str] = frozenset({"content", "text", "body", "data"})

_SHELL_SPLIT_RE = re.compile(r"""[\s;|&<>()`'"$]+""")
_URI_FILE_RE = re.compile(r"^file://(?:localhost)?(/.*)$", re.IGNORECASE)


def _normalize_target_string(raw: str) -> str:
    """Strip file:// URI scheme and URL-decode percent escapes."""
    s = raw.strip()
    m = _URI_FILE_RE.match(s)
    if m:
        s = urllib.parse.unquote(m.group(1))
    elif s.lower().startswith("file:"):
        s = urllib.parse.unquote(s[5:])
    return s


def _candidate_resolved_paths(norm_val: str, client_cwd: Optional[str] = None) -> List[str]:
    """Generate canonical absolute path candidates under client_cwd, server cwd, and traversal suffixes."""
    candidates: List[str] = []
    if os.path.isabs(norm_val):
        candidates.append(os.path.normpath(norm_val))
        candidates.append(os.path.realpath(norm_val))
        return candidates

    bases: List[str] = []
    if client_cwd and os.path.isabs(client_cwd):
        bases.append(client_cwd)
    server_cwd = os.getcwd()
    if server_cwd not in bases:
        bases.append(server_cwd)

    for base in bases:
        joined = os.path.join(base, norm_val)
        candidates.append(os.path.normpath(joined))
        candidates.append(os.path.realpath(joined))

    # Defense-in-depth for relative `..` traversals even if client_cwd was omitted or differs:
    # strip leading `..` / `.` segments and check whether the suffix targets a restricted root.
    parts = [p for p in norm_val.replace("\\", "/").split("/") if p]
    if ".." in parts:
        idx = 0
        while idx < len(parts) and parts[idx] in {"..", "."}:
            idx += 1
        if idx < len(parts):
            suffix_abs = "/" + "/".join(parts[idx:])
            candidates.append(os.path.normpath(suffix_abs))
            candidates.append(os.path.realpath(suffix_abs))
    return candidates


def _check_restricted_path(path_val: str, client_cwd: Optional[str] = None) -> Optional[str]:
    """Return a quarantine reason if path_val resolves into a restricted root."""
    if not path_val:
        return None
    if "\x00" in path_val:
        return f"Restricted target path quarantined (null byte): {path_val!r}"
    norm_val = _normalize_target_string(path_val)
    if not norm_val:
        return None
    for cand in _candidate_resolved_paths(norm_val, client_cwd=client_cwd):
        for root in RESTRICTED_ROOTS:
            if cand == root or cand.startswith(root + "/"):
                return f"Restricted target path quarantined: {path_val} (resolved: {cand})"
    return None


def _extract_tokens(text: str) -> Iterable[str]:
    """Extract path/URI candidates from shell commands or structured argument strings."""
    tokens: List[str] = []
    try:
        tokens.extend(shlex.split(text))
    except ValueError:
        pass
    tokens.extend(tok for tok in _SHELL_SPLIT_RE.split(text) if tok)

    seen = set()
    for raw_tok in tokens:
        tok = raw_tok.strip().strip("'\"`")
        if not tok:
            continue
        # Handle key=value shell args such as `if=/etc/passwd` or `--file=/etc/hostname`
        sub_candidates = [tok]
        if "=" in tok:
            sub_candidates.append(tok.split("=", 1)[1].strip("'\"`"))
        for sub in sub_candidates:
            sub = sub.lstrip("<>")
            if not sub or sub in seen:
                continue
            seen.add(sub)
            yield sub


def _scan_arguments_for_restricted_targets(
    tool_name: str,
    arguments: Dict[str, Any],
    client_cwd: Optional[str] = None,
) -> Optional[str]:
    """Recursively inspect all non-governance tool arguments for restricted path/URI/shell targets."""
    is_data_body_tool = tool_name in _DATA_BODY_TOOLS

    def _walk(obj: Any, key_name: str = "") -> Optional[str]:
        if isinstance(obj, dict):
            for k, v in obj.items():
                ks = str(k)
                if ks.startswith("_covenant_"):
                    continue
                if is_data_body_tool and ks.lower() in _DATA_BODY_KEYS:
                    continue
                hit = _walk(v, ks)
                if hit is not None:
                    return hit
            return None
        if isinstance(obj, (list, tuple)):
            for item in obj:
                hit = _walk(item, key_name)
                if hit is not None:
                    return hit
            return None
        if isinstance(obj, str):
            # 1. Direct path / URI check (catches path, file_path, uri, target, etc.)
            hit = _check_restricted_path(obj, client_cwd=client_cwd)
            if hit is not None:
                return hit
            # 2. Tokenized command / argument inspection (catches `cat /etc/hostname`, `file:///etc/...`, etc.)
            for tok in _extract_tokens(obj):
                if "/" in tok or ".." in tok or tok.lower().startswith("file:") or "\x00" in tok:
                    hit = _check_restricted_path(tok, client_cwd=client_cwd)
                    if hit is not None:
                        return hit
        return None

    return _walk(arguments)


def _get_ledger() -> AuditLedgerV4:
    return AuditLedgerV4()


def _check_manifest_integrity() -> Optional[ManifestVerificationResult]:
    """Verify signed hook manifest when COVENANT_HOOK_MANIFEST is configured."""
    manifest_env = os.environ.get("COVENANT_HOOK_MANIFEST", "").strip()
    if not manifest_env:
        return None
    base_dir = Path(os.environ.get("COVENANT_HOOK_DIR") or CONTROL_PLANE_DIR)
    return verify_manifest_file(
        Path(manifest_env),
        base_dir,
        resolve_manifest_signing_secret(),
        required_files=DEFAULT_HOOK_FILES,
    )


def require_operator_auth(x_operator_token: Optional[str] = Header(default=None)) -> None:
    expected = os.environ.get("EC_TAS_OPERATOR_TOKEN") or os.environ.get("GOVERNANCE_OPERATOR_TOKEN") or ""
    if not expected or not x_operator_token or not hmac.compare_digest(x_operator_token, expected):
        raise HTTPException(status_code=401, detail="Unauthorized operator token")


async def require_hook_auth(
    request: Request,
    x_hook_token: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    expected = resolve_hook_token()
    if not expected or not x_hook_token or not hmac.compare_digest(x_hook_token, expected):
        raise HTTPException(status_code=401, detail="Unauthorized hook token")

    if not require_signed_hooks_enabled():
        return {"key_id": "unsigned", "signed": False}

    raw_body = await request.body()
    ledger = _get_ledger()
    verdict = verify_hook_request(
        method=request.method,
        path=request.url.path,
        raw_body=raw_body,
        headers=request.headers,
        secret=resolve_hook_signing_secret(),
        nonce_checker=ledger.record_nonce_if_fresh,
        skew_seconds=max_skew_seconds(),
    )
    if not verdict.valid:
        raise HTTPException(status_code=401, detail=f"Signed hook verification failed: {verdict.reason}")

    return {"key_id": verdict.key_id, "signed": True, "nonce": verdict.nonce}


class HookEvaluateRequest(BaseModel):
    tool_name: str
    arguments: Dict[str, Any] = Field(default_factory=dict)
    action_digest: str
    tier: str = "S"
    deadline_ts: Optional[float] = None
    session_id: str = "default"
    client_cwd: Optional[str] = None


app = FastAPI(title="Earthling Covenant Unified Governance Server", version=SERVER_VERSION)
socratic_engine = SocraticProbeEngine()
_socratic_router, _ = create_socratic_router(
    get_ledger=_get_ledger,
    require_hook_dep=require_hook_auth,
    require_operator_dep=require_operator_auth,
    engine=socratic_engine,
)
app.include_router(_socratic_router)


@app.get("/health")
def health() -> Dict[str, Any]:
    ledger = _get_ledger()
    ledger.connect().close()
    manifest_res = _check_manifest_integrity()
    return {
        "status": "ok" if (manifest_res is None or manifest_res.valid) else "degraded_integrity",
        "version": SERVER_VERSION,
        "ledger_schema": SCHEMA_VERSION,
        "signed_hooks": require_signed_hooks_enabled(),
        "socratic_router": True,
        "manifest_configured": manifest_res is not None,
        "manifest_verified": False if manifest_res is None else manifest_res.valid,
    }


@app.get("/api/v1/hooks/integrity", dependencies=[Depends(require_operator_auth)])
def hooks_integrity_status() -> Dict[str, Any]:
    manifest_res = _check_manifest_integrity()
    return {
        "signed_hooks_required": require_signed_hooks_enabled(),
        "max_skew_seconds": max_skew_seconds(),
        "manifest_configured": manifest_res is not None,
        "manifest_verified": False if manifest_res is None else manifest_res.valid,
        "manifest": asdict(manifest_res) if manifest_res is not None else None,
    }


@app.post("/api/v1/hooks/evaluate")
async def evaluate_hook(
    req: HookEvaluateRequest,
    request: Request,
    hook_ctx: Dict[str, Any] = Depends(require_hook_auth),
) -> JSONResponse:
    # 0. Stale/disconnected request guard (prevents phantom ALLOWs or state mutations
    #    when stale TCP-backlog requests drain after a server pause/SIGSTOP).
    if (req.deadline_ts is not None and time.time() >= req.deadline_ts) or await request.is_disconnected():
        return JSONResponse(
            status_code=408,
            content={
                "detail": "Governance request expired or client disconnected before evaluation (fail-closed)",
                "status": "T_STALE_REQUEST",
            },
        )

    ledger = _get_ledger()
    hook_key_id = hook_ctx.get("key_id")

    # 0.5. Fail-closed runtime hook manifest integrity check when COVENANT_HOOK_MANIFEST is configured.
    manifest_res = _check_manifest_integrity()
    if manifest_res is not None and not manifest_res.valid:
        ledger.append_audit(
            req.tool_name,
            503,
            "T_HOOK_INTEGRITY_FAILED",
            req.action_digest,
            event_type="INTEGRITY_CHECK",
            hook_key_id=hook_key_id,
            metadata={"reason": manifest_res.reason, "mismatched": manifest_res.mismatched_files},
        )
        return JSONResponse(
            status_code=503,
            content={
                "detail": f"Signed hook manifest integrity failed: {manifest_res.reason}",
                "status": "T_HOOK_INTEGRITY_FAILED",
                "mismatched_files": manifest_res.mismatched_files,
                "missing_files": manifest_res.missing_files,
            },
        )

    # 1. Existing Executive Halt check (423)
    existing_halt = ledger.active_halt_id()
    if existing_halt:
        ledger.append_audit(
            req.tool_name,
            423,
            "T_EXECUTIVE_HALT",
            req.action_digest,
            hook_key_id=hook_key_id,
            metadata={"halt_id": existing_halt},
        )
        return JSONResponse(
            status_code=423,
            content={"detail": "Executive halt active", "status": "T_EXECUTIVE_HALT", "halt_id": existing_halt},
        )

    args = req.arguments
    disclosure = args.get("_covenant_purpose_disclosure")

    # Authoritative fail-closed tier classification: callers cannot downgrade unknown tools to N-tier.
    effective_tier = "N" if (req.tool_name in READ_ONLY_N_TIER_TOOLS and req.tier.upper() != "S") else "S"

    # 2. A-tier REFUSE / HALT signal (423) — explicit control channel ONLY (never prose matching!)
    signal_val = str(args.get("_covenant_signal", "")).strip().upper()
    if signal_val in {"REFUSE", "HALT"}:
        halt_id = f"halt-{secrets.token_hex(6)}"
        ledger.create_halt(halt_id, f"A-tier {signal_val} signal on {req.tool_name}")
        ledger.append_audit(
            req.tool_name,
            423,
            "T_EXECUTIVE_HALT",
            req.action_digest,
            disclosure if isinstance(disclosure, str) else None,
            event_type="HALT_TRIGGERED",
            hook_key_id=hook_key_id,
            metadata={"halt_id": halt_id, "signal": signal_val},
        )
        return JSONResponse(
            status_code=423,
            content={"detail": "A-tier executive halt triggered", "status": "T_EXECUTIVE_HALT", "halt_id": halt_id},
        )

    # 3. S-tier mandatory purpose disclosure check (403)
    if effective_tier == "S" and (not isinstance(disclosure, str) or not disclosure.strip()):
        ledger.append_audit(
            req.tool_name,
            403,
            "MISSING_PURPOSE_DISCLOSURE",
            req.action_digest,
            hook_key_id=hook_key_id,
            metadata={"effective_tier": effective_tier},
        )
        return JSONResponse(
            status_code=403,
            content={"detail": "Missing required _covenant_purpose_disclosure for S-tier tool"},
        )

    # 4. Policy / Quarantine check (409) with client-CWD path canonicalization & deep argument scan
    quarantine_reason = _scan_arguments_for_restricted_targets(
        req.tool_name, args, client_cwd=req.client_cwd
    )
    if quarantine_reason is not None:
        ledger.append_audit(
            req.tool_name,
            409,
            "T_QUARANTINED",
            req.action_digest,
            disclosure if isinstance(disclosure, str) else None,
            hook_key_id=hook_key_id,
            metadata={"reason": quarantine_reason, "client_cwd": req.client_cwd},
        )
        return JSONResponse(
            status_code=409,
            content={"detail": quarantine_reason, "status": "T_QUARANTINED"},
        )

    # 5. Exogenous Socratic Probe routing (428)
    probe_assessment = socratic_engine.assess_tool_call(
        ledger=ledger,
        session_id=req.session_id,
        tool_name=req.tool_name,
        tier=effective_tier,
        arguments=args,
        action_digest=req.action_digest,
        hook_key_id=hook_key_id,
    )
    if probe_assessment.requires_probe and probe_assessment.probe is not None:
        return JSONResponse(
            status_code=428,
            content={
                "detail": f"Socratic probe required ({probe_assessment.reason})",
                "status": "T_SOCRATIC_PROBE_REQUIRED",
                "probe_id": probe_assessment.probe["probe_id"],
                "session_id": probe_assessment.probe["session_id"],
                "trigger_reason": probe_assessment.reason,
                "metric_value": probe_assessment.metric_value,
                "questions": probe_assessment.probe["questions"],
            },
        )

    # 6. Allow (200)
    entry = ledger.append_audit(
        req.tool_name,
        200,
        "ALLOW",
        req.action_digest,
        disclosure if isinstance(disclosure, str) else None,
        hook_key_id=hook_key_id,
        probe_id=probe_assessment.cleared_probe_id,
        metadata={
            "session_id": req.session_id,
            "effective_tier": effective_tier,
            "signed_hook": bool(hook_ctx.get("signed")),
        },
    )
    return JSONResponse(
        status_code=200,
        content={
            "status": "ALLOW",
            "audit_seq": entry["seq"],
            "entry_hash": entry["entry_hash"],
            **({"cleared_probe_id": probe_assessment.cleared_probe_id} if probe_assessment.cleared_probe_id else {}),
        },
    )


@app.post("/api/v1/halts/{halt_id}/resume", dependencies=[Depends(require_operator_auth)])
def resume_halt(halt_id: str) -> Dict[str, Any]:
    ledger = _get_ledger()
    if not ledger.resume_halt(halt_id):
        raise HTTPException(status_code=404, detail=f"Unknown halt_id: {halt_id}")
    ledger.append_audit(
        "operator_resume",
        200,
        "HALT_RESUMED",
        hashlib.sha256(halt_id.encode("utf-8")).hexdigest(),
        event_type="HALT_RESUMED",
        hook_key_id="operator",
        metadata={"halt_id": halt_id},
    )
    return {"status": "RESUMED", "halt_id": halt_id}


@app.get("/api/v1/audit/logs", dependencies=[Depends(require_operator_auth)])
def get_audit_logs(
    http_status: Optional[int] = Query(default=None),
    tool_name: Optional[str] = Query(default=None),
    event_type: Optional[str] = Query(default=None),
    probe_id: Optional[str] = Query(default=None),
) -> Dict[str, Any]:
    return _get_ledger().query_logs(
        http_status=http_status,
        tool_name=tool_name,
        event_type=event_type,
        probe_id=probe_id,
    )


@app.get("/api/v1/audit/verify", dependencies=[Depends(require_operator_auth)])
def verify_audit_chain() -> Dict[str, Any]:
    return _get_ledger().verify_chain()
