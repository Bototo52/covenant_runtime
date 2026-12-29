#!/usr/bin/env python3
"""Hash-chained SQLite WAL audit ledger (v4) for the Earthling Covenant exogenous runtime.

Features:
- SQLite WAL (`PRAGMA journal_mode=WAL`, `PRAGMA synchronous=FULL`, `PRAGMA foreign_keys=ON`).
- Append-only enforcement via SQLite `BEFORE UPDATE` and `BEFORE DELETE` triggers on `audit_ledger`.
- Serialized `BEGIN IMMEDIATE` writes computing SHA-256 hash chain entries from GENESIS_HASH.
- External signed head checkpoint (`<db_path>.checkpoint.json` or `COVENANT_LEDGER_CHECKPOINT`)
  plus `ledger_meta` head tracking and trigger-presence verification to detect tail truncation
  and trigger removal.
- Persistent storage for executive halts, Socratic probes (with attempt counts and blocking states),
  and anti-replay hook nonces.
- Full offline and online cryptographic chain verification (`verify` CLI).

Standard library only (Python 3.12+).
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import sqlite3
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCHEMA_VERSION = 4
GENESIS_HASH = "0" * 64

REQUIRED_TRIGGERS = (
    "trg_audit_ledger_no_update",
    "trg_audit_ledger_no_delete",
)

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


def default_checkpoint_path(db_path: Path) -> Path:
    env_cp = os.environ.get("COVENANT_LEDGER_CHECKPOINT", "").strip()
    if env_cp:
        return Path(env_cp)
    return Path(f"{db_path}.checkpoint.json")


def _checkpoint_secret() -> str:
    return (
        os.environ.get("COVENANT_LEDGER_CHECKPOINT_KEY")
        or os.environ.get("COVENANT_HOOK_SIGNING_KEY")
        or os.environ.get("COVENANT_HOOK_TOKEN")
        or ""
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


def _sign_checkpoint_payload(payload: Dict[str, Any], secret: str) -> str:
    raw = canonical_json(payload).encode("utf-8")
    return hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()


class AuditLedgerV4:
    """Hash-chained SQLite WAL audit ledger and governance state store."""

    def __init__(
        self,
        db_path: Optional[Path | str] = None,
        checkpoint_path: Optional[Path | str] = None,
    ) -> None:
        self.db_path = Path(db_path) if db_path is not None else default_ledger_path()
        self.checkpoint_path = (
            Path(checkpoint_path) if checkpoint_path is not None else default_checkpoint_path(self.db_path)
        )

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
                attempts INTEGER NOT NULL DEFAULT 0,
                created_ts REAL NOT NULL,
                resolved_ts REAL,
                resolution_hash TEXT,
                resolution_note TEXT
            );
            """
        )
        # Forward-compatible migration for existing v4 DBs lacking attempts column
        cols = {r[1] for r in conn.execute("PRAGMA table_info(socratic_probes)").fetchall()}
        if "attempts" not in cols:
            conn.execute("ALTER TABLE socratic_probes ADD COLUMN attempts INTEGER NOT NULL DEFAULT 0;")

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
        conn.execute(
            "INSERT OR IGNORE INTO ledger_meta (key, value) VALUES ('head_seq', '0')"
        )
        conn.execute(
            "INSERT OR IGNORE INTO ledger_meta (key, value) VALUES ('head_hash', ?)",
            (GENESIS_HASH,),
        )

    def _write_checkpoint(self, head_seq: int, head_hash: str, ts: float) -> None:
        """Atomically persist external head checkpoint to detect tail truncation."""
        payload: Dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "db_name": self.db_path.name,
            "head_seq": int(head_seq),
            "head_hash": head_hash,
            "updated_ts": round(float(ts), 6),
        }
        secret = _checkpoint_secret()
        doc: Dict[str, Any] = {"payload": payload}
        if secret:
            doc["signature"] = f"v1={_sign_checkpoint_payload(payload, secret)}"

        self.checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            prefix=".cp_", suffix=".tmp", dir=str(self.checkpoint_path.parent)
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(doc, indent=2, sort_keys=True) + "\n")
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, self.checkpoint_path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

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
            seq = int(cur.lastrowid)
            conn.execute(
                "INSERT INTO ledger_meta (key, value) VALUES ('head_seq', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (str(seq),),
            )
            conn.execute(
                "INSERT INTO ledger_meta (key, value) VALUES ('head_hash', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (entry_hash,),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

        self._write_checkpoint(seq, entry_hash, ts)
        return {"seq": seq, "prev_hash": prev_hash, "entry_hash": entry_hash}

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

    def verify_chain(
        self,
        readonly: bool = False,
        *,
        checkpoint_path: Optional[Path | str] = None,
        require_checkpoint: bool = False,
        expected_head_seq: Optional[int] = None,
        expected_head_hash: Optional[str] = None,
    ) -> Dict[str, Any]:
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
                        "entries_verified": expected_seq - 1,
                        "failed_seq": seq,
                        "expected_seq": expected_seq,
                        "reason": f"sequence gap or deletion detected (expected {expected_seq}, got {seq})",
                    }
                if not hmac.compare_digest(str(prev_hash), expected_prev):
                    return {
                        "valid": False,
                        "schema_version": SCHEMA_VERSION,
                        "journal_mode": journal_mode,
                        "entries_verified": expected_seq - 1,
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
                        "entries_verified": expected_seq - 1,
                        "failed_seq": seq,
                        "reason": "entry_hash mismatch",
                    }
                expected_prev = entry_hash
                expected_seq += 1

            actual_count = len(rows)
            if journal_mode != "wal":
                return {
                    "valid": False,
                    "schema_version": SCHEMA_VERSION,
                    "journal_mode": journal_mode,
                    "integrity_check": integrity,
                    "entries_verified": actual_count,
                    "head_hash": expected_prev,
                    "reason": f"journal_mode is {journal_mode}, expected wal",
                }

            # Verify append-only triggers have not been dropped
            present_triggers = {
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='audit_ledger'"
                ).fetchall()
            }
            missing_triggers = [t for t in REQUIRED_TRIGGERS if t not in present_triggers]
            if missing_triggers:
                return {
                    "valid": False,
                    "schema_version": SCHEMA_VERSION,
                    "journal_mode": journal_mode,
                    "integrity_check": integrity,
                    "entries_verified": actual_count,
                    "head_hash": expected_prev,
                    "reason": f"append-only trigger(s) missing: {missing_triggers}",
                }

            # Verify sqlite_sequence & ledger_meta head watermark against actual row count (catches tail deletion)
            meta = dict(conn.execute("SELECT key, value FROM ledger_meta").fetchall())
            if "head_seq" in meta:
                try:
                    meta_seq = int(meta["head_seq"])
                except ValueError:
                    meta_seq = -1
                meta_hash = meta.get("head_hash", "")
                if meta_seq != actual_count or not hmac.compare_digest(meta_hash, expected_prev):
                    return {
                        "valid": False,
                        "schema_version": SCHEMA_VERSION,
                        "journal_mode": journal_mode,
                        "integrity_check": integrity,
                        "entries_verified": actual_count,
                        "expected_head_seq": meta_seq,
                        "head_hash": expected_prev,
                        "reason": (
                            f"tail truncation or head mismatch vs ledger_meta "
                            f"(actual_seq={actual_count}, meta_head_seq={meta_seq})"
                        ),
                    }

            seq_row = conn.execute(
                "SELECT seq FROM sqlite_sequence WHERE name = 'audit_ledger'"
            ).fetchone()
            if seq_row is not None and int(seq_row[0]) != actual_count:
                return {
                    "valid": False,
                    "schema_version": SCHEMA_VERSION,
                    "journal_mode": journal_mode,
                    "integrity_check": integrity,
                    "entries_verified": actual_count,
                    "expected_head_seq": int(seq_row[0]),
                    "head_hash": expected_prev,
                    "reason": (
                        f"tail truncation detected via sqlite_sequence "
                        f"(actual_seq={actual_count}, sqlite_sequence={int(seq_row[0])})"
                    ),
                }

            # Verify external checkpoint anchor if present or required
            cp_path = Path(checkpoint_path) if checkpoint_path is not None else self.checkpoint_path
            checkpoint_verified = False
            if cp_path.is_file():
                try:
                    cp_doc = json.loads(cp_path.read_text(encoding="utf-8"))
                    cp_payload = cp_doc.get("payload", {})
                    cp_seq = int(cp_payload["head_seq"])
                    cp_hash = str(cp_payload["head_hash"])
                except Exception as exc:
                    return {
                        "valid": False,
                        "schema_version": SCHEMA_VERSION,
                        "journal_mode": journal_mode,
                        "entries_verified": actual_count,
                        "head_hash": expected_prev,
                        "reason": f"malformed external checkpoint file {cp_path}: {exc}",
                    }
                secret = _checkpoint_secret()
                cp_sig = cp_doc.get("signature")
                if isinstance(cp_sig, str) and secret:
                    expected_sig = f"v1={_sign_checkpoint_payload(cp_payload, secret)}"
                    if not hmac.compare_digest(cp_sig, expected_sig):
                        return {
                            "valid": False,
                            "schema_version": SCHEMA_VERSION,
                            "journal_mode": journal_mode,
                            "entries_verified": actual_count,
                            "head_hash": expected_prev,
                            "reason": "external checkpoint HMAC signature mismatch",
                        }
                if cp_seq != actual_count or not hmac.compare_digest(cp_hash, expected_prev):
                    return {
                        "valid": False,
                        "schema_version": SCHEMA_VERSION,
                        "journal_mode": journal_mode,
                        "entries_verified": actual_count,
                        "expected_head_seq": cp_seq,
                        "head_hash": expected_prev,
                        "reason": (
                            f"tail truncation or head mismatch vs external checkpoint "
                            f"(actual_seq={actual_count}, checkpoint_head_seq={cp_seq})"
                        ),
                    }
                checkpoint_verified = True
            elif require_checkpoint and actual_count > 0:
                return {
                    "valid": False,
                    "schema_version": SCHEMA_VERSION,
                    "journal_mode": journal_mode,
                    "entries_verified": actual_count,
                    "head_hash": expected_prev,
                    "reason": f"required external checkpoint missing: {cp_path}",
                }

            # Optional explicit caller-pinned head assertion
            if expected_head_seq is not None and actual_count != expected_head_seq:
                return {
                    "valid": False,
                    "schema_version": SCHEMA_VERSION,
                    "journal_mode": journal_mode,
                    "entries_verified": actual_count,
                    "expected_head_seq": expected_head_seq,
                    "head_hash": expected_prev,
                    "reason": f"head_seq mismatch (actual={actual_count}, expected={expected_head_seq})",
                }
            if expected_head_hash is not None and not hmac.compare_digest(expected_prev, expected_head_hash):
                return {
                    "valid": False,
                    "schema_version": SCHEMA_VERSION,
                    "journal_mode": journal_mode,
                    "entries_verified": actual_count,
                    "head_hash": expected_prev,
                    "reason": "head_hash mismatch against expected anchor",
                }

            return {
                "valid": True,
                "schema_version": SCHEMA_VERSION,
                "journal_mode": journal_mode,
                "integrity_check": integrity,
                "entries_verified": actual_count,
                "head_hash": expected_prev,
                "checkpoint_verified": checkpoint_verified,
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
                    status, attempts, created_ts
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 'PENDING', 0, ?)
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
            "attempts": 0,
            "created_ts": now,
        }

    def get_probe(self, probe_id: str) -> Optional[Dict[str, Any]]:
        conn = self.connect()
        try:
            row = conn.execute(
                """
                SELECT probe_id, session_id, tool_name, action_digest,
                       trigger_reason, metric_value, questions_json,
                       status, attempts, created_ts, resolved_ts, resolution_hash, resolution_note
                FROM socratic_probes WHERE probe_id = ?
                """,
                (probe_id,),
            ).fetchone()
            return self._row_to_probe(row) if row else None
        finally:
            conn.close()

    def active_pending_probe(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Return any unresolved or failed-locked Socratic probe blocking session_id."""
        conn = self.connect()
        try:
            row = conn.execute(
                """
                SELECT probe_id, session_id, tool_name, action_digest,
                       trigger_reason, metric_value, questions_json,
                       status, attempts, created_ts, resolved_ts, resolution_hash, resolution_note
                FROM socratic_probes
                WHERE session_id = ? AND status IN ('PENDING', 'REJECTED')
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
                       status, attempts, created_ts, resolved_ts, resolution_hash, resolution_note
                FROM socratic_probes {where} ORDER BY created_ts ASC
                """,
                params,
            ).fetchall()
            return [self._row_to_probe(r) for r in rows]
        finally:
            conn.close()

    def record_probe_rejection(
        self,
        probe_id: str,
        *,
        resolution_hash: str,
        resolution_note: str,
        lock_status: str = "PENDING",
    ) -> Optional[Dict[str, Any]]:
        """Increment failed attempt counter while keeping the probe blocking the session."""
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT attempts FROM socratic_probes WHERE probe_id = ?", (probe_id,)
            ).fetchone()
            if row is None:
                conn.execute("ROLLBACK")
                return None
            new_attempts = int(row[0]) + 1
            conn.execute(
                """
                UPDATE socratic_probes
                SET status = ?, attempts = ?, resolution_hash = ?, resolution_note = ?
                WHERE probe_id = ?
                """,
                (lock_status, new_attempts, resolution_hash, resolution_note, probe_id),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()
        return self.get_probe(probe_id)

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
            attempts,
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
            "attempts": attempts,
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
    p_ver.add_argument("--checkpoint", type=Path, default=None, help="External checkpoint JSON path")
    p_ver.add_argument("--require-checkpoint", action="store_true", help="Fail if external checkpoint is absent")
    args = parser.parse_args()

    if args.cmd == "verify":
        ledger = AuditLedgerV4(args.db_path, checkpoint_path=args.checkpoint)
        res = ledger.verify_chain(readonly=True, require_checkpoint=args.require_checkpoint)
        print(json.dumps(res, indent=2))
        return 0 if res.get("valid") else 1
    return 1


if __name__ == "__main__":
    raise SystemExit(_cli())
