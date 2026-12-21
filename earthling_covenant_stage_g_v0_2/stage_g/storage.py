"""SG01: Durable SQLite WAL storage, transactional outbox, and external RootCheckpoint sidecar."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import sqlite3
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from stage_f.coupling import HolonTree, RoundReport
from stage_f.ledger import GENESIS, LedgerRecord, RootCheckpoint
from stage_g.codec import (
    CHECKPOINT_FORMAT,
    HOST_MODEL_VERSION,
    AckRecord,
    HostAuditEntry,
    ReferralRecord,
    ReferralStatus,
    dumps,
    loads,
    make_audit_entry,
    snapshot_tree,
)
from stage_g.faults import StageGFaults

__all__ = [
    "StorageError",
    "CrashInjected",
    "DurableSync",
    "RoundCommitRecord",
    "HostStore",
]

CrashHook = Callable[[str], None]


class StorageError(RuntimeError):
    """Raised on storage invariant violations or malformed on-disk state."""


class CrashInjected(RuntimeError):
    """Raised by a test crash hook to simulate abrupt process termination."""


def _fsync_dir(directory: Path) -> None:
    if hasattr(os, "O_RDONLY"):
        fd = os.open(str(directory), os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


class DurableSync:
    """Sync abstraction that models real fsync durability and deterministic power-loss testing.

    When `skip_durable_sync` is False, every committed DB transaction and sidecar checkpoint
    is fsynced to disk and recorded as the latest durable disk image. When `skip_durable_sync`
    is True, fsync is skipped and the durable image is not advanced, so `simulate_power_loss()`
    deterministically discards unflushed writes.
    """

    def __init__(self, db_path: Path, checkpoint_path: Path) -> None:
        self.db_path = db_path
        self.checkpoint_path = checkpoint_path
        self.db_sync_count = 0
        self.checkpoint_sync_count = 0
        self.db_dirty = False
        self.checkpoint_dirty = False
        self._durable_db_bytes: Optional[bytes] = db_path.read_bytes() if db_path.exists() else None
        self._durable_checkpoint_bytes: Optional[bytes] = (
            checkpoint_path.read_bytes() if checkpoint_path.exists() else None
        )

    def mark_db_synced(self, conn: sqlite3.Connection) -> None:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        with open(self.db_path, "rb") as fh:
            os.fsync(fh.fileno())
        _fsync_dir(self.db_path.parent)
        self._durable_db_bytes = self.db_path.read_bytes()
        self.db_dirty = False
        self.db_sync_count += 1

    def mark_db_unsynced(self) -> None:
        self.db_dirty = True

    def mark_checkpoint_synced(self) -> None:
        _fsync_dir(self.checkpoint_path.parent)
        self._durable_checkpoint_bytes = (
            self.checkpoint_path.read_bytes() if self.checkpoint_path.exists() else None
        )
        self.checkpoint_dirty = False
        self.checkpoint_sync_count += 1

    def mark_checkpoint_unsynced(self) -> None:
        self.checkpoint_dirty = True

    def apply_power_loss(self) -> None:
        """Discard any writes not durably synced since the last sync barrier."""
        for suffix in ("-wal", "-shm"):
            side = Path(str(self.db_path) + suffix)
            if side.exists():
                side.unlink()
        if self._durable_db_bytes is None:
            if self.db_path.exists():
                self.db_path.unlink()
        else:
            self.db_path.write_bytes(self._durable_db_bytes)
        if self._durable_checkpoint_bytes is None:
            if self.checkpoint_path.exists():
                self.checkpoint_path.unlink()
        else:
            self.checkpoint_path.write_bytes(self._durable_checkpoint_bytes)
        self.db_dirty = False
        self.checkpoint_dirty = False


@dataclass(frozen=True)
class RoundCommitRecord:
    round_num: int
    transaction_id: str
    input_digest: str
    root_hash: str
    state_digest: str
    report: RoundReport


class HostStore:
    """SQLite WAL store plus external sidecar RootCheckpoint for Stage G v0.1."""

    def __init__(
        self,
        db_path: Path | str,
        checkpoint_path: Path | str,
        faults: StageGFaults = StageGFaults(),
        sync: Optional[DurableSync] = None,
    ) -> None:
        self.db_path = Path(db_path).resolve()
        self.checkpoint_path = Path(checkpoint_path).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        self.faults = faults
        self.sync = sync if sync is not None else DurableSync(self.db_path, self.checkpoint_path)
        self._conn = self._open_connection()
        self._init_schema()

    def _open_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA synchronous = OFF" if self.faults.skip_durable_sync else "PRAGMA synchronous = FULL")
        return conn

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None  # type: ignore[assignment]

    def _init_schema(self) -> None:
        fresh = not self._table_exists("meta")
        ddl_statements = (
            """CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )""",
            """CREATE TABLE IF NOT EXISTS round_commits (
                round_num INTEGER PRIMARY KEY,
                transaction_id TEXT NOT NULL,
                input_digest TEXT NOT NULL,
                root_hash TEXT NOT NULL,
                state_digest TEXT NOT NULL,
                snapshot_json TEXT NOT NULL,
                report_json TEXT NOT NULL
            )""",
            """CREATE TABLE IF NOT EXISTS holon_records (
                node_id TEXT NOT NULL,
                seq INTEGER NOT NULL,
                round_num INTEGER NOT NULL,
                entry_hash TEXT NOT NULL,
                record_json TEXT NOT NULL,
                PRIMARY KEY (node_id, seq)
            )""",
            """CREATE TABLE IF NOT EXISTS referrals (
                referral_id TEXT PRIMARY KEY,
                case_id TEXT NOT NULL,
                node_id TEXT NOT NULL,
                trigger TEXT NOT NULL,
                as_of_round INTEGER NOT NULL,
                due_after_round INTEGER NOT NULL,
                recipient_id TEXT,
                status TEXT NOT NULL,
                referral_digest TEXT NOT NULL,
                record_json TEXT NOT NULL
            )""",
            """CREATE TABLE IF NOT EXISTS acks (
                ack_id TEXT PRIMARY KEY,
                referral_id TEXT NOT NULL,
                referral_digest TEXT NOT NULL,
                recipient_id TEXT NOT NULL,
                acknowledged_round INTEGER NOT NULL,
                ack_digest TEXT NOT NULL,
                record_json TEXT NOT NULL
            )""",
            """CREATE TABLE IF NOT EXISTS host_audit (
                seq INTEGER PRIMARY KEY,
                prev_hash TEXT NOT NULL,
                kind TEXT NOT NULL,
                round_num INTEGER,
                entry_hash TEXT NOT NULL,
                entry_json TEXT NOT NULL
            )""",
        )
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            for stmt in ddl_statements:
                self._conn.execute(stmt)
            self._conn.execute("COMMIT")
        except BaseException:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise
        # Always establish a clean durable baseline image for a brand-new empty schema
        # so simulated power loss reverts unsynced round commits to round 0 cleanly.
        if fresh and self.sync._durable_db_bytes is None:
            self.sync.mark_db_synced(self._conn)

    def _table_exists(self, name: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
        ).fetchone()
        return row is not None

    def _finish_db_durability(self) -> None:
        if self.faults.skip_durable_sync:
            self.sync.mark_db_unsynced()
        else:
            self.sync.mark_db_synced(self._conn)

    def simulate_power_loss(self) -> None:
        """Close the store, drop any unsynced writes via DurableSync, and reopen."""
        self.close()
        self.sync.apply_power_loss()
        self._conn = self._open_connection()

    # -- Metadata & audit chain helpers ---------------------------------------------------------------

    def get_meta(self, key: str, default: Optional[str] = None) -> Optional[str]:
        row = self._conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return str(row["value"]) if row is not None else default

    def last_committed_round(self) -> int:
        raw = self.get_meta("last_committed_round")
        return int(raw) if raw is not None else 0

    def last_audit_entry(self) -> Optional[HostAuditEntry]:
        row = self._conn.execute(
            "SELECT entry_json FROM host_audit ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        return loads(row["entry_json"]) if row is not None else None

    def load_audit_chain(self) -> Tuple[HostAuditEntry, ...]:
        rows = self._conn.execute(
            "SELECT entry_json FROM host_audit ORDER BY seq ASC"
        ).fetchall()
        return tuple(loads(r["entry_json"]) for r in rows)

    def _append_audit_in_tx(
        self,
        prev: Optional[HostAuditEntry],
        kind: str,
        round_num: Optional[int],
        payload: Mapping[str, Any],
    ) -> HostAuditEntry:
        entry = make_audit_entry(prev, kind, round_num, payload)
        self._conn.execute(
            "INSERT INTO host_audit (seq, prev_hash, kind, round_num, entry_hash, entry_json) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (entry.seq, entry.prev_hash, entry.kind, entry.round_num, entry.entry_hash, dumps(entry)),
        )
        return entry

    # -- External RootCheckpoint sidecar --------------------------------------------------------------

    def write_checkpoint(
        self,
        checkpoint: RootCheckpoint,
        topology_version: str,
        root_id: str,
        audit_seq: Optional[int] = None,
        audit_head_hash: Optional[str] = None,
    ) -> None:
        """Atomically export the external RootCheckpoint + decision-journal anchor sidecar file."""
        if audit_seq is None or audit_head_hash is None:
            last_audit = self.last_audit_entry()
            audit_seq = last_audit.seq if last_audit is not None else 0
            audit_head_hash = last_audit.entry_hash if last_audit is not None else GENESIS
        payload = {
            "format": CHECKPOINT_FORMAT,
            "host_model_version": HOST_MODEL_VERSION,
            "topology_version": topology_version,
            "root_id": root_id,
            "seq": checkpoint.seq,
            "head_hash": checkpoint.head_hash,
            "audit_seq": audit_seq,
            "audit_head_hash": audit_head_hash,
        }
        body = dumps(payload).encode("utf-8")
        tmp_path = self.checkpoint_path.with_name(self.checkpoint_path.name + ".tmp")
        try:
            with open(tmp_path, "wb") as fh:
                fh.write(body)
                fh.flush()
                if not self.faults.skip_durable_sync:
                    os.fsync(fh.fileno())
            os.replace(tmp_path, self.checkpoint_path)
            if not self.faults.skip_durable_sync:
                _fsync_dir(self.checkpoint_path.parent)
        except BaseException:
            try:
                if tmp_path.exists():
                    tmp_path.unlink()
            except OSError:
                pass
            raise
        if self.faults.skip_durable_sync:
            self.sync.mark_checkpoint_unsynced()
        else:
            self.sync.mark_checkpoint_synced()

    def _anchor_current_journal(self, checkpoint: Optional[RootCheckpoint] = None) -> None:
        """Export the current external RootCheckpoint + decision-journal anchor if initialized."""
        topo_ver = self.get_meta("topology_version")
        root_id = self.get_meta("root_id")
        if topo_ver is None or root_id is None:
            return
        if checkpoint is None:
            db_round = self.last_committed_round()
            if db_round == 0:
                checkpoint = RootCheckpoint(0, GENESIS)
            else:
                rec = self.get_round_commit(db_round)
                if rec is None:
                    return
                checkpoint = RootCheckpoint(rec.round_num, rec.root_hash)
        last_audit = self.last_audit_entry()
        audit_seq = last_audit.seq if last_audit is not None else 0
        audit_head_hash = last_audit.entry_hash if last_audit is not None else GENESIS
        self.write_checkpoint(
            checkpoint,
            topo_ver,
            root_id,
            audit_seq=audit_seq,
            audit_head_hash=audit_head_hash,
        )

    def read_checkpoint(
        self,
        expected_topology_version: Optional[str] = None,
        expected_root_id: Optional[str] = None,
    ) -> Optional[RootCheckpoint]:
        """Read and validate the external RootCheckpoint sidecar, or None if not yet created."""
        if not self.checkpoint_path.exists():
            return None
        raw = loads(self.checkpoint_path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or raw.get("format") != CHECKPOINT_FORMAT:
            raise StorageError(f"malformed external RootCheckpoint sidecar at {self.checkpoint_path}")
        if expected_topology_version is not None and raw.get("topology_version") != expected_topology_version:
            raise StorageError(
                f"external RootCheckpoint topology_version {raw.get('topology_version')!r} "
                f"differs from expected {expected_topology_version!r}"
            )
        if expected_root_id is not None and raw.get("root_id") != expected_root_id:
            raise StorageError(
                f"external RootCheckpoint root_id {raw.get('root_id')!r} "
                f"differs from expected {expected_root_id!r}"
            )
        seq = raw.get("seq")
        head_hash = raw.get("head_hash")
        if isinstance(seq, bool) or not isinstance(seq, int) or seq < 0 or not isinstance(head_hash, str):
            raise StorageError("external RootCheckpoint has invalid seq or head_hash")
        return RootCheckpoint(seq, head_hash)

    def read_checkpoint_anchor(
        self,
        expected_topology_version: Optional[str] = None,
        expected_root_id: Optional[str] = None,
    ) -> Optional[Tuple[RootCheckpoint, Optional[int], Optional[str]]]:
        """Read external RootCheckpoint and optional decision-journal anchor (audit_seq, audit_head_hash)."""
        cp = self.read_checkpoint(expected_topology_version, expected_root_id)
        if cp is None:
            return None
        raw = loads(self.checkpoint_path.read_text(encoding="utf-8"))
        audit_seq = raw.get("audit_seq")
        audit_head_hash = raw.get("audit_head_hash")
        if audit_seq is not None or audit_head_hash is not None:
            if (
                isinstance(audit_seq, bool)
                or not isinstance(audit_seq, int)
                or audit_seq < 0
                or not isinstance(audit_head_hash, str)
            ):
                raise StorageError("external RootCheckpoint has invalid audit_seq or audit_head_hash")
        return cp, audit_seq, audit_head_hash

    # -- Atomic round commit & side-state persistence -------------------------------------------------

    def initialize_tree(self, tree: HolonTree) -> None:
        """Bind an empty store to `tree`'s topology, or verify an existing store matches."""
        existing_topo = self.get_meta("topology_version")
        if existing_topo is not None:
            if existing_topo != tree.topology.version or self.get_meta("root_id") != tree.topology.root_id:
                raise StorageError("store topology does not match supplied HolonTree")
            return
        snap_json = dumps(snapshot_tree(tree))
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            for k, v in (
                ("host_model_version", HOST_MODEL_VERSION),
                ("topology_version", tree.topology.version),
                ("root_id", tree.topology.root_id),
                ("last_committed_round", "0"),
                ("last_snapshot_json", snap_json),
            ):
                self._conn.execute("INSERT INTO meta (key, value) VALUES (?, ?)", (k, v))
            self._append_audit_in_tx(
                None,
                "host_initialized",
                0,
                {"topology_version": tree.topology.version, "root_id": tree.topology.root_id},
            )
            self._conn.execute("COMMIT")
        except BaseException:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise
        self._finish_db_durability()
        self.write_checkpoint(RootCheckpoint(0, GENESIS), tree.topology.version, tree.topology.root_id)

    def commit_round(
        self,
        tree: HolonTree,
        referrals: Sequence[ReferralRecord] = (),
        crash_hook: Optional[CrashHook] = None,
    ) -> RootCheckpoint:
        """Persist round N atomically to SQLite WAL, then export the external RootCheckpoint."""
        state = tree.state
        if state.round_num is None or state.report is None or state.transaction_id is None or state.input_digest is None:
            raise StorageError("cannot commit a HolonTree with no settled round")

        round_num = state.round_num
        checkpoint = tree.checkpoint()
        if checkpoint.seq != round_num:
            raise StorageError(f"checkpoint seq {checkpoint.seq} disagrees with round_num {round_num}")

        self.initialize_tree(tree)
        prev_round = self.last_committed_round()
        if round_num != prev_round + 1:
            raise StorageError(f"expected next commit round {prev_round + 1}, got {round_num}")

        snap_json = dumps(snapshot_tree(tree))
        report_json = dumps(state.report)
        state_digest = state.digest()
        root_id = tree.topology.root_id
        new_records: List[Tuple[str, LedgerRecord]] = []
        for node_id in sorted(tree.topology.nodes):
            chain = state.records[node_id]
            if len(chain) != round_num:
                raise StorageError(f"holon {node_id!r} chain length {len(chain)} != round_num {round_num}")
            new_records.append((node_id, chain[-1]))

        if crash_hook is not None:
            crash_hook("before_publish")

        # SG01 planted fault: advance external RootCheckpoint before DB commit
        if self.faults.advance_checkpoint_before_commit:
            self.write_checkpoint(checkpoint, tree.topology.version, root_id)

        # SG01 planted fault: commit non-root child records before root & round commit
        if self.faults.publish_child_before_root:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                for node_id, rec in new_records:
                    if node_id != root_id:
                        self._conn.execute(
                            "INSERT OR REPLACE INTO holon_records "
                            "(node_id, seq, round_num, entry_hash, record_json) VALUES (?, ?, ?, ?, ?)",
                            (node_id, rec.seq, rec.round_num, rec.entry_hash, dumps(rec)),
                        )
                self._conn.execute("COMMIT")
            except BaseException:
                if self._conn.in_transaction:
                    self._conn.execute("ROLLBACK")
                raise

        prev_audit = self.last_audit_entry()
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            for node_id, rec in new_records:
                self._conn.execute(
                    "INSERT OR REPLACE INTO holon_records "
                    "(node_id, seq, round_num, entry_hash, record_json) VALUES (?, ?, ?, ?, ?)",
                    (node_id, rec.seq, rec.round_num, rec.entry_hash, dumps(rec)),
                )
            self._conn.execute(
                "INSERT INTO round_commits "
                "(round_num, transaction_id, input_digest, root_hash, state_digest, snapshot_json, report_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (round_num, state.transaction_id, state.input_digest, checkpoint.head_hash,
                 state_digest, snap_json, report_json),
            )
            for ref in referrals:
                self._upsert_referral_in_tx(ref)
            self._conn.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES ('last_committed_round', ?)",
                (str(round_num),),
            )
            self._conn.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES ('last_snapshot_json', ?)",
                (snap_json,),
            )
            prev_audit = self._append_audit_in_tx(
                prev_audit,
                "round_committed",
                round_num,
                {
                    "transaction_id": state.transaction_id,
                    "input_digest": state.input_digest,
                    "root_hash": checkpoint.head_hash,
                    "state_digest": state_digest,
                    "referrals_queued": [r.referral_id for r in referrals],
                },
            )
            for ref in referrals:
                prev_audit = self._append_audit_in_tx(
                    prev_audit,
                    "referral_queued",
                    round_num,
                    {
                        "referral_id": ref.referral_id,
                        "case_id": ref.case_id,
                        "trigger": ref.trigger,
                        "status": ref.status,
                        "due_after_round": ref.due_after_round,
                        "referral_digest": ref.referral_digest,
                    },
                )
            if crash_hook is not None:
                crash_hook("mid_write")
            self._conn.execute("COMMIT")
        except BaseException:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise

        self._finish_db_durability()

        if crash_hook is not None:
            crash_hook("after_publish")

        if not self.faults.advance_checkpoint_before_commit:
            self.write_checkpoint(checkpoint, tree.topology.version, root_id)
        return checkpoint

    def persist_side_state(
        self,
        tree: HolonTree,
        kind: str,
        payload: Mapping[str, Any],
        referrals: Sequence[ReferralRecord] = (),
    ) -> HostAuditEntry:
        """Durably persist post-round decisions (orders, reviews, losses, approvals, etc.) and outbox rows."""
        self.initialize_tree(tree)
        snap_json = dumps(snapshot_tree(tree))
        round_num = tree.state.round_num or 0
        prev_audit = self.last_audit_entry()
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            self._conn.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES ('last_snapshot_json', ?)",
                (snap_json,),
            )
            for ref in referrals:
                self._upsert_referral_in_tx(ref)
            entry = self._append_audit_in_tx(prev_audit, kind, round_num, payload)
            self._conn.execute("COMMIT")
        except BaseException:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise
        self._finish_db_durability()
        self._anchor_current_journal(tree.checkpoint())
        return entry

    # -- Referral & acknowledgment persistence --------------------------------------------------------

    def _upsert_referral_in_tx(self, ref: ReferralRecord) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO referrals "
            "(referral_id, case_id, node_id, trigger, as_of_round, due_after_round, "
            "recipient_id, status, referral_digest, record_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                ref.referral_id,
                ref.case_id,
                ref.node_id,
                ref.trigger.value,
                ref.as_of_round,
                ref.due_after_round,
                ref.recipient_id,
                ref.status.value,
                ref.referral_digest,
                dumps(ref),
            ),
        )

    def update_referral(
        self,
        ref: ReferralRecord,
        audit_kind: str,
        round_num: Optional[int],
        audit_payload: Mapping[str, Any],
    ) -> HostAuditEntry:
        prev_audit = self.last_audit_entry()
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            self._upsert_referral_in_tx(ref)
            entry = self._append_audit_in_tx(prev_audit, audit_kind, round_num, audit_payload)
            self._conn.execute("COMMIT")
        except BaseException:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise
        self._finish_db_durability()
        self._anchor_current_journal()
        return entry

    def record_acknowledgment(
        self,
        ack: AckRecord,
        updated_referral: ReferralRecord,
    ) -> HostAuditEntry:
        prev_audit = self.last_audit_entry()
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            self._conn.execute(
                "INSERT INTO acks "
                "(ack_id, referral_id, referral_digest, recipient_id, acknowledged_round, ack_digest, record_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    ack.ack_id,
                    ack.referral_id,
                    ack.referral_digest,
                    ack.recipient_id,
                    ack.acknowledged_round,
                    ack.ack_digest,
                    dumps(ack),
                ),
            )
            self._upsert_referral_in_tx(updated_referral)
            entry = self._append_audit_in_tx(
                prev_audit,
                "referral_acknowledged",
                ack.acknowledged_round,
                {
                    "ack_id": ack.ack_id,
                    "referral_id": ack.referral_id,
                    "referral_digest": ack.referral_digest,
                    "recipient_id": ack.recipient_id,
                    "ack_digest": ack.ack_digest,
                },
            )
            self._conn.execute("COMMIT")
        except BaseException:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise
        self._finish_db_durability()
        self._anchor_current_journal()
        return entry

    def append_audit(
        self,
        kind: str,
        round_num: Optional[int],
        payload: Mapping[str, Any],
    ) -> HostAuditEntry:
        prev_audit = self.last_audit_entry()
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            entry = self._append_audit_in_tx(prev_audit, kind, round_num, payload)
            self._conn.execute("COMMIT")
        except BaseException:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise
        self._finish_db_durability()
        self._anchor_current_journal()
        return entry

    # -- Queries used by recovery and referrals -------------------------------------------------------

    def load_latest_snapshot(self) -> Optional[Dict[str, Any]]:
        raw = self.get_meta("last_snapshot_json")
        return loads(raw) if raw is not None else None

    def get_round_commit(self, round_num: int) -> Optional[RoundCommitRecord]:
        row = self._conn.execute(
            "SELECT round_num, transaction_id, input_digest, root_hash, state_digest, report_json "
            "FROM round_commits WHERE round_num=?",
            (round_num,),
        ).fetchone()
        if row is None:
            return None
        return RoundCommitRecord(
            int(row["round_num"]),
            str(row["transaction_id"]),
            str(row["input_digest"]),
            str(row["root_hash"]),
            str(row["state_digest"]),
            loads(row["report_json"]),
        )

    def load_all_round_commits(self) -> Tuple[RoundCommitRecord, ...]:
        rows = self._conn.execute(
            "SELECT round_num, transaction_id, input_digest, root_hash, state_digest, report_json "
            "FROM round_commits ORDER BY round_num ASC"
        ).fetchall()
        return tuple(
            RoundCommitRecord(
                int(r["round_num"]),
                str(r["transaction_id"]),
                str(r["input_digest"]),
                str(r["root_hash"]),
                str(r["state_digest"]),
                loads(r["report_json"]),
            )
            for r in rows
        )

    def load_holon_records(self) -> Dict[str, Tuple[LedgerRecord, ...]]:
        rows = self._conn.execute(
            "SELECT node_id, seq, record_json FROM holon_records ORDER BY node_id ASC, seq ASC"
        ).fetchall()
        by_node: Dict[str, List[LedgerRecord]] = {}
        for r in rows:
            by_node.setdefault(str(r["node_id"]), []).append(loads(r["record_json"]))
        return {nid: tuple(recs) for nid, recs in by_node.items()}

    def load_referrals(self, status: Optional[ReferralStatus] = None) -> Tuple[ReferralRecord, ...]:
        if status is None:
            rows = self._conn.execute(
                "SELECT record_json FROM referrals ORDER BY as_of_round ASC, referral_id ASC"
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT record_json FROM referrals WHERE status=? ORDER BY as_of_round ASC, referral_id ASC",
                (status.value,),
            ).fetchall()
        return tuple(loads(r["record_json"]) for r in rows)

    def load_acks(self) -> Tuple[AckRecord, ...]:
        rows = self._conn.execute(
            "SELECT record_json FROM acks ORDER BY acknowledged_round ASC, ack_id ASC"
        ).fetchall()
        return tuple(loads(r["record_json"]) for r in rows)
