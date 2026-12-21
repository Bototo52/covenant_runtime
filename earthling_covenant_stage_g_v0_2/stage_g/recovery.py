"""SG02: Cold-boot crash recovery, external anchor verification, and idempotent replay."""
from __future__ import annotations

from dataclasses import dataclass
import hmac
from typing import Callable, Mapping, Optional, Tuple

from stage_f.coupling import HolonTree, RoundReport
from stage_f.holon import NodeRoundInput
from stage_f.ledger import GENESIS, RootCheckpoint
from stage_g.codec import (
    CodecError,
    ReferralRecord,
    ReferralStatus,
    restore_tree,
    verify_audit_chain,
)
from stage_g.faults import StageGFaults
from stage_g.storage import HostStore, StorageError

__all__ = [
    "RecoveryError",
    "RecoveredState",
    "recover_host",
    "lookup_replay",
]


class RecoveryError(RuntimeError):
    """Fail-closed error raised when persisted state fails integrity or anchor verification."""


@dataclass(frozen=True)
class RecoveredState:
    """Verified state reconstructed from SQLite WAL + external RootCheckpoint on cold boot."""
    tree: HolonTree
    checkpoint: RootCheckpoint
    reconciled_sidecar: bool
    pending_referrals: Tuple[ReferralRecord, ...]
    unroutable_referrals: Tuple[ReferralRecord, ...]
    all_referrals: Tuple[ReferralRecord, ...]
    audit_count: int


