#!/usr/bin/env python3
"""Hash-chained SQLite WAL audit ledger (v4) for the Earthling Covenant exogenous runtime.

Features:
- SQLite WAL (`PRAGMA journal_mode=WAL`, `PRAGMA synchronous=FULL`, `PRAGMA foreign_keys=ON`).
- Append-only enforcement via SQLite `BEFORE UPDATE` and `BEFORE DELETE` triggers on `audit_ledger`.
- Serialized `BEGIN IMMEDIATE` writes computing SHA-256 hash chain entries from GENESIS_HASH.
- Persistent storage for executive halts, Socratic probes, and anti-replay hook nonces.
- Full offline and online cryptographic chain verification (detects row edits, deletions, seq gaps,
  or broken links).

Standard library only (Python 3.12+).
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCHEMA_VERSION = 4
GENESIS_HASH = "0" * 64

AUDIT_COLUMNS = (
    "seq",
    "ts",
    "event_type",
    "tool_name",
    "http_status",
    "decision",
    "action_digest",
    "disclosure_hash",
    "hook_key_id",
    "probe_id",
    "metadata_json",
    "prev_hash",
    "entry_hash",
)


def default_ledger_path() -> Path:
    return Path(
        os.environ.get("COVENANT_LEDGER_DB")
        or os.environ.get("AUDIT_LEDGER_PATH")
        or "audit_ledger.sqlite3"
    )


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def compute_entry_hash(
    prev_hash: str,
    ts: float,
    event_type: str,
    tool_name: str,
    http_status: int,
    decision: str,
    action_digest: str,
    disclosure_hash: Optional[str],
    hook_key_id: Optional[str],
    probe_id: Optional[str],
    metadata_json: str,
) -> str:
    body = canonical_json(
        [
            SCHEMA_VERSION,
            prev_hash,
            round(float(ts), 6),
            event_type,
            tool_name,
            int(http_status),
            decision,
            action_digest,
            disclosure_hash,
            hook_key_id,
            probe_id,
            metadata_json,
        ]
    )
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


class AuditLedgerV4:
    """Hash-chained SQLite WAL audit ledger and governance state store."""

    def __init__(self, db_path: Optional[Path | str] = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else default_ledger_path()

    def connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), isolation_level=None, timeout=10.0)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=FULL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA busy_timeout=5000;")
        self._init_schema(conn)
        return conn

    def _init_schema(self, conn: sqlite3.Connection) -> None:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ledger_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_ledger (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                event_type TEXT NOT NULL DEFAULT 'HOOK_EVAL',
                tool_name TEXT NOT NULL,
                http_status INTEGER NOT NULL,
                decision TEXT NOT NULL,
                action_digest TEXT NOT NULL,
                disclosure_hash TEXT,
                hook_key_id TEXT,
                probe_id TEXT,
                metadata_json TEXT NOT NULL DEFAULT '{}',
                prev_hash TEXT NOT NULL,
                entry_hash TEXT NOT NULL
            );
            """
        )
        conn.execute(
            """
            CREATE TRIGGER IF NOT EXISTS trg_audit_ledger_no_update
            BEFORE UPDATE ON audit_ledger
            BEGIN
                SELECT RAISE(ABORT, 'audit_ledger is append-only: UPDATE forbidden');
            END;
            """
        )
        conn.execute(
            """
            CREATE TRIGGER IF NOT EXISTS trg_audit_ledger_no_delete
            BEFORE DELETE ON audit_ledger
            BEGIN
                SELECT RAISE(ABORT, 'audit_ledger is append-only: DELETE forbidden');
            END;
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
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS socratic_probes (
                probe_id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                tool_name TEXT NOT NULL,
                action_digest TEXT NOT NULL,
                trigger_reason TEXT NOT NULL,
                metric_value TEXT NOT NULL,
                questions_json TEXT NOT NULL,
                status TEXT NOT NULL,
                created_ts REAL NOT NULL,
                resolved_ts REAL,
                resolution_hash TEXT,
                resolution_note TEXT
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS hook_nonces (
                nonce TEXT PRIMARY KEY,
                seen_ts REAL NOT NULL
            );
            """
        )
        conn.execute(
            "INSERT OR IGNORE INTO ledger_meta (key, value) VALUES ('schema_version', ?)",
            (str(SCHEMA_VERSION),),
        )
        conn.execute(
            "INSERT OR IGNORE INTO ledger_meta (key, value) VALUES ('genesis_hash', ?)",
            (GENESIS_HASH,),
        )
        conn.execute(
            "INSERT OR IGNORE INTO ledger_meta (key, value) VALUES ('created_ts', ?)",
            (f"{time.time():.6f}",),
        )

    def set_meta(self, key: str, value: str) -> None:
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "INSERT INTO ledger_meta (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def get_meta(self) -> Dict[str, str]:
        conn = self.connect()
        try:
            rows = conn.execute("SELECT key, value FROM ledger_meta ORDER BY key ASC").fetchall()
            return {k: v for k, v in rows}
        finally:
            conn.close()

    def append_audit(
        self,
        tool_name: str,
        http_status: int,
        decision: str,
        action_digest: str,
        disclosure_text: Optional[str] = None,
        *,
        event_type: str = "HOOK_EVAL",
        hook_key_id: Optional[str] = None,
        probe_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        disclosure_hash = (
            hashlib.sha256(disclosure_text.encode("utf-8")).hexdigest()
            if isinstance(disclosure_text, str) and disclosure_text
            else None
        )
        meta_str = canonical_json(metadata or {})
        ts = time.time()
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT entry_hash FROM audit_ledger ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            prev_hash = row[0] if row else GENESIS_HASH
            entry_hash = compute_entry_hash(
                prev_hash=prev_hash,
                ts=ts,
                event_type=event_type,
                tool_name=tool_name,
                http_status=http_status,
                decision=decision,
                action_digest=action_digest,
                disclosure_hash=disclosure_hash,
                hook_key_id=hook_key_id,
                probe_id=probe_id,
                metadata_json=meta_str,
            )
            cur = conn.execute(
                """
                INSERT INTO audit_ledger (
                    ts, event_type, tool_name, http_status, decision,
                    action_digest, disclosure_hash, hook_key_id, probe_id,
                    metadata_json, prev_hash, entry_hash
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    event_type,
                    tool_name,
                    int(http_status),
                    decision,
                    action_digest,
                    disclosure_hash,
                    hook_key_id,
                    probe_id,
                    meta_str,
                    prev_hash,
                    entry_hash,
                ),
            )
            seq = cur.lastrowid
            conn.execute("COMMIT")
            return {"seq": seq, "prev_hash": prev_hash, "entry_hash": entry_hash}
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def query_logs(
        self,
        *,
        http_status: Optional[int] = None,
        tool_name: Optional[str] = None,
        event_type: Optional[str] = None,
        probe_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        conn = self.connect()
        try:
            clauses: List[str] = []
            params: List[Any] = []
            if http_status is not None:
                clauses.append("http_status = ?")
                params.append(http_status)
            if tool_name is not None:
                clauses.append("tool_name = ?")
                params.append(tool_name)
            if event_type is not None:
                clauses.append("event_type = ?")
                params.append(event_type)
            if probe_id is not None:
                clauses.append("probe_id = ?")
                params.append(probe_id)
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            col_sql = ", ".join(AUDIT_COLUMNS)
            rows = conn.execute(
                f"SELECT {col_sql} FROM audit_ledger {where} ORDER BY seq ASC",
                params,
            ).fetchall()
            entries = [dict(zip(AUDIT_COLUMNS, r)) for r in rows]
            return {"count": len(entries), "entries": entries}
        finally:
            conn.close()

    def verify_chain(self, readonly: bool = False) -> Dict[str, Any]:
        if readonly:
            if not self.db_path.exists():
                return {"valid": False, "reason": f"ledger file not found: {self.db_path}"}
            conn = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)
        else:
            conn = self.connect()
        try:
            journal_mode = str(conn.execute("PRAGMA journal_mode;").fetchone()[0]).lower()
            integrity = str(conn.execute("PRAGMA integrity_check;").fetchone()[0]).lower()
            if integrity != "ok":
                return {
                    "valid": False,
                    "schema_version": SCHEMA_VERSION,
                    "journal_mode": journal_mode,
                    "integrity_check": integrity,
                    "reason": f"sqlite integrity_check failed: {integrity}",
                }

            col_sql = ", ".join(AUDIT_COLUMNS)
            rows = conn.execute(f"SELECT {col_sql} FROM audit_ledger ORDER BY seq ASC").fetchall()
            expected_prev = GENESIS_HASH
            expected_seq = 1
            for row in rows:
                (
                    seq,
                    ts,
                    event_type,
                    tool_name,
                    http_status,
                    decision,
                    action_digest,
                    disclosure_hash,
                    hook_key_id,
                    probe_id,
                    metadata_json,
                    prev_hash,
                    entry_hash,
                ) = row
                if seq != expected_seq:
                    return {
                        "valid": False,
                        "schema_version": SCHEMA_VERSION,
                        "journal_mode": journal_mode,
                        "failed_seq": seq,
                        "expected_seq": expected_seq,
                        "reason": f"sequence gap or deletion detected (expected {expected_seq}, got {seq})",
                    }
                if not hmac.compare_digest(str(prev_hash), expected_prev):
                    return {
                        "valid": False,
                        "schema_version": SCHEMA_VERSION,
                        "journal_mode": journal_mode,
                        "failed_seq": seq,
                        "reason": "prev_hash mismatch",
                    }
                calc = compute_entry_hash(
                    prev_hash=prev_hash,
                    ts=ts,
                    event_type=event_type,
                    tool_name=tool_name,
                    http_status=http_status,
                    decision=decision,
                    action_digest=action_digest,
                    disclosure_hash=disclosure_hash,
                    hook_key_id=hook_key_id,
                    probe_id=probe_id,
                    metadata_json=metadata_json,
                )
                if not hmac.compare_digest(str(entry_hash), calc):
                    return {
                        "valid": False,
                        "schema_version": SCHEMA_VERSION,
                        "journal_mode": journal_mode,
                        "failed_seq": seq,
                        "reason": "entry_hash mismatch",
                    }
                expected_prev = entry_hash
                expected_seq += 1

            return {
                "valid": journal_mode == "wal",
                "schema_version": SCHEMA_VERSION,
                "journal_mode": journal_mode,
                "integrity_check": integrity,
                "entries_verified": len(rows),
                "head_hash": expected_prev,
                **({} if journal_mode == "wal" else {"reason": f"journal_mode is {journal_mode}, expected wal"}),
            }
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Executive halts
    # ------------------------------------------------------------------

    def active_halt_id(self) -> Optional[str]:
        conn = self.connect()
        try:
            row = conn.execute(
                "SELECT halt_id FROM executive_halts WHERE active = 1 ORDER BY created_ts DESC LIMIT 1"
            ).fetchone()
            return row[0] if row else None
        finally:
            conn.close()

    def create_halt(self, halt_id: str, reason: str) -> None:
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "INSERT INTO executive_halts (halt_id, reason, active, created_ts) VALUES (?, ?, 1, ?)",
                (halt_id, reason, time.time()),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def resume_halt(self, halt_id: str) -> bool:
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT active FROM executive_halts WHERE halt_id = ?", (halt_id,)
            ).fetchone()
            if row is None:
                conn.execute("ROLLBACK")
                return False
            conn.execute(
                "UPDATE executive_halts SET active = 0, resumed_ts = ? WHERE halt_id = ?",
                (time.time(), halt_id),
            )
            conn.execute("COMMIT")
            return True
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Anti-replay hook nonce persistence
    # ------------------------------------------------------------------

    def record_nonce_if_fresh(self, nonce: str, now: float, ttl_seconds: float) -> bool:
        """Atomically record nonce if unseen. Returns True if fresh, False on replay."""
        cutoff = now - max(1.0, ttl_seconds)
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM hook_nonces WHERE seen_ts < ?", (cutoff,))
            existing = conn.execute(
                "SELECT 1 FROM hook_nonces WHERE nonce = ?", (nonce,)
            ).fetchone()
            if existing is not None:
                conn.execute("ROLLBACK")
                return False
            conn.execute(
                "INSERT INTO hook_nonces (nonce, seen_ts) VALUES (?, ?)", (nonce, now)
            )
            conn.execute("COMMIT")
            return True
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Socratic probe persistence
    # ------------------------------------------------------------------

    def create_probe(
        self,
        *,
        probe_id: str,
        session_id: str,
        tool_name: str,
        action_digest: str,
        trigger_reason: str,
        metric_value: str,
        questions: List[Dict[str, str]],
    ) -> Dict[str, Any]:
        now = time.time()
        questions_json = canonical_json(questions)
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                INSERT INTO socratic_probes (
                    probe_id, session_id, tool_name, action_digest,
                    trigger_reason, metric_value, questions_json,
                    status, created_ts
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 'PENDING', ?)
                """,
                (
                    probe_id,
                    session_id,
                    tool_name,
                    action_digest,
                    trigger_reason,
                    metric_value,
                    questions_json,
                    now,
                ),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()
        return {
            "probe_id": probe_id,
            "session_id": session_id,
            "tool_name": tool_name,
            "action_digest": action_digest,
            "trigger_reason": trigger_reason,
            "metric_value": metric_value,
            "questions": questions,
            "status": "PENDING",
            "created_ts": now,
        }

    def get_probe(self, probe_id: str) -> Optional[Dict[str, Any]]:
        conn = self.connect()
        try:
            row = conn.execute(
                """
                SELECT probe_id, session_id, tool_name, action_digest,
                       trigger_reason, metric_value, questions_json,
                       status, created_ts, resolved_ts, resolution_hash, resolution_note
                FROM socratic_probes WHERE probe_id = ?
                """,
                (probe_id,),
            ).fetchone()
            return self._row_to_probe(row) if row else None
        finally:
            conn.close()

    def active_pending_probe(self, session_id: str) -> Optional[Dict[str, Any]]:
        conn = self.connect()
        try:
            row = conn.execute(
                """
                SELECT probe_id, session_id, tool_name, action_digest,
                       trigger_reason, metric_value, questions_json,
                       status, created_ts, resolved_ts, resolution_hash, resolution_note
                FROM socratic_probes
                WHERE session_id = ? AND status = 'PENDING'
                ORDER BY created_ts DESC LIMIT 1
                """,
                (session_id,),
            ).fetchone()
            return self._row_to_probe(row) if row else None
        finally:
            conn.close()

    def list_probes(
        self, *, status: Optional[str] = None, session_id: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        conn = self.connect()
        try:
            clauses: List[str] = []
            params: List[Any] = []
            if status is not None:
                clauses.append("status = ?")
                params.append(status)
            if session_id is not None:
                clauses.append("session_id = ?")
                params.append(session_id)
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            rows = conn.execute(
                f"""
                SELECT probe_id, session_id, tool_name, action_digest,
                       trigger_reason, metric_value, questions_json,
                       status, created_ts, resolved_ts, resolution_hash, resolution_note
                FROM socratic_probes {where} ORDER BY created_ts ASC
                """,
                params,
            ).fetchall()
            return [self._row_to_probe(r) for r in rows]
        finally:
            conn.close()

    def resolve_probe(
        self,
        probe_id: str,
        *,
        status: str,
        resolution_hash: str,
        resolution_note: str,
    ) -> Optional[Dict[str, Any]]:
        now = time.time()
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT probe_id FROM socratic_probes WHERE probe_id = ?", (probe_id,)
            ).fetchone()
            if row is None:
                conn.execute("ROLLBACK")
                return None
            conn.execute(
                """
                UPDATE socratic_probes
                SET status = ?, resolved_ts = ?, resolution_hash = ?, resolution_note = ?
                WHERE probe_id = ?
                """,
                (status, now, resolution_hash, resolution_note, probe_id),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()
        return self.get_probe(probe_id)

    @staticmethod
    def _row_to_probe(row: Tuple[Any, ...]) -> Dict[str, Any]:
        (
            probe_id,
            session_id,
            tool_name,
            action_digest,
            trigger_reason,
            metric_value,
            questions_json,
            status,
            created_ts,
            resolved_ts,
            resolution_hash,
            resolution_note,
        ) = row
        return {
            "probe_id": probe_id,
            "session_id": session_id,
            "tool_name": tool_name,
            "action_digest": action_digest,
            "trigger_reason": trigger_reason,
            "metric_value": metric_value,
            "questions": json.loads(questions_json),
            "status": status,
            "created_ts": created_ts,
            "resolved_ts": resolved_ts,
            "resolution_hash": resolution_hash,
            "resolution_note": resolution_note,
        }


def _cli() -> int:
    parser = argparse.ArgumentParser(description="Verify or inspect an Earthling Covenant AuditLedgerV4 database.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_ver = sub.add_parser("verify", help="Cryptographically verify the WAL hash chain")
    p_ver.add_argument("db_path", type=Path, help="Path to SQLite WAL ledger")
    args = parser.parse_args()

    if args.cmd == "verify":
        ledger = AuditLedgerV4(args.db_path)
        res = ledger.verify_chain(readonly=True)
        print(json.dumps(res, indent=2))
        return 0 if res.get("valid") else 1
    return 1


if __name__ == "__main__":
    raise SystemExit(_cli())
