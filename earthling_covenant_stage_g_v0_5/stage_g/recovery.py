"""SG02: Cold-boot crash recovery, external anchor verification, and idempotent replay."""
from __future__ import annotations

from dataclasses import dataclass
import hmac
from typing import Callable, Mapping, Optional, Tuple

from stage_f.coupling import HolonTree, RoundReport
from stage_f.holon import NodeRoundInput
from stage_f.ledger import GENESIS, RootCheckpoint
from stage_g.topology import parent_map_from_tree, rebuild_tree_from_parent_map
from stage_g.codec import (
    loads,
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

    epochs = store.load_epochs()
    if stored_topo != topo.version:
        active_ep = next((e for e in epochs if not e["sealed"]), None)
        if active_ep is not None and active_ep["topology_version"] == stored_topo and active_ep["parent_map_json"] != "{}":
            pmap = loads(active_ep["parent_map_json"])
            tree = rebuild_tree_from_parent_map(tree, pmap)
            topo = tree.topology
    if stored_topo != topo.version or store.get_meta("root_id") != topo.root_id:
        raise RecoveryError(
            f"persisted topology ({stored_topo!r}, {store.get_meta('root_id')!r}) "
            f"does not match supplied HolonTree ({topo.version!r}, {topo.root_id!r})"
        )
    if store.current_epoch() == 1:
        store.backfill_epoch1_parent_map(parent_map_from_tree(tree))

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
    for stale_tmp in store.checkpoint_path.parent.glob(store.checkpoint_path.name + "*.tmp"):
        try:
            stale_tmp.unlink()
        except OSError:
            pass

    anchor_audit_seq = None
    anchor_audit_hash = None
    handoff_sidecar_lag = False
    try:
        anchor_tuple = store.read_checkpoint_anchor(topo.version, topo.root_id)
    except (StorageError, CodecError) as exc:
        cur_ep = store.current_epoch()
        prev_ep = next((e for e in epochs if e["epoch"] == cur_ep - 1 and e["sealed"]), None)
        if prev_ep is not None and (db_round - store.epoch_base_round()) == 0:
            try:
                prev_anchor_tuple = store.read_checkpoint_anchor(prev_ep["topology_version"], topo.root_id)
            except (StorageError, CodecError):
                raise RecoveryError(f"corrupt external RootCheckpoint sidecar: {exc}") from exc
            if prev_anchor_tuple is not None and hmac.compare_digest(
                prev_anchor_tuple[0].head_hash, prev_ep["terminal_root_hash"] or ""
            ):
                anchor_tuple = (RootCheckpoint(0, GENESIS), prev_anchor_tuple[1], prev_anchor_tuple[2])
                handoff_sidecar_lag = True
            else:
                raise RecoveryError(f"corrupt external RootCheckpoint sidecar: {exc}") from exc
        else:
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

    reconciled_sidecar = handoff_sidecar_lag
    if not faults.skip_boot_chain_verification:
        _verify_db_consistency(tree, store, db_round, faults=faults)

        epoch_seq = db_round - store.epoch_base_round()
        if anchor.seq > epoch_seq:
            raise RecoveryError(
                f"external RootCheckpoint seq {anchor.seq} is ahead of DB epoch seq {epoch_seq} "
                "(possible DB truncation or premature checkpoint advance)"
            )
        if anchor.seq < epoch_seq - 1:
            raise RecoveryError(
                f"external RootCheckpoint seq {anchor.seq} lags DB epoch seq {epoch_seq} by more than 1 round"
            )

        problems = tree.problems(anchor)
        if problems:
            raise RecoveryError("Stage F ledger verification failed against external anchor: " + "; ".join(problems))

        current_cp = tree.checkpoint()
        if current_cp.seq != epoch_seq:
            raise RecoveryError(f"restored tree checkpoint seq {current_cp.seq} != DB epoch seq {epoch_seq}")

        if anchor.seq == epoch_seq:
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


def _verify_db_consistency(tree: HolonTree, store: HostStore, db_round: int, faults: StageGFaults = StageGFaults()) -> None:
    """Verify holon_records, round_commits, TreeState digest, and host_audit chain."""
    topo = tree.topology

    # 1. Verify host audit chain
    audit_entries = store.load_audit_chain()
    audit_problems = verify_audit_chain(audit_entries)
    if audit_problems:
        raise RecoveryError("host audit chain verification failed: " + "; ".join(audit_problems))
    rb_audits = [e for e in audit_entries if "review_bars_digest" in e.payload]
    if rb_audits:
        from stage_g.codec import canonical_digest_g as _cdg
        expected_rb_digest = rb_audits[-1].payload["review_bars_digest"]
        actual_rb_digest = _cdg(store.load_review_bars())
        if not hmac.compare_digest(actual_rb_digest, expected_rb_digest):
            raise RecoveryError("persisted review_bars table disagrees with audit-anchored review_bars_digest")

    if not faults.sg07_skip_audit_table_digest_check:
        from stage_g.independence import compute_governance_inventory, compute_sg07_digests
        sg07_audits = [e for e in audit_entries if "sg07_independence_digest" in e.payload]
        if sg07_audits:
            recs = store.load_sg07_panel_records()
            cases = store.load_sg07_review_cases()
            grants = store.load_sg07_emergency_grants()
            atts = store.load_sg07_source_attestations()
            last_ts = store.sg07_last_ts()
            act_ind, act_att = compute_sg07_digests(recs, cases, grants, atts, last_ts)
            exp_ind = sg07_audits[-1].payload["sg07_independence_digest"]
            if not hmac.compare_digest(act_ind, exp_ind):
                raise RecoveryError("persisted SG07 tables disagree with audit-anchored sg07_independence_digest")
            if "sg07_attestations_digest" in sg07_audits[-1].payload:
                exp_att = sg07_audits[-1].payload["sg07_attestations_digest"]
                if not hmac.compare_digest(act_att, exp_att):
                    raise RecoveryError("persisted sg07_source_attestations disagrees with audit-anchored sg07_attestations_digest")
        if store.sg07_schema_version() is not None and not faults.sg07_allow_unexplained_direct_persist:
            known_inv = store.load_sg07_known_inventory()
            if known_inv is not None:
                live_inv = compute_governance_inventory(tree)
                if live_inv != known_inv:
                    raise RecoveryError("restored governance inventory disagrees with persisted SG07 known_inventory")

    from stage_g.ecology import SG08_SCHEMA_VERSION, SG08_TABLES, compute_sg08_ecology_digest
    sg08_sv = store.sg08_schema_version()
    if sg08_sv is not None and sg08_sv != SG08_SCHEMA_VERSION:
        raise StorageError(f"unsupported SG08 schema version {sg08_sv!r}; expected {SG08_SCHEMA_VERSION!r}")
    if not faults.sg08_skip_ecology_digest:
        if sg08_sv is not None and store.load_sg08_physical_ids() is None and not faults.sg08_reconstruct_missing_physical_ids:
            raise RecoveryError("missing physical-ID map in initialized SG08 store")
        sg08_audits = [e for e in audit_entries if "sg08_ecology_digest" in e.payload]
        if sg08_audits:
            if sg08_sv is None:
                raise RecoveryError("sg08_schema_version stripped despite sg08_ecology_digest in host_audit")
            missing_sg08 = sorted(set(SG08_TABLES) - store.existing_table_names())
            if missing_sg08:
                raise StorageError(f"initialized SG08 tables missing ({missing_sg08})")
            last_sg08 = sg08_audits[-1]
            a_ep = int(last_sg08.payload.get("sg08_anchor_epoch", store.current_epoch()))
            a_rn = int(last_sg08.payload.get("sg08_anchor_round", db_round))
            a_hd = str(last_sg08.payload.get("sg08_anchor_head", tree.checkpoint().head_hash))
            phys_ids = store.load_sg08_physical_ids()
            if phys_ids is None:
                if not faults.sg08_reconstruct_missing_physical_ids:
                    raise RecoveryError("missing physical-ID map in initialized SG08 store")
                phys_ids = {
                    n: f"phys:{n}"
                    for n in tree.topology.order
                    if tree.topology.nodes[n].commons is not None
                }
            act_eco = compute_sg08_ecology_digest(
                store.load_sg08_envelopes(),
                store.load_sg08_replenishments(),
                store.load_sg08_accounting(),
                store.load_sg08_breaches(),
                store.load_sg08_attestations(),
                phys_ids,
                a_ep,
                a_rn,
                a_hd,
            )
            exp_eco = str(last_sg08.payload["sg08_ecology_digest"])
            if not hmac.compare_digest(act_eco, exp_eco):
                raise RecoveryError("persisted SG08 ecology tables disagree with audit-anchored sg08_ecology_digest")

    from dataclasses import replace as _dc_replace
    from types import MappingProxyType as _MPT
    epochs = store.load_epochs()
    ep_root_hashes: dict[int, str] = {}
    for ep in epochs:
        if ep["sealed"]:
            if not ep["handoff_digest"]:
                raise RecoveryError(f"sealed epoch {ep['epoch']} is missing handoff_digest link")
            pmap = loads(ep["parent_map_json"])
            if not pmap:
                raise RecoveryError(f"sealed epoch {ep['epoch']} is missing stored parent_map topology")
            ep_tree = rebuild_tree_from_parent_map(tree, pmap)
            if ep_tree.topology.version != ep["topology_version"]:
                raise RecoveryError(
                    f"sealed epoch {ep['epoch']} stored topology_version disagrees with parent_map"
                )
            ep_recs = store.load_holon_records(epoch=ep["epoch"])
            expected_len = (ep["epoch_end_round"] or 0) - ep["epoch_base_round"]
            if expected_len > 0:
                if set(ep_recs) != set(ep_tree.topology.nodes):
                    raise RecoveryError(f"sealed epoch {ep['epoch']} holon_records node set mismatch")
                for nid, chain in ep_recs.items():
                    if len(chain) != expected_len:
                        raise RecoveryError(
                            f"sealed epoch {ep['epoch']} holon {nid!r} chain length {len(chain)} != {expected_len}"
                        )
                ep_tree._state = _dc_replace(ep_tree.state, records=_MPT(ep_recs))
                ep_cp = RootCheckpoint(expected_len, ep["terminal_root_hash"] or "")
                ep_problems = ep_tree.problems(ep_cp)
                if ep_problems:
                    raise RecoveryError(
                        f"sealed epoch {ep['epoch']} Stage F verification failed: " + "; ".join(ep_problems)
                    )
                for offset, rec in enumerate(ep_recs[ep["root_id"]], start=1):
                    ep_root_hashes[ep["epoch_base_round"] + offset] = rec.entry_hash

    epoch_seq = db_round - store.epoch_base_round()
    stored_records = store.load_holon_records()
    expected_nodes = set(topo.nodes)
    if epoch_seq == 0:
        if stored_records:
            raise RecoveryError(
                f"orphan holon_records present at epoch seq 0 for nodes {sorted(stored_records)}"
            )
    else:
        if set(stored_records) != expected_nodes:
            raise RecoveryError(
                f"holon_records node set {sorted(stored_records)} != topology nodes {sorted(expected_nodes)}"
            )
        for nid in sorted(expected_nodes):
            table_chain = stored_records[nid]
            state_chain = tree.state.records[nid]
            if len(table_chain) != epoch_seq or len(state_chain) != epoch_seq:
                raise RecoveryError(
                    f"holon {nid!r} record count mismatch (table={len(table_chain)}, "
                    f"state={len(state_chain)}, epoch_seq={epoch_seq})"
                )
            if table_chain != state_chain:
                raise RecoveryError(f"holon_records for {nid!r} disagree with restored TreeState.records")
        base_round = store.epoch_base_round()
        for offset, rec in enumerate(tree.state.records[topo.root_id], start=1):
            ep_root_hashes[base_round + offset] = rec.entry_hash

    commits = store.load_all_round_commits()
    if len(commits) != db_round:
        raise RecoveryError(f"round_commits count {len(commits)} != db_round {db_round}")
    for idx, commit in enumerate(commits, start=1):
        if commit.round_num != idx:
            raise RecoveryError(f"round_commits gap: expected round {idx}, got {commit.round_num}")
        if commit.report.round_num != idx:
            raise RecoveryError(f"round_commits report round_num {commit.report.round_num} != {idx}")
        expected_rh = ep_root_hashes.get(idx)
        if expected_rh is None or not hmac.compare_digest(commit.root_hash, expected_rh):
            raise RecoveryError(f"round_commits root_hash mismatch at round {idx}")
    if db_round > 0:
        latest = commits[-1]
        if tree.state.round_num != db_round:
            raise RecoveryError(f"restored TreeState.round_num {tree.state.round_num} != db_round {db_round}")
        expected_state_digest = store.get_meta("last_state_digest") or latest.state_digest
        if not hmac.compare_digest(tree.state.digest(), expected_state_digest):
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
    last = store.last_committed_round()

    if last > 0 and round_num == last:
        commit = store.get_round_commit(round_num)
        if commit is None:
            raise RecoveryError(f"missing round_commits entry for committed round {round_num}")
        val_tree = tree
        if store.epoch_base_round() == last and store.current_epoch() > 1:
            epochs = store.load_epochs()
            prev_ep = next((e for e in epochs if e["epoch"] == store.current_epoch() - 1), None)
            if prev_ep is not None and prev_ep["parent_map_json"] != "{}":
                val_tree = rebuild_tree_from_parent_map(tree, loads(prev_ep["parent_map_json"]))
        input_digest = val_tree._validate(round_num, inputs, txn)
        exact = (commit.transaction_id == txn and hmac.compare_digest(commit.input_digest, input_digest))
        if exact or faults.accept_mutated_retry or (
            store.epoch_base_round() == last and faults.accept_mutated_cross_epoch_retry
        ):
            return commit.report
        raise ValueError(f"round {round_num} is already committed with different contents")

    input_digest = tree._validate(round_num, inputs, txn)

    expected = last + 1
    if round_num != expected:
        raise ValueError(f"expected round {expected}, got {round_num}")
    return None