def recover_host(
    tree_factory: Callable[[], HolonTree],
    store: HostStore,
    faults: StageGFaults = StageGFaults(),
) -> RecoveredState:
    """Reconstruct and cryptographically verify a HolonTree and host outbox from disk.

    Fail-closed rules:
    - Full leaf-to-root `verify_records()` must pass against the external RootCheckpoint
      (skipped only when the SG02 planted fault `skip_boot_chain_verification` is enabled).
    - `anchor.seq == db_round`: clean match; external head_hash must match root chain.
    - `anchor.seq == db_round - 1`: confirmed `after_publish` crash before sidecar export;
      advance external sidecar forward to `db_round` and log `recovery_sidecar_catchup`.
    - `anchor.seq > db_round` or `anchor.seq < db_round - 1`: raise `RecoveryError`.
    - Any orphan child record, snapshot/table mismatch, or broken host audit chain raises `RecoveryError`.
    """
    tree = tree_factory()
    topo = tree.topology

    stored_topo = store.get_meta("topology_version")
    if stored_topo is None:
        # Uninitialized fresh store
        existing_cp = store.read_checkpoint(topo.version, topo.root_id)
        if existing_cp is not None and existing_cp.seq > 0:
            raise RecoveryError(
                f"external RootCheckpoint at seq {existing_cp.seq} exceeds uninitialized DB (seq 0)"
            )
        store.initialize_tree(tree)
        cp = store.read_checkpoint(topo.version, topo.root_id) or RootCheckpoint(0, GENESIS)
        return RecoveredState(
            tree=tree,
            checkpoint=cp,
            reconciled_sidecar=False,
            pending_referrals=(),
            unroutable_referrals=(),
            all_referrals=(),
            audit_count=len(store.load_audit_chain()),
        )

    if stored_topo != topo.version or store.get_meta("root_id") != topo.root_id:
        raise RecoveryError(
            f"persisted topology ({stored_topo!r}, {store.get_meta('root_id')!r}) "
            f"does not match supplied HolonTree ({topo.version!r}, {topo.root_id!r})"
        )

    db_round = store.last_committed_round()
    try:
        snapshot = store.load_latest_snapshot()
    except CodecError as exc:
        raise RecoveryError(f"corrupt persisted snapshot: {exc}") from exc
    if snapshot is None:
        raise RecoveryError("missing last_snapshot_json in store metadata")

    try:
        restore_tree(tree, snapshot)
    except (CodecError, KeyError, TypeError, ValueError) as exc:
        raise RecoveryError(f"failed to restore HolonTree snapshot: {exc}") from exc

    # Clean up any stale temporary sidecar left by an interrupted checkpoint write
    stale_tmp = store.checkpoint_path.with_name(store.checkpoint_path.name + ".tmp")
    if stale_tmp.exists():
        try:
            stale_tmp.unlink()
        except OSError:
            pass

    anchor_audit_seq = None
    anchor_audit_hash = None
    try:
        anchor_tuple = store.read_checkpoint_anchor(topo.version, topo.root_id)
    except (StorageError, CodecError) as exc:
        raise RecoveryError(f"corrupt external RootCheckpoint sidecar: {exc}") from exc

    if anchor_tuple is None:
        if db_round <= 1:
            anchor = RootCheckpoint(0, GENESIS)
        else:
            raise RecoveryError(
                f"missing external RootCheckpoint sidecar while DB is at round {db_round}"
            )
    else:
        anchor, anchor_audit_seq, anchor_audit_hash = anchor_tuple

    reconciled_sidecar = False
    if not faults.skip_boot_chain_verification:
        _verify_db_consistency(tree, store, db_round)

        # Anchor-vs-DB reconciliation (SG01/SG02 two-phase boundary)
        if anchor.seq > db_round:
            raise RecoveryError(
                f"external RootCheckpoint seq {anchor.seq} is ahead of DB round {db_round} "
                "(possible DB truncation or premature checkpoint advance)"
            )
        if anchor.seq < db_round - 1:
            raise RecoveryError(
                f"external RootCheckpoint seq {anchor.seq} lags DB round {db_round} by more than 1 round"
            )

        # Full leaf-to-root Stage F chain verification against the external anchor
        problems = tree.problems(anchor)
        if problems:
            raise RecoveryError("Stage F ledger verification failed against external anchor: " + "; ".join(problems))

        current_cp = tree.checkpoint()
        if current_cp.seq != db_round:
            raise RecoveryError(f"restored tree checkpoint seq {current_cp.seq} != DB round {db_round}")

        if anchor.seq == db_round:
            if not hmac.compare_digest(anchor.head_hash, current_cp.head_hash):
                raise RecoveryError("external RootCheckpoint head_hash disagrees with DB root head")
        else:
            # Confirmed 1-round after_publish lag: verify full chain at db_round too, then catch up sidecar
            full_problems = tree.problems(current_cp)
            if full_problems:
                raise RecoveryError("Stage F ledger verification failed at latest round: " + "; ".join(full_problems))
            store.write_checkpoint(current_cp, topo.version, topo.root_id)
            store.append_audit(
                "recovery_sidecar_catchup",
                db_round,
                {
                    "previous_anchor_seq": anchor.seq,
                    "previous_anchor_hash": anchor.head_hash,
                    "new_anchor_seq": current_cp.seq,
                    "new_anchor_hash": current_cp.head_hash,
                },
            )
            anchor = current_cp
            reconciled_sidecar = True

        # Verify external decision-journal anchor against the persisted host_audit chain
        if anchor_audit_seq is not None and anchor_audit_hash is not None:
            audit_chain = store.load_audit_chain()
            db_audit_seq = audit_chain[-1].seq if audit_chain else 0
            db_audit_hash = audit_chain[-1].entry_hash if audit_chain else GENESIS
            if anchor_audit_seq > db_audit_seq:
                raise RecoveryError(
                    f"external decision-journal anchor seq {anchor_audit_seq} is ahead of DB audit seq "
                    f"{db_audit_seq} (possible DB truncation or post-round decision rollback)"
                )
            if anchor_audit_seq == db_audit_seq:
                if not hmac.compare_digest(anchor_audit_hash, db_audit_hash):
                    raise RecoveryError(
                        "external decision-journal anchor hash disagrees with DB host_audit head"
                    )
            else:
                # DB advanced past sidecar (e.g. failed sidecar write after durable post-round commit)
                if anchor_audit_seq == 0:
                    if not hmac.compare_digest(anchor_audit_hash, GENESIS):
                        raise RecoveryError("external decision-journal anchor at seq 0 must match GENESIS")
                else:
                    matched = next((e for e in audit_chain if e.seq == anchor_audit_seq), None)
                    if matched is None or not hmac.compare_digest(anchor_audit_hash, matched.entry_hash):
                        raise RecoveryError(
                            f"external decision-journal anchor at seq {anchor_audit_seq} does not match DB history"
                        )
                store.write_checkpoint(
                    current_cp,
                    topo.version,
                    topo.root_id,
                    audit_seq=db_audit_seq,
                    audit_head_hash=db_audit_hash,
                )
                reconciled_sidecar = True
    else:
        # SG02 planted fault: skip verification and trust stored state directly
        anchor = tree.checkpoint()

    all_refs = store.load_referrals()
    pending_refs = tuple(r for r in all_refs if r.status is ReferralStatus.PENDING_DISPATCH)
    unroutable_refs = tuple(r for r in all_refs if r.status is ReferralStatus.ESCALATION_UNROUTABLE)
    audit_entries = store.load_audit_chain()

    return RecoveredState(
        tree=tree,
        checkpoint=anchor,
        reconciled_sidecar=reconciled_sidecar,
        pending_referrals=pending_refs,
        unroutable_referrals=unroutable_refs,
        all_referrals=all_refs,
        audit_count=len(audit_entries),
    )


