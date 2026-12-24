"""SG01: Durable SQLite WAL storage, transactional outbox, and external RootCheckpoint sidecar."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import sqlite3
import threading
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
    canonical_digest_g,
    dumps,
    loads,
    make_audit_entry,
    snapshot_tree,
)
from stage_g.faults import StageGFaults
from stage_g.ecology import (
    SG08_SCHEMA_VERSION,
    SG08_TABLES,
    ExternalReplenishment,
    RegrowthEnvelope,
    SG08Attestation,
    SG08EnvelopeBreach,
    SG08RoundAccounting,
    ballot_to_dict,
    compute_sg08_ecology_digest,
    dict_to_ballot,
)
from stage_g.independence import (
    EmergencyBallotRecord,
    EmergencyPreservationGrant,
    SG07PanelRecord,
    SG07ReviewCase,
    SG07_SCHEMA_VERSION,
    SourceAttestation,
    compute_sg07_digests,
)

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
        self._tx_guard_begin: Optional[Callable[[], None]] = None
        self._tx_guard_prepare_commit: Optional[Callable[[], Any]] = None
        self._tx_guard_after_commit: Optional[Callable[[Any], None]] = None
        self._tx_guard_active: bool = False
        self._conn = self._open_connection()
        self._init_schema()

    def install_tx_guard(
        self,
        *,
        on_begin: Optional[Callable[[], None]] = None,
        on_prepare_commit: Optional[Callable[[], Any]] = None,
        on_after_commit: Optional[Callable[[Any], None]] = None,
    ) -> None:
        self._tx_guard_begin = on_begin
        self._tx_guard_prepare_commit = on_prepare_commit
        self._tx_guard_after_commit = on_after_commit

    def _begin_guarded_tx(self) -> None:
        self._conn.execute("BEGIN IMMEDIATE")
        if (
            self._tx_guard_begin is not None
            and not self._tx_guard_active
            and not self.faults.sg08_skip_transactional_anchor_check
        ):
            self._tx_guard_active = True
            try:
                self._tx_guard_begin()
            except BaseException:
                if self._conn.in_transaction:
                    self._conn.execute("ROLLBACK")
                raise
            finally:
                self._tx_guard_active = False

    def _commit_guarded_tx(self) -> None:
        candidate: Any = None
        has_candidate = False
        if self._tx_guard_prepare_commit is not None and not self._tx_guard_active:
            if not self._conn.in_transaction:
                raise StorageError("expected an active SQLite transaction at commit")
            self._tx_guard_active = True
            try:
                candidate = self._tx_guard_prepare_commit()
                has_candidate = True
            except BaseException:
                if self._conn.in_transaction:
                    self._conn.execute("ROLLBACK")
                raise
            finally:
                self._tx_guard_active = False
        self._conn.execute("COMMIT")
        if has_candidate and self._tx_guard_after_commit is not None:
            self._tx_guard_after_commit(candidate)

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
        existing_tables = {
            r[0] for r in self._conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        if "meta" in existing_tables:
            row_sv = self._conn.execute(
                "SELECT value FROM meta WHERE key='sg07_schema_version'"
            ).fetchone()
            if row_sv is not None:
                required_sg07 = {
                    "sg07_panel_records",
                    "sg07_source_attestations",
                    "sg07_review_cases",
                    "sg07_emergency_grants",
                }
                missing_sg07 = sorted(required_sg07 - existing_tables)
                if missing_sg07 and not self.faults.sg07_skip_audit_table_digest_check:
                    raise StorageError(
                        f"initialized SG07 tables missing ({missing_sg07}); refusing to silently recreate"
                    )
            row_sg08 = self._conn.execute(
                "SELECT value FROM meta WHERE key='sg08_schema_version'"
            ).fetchone()
            if row_sg08 is not None:
                sg08_sv = str(row_sg08["value"])
                if sg08_sv != SG08_SCHEMA_VERSION:
                    raise StorageError(
                        f"unsupported SG08 schema version {sg08_sv!r}; expected {SG08_SCHEMA_VERSION!r}"
                    )
                missing_sg08 = sorted(set(SG08_TABLES) - existing_tables)
                if missing_sg08 and not self.faults.sg08_skip_ecology_digest:
                    raise StorageError(
                        f"initialized SG08 tables missing ({missing_sg08}); refusing to silently recreate"
                    )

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
                epoch INTEGER NOT NULL DEFAULT 1,
                node_id TEXT NOT NULL,
                seq INTEGER NOT NULL,
                round_num INTEGER NOT NULL,
                entry_hash TEXT NOT NULL,
                record_json TEXT NOT NULL,
                PRIMARY KEY (epoch, node_id, seq)
            )""",
            """CREATE TABLE IF NOT EXISTS epochs (
                epoch INTEGER PRIMARY KEY,
                topology_version TEXT NOT NULL,
                root_id TEXT NOT NULL,
                parent_map_json TEXT NOT NULL,
                epoch_base_round INTEGER NOT NULL,
                epoch_end_round INTEGER,
                terminal_root_hash TEXT,
                handoff_digest TEXT,
                sealed INTEGER NOT NULL DEFAULT 0
            )""",
            """CREATE TABLE IF NOT EXISTS handoffs (
                transaction_id TEXT PRIMARY KEY,
                from_epoch INTEGER NOT NULL,
                to_epoch INTEGER NOT NULL,
                handoff_digest TEXT NOT NULL,
                request_digest TEXT NOT NULL,
                receipt_json TEXT NOT NULL
            )""",
            """CREATE TABLE IF NOT EXISTS review_bars (
                case_id TEXT NOT NULL,
                actor_id TEXT NOT NULL,
                PRIMARY KEY (case_id, actor_id)
            )""",
            """CREATE TABLE IF NOT EXISTS outbox_path_maps (
                referral_id TEXT PRIMARY KEY,
                old_path TEXT NOT NULL,
                new_path TEXT NOT NULL
            )""",
            """CREATE TABLE IF NOT EXISTS affected_orders (
                order_id TEXT NOT NULL,
                handoff_tx_id TEXT NOT NULL,
                node_id TEXT NOT NULL,
                reason TEXT NOT NULL,
                status TEXT NOT NULL,
                PRIMARY KEY (order_id, handoff_tx_id)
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
            """CREATE TABLE IF NOT EXISTS sg07_panel_records (
                record_id TEXT PRIMARY KEY,
                record_json TEXT NOT NULL
            )""",
            """CREATE TABLE IF NOT EXISTS sg07_source_attestations (
                attestation_id TEXT PRIMARY KEY,
                record_json TEXT NOT NULL
            )""",
            """CREATE TABLE IF NOT EXISTS sg07_review_cases (
                case_id TEXT PRIMARY KEY,
                record_json TEXT NOT NULL
            )""",
            """CREATE TABLE IF NOT EXISTS sg07_emergency_grants (
                grant_id TEXT PRIMARY KEY,
                record_json TEXT NOT NULL
            )""",
            """CREATE TABLE IF NOT EXISTS sg08_envelopes (
                item_id TEXT PRIMARY KEY,
                record_json TEXT NOT NULL
            )""",
            """CREATE TABLE IF NOT EXISTS sg08_replenishments (
                item_id TEXT PRIMARY KEY,
                record_json TEXT NOT NULL
            )""",
            """CREATE TABLE IF NOT EXISTS sg08_accounting (
                item_id TEXT PRIMARY KEY,
                record_json TEXT NOT NULL
            )""",
            """CREATE TABLE IF NOT EXISTS sg08_breaches (
                item_id TEXT PRIMARY KEY,
                record_json TEXT NOT NULL
            )""",
            """CREATE TABLE IF NOT EXISTS sg08_attestations (
                item_id TEXT PRIMARY KEY,
                record_json TEXT NOT NULL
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
        self._upgrade_v02_schema_if_needed()
        if fresh and self.sync._durable_db_bytes is None:
            self.sync.mark_db_synced(self._conn)

    def _upgrade_v02_schema_if_needed(self) -> None:
        cols = [r["name"] for r in self._conn.execute("PRAGMA table_info(holon_records)").fetchall()]
        if "epoch" not in cols:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                self._conn.execute(
                    """CREATE TABLE holon_records_v03 (
                        epoch INTEGER NOT NULL DEFAULT 1,
                        node_id TEXT NOT NULL,
                        seq INTEGER NOT NULL,
                        round_num INTEGER NOT NULL,
                        entry_hash TEXT NOT NULL,
                        record_json TEXT NOT NULL,
                        PRIMARY KEY (epoch, node_id, seq)
                    )"""
                )
                self._conn.execute(
                    """INSERT INTO holon_records_v03 (epoch, node_id, seq, round_num, entry_hash, record_json)
                       SELECT 1, node_id, seq, round_num, entry_hash, record_json FROM holon_records"""
                )
                self._conn.execute("DROP TABLE holon_records")
                self._conn.execute("ALTER TABLE holon_records_v03 RENAME TO holon_records")
                if self.get_meta("current_epoch") is None:
                    self._conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('current_epoch', '1')")
                if self.get_meta("epoch_base_round") is None:
                    self._conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('epoch_base_round', '0')")
                topo_ver = self.get_meta("topology_version")
                root_id = self.get_meta("root_id")
                if topo_ver is not None and root_id is not None:
                    exists = self._conn.execute("SELECT 1 FROM epochs WHERE epoch=1").fetchone()
                    if exists is None:
                        self._conn.execute(
                            "INSERT INTO epochs (epoch, topology_version, root_id, parent_map_json, "
                            "epoch_base_round, epoch_end_round, terminal_root_hash, handoff_digest, sealed) "
                            "VALUES (1, ?, ?, '{}', 0, NULL, NULL, NULL, 0)",
                            (topo_ver, root_id),
                        )
                self._conn.execute("COMMIT")
            except BaseException:
                if self._conn.in_transaction:
                    self._conn.execute("ROLLBACK")
                raise
            self._finish_db_durability()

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

    def current_epoch(self) -> int:
        raw = self.get_meta("current_epoch")
        return int(raw) if raw is not None else 1

    def epoch_base_round(self) -> int:
        raw = self.get_meta("epoch_base_round")
        return int(raw) if raw is not None else 0

    def load_epochs(self) -> Tuple[Dict[str, Any], ...]:
        rows = self._conn.execute("SELECT * FROM epochs ORDER BY epoch ASC").fetchall()
        return tuple(dict(r) for r in rows)

    def backfill_epoch1_parent_map(self, parent_map: Mapping[str, Optional[str]]) -> None:
        row = self._conn.execute("SELECT parent_map_json FROM epochs WHERE epoch=1").fetchone()
        if row is not None and row["parent_map_json"] == "{}":
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                self._conn.execute(
                    "UPDATE epochs SET parent_map_json=? WHERE epoch=1",
                    (dumps(dict(parent_map)),),
                )
                self._conn.execute("COMMIT")
            except BaseException:
                if self._conn.in_transaction:
                    self._conn.execute("ROLLBACK")
                raise
            self._finish_db_durability()

    def load_review_bars(self) -> Dict[str, Tuple[str, ...]]:
        rows = self._conn.execute("SELECT case_id, actor_id FROM review_bars ORDER BY case_id, actor_id").fetchall()
        out: Dict[str, List[str]] = {}
        for r in rows:
            out.setdefault(str(r["case_id"]), []).append(str(r["actor_id"]))
        return {k: tuple(v) for k, v in out.items()}

    def load_outbox_path_maps(self) -> Dict[str, Tuple[str, str]]:
        rows = self._conn.execute("SELECT referral_id, old_path, new_path FROM outbox_path_maps").fetchall()
        return {str(r["referral_id"]): (str(r["old_path"]), str(r["new_path"])) for r in rows}

    def load_affected_orders(self) -> Tuple[Dict[str, Any], ...]:
        rows = self._conn.execute("SELECT * FROM affected_orders ORDER BY handoff_tx_id, order_id").fetchall()
        return tuple(dict(r) for r in rows)

    def get_handoff(self, transaction_id: str) -> Optional[Dict[str, Any]]:
        row = self._conn.execute("SELECT * FROM handoffs WHERE transaction_id=?", (transaction_id,)).fetchone()
        return dict(row) if row is not None else None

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
        if not self.faults.advance_checkpoint_before_commit and self.checkpoint_path.exists():
            try:
                existing_raw = loads(self.checkpoint_path.read_text(encoding="utf-8"))
                if (
                    isinstance(existing_raw, dict)
                    and existing_raw.get("format") == CHECKPOINT_FORMAT
                    and existing_raw.get("topology_version") == topology_version
                    and existing_raw.get("root_id") == root_id
                ):
                    ex_seq = existing_raw.get("seq")
                    ex_aseq = existing_raw.get("audit_seq")
                    if (
                        (isinstance(ex_seq, int) and not isinstance(ex_seq, bool) and ex_seq > checkpoint.seq)
                        or (isinstance(ex_aseq, int) and not isinstance(ex_aseq, bool) and ex_aseq > audit_seq)
                    ):
                        return
            except Exception:
                pass
        body = dumps(payload).encode("utf-8")
        tmp_path = self.checkpoint_path.with_name(
            f"{self.checkpoint_path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
        )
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

    def _anchor_current_journal(
        self,
        checkpoint: Optional[RootCheckpoint] = None,
        *,
        audit_entry: Optional[HostAuditEntry] = None,
    ) -> None:
        """Export the current external RootCheckpoint + decision-journal anchor if initialized."""
        topo_ver = self.get_meta("topology_version")
        root_id = self.get_meta("root_id")
        if topo_ver is None or root_id is None:
            return
        if checkpoint is None:
            db_round = self.last_committed_round()
            epoch_seq = db_round - self.epoch_base_round()
            if epoch_seq <= 0:
                checkpoint = RootCheckpoint(0, GENESIS)
            else:
                rec = self.get_round_commit(db_round)
                if rec is None:
                    return
                checkpoint = RootCheckpoint(epoch_seq, rec.root_hash)
        last_audit = audit_entry if audit_entry is not None else self.last_audit_entry()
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
        sg07_bundle: Optional[Mapping[str, Any]] = None,
        sg08_bundle: Optional[Mapping[str, Any]] = None,
    ) -> RootCheckpoint:
        """Persist round N atomically to SQLite WAL, then export the external RootCheckpoint."""
        state = tree.state
        if state.round_num is None or state.report is None or state.transaction_id is None or state.input_digest is None:
            raise StorageError("cannot commit a HolonTree with no settled round")

        round_num = state.round_num
        self.initialize_tree(tree)
        cur_epoch = self.current_epoch()
        base_round = self.epoch_base_round()
        expected_seq = round_num - base_round
        checkpoint = tree.checkpoint()
        if checkpoint.seq != expected_seq:
            raise StorageError(f"checkpoint seq {checkpoint.seq} disagrees with epoch seq {expected_seq}")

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
            if len(chain) != expected_seq:
                raise StorageError(f"holon {node_id!r} chain length {len(chain)} != epoch seq {expected_seq}")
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

        self._begin_guarded_tx()
        try:
            prev_audit = self.last_audit_entry()
            for node_id, rec in new_records:
                write_epoch = 1 if self.faults.overwrite_prior_epoch_records else cur_epoch
                self._conn.execute(
                    "INSERT OR REPLACE INTO holon_records "
                    "(epoch, node_id, seq, round_num, entry_hash, record_json) VALUES (?, ?, ?, ?, ?, ?)",
                    (write_epoch, node_id, rec.seq, rec.round_num, rec.entry_hash, dumps(rec)),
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
            self._conn.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES ('last_state_digest', ?)",
                (state_digest,),
            )
            rc_payload: Dict[str, Any] = {
                "transaction_id": state.transaction_id,
                "input_digest": state.input_digest,
                "root_hash": checkpoint.head_hash,
                "state_digest": state_digest,
                "referrals_queued": [r.referral_id for r in referrals],
            }
            if sg07_bundle is not None:
                ind_dig, att_dig = self._write_sg07_in_tx(sg07_bundle)
                rc_payload["sg07_independence_digest"] = ind_dig
                rc_payload["sg07_attestations_digest"] = att_dig
                rc_payload["review_bars_digest"] = canonical_digest_g(self.load_review_bars())
                rc_payload["sg07_last_ts"] = sg07_bundle["last_ts"]
            if sg08_bundle is not None:
                eco_dig, a_ep, a_rn, a_hd = self._write_sg08_in_tx(
                    sg08_bundle,
                    epoch_override=cur_epoch,
                    round_override=round_num,
                    head_override=checkpoint.head_hash,
                )
                rc_payload["sg08_ecology_digest"] = eco_dig
                rc_payload["sg08_anchor_epoch"] = a_ep
                rc_payload["sg08_anchor_round"] = a_rn
                rc_payload["sg08_anchor_head"] = a_hd
            prev_audit = self._append_audit_in_tx(
                prev_audit,
                "round_committed",
                round_num,
                rc_payload,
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
            self._commit_guarded_tx()
        except BaseException:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise

        self._finish_db_durability()

        if crash_hook is not None:
            crash_hook("after_publish")

        if not self.faults.advance_checkpoint_before_commit:
            self.write_checkpoint(
                checkpoint,
                tree.topology.version,
                root_id,
                audit_seq=prev_audit.seq,
                audit_head_hash=prev_audit.entry_hash,
            )
        return checkpoint

    def persist_side_state(
        self,
        tree: HolonTree,
        kind: str,
        payload: Mapping[str, Any],
        referrals: Sequence[ReferralRecord] = (),
        sg07_bundle: Optional[Mapping[str, Any]] = None,
        sg08_bundle: Optional[Mapping[str, Any]] = None,
        crash_hook: Optional[CrashHook] = None,
    ) -> HostAuditEntry:
        """Durably persist post-round decisions (orders, reviews, losses, approvals, etc.) and outbox rows."""
        self.initialize_tree(tree)
        snap_json = dumps(snapshot_tree(tree))
        round_num = tree.state.round_num or 0
        if crash_hook is not None:
            crash_hook("before_publish")
        self._begin_guarded_tx()
        try:
            prev_audit = self.last_audit_entry()
            self._conn.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES ('last_snapshot_json', ?)",
                (snap_json,),
            )
            self._conn.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES ('last_state_digest', ?)",
                (tree.state.digest(),),
            )
            for ref in referrals:
                self._upsert_referral_in_tx(ref)
            audit_payload = dict(payload)
            if sg07_bundle is not None:
                ind_dig, att_dig = self._write_sg07_in_tx(sg07_bundle)
                audit_payload["sg07_independence_digest"] = ind_dig
                audit_payload["sg07_attestations_digest"] = att_dig
                audit_payload["review_bars_digest"] = canonical_digest_g(self.load_review_bars())
                audit_payload["sg07_last_ts"] = sg07_bundle["last_ts"]
            if sg08_bundle is not None:
                eco_dig, a_ep, a_rn, a_hd = self._write_sg08_in_tx(
                    sg08_bundle,
                    round_override=round_num,
                    head_override=tree.checkpoint().head_hash,
                )
                audit_payload["sg08_ecology_digest"] = eco_dig
                audit_payload["sg08_anchor_epoch"] = a_ep
                audit_payload["sg08_anchor_round"] = a_rn
                audit_payload["sg08_anchor_head"] = a_hd
            entry = self._append_audit_in_tx(prev_audit, kind, round_num, audit_payload)
            if crash_hook is not None:
                crash_hook("mid_write")
            self._commit_guarded_tx()
        except BaseException:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise
        self._finish_db_durability()
        if crash_hook is not None:
            crash_hook("after_publish")
        self._anchor_current_journal(tree.checkpoint(), audit_entry=entry)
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
        self._begin_guarded_tx()
        try:
            prev_audit = self.last_audit_entry()
            self._upsert_referral_in_tx(ref)
            entry = self._append_audit_in_tx(prev_audit, audit_kind, round_num, audit_payload)
            self._commit_guarded_tx()
        except BaseException:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise
        self._finish_db_durability()
        self._anchor_current_journal(audit_entry=entry)
        return entry

    def record_acknowledgment(
        self,
        ack: AckRecord,
        updated_referral: ReferralRecord,
    ) -> HostAuditEntry:
        self._begin_guarded_tx()
        try:
            prev_audit = self.last_audit_entry()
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
            self._commit_guarded_tx()
        except BaseException:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise
        self._finish_db_durability()
        self._anchor_current_journal(audit_entry=entry)
        return entry

    def append_audit(
        self,
        kind: str,
        round_num: Optional[int],
        payload: Mapping[str, Any],
    ) -> HostAuditEntry:
        self._begin_guarded_tx()
        try:
            prev_audit = self.last_audit_entry()
            entry = self._append_audit_in_tx(prev_audit, kind, round_num, payload)
            self._commit_guarded_tx()
        except BaseException:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise
        self._finish_db_durability()
        self._anchor_current_journal(audit_entry=entry)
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

    def load_holon_records(self, epoch: Optional[int] = None) -> Dict[str, Tuple[LedgerRecord, ...]]:
        target_epoch = self.current_epoch() if epoch is None else epoch
        rows = self._conn.execute(
            "SELECT node_id, seq, record_json FROM holon_records WHERE epoch=? ORDER BY node_id ASC, seq ASC",
            (target_epoch,),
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

    def commit_handoff(
        self,
        *,
        old_tree: HolonTree,
        new_tree: HolonTree,
        transaction_id: str,
        from_epoch: int,
        to_epoch: int,
        handoff_digest: str,
        request_digest: str,
        parent_map_old: Mapping[str, Optional[str]],
        parent_map_new: Mapping[str, Optional[str]],
        review_bars: Mapping[str, Sequence[str]],
        outbox_path_map: Mapping[str, Tuple[str, str]],
        affected_orders: Sequence[Tuple[str, str, str, str]],
        host_projected_settlement: Optional[Mapping[str, Any]] = None,
        sg07_bundle: Optional[Mapping[str, Any]] = None,
        sg08_bundle: Optional[Mapping[str, Any]] = None,
        referrals: Sequence[ReferralRecord],
        receipt: Any,
        crash_hook: Optional[CrashHook] = None,
    ) -> HostAuditEntry:
        cur_round = old_tree.state.round_num or 0
        old_cp = old_tree.checkpoint()
        snap_json = dumps(snapshot_tree(new_tree))
        new_state_digest = new_tree.state.digest()
        if crash_hook is not None:
            crash_hook("before_publish")

        self._begin_guarded_tx()
        try:
            prev_audit = self.last_audit_entry()
            seal_digest = None if self.faults.skip_epoch_seal_link else handoff_digest
            self._conn.execute(
                "INSERT OR IGNORE INTO epochs "
                "(epoch, topology_version, root_id, parent_map_json, epoch_base_round, "
                "epoch_end_round, terminal_root_hash, handoff_digest, sealed) "
                "VALUES (?, ?, ?, ?, ?, NULL, NULL, NULL, 0)",
                (from_epoch, old_tree.topology.version, old_tree.topology.root_id,
                 dumps(dict(parent_map_old)), self.epoch_base_round()),
            )
            self._conn.execute(
                "UPDATE epochs SET parent_map_json=?, epoch_end_round=?, terminal_root_hash=?, "
                "handoff_digest=?, sealed=1 WHERE epoch=?",
                (dumps(dict(parent_map_old)), cur_round, old_cp.head_hash, seal_digest, from_epoch),
            )
            self._conn.execute(
                "INSERT INTO epochs "
                "(epoch, topology_version, root_id, parent_map_json, epoch_base_round, "
                "epoch_end_round, terminal_root_hash, handoff_digest, sealed) "
                "VALUES (?, ?, ?, ?, ?, NULL, NULL, ?, 0)",
                (to_epoch, new_tree.topology.version, new_tree.topology.root_id,
                 dumps(dict(parent_map_new)), cur_round, seal_digest),
            )
            for cid, actors in review_bars.items():
                for aid in actors:
                    self._conn.execute(
                        "INSERT OR IGNORE INTO review_bars (case_id, actor_id) VALUES (?, ?)",
                        (cid, aid),
                    )
            for rid, (old_p, new_p) in outbox_path_map.items():
                self._conn.execute(
                    "INSERT OR REPLACE INTO outbox_path_maps (referral_id, old_path, new_path) "
                    "VALUES (?, ?, ?)",
                    (rid, str(old_p), str(new_p)),
                )
                if self.faults.rewrite_referral_digest_on_handoff:
                    from dataclasses import replace as _dc_replace
                    row = self._conn.execute("SELECT record_json FROM referrals WHERE referral_id=?", (rid,)).fetchone()
                    if row is not None:
                        ref_obj = loads(row["record_json"])
                        mut_ref = _dc_replace(ref_obj, referral_digest=ref_obj.referral_digest + "_rewritten")
                        self._conn.execute(
                            "UPDATE referrals SET referral_digest=?, record_json=? WHERE referral_id=?",
                            (mut_ref.referral_digest, dumps(mut_ref), rid),
                        )
            for oid, nid, reason, status in affected_orders:
                self._conn.execute(
                    "INSERT OR REPLACE INTO affected_orders (order_id, handoff_tx_id, node_id, reason, status) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (oid, transaction_id, nid, reason, status),
                )
            for ref in referrals:
                self._upsert_referral_in_tx(ref)
            self._conn.execute(
                "INSERT INTO handoffs (transaction_id, from_epoch, to_epoch, handoff_digest, "
                "request_digest, receipt_json) VALUES (?, ?, ?, ?, ?, ?)",
                (transaction_id, from_epoch, to_epoch, handoff_digest, request_digest, dumps(receipt)),
            )
            for k, v in (
                ("topology_version", new_tree.topology.version),
                ("current_epoch", str(to_epoch)),
                ("epoch_base_round", str(cur_round)),
                ("last_snapshot_json", snap_json),
                ("last_state_digest", new_state_digest),
            ):
                self._conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (k, v))
            th_payload: Dict[str, Any] = {
                "transaction_id": transaction_id,
                "from_epoch": from_epoch,
                "to_epoch": to_epoch,
                "from_topology_version": old_tree.topology.version,
                "to_topology_version": new_tree.topology.version,
                "handoff_digest": seal_digest,
                "review_bars_digest": canonical_digest_g(self.load_review_bars()),
                "host_projected_settlement": dict(host_projected_settlement or {}),
            }
            if sg07_bundle is not None:
                ind_dig, att_dig = self._write_sg07_in_tx(sg07_bundle)
                th_payload["sg07_independence_digest"] = ind_dig
                th_payload["sg07_attestations_digest"] = att_dig
                th_payload["sg07_last_ts"] = sg07_bundle["last_ts"]
            if sg08_bundle is not None:
                eco_dig, a_ep, a_rn, a_hd = self._write_sg08_in_tx(
                    sg08_bundle,
                    epoch_override=to_epoch,
                    round_override=cur_round,
                    head_override=new_tree.checkpoint().head_hash,
                )
                th_payload["sg08_ecology_digest"] = eco_dig
                th_payload["sg08_anchor_epoch"] = a_ep
                th_payload["sg08_anchor_round"] = a_rn
                th_payload["sg08_anchor_head"] = a_hd
            entry = self._append_audit_in_tx(
                prev_audit,
                "topology_handoff",
                cur_round,
                th_payload,
            )
            for oid, nid, reason, status in affected_orders:
                entry = self._append_audit_in_tx(
                    entry,
                    "affected_order_referred",
                    cur_round,
                    {"order_id": oid, "node_id": nid, "reason": reason, "status": status},
                )
            if crash_hook is not None:
                crash_hook("mid_write")
            self._commit_guarded_tx()
        except BaseException:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise

        self._finish_db_durability()
        if crash_hook is not None:
            crash_hook("after_publish")

        self.write_checkpoint(
            new_tree.checkpoint(),
            new_tree.topology.version,
            new_tree.topology.root_id,
            audit_seq=entry.seq,
            audit_head_hash=entry.entry_hash,
        )
        return entry

    def _write_sg07_in_tx(self, bundle: Mapping[str, Any]) -> Tuple[str, str]:
        records: Mapping[str, SG07PanelRecord] = bundle["records"]
        cases: Mapping[str, SG07ReviewCase] = bundle["cases"]
        grants: Mapping[str, EmergencyPreservationGrant] = bundle["grants"]
        attestations: Mapping[str, SourceAttestation] = bundle["attestations"]
        last_ts: int = int(bundle["last_ts"])
        known_inventory = bundle.get("known_inventory")

        self._conn.execute("DELETE FROM sg07_panel_records")
        for rid, rec in sorted(records.items()):
            self._conn.execute(
                "INSERT INTO sg07_panel_records (record_id, record_json) VALUES (?, ?)",
                (rid, dumps(rec.__dict__)),
            )
        self._conn.execute("DELETE FROM sg07_review_cases")
        for cid, case in sorted(cases.items()):
            self._conn.execute(
                "INSERT INTO sg07_review_cases (case_id, record_json) VALUES (?, ?)",
                (cid, dumps(case.__dict__)),
            )
        self._conn.execute("DELETE FROM sg07_emergency_grants")
        for gid, grant in sorted(grants.items()):
            gdict = dict(grant.__dict__)
            gdict["ballot_history"] = [dict(b.__dict__) for b in grant.ballot_history]
            self._conn.execute(
                "INSERT INTO sg07_emergency_grants (grant_id, record_json) VALUES (?, ?)",
                (gid, dumps(gdict)),
            )
        self._conn.execute("DELETE FROM sg07_source_attestations")
        for aid, att in sorted(attestations.items()):
            self._conn.execute(
                "INSERT INTO sg07_source_attestations (attestation_id, record_json) VALUES (?, ?)",
                (aid, dumps(att.__dict__)),
            )
        self._conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES ('sg07_schema_version', ?)",
            (SG07_SCHEMA_VERSION,),
        )
        self._conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES ('sg07_last_ts', ?)",
            (str(last_ts),),
        )
        if known_inventory is not None:
            self._conn.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES ('sg07_known_inventory_json', ?)",
                (dumps(known_inventory),),
            )
        if "migration_inventory_digest" in bundle and bundle["migration_inventory_digest"] is not None:
            self._conn.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES ('sg07_migration_inventory_digest', ?)",
                (str(bundle["migration_inventory_digest"]),),
            )
        return compute_sg07_digests(records, cases, grants, attestations, last_ts)

    def load_sg07_panel_records(self) -> Dict[str, SG07PanelRecord]:
        rows = self._conn.execute(
            "SELECT record_id, record_json FROM sg07_panel_records ORDER BY record_id ASC"
        ).fetchall()
        out: Dict[str, SG07PanelRecord] = {}
        for r in rows:
            d = dict(loads(r["record_json"]))
            for k in ("claimant_or_target", "all_seats", "approving_voters", "dissenting_voters", "recused_voters"):
                d[k] = tuple(d[k])
            out[str(r["record_id"])] = SG07PanelRecord(**d)
        return out

    def load_sg07_review_cases(self) -> Dict[str, SG07ReviewCase]:
        rows = self._conn.execute(
            "SELECT case_id, record_json FROM sg07_review_cases ORDER BY case_id ASC"
        ).fetchall()
        out: Dict[str, SG07ReviewCase] = {}
        for r in rows:
            d = dict(loads(r["record_json"]))
            for k in ("claimant_or_target", "record_ids", "barred_actors", "acknowledged_by"):
                d[k] = tuple(d[k])
            if "provisional_ended" not in d:
                d["provisional_ended"] = d.get("status") in ("hard_stop_withheld", "emergency_active")
            if d.get("frozen_beneficiary") is not None:
                d["frozen_beneficiary"] = tuple(d["frozen_beneficiary"])
            out[str(r["case_id"])] = SG07ReviewCase(**d)
        return out

    def load_sg07_emergency_grants(self) -> Dict[str, EmergencyPreservationGrant]:
        rows = self._conn.execute(
            "SELECT grant_id, record_json FROM sg07_emergency_grants ORDER BY grant_id ASC"
        ).fetchall()
        out: Dict[str, EmergencyPreservationGrant] = {}
        for r in rows:
            d = dict(loads(r["record_json"]))
            d["claimant"] = tuple(d["claimant"])
            d["authorized_voters"] = tuple(d["authorized_voters"])
            for k in ("original_yes_voters", "original_no_voters", "eligible_no_voters", "authorized_decision_ids", "authority_scope"):
                if k in d and d[k] is not None:
                    d[k] = tuple(d[k])
            if "ballot_history" in d and d["ballot_history"] is not None:
                bh = []
                for raw_b in d["ballot_history"]:
                    bd = dict(raw_b)
                    for bk in ("yes_voters", "no_voters", "recused_voters", "authority_scope", "authorized_decision_ids"):
                        bd[bk] = tuple(bd[bk])
                    bh.append(EmergencyBallotRecord(**bd))
                d["ballot_history"] = tuple(bh)
            out[str(r["grant_id"])] = EmergencyPreservationGrant(**d)
        return out

    def load_sg07_source_attestations(self) -> Dict[str, SourceAttestation]:
        rows = self._conn.execute(
            "SELECT attestation_id, record_json FROM sg07_source_attestations ORDER BY attestation_id ASC"
        ).fetchall()
        out: Dict[str, SourceAttestation] = {}
        for r in rows:
            d = dict(loads(r["record_json"]))
            out[str(r["attestation_id"])] = SourceAttestation(**d)
        return out

    def sg07_last_ts(self) -> int:
        raw = self.get_meta("sg07_last_ts")
        return int(raw) if raw is not None else 0

    def sg07_schema_version(self) -> Optional[str]:
        return self.get_meta("sg07_schema_version")

    def load_sg07_known_inventory(self) -> Optional[Dict[str, Any]]:
        raw = self.get_meta("sg07_known_inventory_json")
        return loads(raw) if raw is not None else None

    # -- SG08 ecology & replenishment persistence -----------------------------------------------------

    def sg08_schema_version(self) -> Optional[str]:
        return self.get_meta("sg08_schema_version")

    def existing_table_names(self) -> set[str]:
        return {
            r[0] for r in self._conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }

    def load_sg08_physical_ids(self) -> Optional[Dict[str, str]]:
        raw = self.get_meta("sg08_physical_ids_json")
        return dict(loads(raw)) if raw is not None else None

    def load_sg08_envelopes(self) -> Dict[str, RegrowthEnvelope]:
        rows = self._conn.execute(
            "SELECT item_id, record_json FROM sg08_envelopes ORDER BY item_id ASC"
        ).fetchall()
        out: Dict[str, RegrowthEnvelope] = {}
        for r in rows:
            d = dict(loads(r["record_json"]))
            d["ballot_history"] = tuple(dict_to_ballot(b) for b in d.get("ballot_history", ()))
            out[str(r["item_id"])] = RegrowthEnvelope(**d)
        return out

    def load_sg08_replenishments(self) -> Dict[str, ExternalReplenishment]:
        rows = self._conn.execute(
            "SELECT item_id, record_json FROM sg08_replenishments ORDER BY item_id ASC"
        ).fetchall()
        out: Dict[str, ExternalReplenishment] = {}
        for r in rows:
            d = dict(loads(r["record_json"]))
            for k in (
                "authority_scope",
                "subtree_snapshot",
                "authorized_voters",
                "original_yes_voters",
                "original_no_voters",
                "eligible_no_voters",
            ):
                d[k] = tuple(d[k])
            d["ballot_history"] = tuple(dict_to_ballot(b) for b in d.get("ballot_history", ()))
            out[str(r["item_id"])] = ExternalReplenishment(**d)
        return out

    def load_sg08_accounting(self) -> Dict[str, SG08RoundAccounting]:
        rows = self._conn.execute(
            "SELECT item_id, record_json FROM sg08_accounting ORDER BY item_id ASC"
        ).fetchall()
        out: Dict[str, SG08RoundAccounting] = {}
        for r in rows:
            d = dict(loads(r["record_json"]))
            d["aid_receipt_ids"] = tuple(d.get("aid_receipt_ids", ()))
            out[str(r["item_id"])] = SG08RoundAccounting(**d)
        return out

    def load_sg08_breaches(self) -> Dict[str, SG08EnvelopeBreach]:
        rows = self._conn.execute(
            "SELECT item_id, record_json FROM sg08_breaches ORDER BY item_id ASC"
        ).fetchall()
        out: Dict[str, SG08EnvelopeBreach] = {}
        for r in rows:
            out[str(r["item_id"])] = SG08EnvelopeBreach(**dict(loads(r["record_json"])))
        return out

    def load_sg08_attestations(self) -> Dict[str, SG08Attestation]:
        rows = self._conn.execute(
            "SELECT item_id, record_json FROM sg08_attestations ORDER BY item_id ASC"
        ).fetchall()
        out: Dict[str, SG08Attestation] = {}
        for r in rows:
            out[str(r["item_id"])] = SG08Attestation(**dict(loads(r["record_json"])))
        return out

    def _write_sg08_in_tx(
        self,
        bundle: Mapping[str, Any],
        *,
        epoch_override: Optional[int] = None,
        round_override: Optional[int] = None,
        head_override: Optional[str] = None,
    ) -> Tuple[str, int, int, str]:
        sv = self.sg08_schema_version()
        if sv is not None and sv != SG08_SCHEMA_VERSION:
            raise StorageError(f"refusing to overwrite unsupported SG08 schema version {sv!r}")

        envelopes: Mapping[str, RegrowthEnvelope] = bundle["envelopes"]
        replenishments: Mapping[str, ExternalReplenishment] = bundle["replenishments"]
        accounting: Mapping[str, SG08RoundAccounting] = bundle["accounting"]
        breaches: Mapping[str, SG08EnvelopeBreach] = bundle["breaches"]
        attestations: Mapping[str, SG08Attestation] = bundle["attestations"]
        physical_ids: Mapping[str, str] = bundle["physical_ids"]

        self._conn.execute("DELETE FROM sg08_envelopes")
        for k, v in sorted(envelopes.items()):
            d = {**v.__dict__, "ballot_history": [ballot_to_dict(b) for b in v.ballot_history]}
            self._conn.execute("INSERT INTO sg08_envelopes (item_id, record_json) VALUES (?, ?)", (k, dumps(d)))

        self._conn.execute("DELETE FROM sg08_replenishments")
        for k, v in sorted(replenishments.items()):
            d = {**v.__dict__, "ballot_history": [ballot_to_dict(b) for b in v.ballot_history]}
            self._conn.execute("INSERT INTO sg08_replenishments (item_id, record_json) VALUES (?, ?)", (k, dumps(d)))

        self._conn.execute("DELETE FROM sg08_accounting")
        for k, v in sorted(accounting.items()):
            self._conn.execute("INSERT INTO sg08_accounting (item_id, record_json) VALUES (?, ?)", (k, dumps(v.__dict__)))

        self._conn.execute("DELETE FROM sg08_breaches")
        for k, v in sorted(breaches.items()):
            self._conn.execute("INSERT INTO sg08_breaches (item_id, record_json) VALUES (?, ?)", (k, dumps(v.__dict__)))

        self._conn.execute("DELETE FROM sg08_attestations")
        for k, v in sorted(attestations.items()):
            self._conn.execute("INSERT INTO sg08_attestations (item_id, record_json) VALUES (?, ?)", (k, dumps(v.__dict__)))

        self._conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES ('sg08_schema_version', ?)",
            (SG08_SCHEMA_VERSION,),
        )
        self._conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES ('sg08_physical_ids_json', ?)",
            (dumps(dict(physical_ids)),),
        )
        a_ep = self.current_epoch() if epoch_override is None else int(epoch_override)
        a_rn = self.last_committed_round() if round_override is None else int(round_override)
        a_hd = str(head_override) if head_override is not None else GENESIS
        eco_dig = compute_sg08_ecology_digest(
            envelopes,
            replenishments,
            accounting,
            breaches,
            attestations,
            physical_ids,
            a_ep,
            a_rn,
            a_hd,
        )
        return eco_dig, a_ep, a_rn, a_hd
