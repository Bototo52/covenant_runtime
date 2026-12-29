#!/usr/bin/env python3
"""Unified Governance Server v5.0.1 (Policy Registry + AuditLedgerV4 WAL + Signed Hooks + Socratic Router).

Exogenous control-plane surface:
- GET  /health                          (honest manifest_configured / manifest_verified reporting)
- GET  /api/v1/hooks/integrity          (operator auth: live signed hook manifest & policy status)
- GET  /api/v1/policy/registry          (operator auth: active approved tools, risk levels, & agents)
- POST /api/v1/hooks/evaluate           (signed hook auth with key-derived agent identity & server-computed
                                         action_digest: 200 Allow, 400 Digest Mismatch, 403 Unregistered /
                                         Undeclared / Disclosure, 408 Stale, 409 Quarantine / Allowlist /
                                         URI Scheme / Protected File / Shell-Off, 423 Halt, 428 Socratic
                                         Probe / Operator Approval / Operator Lock, 503 Integrity/Tamper)
- POST /api/v1/halts/{halt_id}/resume   (operator auth: constant-time X-Operator-Token)
- GET  /api/v1/audit/logs               (operator auth: status/tool/event/probe filtering)
- GET  /api/v1/audit/verify             (operator auth: v4 SQLite WAL + checkpoint + recovery loss reporting)
- POST /api/v1/audit/recover            (operator auth: logged recovery comparing against prior checkpoint)
- POST /api/v1/socratic/probe           (signed hook auth: CUSUM drift & invariance probe routing)
- POST /api/v1/socratic/probes/{id}/respond (signed hook auth: owner-only speed-bump rationale / halt)
- POST /api/v1/socratic/probes/{id}/approve (operator auth: human-in-the-loop approval & clearance)
- POST /api/v1/socratic/probes/{id}/clear   (operator auth: administrative lock release)
- GET  /api/v1/socratic/probes          (operator auth: inspect Socratic probes & full request_payload)
- GET  /api/v1/socratic/probes/{id}     (operator auth: inspect single probe & full request_payload)
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import tempfile
import time
import urllib.parse
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from audit_ledger_v4 import AuditLedgerV4, LedgerTamperError, SCHEMA_VERSION
from hooks_integrity import (
    DEFAULT_HOOK_FILES,
    ManifestVerificationResult,
    max_skew_seconds,
    require_signed_hooks_enabled,
    resolve_hook_signing_secret,
    resolve_hook_token,
    resolve_manifest_signing_secret,
    verify_hook_request_multi,
    verify_manifest_file,
)
from policy_registry import ToolSpec, load_policy_registry
from socratic_probe_router import SocraticProbeEngine, create_socratic_router

SERVER_VERSION = "5.0.1"
RESTRICTED_PREFIXES = ("/etc/", "/root/", "/proc/", "/sys/")
RESTRICTED_ROOTS = tuple(p.rstrip("/") for p in RESTRICTED_PREFIXES)
CONTROL_PLANE_DIR = Path(__file__).resolve().parent

_URI_SCHEME_RE = re.compile(r"^([A-Za-z][A-Za-z0-9+.-]*):(.*)$")
_LOCAL_FILE_URI_RE = re.compile(r"^file://(?:localhost)?(/.*)$", re.IGNORECASE)


def compute_action_digest(tool_name: str, arguments: Dict[str, Any]) -> str:
    """Server-authoritative canonical SHA-256 fingerprint of (tool_name, arguments sans probe token)."""
    digest_args = {k: v for k, v in arguments.items() if k != "_covenant_probe_token"}
    canonical = json.dumps({"tool": tool_name, "arguments": digest_args}, sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _shell_execution_allowed() -> bool:
    return os.environ.get("COVENANT_ALLOW_SHELL", "0").strip().lower() in {"1", "true", "yes", "on"}


def _is_restricted_candidate(cand: str) -> bool:
    for root in RESTRICTED_ROOTS:
        if cand == root or cand.startswith(root + "/"):
            return True
    return False


def _protected_governance_targets(ledger: AuditLedgerV4) -> Tuple[List[str], List[str]]:
    dirs: List[str] = []
    for p in (CONTROL_PLANE_DIR,):
        for cand in (os.path.normpath(str(p)), os.path.realpath(str(p))):
            if cand not in dirs:
                dirs.append(cand)

    files: List[str] = []
    raw_files = list(ledger.protected_paths())
    for env_key in ("COVENANT_HOOK_MANIFEST", "COVENANT_POLICY_REGISTRY"):
        val = os.environ.get(env_key, "").strip()
        if val:
            raw_files.append(Path(val))
    for p in raw_files:
        for cand in (os.path.normpath(os.path.abspath(str(p))), os.path.realpath(os.path.abspath(str(p)))):
            if cand not in files:
                files.append(cand)
    return dirs, files


def _is_protected_governance_path(cand: str, protected_dirs: Sequence[str], protected_files: Sequence[str]) -> bool:
    for f in protected_files:
        if cand == f:
            return True
    for d in protected_dirs:
        if cand == d or cand.startswith(d + "/"):
            return True
    return False


def _resolve_allowed_roots(client_cwd: Optional[str]) -> List[str]:
    """Return canonical allowed folder roots.

    When COVENANT_ALLOWED_ROOTS is configured, ONLY those folders are allowed.
    Otherwise defaults to [client_cwd, system temp dir] (note: without COVENANT_ALLOWED_ROOTS,
    a direct caller controls client_cwd; set COVENANT_ALLOWED_ROOTS explicitly in production).
    """
    raw_env = os.environ.get("COVENANT_ALLOWED_ROOTS", "").strip()
    roots: List[str] = []
    if raw_env:
        raw_list = [p.strip() for p in raw_env.split(os.pathsep) if p.strip()]
    else:
        raw_list = []
        if client_cwd and os.path.isabs(client_cwd):
            raw_list.append(client_cwd)
        else:
            raw_list.append(os.getcwd())
        raw_list.append(tempfile.gettempdir())

    for entry in raw_list:
        for cand in (os.path.normpath(os.path.abspath(entry)), os.path.realpath(os.path.abspath(entry))):
            if cand != "/" and not _is_restricted_candidate(cand) and cand not in roots:
                roots.append(cand)
    return roots


def _is_within_roots(cand: str, allowed_roots: Sequence[str]) -> bool:
    if _is_restricted_candidate(cand):
        return False
    for root in allowed_roots:
        if cand == root or cand.startswith(root + "/"):
            return True
    return False


def _parse_uri_or_path(raw: str) -> Tuple[Optional[str], Optional[str]]:
    """Parse a path or URI. Returns (normalized_local_path, error_reason).

    Rejects all non-`file:` URI schemes (http://, https://, fs://, etc.) and non-local
    `file://otherhost/...` authorities so metadata endpoints and custom schemes cannot bypass
    folder allowlisting.
    """
    s = raw.strip()
    if not s:
        return "", None
    m_scheme = _URI_SCHEME_RE.match(s)
    if m_scheme:
        scheme = m_scheme.group(1).lower()
        if scheme != "file":
            return (
                None,
                f"Disallowed URI scheme '{scheme}:' quarantined (only local file:// URIs within allowed roots are permitted): {raw}",
            )
        if "?" in s or "#" in s:
            return None, f"file:// URI with a query or fragment quarantined: {raw}"
        m_local = _LOCAL_FILE_URI_RE.match(s)
        if not m_local:
            return None, f"Non-local or malformed file:// URI quarantined: {raw}"
        return urllib.parse.unquote(m_local.group(1)), None
    return s, None


def _check_declared_path(
    path_val: str,
    *,
    allowed_roots: Sequence[str],
    resolution_bases: Sequence[str],
    protected_dirs: Sequence[str],
    protected_files: Sequence[str],
) -> Optional[str]:
    if not path_val:
        return None
    if "\x00" in path_val:
        return f"Restricted target path quarantined (null byte): {path_val!r}"

    norm_val, uri_err = _parse_uri_or_path(path_val)
    if uri_err is not None:
        return uri_err
    if not norm_val:
        return None
    if norm_val.startswith("~"):
        norm_val = os.path.expanduser(norm_val)

    candidates: List[str] = []
    if os.path.isabs(norm_val):
        candidates.append(os.path.normpath(norm_val))
        candidates.append(os.path.realpath(norm_val))
    else:
        for base in resolution_bases:
            joined = os.path.join(base, norm_val)
            candidates.append(os.path.normpath(joined))
            candidates.append(os.path.realpath(joined))
        parts = [p for p in norm_val.replace("\\", "/").split("/") if p]
        if ".." in parts:
            idx = 0
            while idx < len(parts) and parts[idx] in {"..", "."}:
                idx += 1
            if idx < len(parts):
                suffix_abs = "/" + "/".join(parts[idx:])
                if _is_restricted_candidate(os.path.normpath(suffix_abs)):
                    return f"Restricted target path quarantined: {path_val} (resolved: {suffix_abs})"

    for cand in candidates:
        if _is_protected_governance_path(cand, protected_dirs, protected_files):
            return f"Protected governance/ledger file quarantined: {path_val} (resolved: {cand})"
        if _is_restricted_candidate(cand):
            return f"Restricted target path quarantined: {path_val} (resolved: {cand})"
        if not _is_within_roots(cand, allowed_roots):
            return f"Target path outside allowed roots quarantined: {path_val} (resolved: {cand})"
    return None


def _evaluate_registered_tool_paths(
    spec: ToolSpec,
    arguments: Dict[str, Any],
    *,
    ledger: AuditLedgerV4,
    client_cwd: Optional[str],
) -> Optional[str]:
    if not spec.path_fields and not spec.base_dir_fields:
        return None

    allowed_roots = _resolve_allowed_roots(client_cwd)
    protected_dirs, protected_files = _protected_governance_targets(ledger)
    resolution_bases: List[str] = []
    if client_cwd and os.path.isabs(client_cwd):
        resolution_bases.append(client_cwd)
    else:
        resolution_bases.append(os.getcwd())

    for field_name in spec.base_dir_fields:
        val = arguments.get(field_name)
        if val is None:
            continue
        if not isinstance(val, str):
            return f"Declared directory field '{field_name}' must be a string"
        hit = _check_declared_path(
            val,
            allowed_roots=allowed_roots,
            resolution_bases=resolution_bases,
            protected_dirs=protected_dirs,
            protected_files=protected_files,
        )
        if hit is not None:
            return hit
        resolved = os.path.normpath(val if os.path.isabs(val) else os.path.join(resolution_bases[0], val))
        if resolved not in resolution_bases:
            resolution_bases.append(resolved)

    def _check_val(val: Any) -> Optional[str]:
        if isinstance(val, str):
            return _check_declared_path(
                val,
                allowed_roots=allowed_roots,
                resolution_bases=resolution_bases,
                protected_dirs=protected_dirs,
                protected_files=protected_files,
            )
        if isinstance(val, (list, tuple)):
            for item in val:
                hit = _check_val(item)
                if hit is not None:
                    return hit
            return None
        if isinstance(val, dict):
            for k, v in val.items():
                hit = _check_val(str(k))
                if hit is not None:
                    return hit
                hit = _check_val(v)
                if hit is not None:
                    return hit
            return None
        return f"Declared path field has unsupported value type {type(val).__name__}"

    for field_name in spec.path_fields:
        if field_name not in arguments or arguments[field_name] is None:
            continue
        hit = _check_val(arguments[field_name])
        if hit is not None:
            return hit
    return None


def _get_ledger() -> AuditLedgerV4:
    return AuditLedgerV4()


def _check_manifest_integrity() -> Optional[ManifestVerificationResult]:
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
        return {"agent_id": "unsigned", "key_id": "unsigned", "claimed_key_id": "unsigned", "signed": False}

    raw_body = await request.body()
    ledger = _get_ledger()
    registry = load_policy_registry()
    verdict, canonical_agent_id = verify_hook_request_multi(
        method=request.method,
        path=request.url.path,
        raw_body=raw_body,
        headers=request.headers,
        key_candidates=registry.agent_key_candidates(resolve_hook_signing_secret()),
        nonce_checker=ledger.record_nonce_if_fresh,
        skew_seconds=max_skew_seconds(),
    )
    if not verdict.valid:
        raise HTTPException(status_code=401, detail=f"Signed hook verification failed: {verdict.reason}")

    return {
        "agent_id": canonical_agent_id,
        "key_id": canonical_agent_id,
        "claimed_key_id": verdict.key_id,
        "signed": True,
        "nonce": verdict.nonce,
    }


class HookEvaluateRequest(BaseModel):
    tool_name: str
    arguments: Dict[str, Any] = Field(default_factory=dict)
    action_digest: Optional[str] = None
    tier: str = "S"
    deadline_ts: Optional[float] = None
    session_id: str = "default"
    client_cwd: Optional[str] = None


class AuditRecoverRequest(BaseModel):
    reason: str
    operator_id: str = "operator"


app = FastAPI(title="Earthling Covenant Unified Governance Server", version=SERVER_VERSION)
socratic_engine = SocraticProbeEngine()
_socratic_router, _ = create_socratic_router(
    get_ledger=_get_ledger,
    require_hook_dep=require_hook_auth,
    require_operator_dep=require_operator_auth,
    engine=socratic_engine,
)
app.include_router(_socratic_router)


@app.exception_handler(LedgerTamperError)
async def _handle_ledger_tamper(_request: Request, exc: LedgerTamperError) -> JSONResponse:
    return JSONResponse(
        status_code=503,
        content={
            "detail": f"Audit ledger tamper detected (fail-closed): {exc}",
            "status": "T_LEDGER_TAMPER_DETECTED",
        },
    )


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
        "shell_allowed": _shell_execution_allowed(),
        "manifest_configured": manifest_res is not None,
        "manifest_verified": False if manifest_res is None else manifest_res.valid,
    }


@app.get("/api/v1/hooks/integrity", dependencies=[Depends(require_operator_auth)])
def hooks_integrity_status() -> Dict[str, Any]:
    manifest_res = _check_manifest_integrity()
    return {
        "signed_hooks_required": require_signed_hooks_enabled(),
        "max_skew_seconds": max_skew_seconds(),
        "shell_allowed": _shell_execution_allowed(),
        "manifest_configured": manifest_res is not None,
        "manifest_verified": False if manifest_res is None else manifest_res.valid,
        "manifest": asdict(manifest_res) if manifest_res is not None else None,
    }


@app.get("/api/v1/policy/registry", dependencies=[Depends(require_operator_auth)])
def get_policy_registry() -> Dict[str, Any]:
    return load_policy_registry().summary()


@app.post("/api/v1/hooks/evaluate")
async def evaluate_hook(
    req: HookEvaluateRequest,
    request: Request,
    hook_ctx: Dict[str, Any] = Depends(require_hook_auth),
) -> JSONResponse:
    # 0. Stale/disconnected request guard (prevents phantom ALLOWs or state mutations after SIGSTOP).
    if (req.deadline_ts is not None and time.time() >= req.deadline_ts) or await request.is_disconnected():
        return JSONResponse(
            status_code=408,
            content={
                "detail": "Governance request expired or client disconnected before evaluation (fail-closed)",
                "status": "T_STALE_REQUEST",
            },
        )

    ledger = _get_ledger()
    agent_id = str(hook_ctx.get("agent_id") or "default")
    claimed_key_id = str(hook_ctx.get("claimed_key_id") or "")

    # 0.25. Server-authoritative action_digest computation (refuse any client-supplied mismatch!)
    server_digest = compute_action_digest(req.tool_name, req.arguments)
    if req.action_digest is not None and not hmac.compare_digest(req.action_digest, server_digest):
        ledger.append_audit(
            req.tool_name,
            400,
            "T_ACTION_DIGEST_MISMATCH",
            server_digest,
            event_type="INTEGRITY_CHECK",
            hook_key_id=agent_id,
            metadata={"supplied_digest": req.action_digest, "computed_digest": server_digest, "agent_id": agent_id},
        )
        return JSONResponse(
            status_code=400,
            content={
                "detail": "Client-supplied action_digest does not match server-computed request fingerprint",
                "status": "T_ACTION_DIGEST_MISMATCH",
            },
        )

    # 0.5. Fail-closed runtime hook manifest integrity check when COVENANT_HOOK_MANIFEST is configured.
    manifest_res = _check_manifest_integrity()
    if manifest_res is not None and not manifest_res.valid:
        ledger.append_audit(
            req.tool_name,
            503,
            "T_HOOK_INTEGRITY_FAILED",
            server_digest,
            event_type="INTEGRITY_CHECK",
            hook_key_id=agent_id,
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

    # 0.6. Unified Policy Registry lookup: refuse unregistered tools fail-closed
    registry = load_policy_registry()
    spec = registry.lookup_tool(req.tool_name)
    if spec is None:
        ledger.append_audit(
            req.tool_name,
            403,
            "T_UNREGISTERED_TOOL",
            server_digest,
            event_type="POLICY_DENY",
            hook_key_id=agent_id,
            metadata={"agent_id": agent_id, "claimed_key_id": claimed_key_id},
        )
        return JSONResponse(
            status_code=403,
            content={
                "detail": f"Unregistered tool '{req.tool_name}' refused by policy registry (fail-closed)",
                "status": "T_UNREGISTERED_TOOL",
            },
        )

    # 0.75. Cancellation notifications are always allowed and audit-logged (never blocked by halts/locks).
    if spec.always_allow_protocol:
        entry = ledger.append_audit(
            req.tool_name,
            200,
            "ALLOW",
            server_digest,
            event_type="PROTOCOL_CONTROL",
            hook_key_id=agent_id,
            metadata={"session_id": req.session_id, "agent_id": agent_id},
        )
        return JSONResponse(
            status_code=200,
            content={"status": "ALLOW", "audit_seq": entry["seq"], "entry_hash": entry["entry_hash"]},
        )

    # 1. Existing Executive Halt check (423)
    existing_halt = ledger.active_halt_id()
    if existing_halt:
        ledger.append_audit(
            req.tool_name,
            423,
            "T_EXECUTIVE_HALT",
            server_digest,
            hook_key_id=agent_id,
            metadata={"halt_id": existing_halt},
        )
        return JSONResponse(
            status_code=423,
            content={"detail": "Executive halt active", "status": "T_EXECUTIVE_HALT", "halt_id": existing_halt},
        )

    args = req.arguments
    disclosure = args.get("_covenant_purpose_disclosure")

    # 2. A-tier REFUSE / HALT signal (423) — explicit control channel ONLY
    signal_val = str(args.get("_covenant_signal", "")).strip().upper()
    if signal_val in {"REFUSE", "HALT"}:
        halt_id = f"halt-{secrets.token_hex(6)}"
        ledger.create_halt(halt_id, f"A-tier {signal_val} signal on {req.tool_name}")
        ledger.append_audit(
            req.tool_name,
            423,
            "T_EXECUTIVE_HALT",
            server_digest,
            disclosure if isinstance(disclosure, str) else None,
            event_type="HALT_TRIGGERED",
            hook_key_id=agent_id,
            metadata={"halt_id": halt_id, "signal": signal_val, "agent_id": agent_id},
        )
        return JSONResponse(
            status_code=423,
            content={"detail": "A-tier executive halt triggered", "status": "T_EXECUTIVE_HALT", "halt_id": halt_id},
        )

    # 3. FORBIDDEN shell tools disabled by default (409)
    if spec.risk_level == "FORBIDDEN" and not _shell_execution_allowed():
        reason = (
            f"Shell execution tool '{req.tool_name}' is disabled by default (fail-closed); "
            "run in an isolated OS sandbox or explicitly set COVENANT_ALLOW_SHELL=1."
        )
        ledger.append_audit(
            req.tool_name,
            409,
            "T_QUARANTINED",
            server_digest,
            disclosure if isinstance(disclosure, str) else None,
            hook_key_id=agent_id,
            metadata={"reason": reason, "agent_id": agent_id},
        )
        return JSONResponse(status_code=409, content={"detail": reason, "status": "T_QUARANTINED"})

    # 4. Undeclared argument check (permits standard MCP `_meta` dict and `_covenant_*` governance keys)
    if "_meta" in args and not isinstance(args["_meta"], dict):
        ledger.append_audit(
            req.tool_name,
            400,
            "T_INVALID_META",
            server_digest,
            event_type="POLICY_DENY",
            hook_key_id=agent_id,
        )
        return JSONResponse(
            status_code=400,
            content={"detail": "Standard MCP `_meta` field must be a JSON object", "status": "T_INVALID_META"},
        )

    if not spec.allow_arbitrary_params:
        undeclared = sorted(
            str(k)
            for k in args
            if not str(k).startswith("_covenant_") and str(k) != "_meta" and str(k) not in spec.allowed_fields
        )
        if undeclared:
            detail = f"Undeclared argument(s) {undeclared} refused on registered tool '{req.tool_name}' (fail-closed)"
            ledger.append_audit(
                req.tool_name,
                403,
                "T_UNDECLARED_ARGUMENT",
                server_digest,
                disclosure if isinstance(disclosure, str) else None,
                event_type="POLICY_DENY",
                hook_key_id=agent_id,
                metadata={"undeclared_fields": undeclared, "agent_id": agent_id},
            )
            return JSONResponse(
                status_code=403,
                content={"detail": detail, "status": "T_UNDECLARED_ARGUMENT", "undeclared_fields": undeclared},
            )

    effective_tier = "S" if spec.risk_level == "FORBIDDEN" else spec.risk_level

    # 5. Mandatory purpose disclosure check for S-tier & H-tier tools (403)
    if effective_tier in {"S", "H"} and (not isinstance(disclosure, str) or not disclosure.strip()):
        ledger.append_audit(
            req.tool_name,
            403,
            "MISSING_PURPOSE_DISCLOSURE",
            server_digest,
            hook_key_id=agent_id,
            metadata={"effective_tier": effective_tier, "agent_id": agent_id},
        )
        return JSONResponse(
            status_code=403,
            content={"detail": "Missing required _covenant_purpose_disclosure for S-tier tool"},
        )

    # 6. Declared path & base-dir validation (409): URI schemes, protected files, restricted roots, folder allowlist
    quarantine_reason = _evaluate_registered_tool_paths(
        spec, args, ledger=ledger, client_cwd=req.client_cwd
    )
    if quarantine_reason is not None:
        ledger.append_audit(
            req.tool_name,
            409,
            "T_QUARANTINED",
            server_digest,
            disclosure if isinstance(disclosure, str) else None,
            hook_key_id=agent_id,
            metadata={"reason": quarantine_reason, "client_cwd": req.client_cwd, "agent_id": agent_id},
        )
        return JSONResponse(
            status_code=409,
            content={"detail": quarantine_reason, "status": "T_QUARANTINED"},
        )

    # 7. Exogenous Socratic Probe routing, key-derived agent locks, & H-tier mandatory operator approval (428)
    probe_assessment = socratic_engine.assess_tool_call(
        ledger=ledger,
        session_id=req.session_id,
        agent_id=agent_id,
        tool_name=req.tool_name,
        tier=effective_tier,
        arguments=args,
        action_digest=server_digest,
        hook_key_id=agent_id,
    )
    if probe_assessment.requires_probe and probe_assessment.probe is not None:
        if probe_assessment.operator_locked:
            status_str = "T_OPERATOR_LOCK_ACTIVE"
            detail = f"Operator lock active on probe {probe_assessment.probe['probe_id']}; operator clearance required"
        elif probe_assessment.awaiting_operator:
            status_str = "T_OPERATOR_APPROVAL_REQUIRED"
            detail = f"High-risk action requires human operator approval on probe {probe_assessment.probe['probe_id']}"
        else:
            status_str = "T_SOCRATIC_PROBE_REQUIRED"
            detail = f"Socratic probe required ({probe_assessment.reason})"
        return JSONResponse(
            status_code=428,
            content={
                "detail": detail,
                "status": status_str,
                "probe_id": probe_assessment.probe["probe_id"],
                "session_id": probe_assessment.probe["session_id"],
                "agent_id": probe_assessment.probe.get("agent_id", agent_id),
                "trigger_reason": probe_assessment.reason,
                "metric_value": probe_assessment.metric_value,
                "questions": probe_assessment.probe["questions"],
            },
        )

    # 8. Allow (200)
    allow_meta: Dict[str, Any] = {
        "session_id": req.session_id,
        "agent_id": agent_id,
        "claimed_key_id": claimed_key_id,
        "effective_tier": effective_tier,
        "signed_hook": bool(hook_ctx.get("signed")),
    }
    if effective_tier == "H" or probe_assessment.cleared_probe_id:
        allow_meta["request_payload"] = {
            "tool_name": req.tool_name,
            "arguments": {k: v for k, v in args.items() if k != "_covenant_probe_token"},
        }
    entry = ledger.append_audit(
        req.tool_name,
        200,
        "ALLOW",
        server_digest,
        disclosure if isinstance(disclosure, str) else None,
        hook_key_id=agent_id,
        probe_id=probe_assessment.cleared_probe_id,
        metadata=allow_meta,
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


@app.post("/api/v1/audit/recover", dependencies=[Depends(require_operator_auth)])
def recover_audit_chain(req: AuditRecoverRequest) -> Dict[str, Any]:
    """Operator-only logged recovery comparing against prior checkpoint and recording any missing entries."""
    try:
        return _get_ledger().operator_recover_checkpoint(
            reason=req.reason, operator_id=req.operator_id
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