def _verify_db_consistency(tree: HolonTree, store: HostStore, db_round: int) -> None:
    """Verify holon_records, round_commits, TreeState digest, and host_audit chain."""
    topo = tree.topology

    # 1. Verify host audit chain
    audit_entries = store.load_audit_chain()
    audit_problems = verify_audit_chain(audit_entries)
    if audit_problems:
        raise RecoveryError("host audit chain verification failed: " + "; ".join(audit_problems))

    # 2. Verify holon_records match tree.state.records with no orphan child writes
    stored_records = store.load_holon_records()
    expected_nodes = set(topo.nodes)
    if db_round == 0:
        if stored_records:
            raise RecoveryError(
                f"orphan holon_records present at DB round 0 for nodes {sorted(stored_records)}"
            )
    else:
        if set(stored_records) != expected_nodes:
            raise RecoveryError(
                f"holon_records node set {sorted(stored_records)} != topology nodes {sorted(expected_nodes)}"
            )
        for nid in sorted(expected_nodes):
            table_chain = stored_records[nid]
            state_chain = tree.state.records[nid]
            if len(table_chain) != db_round or len(state_chain) != db_round:
                raise RecoveryError(
                    f"holon {nid!r} record count mismatch (table={len(table_chain)}, "
                    f"state={len(state_chain)}, db_round={db_round})"
                )
            if table_chain != state_chain:
                raise RecoveryError(f"holon_records for {nid!r} disagree with restored TreeState.records")

    # 3. Verify round_commits sequence, root hashes, and latest TreeState digest
    commits = store.load_all_round_commits()
    if len(commits) != db_round:
        raise RecoveryError(f"round_commits count {len(commits)} != db_round {db_round}")
    root_chain = tree.state.records[topo.root_id]
    for idx, commit in enumerate(commits, start=1):
        if commit.round_num != idx:
            raise RecoveryError(f"round_commits gap: expected round {idx}, got {commit.round_num}")
        if not hmac.compare_digest(commit.root_hash, root_chain[idx - 1].entry_hash):
            raise RecoveryError(f"round_commits root_hash mismatch at round {idx}")
    if db_round > 0:
        latest = commits[-1]
        if tree.state.round_num != db_round:
            raise RecoveryError(f"restored TreeState.round_num {tree.state.round_num} != db_round {db_round}")
        if not hmac.compare_digest(tree.state.digest(), latest.state_digest):
            raise RecoveryError("restored TreeState.digest() disagrees with committed state_digest")
        if tree.state.report != latest.report:
            raise RecoveryError("restored TreeState.report disagrees with persisted RoundReport")


def lookup_replay(
    store: HostStore,
    tree: HolonTree,
    round_num: int,
    inputs: Mapping[str, NodeRoundInput],
    transaction_id: Optional[str] = None,
    faults: StageGFaults = StageGFaults(),
) -> Optional[RoundReport]:
    """Check whether `(round_num, inputs, transaction_id)` is a valid cold-boot retry.

    Returns the stored `RoundReport` on an exact retry of the latest committed round without
    mutating state. Returns `None` if `round_num` is the next expected round. Raises `ValueError`
    on mutated retry payloads or out-of-sequence round numbers (matching Stage F semantics).
    """
    txn = transaction_id or f"round-{round_num}"
    input_digest = tree._validate(round_num, inputs, txn)
    last = store.last_committed_round()

    if last > 0 and round_num == last:
        commit = store.get_round_commit(round_num)
        if commit is None:
            raise RecoveryError(f"missing round_commits entry for committed round {round_num}")
        exact = (commit.transaction_id == txn and hmac.compare_digest(commit.input_digest, input_digest))
        if exact or faults.accept_mutated_retry:
            return commit.report
        raise ValueError(f"round {round_num} is already committed with different contents")

    expected = last + 1
    if round_num != expected:
        raise ValueError(f"expected round {expected}, got {round_num}")
    return None
