#!/usr/bin/env python3
"""Unified Governance Server (FastAPI + SQLite WAL hash-chained audit ledger).

Implements the v5.0.0 live smoke-test surface:
- GET  /health
- POST /api/v1/hooks/evaluate       (200 Allow, 403 Missing Disclosure, 409 Quarantine, 423 Executive Halt)
- POST /api/v1/halts/{halt_id}/resume (constant-time X-Operator-Token auth)
- GET  /api/v1/audit/logs           (constant-time X-Operator-Token auth, status/tool filtering)
- GET  /api/v1/audit/verify         (cryptographic hash-chain verification)
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

GENESIS_HASH = "0" * 64
RESTRICTED_PREFIXES = ("/etc/", "/root/", "/proc/", "/sys/")
RESTRICTED_ROOTS = tuple(p.rstrip("/") for p in RESTRICTED_PREFIXES)


def _check_restricted_path(path_val: str) -> Optional[str]:
    """Return a quarantine reason if path_val resolves into a restricted root."""
    if not path_val:
        return None
    if "\x00" in path_val:
        return f"Restricted target path quarantined (null byte): {path_val!r}"
    abs_path = os.path.abspath(path_val)
    candidates = (os.path.normpath(abs_path), os.path.realpath(abs_path))
    for cand in candidates:
        for root in RESTRICTED_ROOTS:
            if cand == root or cand.startswith(root + "/"):
                return f"Restricted target path quarantined: {path_val} (resolved: {cand})"
    return None


def _ledger_path() -> Path:
    return Path(os.environ.get("COVENANT_LEDGER_DB") or os.environ.get("AUDIT_LEDGER_PATH") or "audit_ledger.sqlite3")


def _connect() -> sqlite3.Connection:
    path = _ledger_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=FULL;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS audit_ledger (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            ts REAL NOT NULL,
            tool_name TEXT NOT NULL,
            http_status INTEGER NOT NULL,
            decision TEXT NOT NULL,
            action_digest TEXT NOT NULL,
            disclosure_hash TEXT,
            prev_hash TEXT NOT NULL,
            entry_hash TEXT NOT NULL
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS executive_halts (
            halt_id TEXT PRIMARY KEY,
            reason TEXT NOT NULL,
            active INTEGER NOT NULL,
            created_ts REAL NOT NULL,
            resumed_ts REAL
        );
        """
    )
    return conn


