#!/usr/bin/env python3
"""Hash-chained SQLite WAL audit ledger (v4) for the Earthling Covenant exogenous runtime.

Features:
- SQLite WAL (`PRAGMA journal_mode=WAL`, `PRAGMA synchronous=FULL`, `PRAGMA foreign_keys=ON`).
- Append-only enforcement via SQLite `BEFORE UPDATE` and `BEFORE DELETE` triggers on `audit_ledger`.
- Strictly linearizable writes (per-DB thread lock + `fcntl.flock` + `BEGIN IMMEDIATE`) so
  concurrent writers never race between SQLite commit and external checkpoint/mirror writes.
- 2-Phase Signed Intent Crash Recovery (`<db_path>.intent.json`):
  Records the intended next `(prev_seq, prev_hash -> next_seq, next_hash)` BEFORE SQLite `COMMIT`,
  distinguishing honest crashes (between DB commit and primary checkpoint, OR between primary
  checkpoint and mirror checkpoint) from tampering or truncation.
- Fail-closed missing-checkpoint & unsigned-checkpoint guards: refuses to append if a non-empty
  ledger is missing its external checkpoint or has an unsigned/forged checkpoint while a signing
  key is configured.
- Transparent operator recovery (`operator_recover_checkpoint` / CLI `recover`): compares the
  surviving DB against the last signed checkpoint/mirror, records exact `missing_entries` and
  `expected_checkpoint_seq` in an immutable `OPERATOR_RECOVERY` audit row, and `verify_chain()`
  continues reporting recorded data loss (`data_loss_recorded`, `missing_entries_recorded`,
  `recovery_events`).
- Agent-key-only probe lookup (`active_operator_lock` & `active_pending_probe` query strictly by
  canonical `agent_id`, never `session_id`) and full `request_payload_json` storage on probes.

Standard library only (Python 3.12+).
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import hmac
import json
import os
import sqlite3
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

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

_THREAD_LOCKS_GUARD = threading.Lock()
_THREAD_LOCKS: Dict[str, threading.Lock] = {}


class LedgerTamperError(RuntimeError):
    """Raised when pre-append verification detects truncation, missing checkpoint, trigger removal, or forgery."""


def _thread_lock_for(db_path: Path) -> threading.Lock:
    key = str(db_path.resolve())
    with _THREAD_LOCKS_GUARD:
        lock = _THREAD_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _THREAD_LOCKS[key] = lock
        return lock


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


def optional_mirror_checkpoint_path() -> Optional[Path]:
    raw = os.environ.get("COVENANT_LEDGER_CHECKPOINT_MIRROR", "").strip()
    return Path(raw) if raw else None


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


def _sign_doc_payload(payload: Dict[str, Any], secret: str) -> str:
    raw = canonical_json(payload).encode("utf-8")
    return hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()


def _verify_signed_doc(doc: Dict[str, Any], *, secret: str, label: str) -> Tuple[bool, str, Dict[str, Any]]:
    payload = doc.get("payload")
    if not isinstance(payload, dict):
        return False, f"malformed {label}: missing payload", {}
    sig = doc.get("signature")
    if secret:
        if not isinstance(sig, str) or not sig.startswith("v1="):
            return False, f"unsigned {label} rejected while signing key is configured", {}
        expected = f"v1={_sign_doc_payload(payload, secret)}"
        if not hmac.compare_digest(sig, expected):
            return False, f"{label} HMAC signature mismatch", {}
    return True, "ok", payload


def _read_verified_checkpoint(cp_path: Path, *, secret: str) -> Tuple[bool, str, Optional[Tuple[int, str]]]:
    """Read and authenticate a checkpoint file without comparing against a DB head."""
    try:
        cp_doc = json.loads(cp_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return False, f"malformed external checkpoint file {cp_path}: {exc}", None

    ok, reason, cp_payload = _verify_signed_doc(cp_doc, secret=secret, label=f"external checkpoint ({cp_path.name})")
    if not ok:
        return False, reason, None
    try:
        cp_seq = int(cp_payload["head_seq"])
        cp_hash = str(cp_payload["head_hash"])
    except Exception as exc:
        return False, f"malformed external checkpoint payload {cp_path}: {exc}", None
    return True, "ok", (cp_seq, cp_hash)


def _verify_checkpoint_file(
    cp_path: Path,
    actual_count: int,
    actual_head_hash: str,
    *,
    secret: str,
) -> Tuple[bool, str, Optional[Tuple[int, str]]]:
    """Verify a checkpoint JSON file against actual_count/actual_head_hash."""
    ok, reason, vals = _read_verified_checkpoint(cp_path, secret=secret)
    if not ok or vals is None:
        return False, reason, None
    cp_seq, cp_hash = vals
    if cp_seq != actual_count or not hmac.compare_digest(cp_hash, actual_head_hash):
        return (
            False,
            f"tail truncation or head mismatch vs external checkpoint "
            f"(actual_seq={actual_count}, checkpoint_head_seq={cp_seq})",
            (cp_seq, cp_hash),
        )
    return True, "ok", (cp_seq, cp_hash)


def _atomic_write_json(path: Path, doc: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".cp_", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(doc, indent=2, sort_keys=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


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
        self.intent_path = Path(f"{self.db_path}.intent.json")
        self._lock_path = Path(f"{self.db_path}.lock")

    def protected_paths(self) -> List[Path]:
        """Return all filesystem paths belonging to this ledger that agents must never access."""
        paths = [
            self.db_path,
            Path(f"{self.db_path}-wal"),
            Path(f"{self.db_path}-shm"),
            Path(f"{self.db_path}-journal"),
            self.checkpoint_path,
            self.intent_path,
            self._lock_path,
        ]
        mirror = optional_mirror_checkpoint_path()
        if mirror is not None:
            paths.append(mirror)
        return paths

    @contextlib.contextmanager
    def _exclusive_write_lock(self) -> Iterator[None]:
        """Serialize SQLite commit + intent/checkpoint updates across threads and processes."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        tlock = _thread_lock_for(self.db_path)
        with tlock:
            fd = os.open(str(self._lock_path), os.O_CREAT | os.O_RDWR, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                yield
            finally:
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                finally:
                    os.close(fd)

    def connect(self, *, init_schema: bool = True) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), isolation_level=None, timeout=15.0)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=FULL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA busy_timeout=10000;")
        if init_schema:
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
                agent_id TEXT NOT NULL DEFAULT 'default',
                tool_name TEXT NOT NULL,
                action_digest TEXT NOT NULL,
                request_payload_json TEXT NOT NULL DEFAULT '{}',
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
        cols = {r[1] for r in conn.execute("PRAGMA table_info(socratic_probes)").fetchall()}
        if "attempts" not in cols:
            conn.execute("ALTER TABLE socratic_probes ADD COLUMN attempts INTEGER NOT NULL DEFAULT 0;")
        if "agent_id" not in cols:
            conn.execute("ALTER TABLE socratic_probes ADD COLUMN agent_id TEXT NOT NULL DEFAULT 'default';")
        if "request_payload_json" not in cols:
            conn.execute("ALTER TABLE socratic_probes ADD COLUMN request_payload_json TEXT NOT NULL DEFAULT '{}';")

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS agent_state (
                agent_id TEXT PRIMARY KEY,
                failed_attempts INTEGER NOT NULL DEFAULT 0,
                locked INTEGER NOT NULL DEFAULT 0,
                lock_probe_id TEXT,
                updated_ts REAL NOT NULL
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
        conn.execute("INSERT OR IGNORE INTO ledger_meta (key, value) VALUES ('head_seq', '0')")
        conn.execute(
            "INSERT OR IGNORE INTO ledger_meta (key, value) VALUES ('head_hash', ?)",
            (GENESIS_HASH,),
        )

    def _write_intent(
        self,
        *,
        prev_seq: int,
        prev_hash: str,
        next_seq: int,
        next_hash: str,
        ts: float,
    ) -> None:
        """Phase-1 signed write-ahead intent persisted BEFORE SQLite COMMIT."""
        payload: Dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "db_name": self.db_path.name,
            "prev_seq": int(prev_seq),
            "prev_hash": prev_hash,
            "next_seq": int(next_seq),
            "next_hash": next_hash,
            "ts": round(float(ts), 6),
        }
        secret = _checkpoint_secret()
        doc: Dict[str, Any] = {"payload": payload}
        if secret:
            doc["signature"] = f"v1={_sign_doc_payload(payload, secret)}"
        _atomic_write_json(self.intent_path, doc)

    def _clear_intent(self) -> None:
        try:
            self.intent_path.unlink()
        except FileNotFoundError:
            pass

    def _read_verified_intent(self, secret: str) -> Optional[Dict[str, Any]]:
        if not self.intent_path.is_file():
            return None
        try:
            doc = json.loads(self.intent_path.read_text(encoding="utf-8"))
        except Exception:
            return None
        ok, _, payload = _verify_signed_doc(doc, secret=secret, label="crash-recovery intent")
        if not ok:
            return None
        return payload

    def _write_checkpoint_to(self, path: Path, head_seq: int, head_hash: str, ts: float) -> None:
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
            doc["signature"] = f"v1={_sign_doc_payload(payload, secret)}"
        _atomic_write_json(path, doc)

    def _write_checkpoint(self, head_seq: int, head_hash: str, ts: float) -> None:
        """Atomically persist external head checkpoint (and optional mirror)."""
        self._write_checkpoint_to(self.checkpoint_path, head_seq, head_hash, ts)
        mirror = optional_mirror_checkpoint_path()
        if mirror is not None and mirror.resolve() != self.checkpoint_path.resolve():
            self._write_checkpoint_to(mirror, head_seq, head_hash, ts)

    @staticmethod
    def _intent_bridges(
        intent: Optional[Dict[str, Any]],
        *,
        cp_seq: int,
        cp_hash: str,
        db_seq: int,
        db_hash: str,
        db_prev_link: str,
    ) -> bool:
        return (
            intent is not None
            and int(intent.get("prev_seq", -1)) == cp_seq
            and hmac.compare_digest(str(intent.get("prev_hash", "")), cp_hash)
            and int(intent.get("next_seq", -1)) == db_seq
            and db_seq == cp_seq + 1
            and hmac.compare_digest(str(intent.get("next_hash", "")), db_hash)
            and hmac.compare_digest(db_prev_link, cp_hash)
        )

    def _verify_pre_append(self, conn: sqlite3.Connection) -> Tuple[int, str]:
        """Verify triggers, watermarks, checkpoint, and optional mirror BEFORE appending.

        Handles honest crashes between DB commit and primary checkpoint OR between primary
        checkpoint and mirror checkpoint via `<db>.intent.json`, while failing closed on any
        truncation, missing checkpoint, or forgery.
        """
        present_triggers = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='audit_ledger'"
            ).fetchall()
        }
        missing = [t for t in REQUIRED_TRIGGERS if t not in present_triggers]
        if missing:
            raise LedgerTamperError(f"append-only trigger(s) missing before append: {missing}")

        count_row = conn.execute("SELECT COUNT(*), COALESCE(MAX(seq), 0) FROM audit_ledger").fetchone()
        row_count = int(count_row[0])
        max_seq = int(count_row[1])
        if row_count != max_seq:
            raise LedgerTamperError(
                f"sequence gap detected before append (row_count={row_count}, max_seq={max_seq})"
            )

        if max_seq > 0:
            head_row = conn.execute(
                f"SELECT {', '.join(AUDIT_COLUMNS)} FROM audit_ledger WHERE seq = ?",
                (max_seq,),
            ).fetchone()
            if head_row is None:
                raise LedgerTamperError(f"missing head row seq={max_seq}")
            (
                _,
                h_ts,
                h_evt,
                h_tool,
                h_status,
                h_dec,
                h_dig,
                h_disc,
                h_kid,
                h_pid,
                h_meta,
                h_prev,
                h_hash,
            ) = head_row
            recalc = compute_entry_hash(
                prev_hash=h_prev,
                ts=h_ts,
                event_type=h_evt,
                tool_name=h_tool,
                http_status=h_status,
                decision=h_dec,
                action_digest=h_dig,
                disclosure_hash=h_disc,
                hook_key_id=h_kid,
                probe_id=h_pid,
                metadata_json=h_meta,
            )
            if not hmac.compare_digest(str(h_hash), recalc):
                raise LedgerTamperError(f"head entry_hash tampered at seq={max_seq}")
            prev_hash = str(h_hash)
            head_prev_link = str(h_prev)
        else:
            prev_hash = GENESIS_HASH
            head_prev_link = GENESIS_HASH

        meta = dict(conn.execute("SELECT key, value FROM ledger_meta").fetchall())
        if "head_seq" in meta:
            try:
                meta_seq = int(meta["head_seq"])
            except ValueError as exc:
                raise LedgerTamperError("corrupt ledger_meta.head_seq") from exc
            meta_hash = meta.get("head_hash", "")
            if meta_seq != max_seq or not hmac.compare_digest(meta_hash, prev_hash):
                raise LedgerTamperError(
                    f"ledger_meta watermark mismatch before append "
                    f"(actual_seq={max_seq}, meta_head_seq={meta_seq})"
                )

        seq_row = conn.execute(
            "SELECT seq FROM sqlite_sequence WHERE name = 'audit_ledger'"
        ).fetchone()
        if seq_row is not None and int(seq_row[0]) != max_seq:
            raise LedgerTamperError(
                f"sqlite_sequence mismatch before append (actual_seq={max_seq}, sqlite_sequence={int(seq_row[0])})"
            )

        secret = _checkpoint_secret()
        intent = self._read_verified_intent(secret)

        # 1. Verify primary checkpoint (or recover honest crash between DB commit and checkpoint flush)
        if self.checkpoint_path.is_file():
            ok, reason, cp_vals = _verify_checkpoint_file(
                self.checkpoint_path, max_seq, prev_hash, secret=secret
            )
            if not ok:
                if cp_vals is not None and self._intent_bridges(
                    intent,
                    cp_seq=cp_vals[0],
                    cp_hash=cp_vals[1],
                    db_seq=max_seq,
                    db_hash=prev_hash,
                    db_prev_link=head_prev_link,
                ):
                    self._write_checkpoint_to(
                        self.checkpoint_path, max_seq, prev_hash, float(intent.get("ts", time.time()))  # type: ignore[union-attr]
                    )
                else:
                    raise LedgerTamperError(f"refusing to append over tampered ledger: {reason}")
        elif max_seq > 0:
            if self._intent_bridges(
                intent,
                cp_seq=0,
                cp_hash=GENESIS_HASH,
                db_seq=max_seq,
                db_hash=prev_hash,
                db_prev_link=head_prev_link,
            ):
                self._write_checkpoint_to(
                    self.checkpoint_path, max_seq, prev_hash, float(intent.get("ts", time.time()))  # type: ignore[union-attr]
                )
            else:
                raise LedgerTamperError(
                    f"external checkpoint missing for non-empty ledger (actual_seq={max_seq}, expected {self.checkpoint_path.name})"
                )

        # 2. Verify optional mirror checkpoint (or recover honest crash between primary checkpoint & mirror!)
        mirror = optional_mirror_checkpoint_path()
        if mirror is not None and mirror.is_file() and mirror.resolve() != self.checkpoint_path.resolve():
            ok, reason, m_vals = _verify_checkpoint_file(mirror, max_seq, prev_hash, secret=secret)
            if not ok:
                if m_vals is not None and self._intent_bridges(
                    intent,
                    cp_seq=m_vals[0],
                    cp_hash=m_vals[1],
                    db_seq=max_seq,
                    db_hash=prev_hash,
                    db_prev_link=head_prev_link,
                ):
                    self._write_checkpoint_to(
                        mirror, max_seq, prev_hash, float(intent.get("ts", time.time()))  # type: ignore[union-attr]
                    )
                else:
                    raise LedgerTamperError(f"refusing to append over tampered ledger (mirror): {reason}")

        # 3. Only clear intent AFTER both primary checkpoint AND mirror are confirmed in sync!
        if self.intent_path.is_file():
            self._clear_intent()

        return max_seq, prev_hash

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

        with self._exclusive_write_lock():
            existed = self.db_path.exists() and self.db_path.stat().st_size > 0
            conn = self.connect(init_schema=not existed)
            try:
                conn.execute("BEGIN IMMEDIATE")
                if existed:
                    tbl = conn.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='audit_ledger'"
                    ).fetchone()
                    if tbl is None:
                        self._init_schema(conn)
                prev_seq, prev_hash = self._verify_pre_append(conn)
                next_seq = prev_seq + 1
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
                # Phase 1: Write & fsync signed write-ahead intent BEFORE SQLite COMMIT
                self._write_intent(
                    prev_seq=prev_seq,
                    prev_hash=prev_hash,
                    next_seq=next_seq,
                    next_hash=entry_hash,
                    ts=ts,
                )
                # Phase 2: Insert row, update ledger_meta watermarks, and COMMIT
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
                if seq != next_seq:
                    raise LedgerTamperError(f"unexpected seq {seq} != {next_seq}")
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
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.DatabaseError:
                    pass
                raise
            finally:
                conn.close()

            # Phase 3: Flush external signed checkpoint + optional mirror
            self._write_checkpoint(seq, entry_hash, ts)
            # Phase 4: Clear completed intent ONLY after both primary and mirror are durable
            self._clear_intent()
            return {"seq": seq, "prev_hash": prev_hash, "entry_hash": entry_hash}

    def operator_recover_checkpoint(self, *, reason: str, operator_id: str = "operator") -> Dict[str, Any]:
        """Operator-only logged recovery comparing against last signed checkpoint & recording missing entries."""
        clean_reason = reason.strip()
        if len(clean_reason) < 4:
            raise ValueError("Operator recovery requires a non-empty reason (>=4 chars)")

        with self._exclusive_write_lock():
            if not self.db_path.exists():
                raise FileNotFoundError(f"Ledger not found: {self.db_path}")

            secret = _checkpoint_secret()
            # Inspect last known signed checkpoint / mirror BEFORE re-anchoring so loss is never hidden!
            expected_cp_seq: Optional[int] = None
            expected_cp_hash: Optional[str] = None
            prior_cp_status = "missing"
            anchor_candidates: List[Tuple[str, Path]] = [("primary", self.checkpoint_path)]
            mirror = optional_mirror_checkpoint_path()
            if mirror is not None and mirror.resolve() != self.checkpoint_path.resolve():
                anchor_candidates.append(("mirror", mirror))

            for label, apath in anchor_candidates:
                if not apath.is_file():
                    continue
                ok, why, vals = _read_verified_checkpoint(apath, secret=secret)
                if ok and vals is not None:
                    a_seq, a_hash = vals
                    if expected_cp_seq is None or a_seq > expected_cp_seq:
                        expected_cp_seq = a_seq
                        expected_cp_hash = a_hash
                        prior_cp_status = f"verified_{label}"
                elif prior_cp_status == "missing":
                    prior_cp_status = f"invalid_{label}:{why}"

            conn = self.connect(init_schema=False)
            try:
                conn.execute("BEGIN IMMEDIATE")
                journal_mode = str(conn.execute("PRAGMA journal_mode;").fetchone()[0]).lower()
                integrity = str(conn.execute("PRAGMA integrity_check;").fetchone()[0]).lower()
                if integrity != "ok" or journal_mode != "wal":
                    raise LedgerTamperError(f"Cannot recover corrupt DB (integrity={integrity}, mode={journal_mode})")

                col_sql = ", ".join(AUDIT_COLUMNS)
                rows = conn.execute(f"SELECT {col_sql} FROM audit_ledger ORDER BY seq ASC").fetchall()
                expected_prev = GENESIS_HASH
                expected_seq = 1
                for row in rows:
                    (
                        seq,
                        r_ts,
                        r_evt,
                        r_tool,
                        r_status,
                        r_dec,
                        r_dig,
                        r_disc,
                        r_kid,
                        r_pid,
                        r_meta,
                        r_prev,
                        r_hash,
                    ) = row
                    if seq != expected_seq or not hmac.compare_digest(str(r_prev), expected_prev):
                        raise LedgerTamperError(f"Surviving chain broken at seq={seq}; cannot auto-recover")
                    calc = compute_entry_hash(
                        prev_hash=r_prev,
                        ts=r_ts,
                        event_type=r_evt,
                        tool_name=r_tool,
                        http_status=r_status,
                        decision=r_dec,
                        action_digest=r_dig,
                        disclosure_hash=r_disc,
                        hook_key_id=r_kid,
                        probe_id=r_pid,
                        metadata_json=r_meta,
                    )
                    if not hmac.compare_digest(str(r_hash), calc):
                        raise LedgerTamperError(f"Surviving row hash mismatch at seq={seq}; cannot auto-recover")
                    expected_prev = str(r_hash)
                    expected_seq += 1

                # Also check ledger_meta watermark in case checkpoint file was deleted but meta kept higher head
                meta = dict(conn.execute("SELECT key, value FROM ledger_meta").fetchall())
                if "head_seq" in meta:
                    try:
                        m_seq = int(meta["head_seq"])
                        if expected_cp_seq is None or m_seq > expected_cp_seq:
                            expected_cp_seq = m_seq
                            expected_cp_hash = meta.get("head_hash")
                    except ValueError:
                        pass

                present_triggers = {
                    r[0]
                    for r in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='audit_ledger'"
                    ).fetchall()
                }
                restored_triggers = [t for t in REQUIRED_TRIGGERS if t not in present_triggers]
                self._init_schema(conn)

                surviving_seq = len(rows)
                missing_entries = (
                    max(0, expected_cp_seq - surviving_seq)
                    if expected_cp_seq is not None
                    else None
                )
                if expected_cp_seq is not None and surviving_seq < expected_cp_seq:
                    discrepancy = f"tail_truncation:{missing_entries}_entries_missing"
                elif prior_cp_status == "missing":
                    discrepancy = "prior_checkpoint_missing"
                elif prior_cp_status.startswith("invalid_"):
                    discrepancy = prior_cp_status
                elif expected_cp_hash and not hmac.compare_digest(expected_prev, expected_cp_hash):
                    discrepancy = "head_hash_diverged_from_checkpoint"
                else:
                    discrepancy = "checkpoint_resync"

                rec_ts = time.time()
                rec_meta_obj: Dict[str, Any] = {
                    "operator_id": operator_id,
                    "reason": clean_reason,
                    "recovered_from_seq": surviving_seq,
                    "recovered_from_hash": expected_prev,
                    "expected_checkpoint_seq": expected_cp_seq,
                    "expected_checkpoint_hash": expected_cp_hash,
                    "missing_entries": missing_entries,
                    "prior_checkpoint_status": prior_cp_status,
                    "discrepancy": discrepancy,
                    "restored_triggers": restored_triggers,
                }
                rec_meta = canonical_json(rec_meta_obj)
                rec_digest = hashlib.sha256(
                    f"recover:{surviving_seq}:{expected_cp_seq}:{expected_prev}:{clean_reason}".encode()
                ).hexdigest()
                rec_hash = compute_entry_hash(
                    prev_hash=expected_prev,
                    ts=rec_ts,
                    event_type="OPERATOR_RECOVERY",
                    tool_name="operator_ledger_recover",
                    http_status=200,
                    decision="LEDGER_RECOVERED",
                    action_digest=rec_digest,
                    disclosure_hash=None,
                    hook_key_id=operator_id,
                    probe_id=None,
                    metadata_json=rec_meta,
                )
                cur = conn.execute(
                    """
                    INSERT INTO audit_ledger (
                        ts, event_type, tool_name, http_status, decision,
                        action_digest, disclosure_hash, hook_key_id, probe_id,
                        metadata_json, prev_hash, entry_hash
                    )
                    VALUES (?, 'OPERATOR_RECOVERY', 'operator_ledger_recover', 200, 'LEDGER_RECOVERED',
                            ?, NULL, ?, NULL, ?, ?, ?)
                    """,
                    (rec_ts, rec_digest, operator_id, rec_meta, expected_prev, rec_hash),
                )
                new_seq = int(cur.lastrowid)
                conn.execute(
                    "INSERT INTO ledger_meta (key, value) VALUES ('head_seq', ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (str(new_seq),),
                )
                conn.execute(
                    "INSERT INTO ledger_meta (key, value) VALUES ('head_hash', ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (rec_hash,),
                )
                conn.execute("COMMIT")
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.DatabaseError:
                    pass
                raise
            finally:
                conn.close()

            self._write_checkpoint(new_seq, rec_hash, rec_ts)
            self._clear_intent()
            return {
                "status": "RECOVERED",
                "recovered_from_seq": surviving_seq,
                "expected_checkpoint_seq": expected_cp_seq,
                "missing_entries": missing_entries,
                "discrepancy": discrepancy,
                "new_head_seq": new_seq,
                "new_head_hash": rec_hash,
                "restored_triggers": restored_triggers,
            }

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
            conn = self.connect(init_schema=not (self.db_path.exists() and self.db_path.stat().st_size > 0))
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
            recovery_events: List[Dict[str, Any]] = []
            missing_entries_total = 0
            data_loss_recorded = False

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
                if event_type == "OPERATOR_RECOVERY":
                    try:
                        rmeta = json.loads(metadata_json)
                    except Exception:
                        rmeta = {}
                    miss = rmeta.get("missing_entries")
                    if isinstance(miss, int) and miss > 0:
                        missing_entries_total += miss
                        data_loss_recorded = True
                    elif rmeta.get("discrepancy") not in (None, "checkpoint_resync"):
                        data_loss_recorded = True
                    recovery_events.append(
                        {
                            "seq": seq,
                            "reason": rmeta.get("reason"),
                            "recovered_from_seq": rmeta.get("recovered_from_seq"),
                            "expected_checkpoint_seq": rmeta.get("expected_checkpoint_seq"),
                            "missing_entries": miss,
                            "discrepancy": rmeta.get("discrepancy"),
                        }
                    )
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

            cp_path = Path(checkpoint_path) if checkpoint_path is not None else self.checkpoint_path
            secret = _checkpoint_secret()
            checkpoint_verified = False
            if cp_path.is_file():
                ok, reason, _ = _verify_checkpoint_file(cp_path, actual_count, expected_prev, secret=secret)
                if not ok:
                    return {
                        "valid": False,
                        "schema_version": SCHEMA_VERSION,
                        "journal_mode": journal_mode,
                        "integrity_check": integrity,
                        "entries_verified": actual_count,
                        "head_hash": expected_prev,
                        "checkpoint_verified": False,
                        "reason": reason,
                    }
                checkpoint_verified = True
            elif require_checkpoint and actual_count > 0:
                return {
                    "valid": False,
                    "schema_version": SCHEMA_VERSION,
                    "journal_mode": journal_mode,
                    "integrity_check": integrity,
                    "entries_verified": actual_count,
                    "head_hash": expected_prev,
                    "checkpoint_verified": False,
                    "reason": f"required external checkpoint missing: {cp_path}",
                }

            mirror = optional_mirror_checkpoint_path()
            if mirror is not None and mirror.is_file() and mirror.resolve() != cp_path.resolve():
                ok, reason, _ = _verify_checkpoint_file(mirror, actual_count, expected_prev, secret=secret)
                if not ok:
                    return {
                        "valid": False,
                        "schema_version": SCHEMA_VERSION,
                        "journal_mode": journal_mode,
                        "integrity_check": integrity,
                        "entries_verified": actual_count,
                        "head_hash": expected_prev,
                        "checkpoint_verified": False,
                        "reason": f"mirror checkpoint verification failed: {reason}",
                    }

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

            result: Dict[str, Any] = {
                "valid": True,
                "schema_version": SCHEMA_VERSION,
                "journal_mode": journal_mode,
                "integrity_check": integrity,
                "entries_verified": actual_count,
                "head_hash": expected_prev,
                "checkpoint_verified": checkpoint_verified,
                "data_loss_recorded": data_loss_recorded,
                "missing_entries_recorded": missing_entries_total,
            }
            if recovery_events:
                result["recovery_events"] = recovery_events
            if data_loss_recorded:
                has_unknown_loss = any(
                    ev.get("missing_entries") is None
                    or (
                        ev.get("missing_entries") == 0
                        and ev.get("discrepancy") not in (None, "checkpoint_resync")
                    )
                    for ev in recovery_events
                )
                if missing_entries_total > 0 and has_unknown_loss:
                    loss_desc = f"{missing_entries_total}+ (plus unknown) missing entries"
                elif missing_entries_total > 0:
                    loss_desc = f"{missing_entries_total} missing entries"
                else:
                    loss_desc = "unknown missing entries"
                result["reason"] = (
                    f"chain verified after operator recovery, but prior loss recorded "
                    f"({loss_desc} across {len(recovery_events)} recovery event(s))"
                )
            return result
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
    # Per-agent cumulative failure tracking & agent-key-only Socratic probe persistence
    # ------------------------------------------------------------------

    def get_agent_state(self, agent_id: str) -> Dict[str, Any]:
        conn = self.connect()
        try:
            row = conn.execute(
                "SELECT failed_attempts, locked, lock_probe_id, updated_ts FROM agent_state WHERE agent_id = ?",
                (agent_id,),
            ).fetchone()
            if row is None:
                return {"agent_id": agent_id, "failed_attempts": 0, "locked": False, "lock_probe_id": None}
            return {
                "agent_id": agent_id,
                "failed_attempts": int(row[0]),
                "locked": bool(row[1]),
                "lock_probe_id": row[2],
                "updated_ts": row[3],
            }
        finally:
            conn.close()

    def increment_agent_failure(self, agent_id: str, probe_id: str, max_attempts: int) -> Tuple[int, bool]:
        now = time.time()
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT failed_attempts, locked FROM agent_state WHERE agent_id = ?",
                (agent_id,),
            ).fetchone()
            prev_fails = int(row[0]) if row else 0
            new_fails = prev_fails + 1
            now_locked = bool(row[1]) if row else False
            if new_fails >= max_attempts:
                now_locked = True
            conn.execute(
                """
                INSERT INTO agent_state (agent_id, failed_attempts, locked, lock_probe_id, updated_ts)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(agent_id) DO UPDATE SET
                    failed_attempts = excluded.failed_attempts,
                    locked = excluded.locked,
                    lock_probe_id = CASE WHEN excluded.locked = 1 THEN excluded.lock_probe_id ELSE agent_state.lock_probe_id END,
                    updated_ts = excluded.updated_ts
                """,
                (agent_id, new_fails, 1 if now_locked else 0, probe_id if now_locked else None, now),
            )
            conn.execute("COMMIT")
            return new_fails, now_locked
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def clear_agent_state(self, agent_id: str) -> None:
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "INSERT INTO agent_state (agent_id, failed_attempts, locked, lock_probe_id, updated_ts) "
                "VALUES (?, 0, 0, NULL, ?) "
                "ON CONFLICT(agent_id) DO UPDATE SET failed_attempts = 0, locked = 0, lock_probe_id = NULL, updated_ts = excluded.updated_ts",
                (agent_id, time.time()),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def create_probe(
        self,
        *,
        probe_id: str,
        session_id: str,
        agent_id: str,
        tool_name: str,
        action_digest: str,
        trigger_reason: str,
        metric_value: str,
        questions: List[Dict[str, str]],
        request_payload: Optional[Dict[str, Any]] = None,
        initial_status: str = "PENDING",
    ) -> Dict[str, Any]:
        now = time.time()
        questions_json = canonical_json(questions)
        req_payload = request_payload or {"tool_name": tool_name}
        req_payload_json = canonical_json(req_payload)
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                INSERT INTO socratic_probes (
                    probe_id, session_id, agent_id, tool_name, action_digest,
                    request_payload_json, trigger_reason, metric_value, questions_json,
                    status, attempts, created_ts
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    probe_id,
                    session_id,
                    agent_id,
                    tool_name,
                    action_digest,
                    req_payload_json,
                    trigger_reason,
                    metric_value,
                    questions_json,
                    initial_status,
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
            "agent_id": agent_id,
            "tool_name": tool_name,
            "action_digest": action_digest,
            "request_payload": req_payload,
            "trigger_reason": trigger_reason,
            "metric_value": metric_value,
            "questions": questions,
            "status": initial_status,
            "attempts": 0,
            "created_ts": now,
        }

    def get_probe(self, probe_id: str) -> Optional[Dict[str, Any]]:
        conn = self.connect()
        try:
            row = conn.execute(
                """
                SELECT probe_id, session_id, agent_id, tool_name, action_digest,
                       request_payload_json, trigger_reason, metric_value, questions_json,
                       status, attempts, created_ts, resolved_ts, resolution_hash, resolution_note
                FROM socratic_probes WHERE probe_id = ?
                """,
                (probe_id,),
            ).fetchone()
            return self._row_to_probe(row) if row else None
        finally:
            conn.close()

    def active_operator_lock(self, *, agent_id: str) -> Optional[Dict[str, Any]]:
        """Return any active REJECTED operator lock bound strictly to canonical agent_id (never session_id)."""
        conn = self.connect()
        try:
            row = conn.execute(
                """
                SELECT probe_id, session_id, agent_id, tool_name, action_digest,
                       request_payload_json, trigger_reason, metric_value, questions_json,
                       status, attempts, created_ts, resolved_ts, resolution_hash, resolution_note
                FROM socratic_probes
                WHERE agent_id = ? AND status = 'REJECTED'
                ORDER BY created_ts DESC LIMIT 1
                """,
                (agent_id,),
            ).fetchone()
            return self._row_to_probe(row) if row else None
        finally:
            conn.close()

    def active_pending_probe(self, *, agent_id: str) -> Optional[Dict[str, Any]]:
        """Return any unresolved PENDING, AWAITING_OPERATOR, or REJECTED probe strictly for agent_id."""
        conn = self.connect()
        try:
            row = conn.execute(
                """
                SELECT probe_id, session_id, agent_id, tool_name, action_digest,
                       request_payload_json, trigger_reason, metric_value, questions_json,
                       status, attempts, created_ts, resolved_ts, resolution_hash, resolution_note
                FROM socratic_probes
                WHERE agent_id = ? AND status IN ('PENDING', 'AWAITING_OPERATOR', 'REJECTED')
                ORDER BY created_ts DESC LIMIT 1
                """,
                (agent_id,),
            ).fetchone()
            return self._row_to_probe(row) if row else None
        finally:
            conn.close()

    def list_probes(
        self,
        *,
        status: Optional[str] = None,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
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
            if agent_id is not None:
                clauses.append("agent_id = ?")
                params.append(agent_id)
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            rows = conn.execute(
                f"""
                SELECT probe_id, session_id, agent_id, tool_name, action_digest,
                       request_payload_json, trigger_reason, metric_value, questions_json,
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

    def consume_verified_probe_atomic(
        self,
        probe_id: str,
        *,
        agent_id: str,
        action_digest: str,
        tool_name: Optional[str] = None,
        require_operator_approval: bool = False,
    ) -> bool:
        """Atomically transition a VERIFIED probe to CONSUMED exactly once (race-safe)."""
        now = time.time()
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            clauses = [
                "probe_id = ?",
                "status = 'VERIFIED'",
                "agent_id = ?",
                "action_digest = ?",
            ]
            params: List[Any] = [now, probe_id, agent_id, action_digest]
            if tool_name is not None:
                clauses.append("tool_name = ?")
                params.append(tool_name)
            if require_operator_approval:
                clauses.append("resolution_note = 'Approved by authenticated human operator'")
            cur = conn.execute(
                f"""
                UPDATE socratic_probes
                SET status = 'CONSUMED', resolved_ts = ?, resolution_note = 'Clearance token consumed on governed execution'
                WHERE {' AND '.join(clauses)}
                """,
                params,
            )
            changed = cur.rowcount == 1
            conn.execute("COMMIT")
            return changed
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    @staticmethod
    def _row_to_probe(row: Tuple[Any, ...]) -> Dict[str, Any]:
        (
            probe_id,
            session_id,
            agent_id,
            tool_name,
            action_digest,
            request_payload_json,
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
            "agent_id": agent_id,
            "tool_name": tool_name,
            "action_digest": action_digest,
            "request_payload": json.loads(request_payload_json) if request_payload_json else {},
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
    parser = argparse.ArgumentParser(description="Verify or recover an Earthling Covenant AuditLedgerV4 database.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ver = sub.add_parser("verify", help="Cryptographically verify the WAL hash chain")
    p_ver.add_argument("db_path", type=Path, help="Path to SQLite WAL ledger")
    p_ver.add_argument("--checkpoint", type=Path, default=None, help="External checkpoint JSON path")
    p_ver.add_argument("--require-checkpoint", action="store_true", help="Fail if external checkpoint is absent")

    p_rec = sub.add_parser("recover", help="Operator-only recovery: compare prior checkpoint, record missing entries, re-anchor, and log OPERATOR_RECOVERY")
    p_rec.add_argument("db_path", type=Path, help="Path to SQLite WAL ledger")
    p_rec.add_argument("--reason", required=True, help="Mandatory operator audit reason for recovery")
    p_rec.add_argument("--operator-id", default="operator-cli", help="Operator identifier recorded in the recovery entry")
    p_rec.add_argument("--checkpoint", type=Path, default=None, help="External checkpoint JSON path")

    args = parser.parse_args()

    if args.cmd == "verify":
        ledger = AuditLedgerV4(args.db_path, checkpoint_path=args.checkpoint)
        res = ledger.verify_chain(readonly=True, require_checkpoint=args.require_checkpoint)
        print(json.dumps(res, indent=2))
        return 0 if res.get("valid") else 1

    if args.cmd == "recover":
        ledger = AuditLedgerV4(args.db_path, checkpoint_path=args.checkpoint)
        res = ledger.operator_recover_checkpoint(reason=args.reason, operator_id=args.operator_id)
        print(json.dumps(res, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(_cli())