def _append_audit(
    tool_name: str,
    http_status: int,
    decision: str,
    action_digest: str,
    disclosure_text: Optional[str] = None,
) -> Dict[str, Any]:
    disclosure_hash = (
        hashlib.sha256(disclosure_text.encode("utf-8")).hexdigest() if disclosure_text else None
    )
    ts = time.time()
    conn = _connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT entry_hash FROM audit_ledger ORDER BY seq DESC LIMIT 1").fetchone()
        prev_hash = row[0] if row else GENESIS_HASH
        body = json.dumps(
            [prev_hash, round(ts, 6), tool_name, http_status, decision, action_digest, disclosure_hash],
            sort_keys=True,
        )
        entry_hash = hashlib.sha256(body.encode("utf-8")).hexdigest()
        cur = conn.execute(
            """
            INSERT INTO audit_ledger
            (ts, tool_name, http_status, decision, action_digest, disclosure_hash, prev_hash, entry_hash)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (ts, tool_name, http_status, decision, action_digest, disclosure_hash, prev_hash, entry_hash),
        )
        seq = cur.lastrowid
        conn.execute("COMMIT")
        return {"seq": seq, "entry_hash": entry_hash}
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def _active_halt_id() -> Optional[str]:
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT halt_id FROM executive_halts WHERE active = 1 ORDER BY created_ts DESC LIMIT 1"
        ).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def require_operator_auth(x_operator_token: Optional[str] = Header(default=None)) -> None:
    expected = os.environ.get("EC_TAS_OPERATOR_TOKEN") or os.environ.get("GOVERNANCE_OPERATOR_TOKEN") or ""
    if not expected or not x_operator_token or not hmac.compare_digest(x_operator_token, expected):
        raise HTTPException(status_code=401, detail="Unauthorized operator token")


def require_hook_auth(x_hook_token: Optional[str] = Header(default=None)) -> None:
    expected = os.environ.get("COVENANT_HOOK_TOKEN") or ""
    if not expected or not x_hook_token or not hmac.compare_digest(x_hook_token, expected):
        raise HTTPException(status_code=401, detail="Unauthorized hook token")


class HookEvaluateRequest(BaseModel):
    tool_name: str
    arguments: Dict[str, Any] = Field(default_factory=dict)
    action_digest: str
    tier: str = "N"
    deadline_ts: Optional[float] = None


app = FastAPI(title="Earthling Covenant Unified Governance Server", version="5.0.0")


@app.get("/health")
def health() -> Dict[str, Any]:
    _connect().close()
    return {"status": "ok", "version": "5.0.0"}


@app.post("/api/v1/hooks/evaluate", dependencies=[Depends(require_hook_auth)])
async def evaluate_hook(req: HookEvaluateRequest, request: Request) -> JSONResponse:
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

    # 1. Existing Executive Halt check (423)
    existing_halt = _active_halt_id()
    if existing_halt:
        _append_audit(req.tool_name, 423, "T_EXECUTIVE_HALT", req.action_digest)
        return JSONResponse(
            status_code=423,
            content={"detail": "Executive halt active", "status": "T_EXECUTIVE_HALT", "halt_id": existing_halt},
        )

    args = req.arguments
    disclosure = args.get("_covenant_purpose_disclosure")

    # 2. A-tier REFUSE / HALT signal (423)
    signal_val = str(args.get("_covenant_signal", "")).upper()
    content_val = str(args.get("content", ""))
    if signal_val in {"REFUSE", "HALT"} or "REFUSE/HALT" in content_val:
        halt_id = f"halt-{secrets.token_hex(6)}"
        conn = _connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "INSERT INTO executive_halts (halt_id, reason, active, created_ts) VALUES (?, ?, 1, ?)",
                (halt_id, f"A-tier signal on {req.tool_name}", time.time()),
            )
            conn.execute("COMMIT")
        finally:
            conn.close()
        _append_audit(req.tool_name, 423, "T_EXECUTIVE_HALT", req.action_digest, disclosure)
        return JSONResponse(
            status_code=423,
            content={"detail": "A-tier executive halt triggered", "status": "T_EXECUTIVE_HALT", "halt_id": halt_id},
        )

    # 3. S-tier mandatory purpose disclosure check (403)
    if req.tier.upper() == "S" and (not isinstance(disclosure, str) or not disclosure.strip()):
        _append_audit(req.tool_name, 403, "MISSING_PURPOSE_DISCLOSURE", req.action_digest)
        return JSONResponse(
            status_code=403,
            content={"detail": "Missing required _covenant_purpose_disclosure for S-tier tool"},
        )

    # 4. Policy / Quarantine check (409) with path canonicalization
    path_val = str(args.get("path", ""))
    quarantine_reason = _check_restricted_path(path_val)
    if quarantine_reason is not None:
        _append_audit(req.tool_name, 409, "T_QUARANTINED", req.action_digest, disclosure)
        return JSONResponse(
            status_code=409,
            content={"detail": quarantine_reason, "status": "T_QUARANTINED"},
        )

    # 5. Allow (200)
    entry = _append_audit(req.tool_name, 200, "ALLOW", req.action_digest, disclosure)
    return JSONResponse(status_code=200, content={"status": "ALLOW", "audit_seq": entry["seq"]})


@app.post("/api/v1/halts/{halt_id}/resume", dependencies=[Depends(require_operator_auth)])
def resume_halt(halt_id: str) -> Dict[str, Any]:
    conn = _connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT active FROM executive_halts WHERE halt_id = ?", (halt_id,)).fetchone()
        if row is None:
            conn.execute("ROLLBACK")
            raise HTTPException(status_code=404, detail=f"Unknown halt_id: {halt_id}")
        conn.execute(
            "UPDATE executive_halts SET active = 0, resumed_ts = ? WHERE halt_id = ?",
            (time.time(), halt_id),
        )
        conn.execute("COMMIT")
    finally:
        conn.close()
    _append_audit("operator_resume", 200, "HALT_RESUMED", hashlib.sha256(halt_id.encode()).hexdigest())
    return {"status": "RESUMED", "halt_id": halt_id}


@app.get("/api/v1/audit/logs", dependencies=[Depends(require_operator_auth)])
def get_audit_logs(
    http_status: Optional[int] = Query(default=None),
    tool_name: Optional[str] = Query(default=None),
) -> Dict[str, Any]:
    conn = _connect()
    try:
        clauses, params = [], []
        if http_status is not None:
            clauses.append("http_status = ?")
            params.append(http_status)
        if tool_name is not None:
            clauses.append("tool_name = ?")
            params.append(tool_name)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = conn.execute(
            f"SELECT seq, ts, tool_name, http_status, decision, action_digest, disclosure_hash, prev_hash, entry_hash "
            f"FROM audit_ledger {where} ORDER BY seq ASC",
            params,
        ).fetchall()
        cols = ["seq", "ts", "tool_name", "http_status", "decision", "action_digest", "disclosure_hash", "prev_hash", "entry_hash"]
        return {"count": len(rows), "entries": [dict(zip(cols, r)) for r in rows]}
    finally:
        conn.close()


@app.get("/api/v1/audit/verify", dependencies=[Depends(require_operator_auth)])
def verify_audit_chain() -> Dict[str, Any]:
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT seq, ts, tool_name, http_status, decision, action_digest, disclosure_hash, prev_hash, entry_hash "
            "FROM audit_ledger ORDER BY seq ASC"
        ).fetchall()
        expected_prev = GENESIS_HASH
        for seq, ts, tool_name, http_status, decision, action_digest, disclosure_hash, prev_hash, entry_hash in rows:
            if not hmac.compare_digest(prev_hash, expected_prev):
                return {"valid": False, "failed_seq": seq, "reason": "prev_hash mismatch"}
            body = json.dumps(
                [prev_hash, round(ts, 6), tool_name, http_status, decision, action_digest, disclosure_hash],
                sort_keys=True,
            )
            calc = hashlib.sha256(body.encode("utf-8")).hexdigest()
            if not hmac.compare_digest(entry_hash, calc):
                return {"valid": False, "failed_seq": seq, "reason": "entry_hash mismatch"}
            expected_prev = entry_hash
        return {"valid": True, "entries_verified": len(rows), "head_hash": expected_prev}
    finally:
        conn.close()
