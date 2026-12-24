"""Stage G v0.4 host orchestration layer (SG01-SG07) over unmodified Stage F v0.25."""
from __future__ import annotations

import copy
from dataclasses import replace
from fractions import Fraction
import hmac
import inspect
from pathlib import Path
from types import MappingProxyType
from typing import Any, Callable, Collection, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from stage_b.models import NeedClass
from stage_b.verification import PanelVote
from stage_d.appeals import EvidenceBundle
from stage_d.sanctions import SanctionOrder, SanctionTier
from stage_f.coupling import (
    CompletedReview,
    EffectApproval,
    HolonTree,
    LossRecord,
    PanelOrder,
    RoundReport,
    Withdrawal,
    _panel_seats,
)
from stage_f.holon import NodeRoundInput
from stage_f.ledger import GENESIS, RootCheckpoint, canonical_digest
from stage_f.recognition import (
    Criterion,
    CriterionRuling,
    RecognitionDecision,
    RecognitionStatus,
    SharedAuthority,
    ViabilityFinding,
    vote_terms,
)
from stage_g.codec import (
    AckRecord,
    HostAuditEntry,
    ReferralRecord,
    ReferralStatus,
    ReferralTrigger,
    _restore_authority,
    _restore_governance,
    _snapshot_authority,
    _snapshot_governance,
    canonical_digest_g,
    dumps,
    loads,
    verify_audit_chain,
)
from stage_g.faults import StageGFaults
from stage_g.ecology import (
    SG08_SCHEMA_VERSION,
    SG08_TABLES,
    ExternalReplenishment,
    RegrowthEnvelope,
    SG08Anchor,
    SG08Attestation,
    SG08BallotEntry,
    SG08EnvelopeBreach,
    SG08Error,
    SG08RoundAccounting,
    compute_scope_for_commons,
    compute_sg08_ecology_digest,
    compute_sg08_payload_digest,
    floor_viability_diagnostic,
    sg08_isolated_round_context,
    sweep_pending_replenishments,
)
from stage_g.independence import (
    EMERGENCY_DEFAULT_CAP_FRACTION,
    SG07_SCHEMA_VERSION,
    EmergencyPreservationGrant,
    PanelAppointment,
    SG07Error,
    SG07MeritsDecision,
    SG07PanelRecord,
    SG07ReviewCase,
    SourceAttestation,
    advance_sg07_clocks,
    apply_prospective_sg07_step,
    authorize_emergency_preservation as _authorize_emergency_preservation,
    check_reciprocal_source_and_panel_conflicts,
    compute_emergency_grant_attributions,
    compute_governance_inventory,
    compute_sg07_digests,
    compute_source_payload_digest,
    evaluate_sg07_merits_panel,
    extract_incoming_stakes,
    migrate_legacy_inventory,
    revalidate_emergency_preservation as _revalidate_emergency_preservation,
    resolve_effective_preservation_target,
    resolve_seated_participation,
    sg07_effective_context,
    sweep_continuing_independence,
    validate_source_attestation,
)
from stage_g.recovery import RecoveredState, RecoveryError, lookup_replay, recover_host
from stage_g.referrals import DeadlineStatus, DispatchFn, ReferralController
from stage_g.storage import CrashHook, DurableSync, HostStore, StorageError
from stage_g.topology import (
    AffectedOrderDisposition,
    HandoffReceipt,
    PanelApproval,
    TopologyHandoffError,
    TopologyHandoffPlan,
    _clone_tree_isolated,
    collect_pre_handoff_review_bars,
    compute_projected_settlement,
    compute_state_digest,
    parent_map_from_tree,
    rebuild_tree_from_parent_map,
    reparent_tree,
    validate_handoff,
)

__all__ = ["StageGHost"]


class StageGHost:
    """Crash-safe durable host with SG01-SG07 governance controls over unmodified Stage F v0.25."""

    def __init__(
        self,
        tree: HolonTree,
        store: HostStore,
        authorized_roster: Collection[str],
        external_recipients: Sequence[str] = (),
        transport: Optional[DispatchFn] = None,
        quorum: int = 2,
        faults: StageGFaults = StageGFaults(),
        recovered: Optional[RecoveredState] = None,
        emergency_roster: Sequence[str] = (),
        emergency_cap_fraction: Fraction = EMERGENCY_DEFAULT_CAP_FRACTION,
        tree_factory: Optional[Callable[[], HolonTree]] = None,
    ) -> None:
        self.tree = tree
        self.store = store
        self._tree_factory = tree_factory
        self.authorized_roster: Tuple[str, ...] = tuple(sorted(set(authorized_roster)))
        self.external_recipients: Tuple[str, ...] = tuple(external_recipients)
        self.emergency_roster: Tuple[str, ...] = tuple(
            dict.fromkeys(m.strip() for m in emergency_roster if isinstance(m, str) and m.strip())
        )
        self.emergency_cap_fraction: Fraction = Fraction(emergency_cap_fraction)
        if self.emergency_cap_fraction <= 0 or self.emergency_cap_fraction > 1:
            raise ValueError("emergency_cap_fraction must be in (0, 1]")
        self.quorum = quorum
        self.faults = faults
        self.referrals = ReferralController(store, transport=transport, faults=faults)
        self.recovered = recovered
        self.boot_dispatch_error: Optional[Exception] = None

        self._sg07_records: Dict[str, SG07PanelRecord] = store.load_sg07_panel_records()
        self._sg07_cases: Dict[str, SG07ReviewCase] = store.load_sg07_review_cases()
        self._sg07_grants: Dict[str, EmergencyPreservationGrant] = store.load_sg07_emergency_grants()
        self._sg07_attestations: Dict[str, SourceAttestation] = store.load_sg07_source_attestations()
        self._sg07_last_ts: int = store.sg07_last_ts()
        saved_inv = store.load_sg07_known_inventory()
        self._sg07_known_inventory: Dict[str, Any] = (
            saved_inv if saved_inv is not None else compute_governance_inventory(tree)
        )

        self._sg08_corrupted_reason: Optional[str] = None
        self._needs_postcommit_sync: bool = False
        self._sg08_physical_ids: Dict[str, str] = {}
        self._sg08_envelopes: Dict[str, RegrowthEnvelope] = {}
        self._sg08_replenishments: Dict[str, ExternalReplenishment] = {}
        self._sg08_accounting: Dict[str, SG08RoundAccounting] = {}
        self._sg08_breaches: Dict[str, SG08EnvelopeBreach] = {}
        self._sg08_attestations: Dict[str, SG08Attestation] = {}
        self._sg08_anchor: SG08Anchor = SG08Anchor(
            audit_seq=None,
            audit_hash=None,
            sg08_audit_seq=None,
            sg08_audit_hash=None,
            ecology_digest=None,
            sg07_ind_digest=None,
            sg07_att_digest=None,
            review_bars_digest=None,
            known_inventory_digest=None,
            state_digest=None,
            epoch=store.current_epoch(),
            round_num=tree.state.round_num or 0,
            stage_f_head=tree.checkpoint().head_hash,
        )
        self._bind_initial_sg08_state()

    def _bind_initial_sg08_state(self) -> None:
        loaded, db_anchor, _last_aud = self._read_and_verify_persisted_sg08(in_tx=False)
        self._check_loaded_base(db_anchor)
        self._adopt_loaded_sg08(loaded, db_anchor)
        self.store.install_tx_guard(
            on_begin=self._on_tx_begin_immediate,
            on_prepare_commit=self._on_tx_prepare_commit,
            on_after_commit=self._on_tx_after_commit,
        )

    @classmethod
    def open(
        cls,
        tree_factory: Callable[[], HolonTree],
        db_path: Path | str,
        checkpoint_path: Path | str,
        authorized_roster: Collection[str],
        external_recipients: Sequence[str] = (),
        transport: Optional[DispatchFn] = None,
        quorum: int = 2,
        faults: StageGFaults = StageGFaults(),
        sync: Optional[DurableSync] = None,
        emergency_roster: Sequence[str] = (),
        emergency_cap_fraction: Fraction = EMERGENCY_DEFAULT_CAP_FRACTION,
        migration_crash_hook: Optional[CrashHook] = None,
    ) -> "StageGHost":
        store = HostStore(db_path, checkpoint_path, faults=faults, sync=sync)
        try:
            recovered = recover_host(tree_factory, store, faults=faults)
        except BaseException:
            store.close()
            raise
        try:
            host = cls(
                tree=recovered.tree,
                store=store,
                authorized_roster=authorized_roster,
                external_recipients=external_recipients,
                transport=transport,
                quorum=quorum,
                faults=faults,
                recovered=recovered,
                emergency_roster=emergency_roster,
                emergency_cap_fraction=emergency_cap_fraction,
                tree_factory=tree_factory,
            )
        except BaseException:
            store.close()
            raise
        if store.sg07_schema_version() is None:
            live_inv = compute_governance_inventory(host.tree)
            has_legacy = any(
                bool(a["decisions"] or a["findings"] or a["rulings"])
                for a in live_inv["authorities"].values()
            ) or bool(live_inv["sanctions"])
            if has_legacy:
                added_recs, opened_cases = migrate_legacy_inventory(
                    host.tree,
                    current_round=host.tree.state.round_num or 0,
                    as_of_ts=host._sg07_last_ts,
                    external_recipients=host.external_recipients,
                    records=host._sg07_records,
                    cases=host._sg07_cases,
                    faults=host.faults,
                )
                host._sg07_known_inventory = live_inv
                mig_digest = canonical_digest_g(live_inv)
                try:
                    host.store.persist_side_state(
                        host.tree,
                        "sg07_legacy_migration",
                        {
                            "sg07_schema_version": SG07_SCHEMA_VERSION,
                            "legacy_records_added": added_recs,
                            "legacy_cases_opened": opened_cases,
                            "sg07_migration_inventory_digest": mig_digest,
                        },
                        sg07_bundle=host._make_sg07_bundle(migration_inventory_digest=mig_digest),
                        crash_hook=migration_crash_hook,
                    )
                except BaseException:
                    store.close()
                    raise

        if store.sg08_schema_version() is None:
            for n in host.tree.topology.order:
                if host.tree.topology.nodes[n].commons is not None and n not in host._sg08_physical_ids:
                    host._sg08_physical_ids[n] = f"phys:{n}"
            if store.last_audit_entry() is not None:
                try:
                    host.store.persist_side_state(
                        host.tree,
                        "sg08_schema_initialized",
                        {
                            "sg08_schema_version": SG08_SCHEMA_VERSION,
                            "migrated_commons": sorted(host._sg08_physical_ids),
                        },
                        sg07_bundle=host._make_sg07_bundle(),
                        sg08_bundle=host._make_sg08_bundle(),
                        crash_hook=migration_crash_hook,
                    )
                except BaseException:
                    store.close()
                    raise

        try:
            host.referrals.dispatch_pending(current_round=host.tree.state.round_num)
        except Exception as exc:
            host.boot_dispatch_error = exc
        return host

    def close(self) -> None:
        self.store.close()

    @property
    def checkpoint(self) -> RootCheckpoint:
        self._sync_after_postcommit_if_needed()
        return self.tree.checkpoint()

    def _make_sg08_bundle(self) -> Dict[str, Any]:
        for n in self.tree.topology.order:
            if self.tree.topology.nodes[n].commons is not None and n not in self._sg08_physical_ids:
                self._sg08_physical_ids[n] = f"phys:{n}"
        return {
            "physical_ids": self._sg08_physical_ids,
            "envelopes": self._sg08_envelopes,
            "replenishments": self._sg08_replenishments,
            "accounting": self._sg08_accounting,
            "breaches": self._sg08_breaches,
            "attestations": self._sg08_attestations,
        }

    def _snapshot_sg08(self) -> Tuple[Any, ...]:
        return (
            copy.deepcopy(self._sg08_physical_ids),
            copy.deepcopy(self._sg08_envelopes),
            copy.deepcopy(self._sg08_replenishments),
            copy.deepcopy(self._sg08_accounting),
            copy.deepcopy(self._sg08_breaches),
            copy.deepcopy(self._sg08_attestations),
        )

    def _restore_sg08(self, snap: Tuple[Any, ...]) -> None:
        (
            self._sg08_physical_ids,
            self._sg08_envelopes,
            self._sg08_replenishments,
            self._sg08_accounting,
            self._sg08_breaches,
            self._sg08_attestations,
        ) = snap

    def _adopt_loaded_sg08(self, loaded: Mapping[str, Any], anchor: SG08Anchor) -> None:
        self._sg08_physical_ids = dict(loaded["physical_ids"])
        self._sg08_envelopes = dict(loaded["envelopes"])
        self._sg08_replenishments = dict(loaded["replenishments"])
        self._sg08_accounting = dict(loaded["accounting"])
        self._sg08_breaches = dict(loaded["breaches"])
        self._sg08_attestations = dict(loaded["attestations"])
        self._sg08_anchor = anchor
        self._sg08_corrupted_reason = None
        self._needs_postcommit_sync = False

    def _unresolved_breach_phys_ids(self) -> Set[str]:
        return {b.physical_id for b in self._sg08_breaches.values() if not b.resolved}

    def _current_ecology_digest(self) -> str:
        for n in self.tree.topology.order:
            if self.tree.topology.nodes[n].commons is not None and n not in self._sg08_physical_ids:
                self._sg08_physical_ids[n] = f"phys:{n}"
        return compute_sg08_ecology_digest(
            self._sg08_envelopes,
            self._sg08_replenishments,
            self._sg08_accounting,
            self._sg08_breaches,
            self._sg08_attestations,
            self._sg08_physical_ids,
            self.store.current_epoch(),
            self.tree.state.round_num or 0,
            self.tree.checkpoint().head_hash,
        )

    def _on_tx_begin_immediate(self) -> None:
        self._assert_handle_fresh(in_tx=True)

    def _on_tx_prepare_commit(self) -> SG08Anchor:
        _, candidate, _ = self._read_and_verify_persisted_sg08(in_tx=True)
        return candidate

    def _on_tx_after_commit(self, candidate: SG08Anchor) -> None:
        self._sg08_anchor = candidate

    def _check_loaded_base(self, anchor: SG08Anchor) -> None:
        if self.faults.sg08_skip_ecology_digest or self.faults.skip_boot_chain_verification:
            return
        ind, att = compute_sg07_digests(
            self._sg07_records,
            self._sg07_cases,
            self._sg07_grants,
            self._sg07_attestations,
            self._sg07_last_ts,
        )
        rb_dig = canonical_digest_g(self.store.load_review_bars())
        inv_dig = canonical_digest_g(self._sg07_known_inventory)
        if (
            (
                not self.faults.sg07_skip_audit_table_digest_check
                and anchor.sg07_ind_digest is not None
                and not hmac.compare_digest(ind, anchor.sg07_ind_digest)
            )
            or (
                not self.faults.sg07_skip_audit_table_digest_check
                and anchor.sg07_att_digest is not None
                and not hmac.compare_digest(att, anchor.sg07_att_digest)
            )
            or (anchor.review_bars_digest is not None and not hmac.compare_digest(rb_dig, anchor.review_bars_digest))
            or (
                anchor.known_inventory_digest is not None
                and not self.faults.sg07_allow_unexplained_direct_persist
                and not hmac.compare_digest(inv_dig, anchor.known_inventory_digest)
            )
            or (anchor.state_digest is not None and not hmac.compare_digest(self.tree.state.digest(), anchor.state_digest))
            or (self.tree.state.round_num or 0) != anchor.round_num
            or self.store.current_epoch() != anchor.epoch
            or not hmac.compare_digest(self.tree.checkpoint().head_hash, anchor.stage_f_head)
        ):
            self._sg08_corrupted_reason = "loaded governance or tree differs from the audit anchor, reopen"
            raise SG08Error(self._sg08_corrupted_reason)

    def _read_and_verify_persisted_sg08(
        self,
        *,
        in_tx: bool = False,
    ) -> Tuple[Dict[str, Any], SG08Anchor, Optional[HostAuditEntry]]:
        sv = self.store.sg08_schema_version()
        if sv is not None:
            if sv != SG08_SCHEMA_VERSION:
                raise StorageError(f"unsupported SG08 schema version {sv!r}; expected {SG08_SCHEMA_VERSION!r}")
            missing = sorted(set(SG08_TABLES) - self.store.existing_table_names())
            if missing and not self.faults.sg08_skip_ecology_digest:
                raise StorageError(f"initialized SG08 tables missing ({missing}); refusing to continue")

        audits = self.store.load_audit_chain()
        if not self.faults.sg08_skip_ecology_digest and not self.faults.skip_boot_chain_verification:
            audit_probs = verify_audit_chain(audits)
            if audit_probs:
                raise RecoveryError("host_audit chain verification failed: " + "; ".join(audit_probs))

        last_audit = audits[-1] if audits else None

        sg07_audits = [e for e in audits if "sg07_independence_digest" in e.payload]
        sg07_ind_dig: Optional[str] = None
        sg07_att_dig: Optional[str] = None
        if sg07_audits:
            last_sg07 = sg07_audits[-1]
            sg07_ind_dig = str(last_sg07.payload["sg07_independence_digest"])
            if "sg07_attestations_digest" in last_sg07.payload:
                sg07_att_dig = str(last_sg07.payload["sg07_attestations_digest"])
            if not self.faults.sg07_skip_audit_table_digest_check and not self.faults.skip_boot_chain_verification:
                act_ind, act_att = compute_sg07_digests(
                    self.store.load_sg07_panel_records(),
                    self.store.load_sg07_review_cases(),
                    self.store.load_sg07_emergency_grants(),
                    self.store.load_sg07_source_attestations(),
                    self.store.sg07_last_ts(),
                )
                if not hmac.compare_digest(act_ind, sg07_ind_dig):
                    msg = "persisted SG07 tables disagree with audit-anchored sg07_independence_digest"
                    self._sg08_corrupted_reason = msg
                    raise RecoveryError(msg)
                if sg07_att_dig is not None and not hmac.compare_digest(act_att, sg07_att_dig):
                    msg = "persisted sg07_source_attestations disagrees with audit-anchored sg07_attestations_digest"
                    self._sg08_corrupted_reason = msg
                    raise RecoveryError(msg)

        rb_audits = [e for e in audits if "review_bars_digest" in e.payload]
        rb_dig: Optional[str] = None
        if rb_audits:
            rb_dig = str(rb_audits[-1].payload["review_bars_digest"])
            if not self.faults.sg08_skip_ecology_digest and not self.faults.skip_boot_chain_verification:
                act_rb = canonical_digest_g(self.store.load_review_bars())
                if not hmac.compare_digest(act_rb, rb_dig):
                    msg = "persisted review_bars table disagrees with audit-anchored review_bars_digest"
                    self._sg08_corrupted_reason = msg
                    raise RecoveryError(msg)

        saved_inv = self.store.load_sg07_known_inventory()
        known_inv_dig = canonical_digest_g(saved_inv) if saved_inv is not None else None

        sg08_audits = [e for e in audits if "sg08_ecology_digest" in e.payload]
        if sg08_audits and sv is None and not self.faults.sg08_skip_ecology_digest:
            raise RecoveryError("sg08_schema_version stripped despite sg08_ecology_digest in host_audit")

        phys_ids = self.store.load_sg08_physical_ids()
        if phys_ids is None:
            if (
                (sg08_audits or sv is not None)
                and not self.faults.sg08_skip_ecology_digest
                and not self.faults.sg08_reconstruct_missing_physical_ids
            ):
                raise RecoveryError("missing physical-ID map in initialized SG08 store")
            phys_ids = {
                n: f"phys:{n}"
                for n in self.tree.topology.order
                if self.tree.topology.nodes[n].commons is not None
            }
        loaded = {
            "physical_ids": phys_ids,
            "envelopes": self.store.load_sg08_envelopes(),
            "replenishments": self.store.load_sg08_replenishments(),
            "accounting": self.store.load_sg08_accounting(),
            "breaches": self.store.load_sg08_breaches(),
            "attestations": self.store.load_sg08_attestations(),
        }

        db_ep = self.store.current_epoch()
        db_rn = self.store.last_committed_round()
        db_state_digest = self.store.get_meta("last_state_digest")
        db_head = self.tree.checkpoint().head_hash
        if db_rn > self.store.epoch_base_round():
            rc = self.store.get_round_commit(db_rn)
            if rc is not None:
                db_head = rc.root_hash
        elif db_ep > 1 and db_rn == self.store.epoch_base_round():
            db_head = GENESIS

        if sg08_audits:
            last_sg08 = sg08_audits[-1]
            a_ep = int(last_sg08.payload.get("sg08_anchor_epoch", db_ep))
            a_rn = int(last_sg08.payload.get("sg08_anchor_round", db_rn))
            a_hd = str(last_sg08.payload.get("sg08_anchor_head", db_head))
            expected_dig = str(last_sg08.payload["sg08_ecology_digest"])
            if not self.faults.sg08_skip_ecology_digest and not self.faults.skip_boot_chain_verification:
                actual_dig = compute_sg08_ecology_digest(
                    loaded["envelopes"],
                    loaded["replenishments"],
                    loaded["accounting"],
                    loaded["breaches"],
                    loaded["attestations"],
                    loaded["physical_ids"],
                    a_ep,
                    a_rn,
                    a_hd,
                )
                if not hmac.compare_digest(actual_dig, expected_dig):
                    msg = "persisted SG08 ecology tables disagree with audit-anchored sg08_ecology_digest"
                    self._sg08_corrupted_reason = msg
                    raise RecoveryError(msg)
            sg08_seq: Optional[int] = last_sg08.seq
            sg08_hash: Optional[str] = last_sg08.entry_hash
            eco_dig: Optional[str] = expected_dig
        else:
            sg08_seq = None
            sg08_hash = None
            eco_dig = None

        db_anchor = SG08Anchor(
            audit_seq=None if last_audit is None else last_audit.seq,
            audit_hash=None if last_audit is None else last_audit.entry_hash,
            sg08_audit_seq=sg08_seq,
            sg08_audit_hash=sg08_hash,
            ecology_digest=eco_dig,
            sg07_ind_digest=sg07_ind_dig,
            sg07_att_digest=sg07_att_dig,
            review_bars_digest=rb_dig,
            known_inventory_digest=known_inv_dig,
            state_digest=db_state_digest,
            epoch=db_ep,
            round_num=db_rn,
            stage_f_head=db_head,
        )
        return loaded, db_anchor, last_audit

    def _sync_after_postcommit_if_needed(self) -> None:
        if not self._needs_postcommit_sync:
            return
        self._reconcile_in_memory_from_store()

    def _assert_handle_fresh(self, *, in_tx: bool = False) -> SG08Anchor:
        if not in_tx:
            self._sync_after_postcommit_if_needed()
        if self._sg08_corrupted_reason is not None and not self.faults.sg08_skip_ecology_digest:
            raise RecoveryError(self._sg08_corrupted_reason)
        _loaded, db_anchor, _last_aud = self._read_and_verify_persisted_sg08(in_tx=in_tx)
        if self.faults.sg08_skip_ecology_digest or (in_tx and self.faults.sg08_skip_transactional_anchor_check):
            return db_anchor

        if db_anchor.audit_seq != self._sg08_anchor.audit_seq or db_anchor.audit_hash != self._sg08_anchor.audit_hash:
            raise SG08Error(
                f"stale handle: complete host_audit head advanced by another writer "
                f"(handle_seq={self._sg08_anchor.audit_seq}, db_seq={db_anchor.audit_seq})"
            )
        if (
            db_anchor.sg08_audit_seq != self._sg08_anchor.sg08_audit_seq
            or db_anchor.sg08_audit_hash != self._sg08_anchor.sg08_audit_hash
            or db_anchor.ecology_digest != self._sg08_anchor.ecology_digest
        ):
            raise SG08Error(
                f"stale handle: durable ecology state advanced "
                f"(handle_sg08_seq={self._sg08_anchor.sg08_audit_seq}, db_sg08_seq={db_anchor.sg08_audit_seq})"
            )
        if (
            db_anchor.sg07_ind_digest != self._sg08_anchor.sg07_ind_digest
            or db_anchor.sg07_att_digest != self._sg08_anchor.sg07_att_digest
            or db_anchor.review_bars_digest != self._sg08_anchor.review_bars_digest
            or db_anchor.epoch != self._sg08_anchor.epoch
            or db_anchor.round_num != self._sg08_anchor.round_num
            or db_anchor.state_digest != self._sg08_anchor.state_digest
        ):
            raise SG08Error(
                f"stale handle: durable governance/tree state advanced "
                f"(handle=({self._sg08_anchor.epoch},{self._sg08_anchor.round_num}), "
                f"db=({db_anchor.epoch},{db_anchor.round_num}))"
            )
        if not in_tx and self._sg08_anchor.ecology_digest is not None:
            mem_dig = compute_sg08_ecology_digest(
                self._sg08_envelopes,
                self._sg08_replenishments,
                self._sg08_accounting,
                self._sg08_breaches,
                self._sg08_attestations,
                self._sg08_physical_ids,
                self._sg08_anchor.epoch,
                self._sg08_anchor.round_num,
                self._sg08_anchor.stage_f_head,
            )
            if not hmac.compare_digest(mem_dig, self._sg08_anchor.ecology_digest):
                msg = "in-memory SG08 ecology state diverges from verified anchor"
                self._sg08_corrupted_reason = msg
                raise RecoveryError(msg)
        return db_anchor

    def _reconcile_in_memory_from_store(self, *, pre_snap: Optional[Tuple[Any, ...]] = None) -> None:
        try:
            loaded, db_anchor, _last_aud = self._read_and_verify_persisted_sg08(in_tx=False)
        except (RecoveryError, StorageError, SG08Error) as exc:
            self._sg08_corrupted_reason = str(exc)
            if pre_snap is not None:
                self._restore_sg08(pre_snap)
            return

        if (
            not self.faults.sg08_skip_ecology_digest
            and (
                db_anchor.audit_seq != self._sg08_anchor.audit_seq
                or db_anchor.audit_hash != self._sg08_anchor.audit_hash
            )
        ):
            if pre_snap is not None:
                self._restore_sg08(pre_snap)
            return

        try:
            if self._tree_factory is not None:
                self.store.install_tx_guard(on_begin=None, on_prepare_commit=None, on_after_commit=None)
                try:
                    recovered = recover_host(self._tree_factory, self.store, faults=self.faults)
                finally:
                    self.store.install_tx_guard(
                        on_begin=self._on_tx_begin_immediate,
                        on_prepare_commit=self._on_tx_prepare_commit,
                        on_after_commit=self._on_tx_after_commit,
                    )
                self.tree = recovered.tree
                self.recovered = recovered
                loaded, db_anchor, _last_aud = self._read_and_verify_persisted_sg08(in_tx=False)
        except (RecoveryError, StorageError, SG08Error) as exc:
            self._sg08_corrupted_reason = str(exc)
            if pre_snap is not None:
                self._restore_sg08(pre_snap)
            return

        self._sg07_records = self.store.load_sg07_panel_records()
        self._sg07_cases = self.store.load_sg07_review_cases()
        self._sg07_grants = self.store.load_sg07_emergency_grants()
        self._sg07_attestations = self.store.load_sg07_source_attestations()
        self._sg07_last_ts = self.store.sg07_last_ts()
        saved_inv = self.store.load_sg07_known_inventory()
        if saved_inv is not None:
            self._sg07_known_inventory = saved_inv

        self._check_loaded_base(db_anchor)
        self._adopt_loaded_sg08(loaded, db_anchor)

    def _handle_post_tx_exception(self, pre_anchor: SG08Anchor, pre_sg08: Tuple[Any, ...]) -> bool:
        committed_ours = (
            self._sg08_anchor.audit_seq != pre_anchor.audit_seq
            or self._sg08_anchor.audit_hash != pre_anchor.audit_hash
        )
        if committed_ours:
            self._needs_postcommit_sync = True
            return True
        self._restore_sg08(pre_sg08)
        try:
            self._read_and_verify_persisted_sg08(in_tx=False)
        except (RecoveryError, StorageError, SG08Error) as exc:
            self._sg08_corrupted_reason = str(exc)
        return False

    def _make_sg07_bundle(
        self,
        *,
        records: Optional[Mapping[str, SG07PanelRecord]] = None,
        cases: Optional[Mapping[str, SG07ReviewCase]] = None,
        grants: Optional[Mapping[str, EmergencyPreservationGrant]] = None,
        attestations: Optional[Mapping[str, SourceAttestation]] = None,
        last_ts: Optional[int] = None,
        known_inventory: Optional[Mapping[str, Any]] = None,
        migration_inventory_digest: Optional[str] = None,
    ) -> Dict[str, Any]:
        return {
            "records": self._sg07_records if records is None else records,
            "cases": self._sg07_cases if cases is None else cases,
            "grants": self._sg07_grants if grants is None else grants,
            "attestations": self._sg07_attestations if attestations is None else attestations,
            "last_ts": self._sg07_last_ts if last_ts is None else last_ts,
            "known_inventory": self._sg07_known_inventory if known_inventory is None else known_inventory,
            "migration_inventory_digest": migration_inventory_digest,
        }

    def _advance_ts(self, as_of_ts: Optional[int]) -> int:
        if as_of_ts is None:
            return self._sg07_last_ts
        if as_of_ts < self._sg07_last_ts:
            raise ValueError(f"monotonic as_of_ts ({as_of_ts}) cannot move behind {self._sg07_last_ts}")
        return int(as_of_ts)

    def _reconcile_governance_inventory(self) -> None:
        self._sync_after_postcommit_if_needed()
        if self.faults.sg07_allow_unexplained_direct_persist:
            self._sg07_known_inventory = compute_governance_inventory(self.tree)
            return
        live_inv = compute_governance_inventory(self.tree)
        if live_inv != self._sg07_known_inventory:
            raise ValueError(
                "unexplained direct governance mutation outside typed SG07 host wrappers; "
                "use typed StageGHost methods (review_recognition, appeal_recognition, issue_sanction, etc.)"
            )

    def _snapshot_sg07(self) -> Tuple[Any, ...]:
        return (
            copy.deepcopy(self._sg07_records),
            copy.deepcopy(self._sg07_cases),
            copy.deepcopy(self._sg07_grants),
            copy.deepcopy(self._sg07_attestations),
            self._sg07_last_ts,
            copy.deepcopy(self._sg07_known_inventory),
        )

    def _restore_sg07(self, snap: Tuple[Any, ...]) -> None:
        (
            self._sg07_records,
            self._sg07_cases,
            self._sg07_grants,
            self._sg07_attestations,
            self._sg07_last_ts,
            self._sg07_known_inventory,
        ) = snap

    def _maybe_close_sg07_cases_for_lineage(
        self,
        decision_kind: str,
        lineage_key: str,
        new_rec: SG07PanelRecord,
        round_num: int,
    ) -> None:
        makers = set(new_rec.all_seats) | ({new_rec.attested_by} if new_rec.attested_by else set())
        for cid, case in list(self._sg07_cases.items()):
            if case.status == "closed":
                continue
            if case.decision_kind != decision_kind or case.lineage_key != lineage_key:
                continue
            overlap = makers & set(case.barred_actors)
            if overlap and not self.faults.sg07_clear_lapse_on_conflicted_replacement:
                raise SG07Error(
                    f"conflicted/barred actor(s) {sorted(overlap)} cannot supersede or close SG07 case {cid!r}"
                )
            # Finding 1: Supersede ONLY unresolved records belonging to `new_rec.authority_id`
            # (unless the planted fault is active). Close the case ONLY when ALL authorities in the case are resolved!
            for old_rid in case.record_ids:
                if old_rid not in self._sg07_records or old_rid == new_rec.record_id:
                    continue
                old_rec = self._sg07_records[old_rid]
                if self.faults.sg07_single_authority_clears_all_authorities or old_rec.authority_id == new_rec.authority_id:
                    if old_rec.superseded_by_record_id is None:
                        self._sg07_records[old_rid] = replace(
                            old_rec, superseded_by_record_id=new_rec.record_id
                        )
            still_unresolved = [
                old_rid for old_rid in case.record_ids
                if old_rid in self._sg07_records
                and self._sg07_records[old_rid].superseded_by_record_id is None
            ]
            if not still_unresolved:
                self._sg07_cases[cid] = replace(
                    case,
                    status="closed",
                    closed_by_record_id=new_rec.record_id,
                    closed_round=round_num,
                )
                for gid, g in list(self._sg07_grants.items()):
                    if g.case_id == cid and not g.expired:
                        self._sg07_grants[gid] = replace(
                            g,
                            expired=True,
                            status="expired_unused" if g.used_in_round is None else g.status,
                        )

    def _fault_shift_case_clock(self, case_id: str) -> None:
        nodes = dict(self.tree._state.nodes)
        changed = False
        for nid, nstate in nodes.items():
            new_open = []
            for c in nstate.open_cases:
                if c.case_id == case_id and c.events:
                    shifted_events = tuple(r + 1 for r in c.events)
                    shifted_acts = tuple((r + 1, k, n) for r, k, n in c.acts)
                    new_open.append(replace(c, events=shifted_events, acts=shifted_acts))
                    changed = True
                else:
                    new_open.append(c)
            new_closed = []
            for c in nstate.closed_cases:
                if c.case_id == case_id and c.events:
                    shifted_events = tuple(r + 1 for r in c.events)
                    shifted_acts = tuple((r + 1, k, n) for r, k, n in c.acts)
                    new_closed.append(replace(c, events=shifted_events, acts=shifted_acts))
                    changed = True
                else:
                    new_closed.append(c)
            if changed:
                nodes[nid] = replace(nstate, open_cases=tuple(new_open), closed_cases=tuple(new_closed))
        if changed:
            self.tree._state = replace(self.tree._state, nodes=MappingProxyType(nodes))

    def run_round(
        self,
        round_num: int,
        inputs: Mapping[str, NodeRoundInput],
        transaction_id: Optional[str] = None,
        crash_hook: Optional[CrashHook] = None,
        as_of_ts: Optional[int] = None,
    ) -> RoundReport:
        self._sync_after_postcommit_if_needed()
        if self._sg08_corrupted_reason is not None and not self.faults.sg08_skip_ecology_digest:
            raise RecoveryError(self._sg08_corrupted_reason)
        replayed = lookup_replay(
            self.store, self.tree, round_num, inputs, transaction_id=transaction_id, faults=self.faults
        )
        if replayed is not None:
            self._read_and_verify_persisted_sg08(in_tx=False)
            self.referrals.dispatch_pending(current_round=self.tree.state.round_num)
            return replayed

        self._assert_handle_fresh(in_tx=False)
        self._reconcile_governance_inventory()

        pre_anchor = self._sg08_anchor
        sg07_snap = self._snapshot_sg07()
        sg08_snap = self._snapshot_sg08()
        prev_state = self.tree._state
        auth_snaps = {
            nid: _snapshot_authority(h.authority)
            for nid, h in self.tree.topology.nodes.items()
            if h.authority is not None
        }
        gov_snaps = {
            nid: _snapshot_governance(h.governance)
            for nid, h in self.tree.topology.nodes.items()
        }

        try:
            cur_ts = self._advance_ts(as_of_ts)
            self._sg07_last_ts = cur_ts

            newly_lapsed = apply_prospective_sg07_step(
                self.tree,
                inputs,
                round_num,
                cur_ts,
                records=self._sg07_records,
                cases=self._sg07_cases,
                grants=self._sg07_grants,
                external_recipients=self.external_recipients,
                quorum=self.quorum,
                faults=self.faults,
            )

            if self.faults.sg07_auto_revive_struck_criterion:
                for lrec in newly_lapsed:
                    if lrec.decision_kind == "criterion_ruling" and lrec.criterion_id:
                        auth = self.tree.topology.nodes[lrec.authority_id].authority
                        if auth is not None and lrec.criterion_id in auth.criteria:
                            auth.criteria[lrec.criterion_id] = replace(
                                auth.criteria[lrec.criterion_id], struck_from=None
                            )

            if self.faults.sg07_replay_sanction_financials_on_lapse:
                for lrec in newly_lapsed:
                    if lrec.decision_kind in ("sanction", "sanction_overturn"):
                        sanc = self.tree.topology.nodes[lrec.authority_id].governance.sanctions
                        order = sanc.orders.get(lrec.decision_id)
                        if order is not None:
                            sanc.restitution.sponsor_restitution_debt[order.sponsor_id] = (
                                sanc.restitution.sponsor_restitution_debt.get(order.sponsor_id, Fraction(0))
                                + Fraction(3)
                            )

            stakes = extract_incoming_stakes(self.tree, inputs)
            elig_aid = sweep_pending_replenishments(
                self.tree,
                stakes,
                round_num,
                self._sg08_replenishments,
                quorum=self.quorum,
                faults=self.faults,
            )
            round_acc: Dict[str, SG08RoundAccounting] = {}
            aid_allocs: Dict[str, Tuple[Fraction, Fraction]] = {}
            breached_ids = self._unresolved_breach_phys_ids()
            for n in self.tree.topology.order:
                if self.tree.topology.nodes[n].commons is not None and n not in self._sg08_physical_ids:
                    self._sg08_physical_ids[n] = f"phys:{n}"

            with sg07_effective_context(
                self.tree,
                self._sg07_records,
                self._sg07_cases,
                self._sg07_grants,
                cur_ts,
                faults=self.faults,
            ):
                with sg08_isolated_round_context(
                    self.tree,
                    round_num=round_num,
                    epoch=self.store.current_epoch(),
                    envelopes=self._sg08_envelopes,
                    physical_ids=self._sg08_physical_ids,
                    eligible_aid_by_commons=elig_aid,
                    accounting_out=round_acc,
                    aid_allocations_out=aid_allocs,
                    unresolved_breach_phys_ids=breached_ids,
                    faults=self.faults,
                ):
                    report = self.tree.run_round(round_num, inputs, transaction_id=transaction_id)

            for nid, acc in round_acc.items():
                self._sg08_accounting[f"r{round_num}:{nid}"] = acc
            for rid, (cred, ov) in aid_allocs.items():
                old_r = self._sg08_replenishments[rid]
                self._sg08_replenishments[rid] = replace(
                    old_r,
                    status="credited",
                    credited_amount=str(cred),
                    overflow_amount=str(ov),
                    executed_round=round_num,
                )

            grant_attributions = compute_emergency_grant_attributions(
                self.tree,
                inputs,
                report,
                round_num,
                cur_ts,
                records=self._sg07_records,
                cases=self._sg07_cases,
                grants=self._sg07_grants,
                faults=self.faults,
            )
            for gid, g in list(self._sg07_grants.items()):
                if not g.expired and g.interval_round <= round_num:
                    attr = grant_attributions.get(gid, Fraction(0))
                    was_used = (g.interval_round == round_num and g.status == "active" and attr > 0)
                    self._sg07_grants[gid] = replace(
                        g,
                        used_in_round=round_num if was_used else None,
                        expired=True,
                        status="used" if was_used else "expired_unused",
                        attributed_amount=str(attr if was_used else Fraction(0)),
                    )
                    if g.case_id in self._sg07_cases and self._sg07_cases[g.case_id].status == "emergency_active":
                        self._sg07_cases[g.case_id] = replace(
                            self._sg07_cases[g.case_id], status="hard_stop_withheld"
                        )

            queued_referrals = self.referrals.build_round_referrals(
                self.tree,
                self.authorized_roster,
                self.external_recipients,
                quorum=self.quorum,
                include_overflow=True,
            )

            if self.faults.reset_clock_on_referral_or_ack and queued_referrals:
                for ref in queued_referrals:
                    self._fault_shift_case_clock(ref.case_id)

            self._sg07_known_inventory = compute_governance_inventory(self.tree)
            self.store.commit_round(
                self.tree,
                referrals=queued_referrals,
                crash_hook=crash_hook,
                sg07_bundle=self._make_sg07_bundle(),
                sg08_bundle=self._make_sg08_bundle(),
            )
        except BaseException:
            committed_ours = self._handle_post_tx_exception(pre_anchor, sg08_snap)
            if not committed_ours:
                self.tree._state = prev_state
                for nid, asnap in auth_snaps.items():
                    _restore_authority(self.tree.topology.nodes[nid].authority, asnap)  # type: ignore[arg-type]
                for nid, gsnap in gov_snaps.items():
                    _restore_governance(self.tree.topology.nodes[nid].governance, gsnap)
                self._restore_sg07(sg07_snap)
            raise

        self.referrals.dispatch_pending(current_round=round_num)
        return report

    def update_roster(self, authorized_roster: Collection[str]) -> List[ReferralRecord]:
        self._reconcile_governance_inventory()
        self.authorized_roster = tuple(sorted(set(authorized_roster)))
        queued = self.referrals.build_round_referrals(
            self.tree,
            self.authorized_roster,
            self.external_recipients,
            quorum=self.quorum,
            include_overflow=False,
        )
        self.store.persist_side_state(
            self.tree,
            "roster_updated",
            {"authorized_roster": list(self.authorized_roster), "referrals_queued": [r.referral_id for r in queued]},
            referrals=queued,
            sg07_bundle=self._make_sg07_bundle(),
        )
        self.referrals.dispatch_pending(current_round=self.tree.state.round_num)
        return queued

    def update_external_recipients(self, external_recipients: Sequence[str]) -> List[ReferralRecord]:
        self._reconcile_governance_inventory()
        self.external_recipients = tuple(external_recipients)
        queued = self.referrals.build_round_referrals(
            self.tree,
            self.authorized_roster,
            self.external_recipients,
            quorum=self.quorum,
            include_overflow=False,
        )
        self.store.persist_side_state(
            self.tree,
            "external_recipients_updated",
            {"external_recipients": list(self.external_recipients), "referrals_queued": [r.referral_id for r in queued]},
            referrals=queued,
            sg07_bundle=self._make_sg07_bundle(),
        )
        self.referrals.dispatch_pending(current_round=self.tree.state.round_num)
        return queued

    def acknowledge_referral(
        self,
        referral_id: str,
        recipient_id: str,
        referral_digest: str,
        note: str = "acknowledged",
    ) -> AckRecord:
        self._reconcile_governance_inventory()
        ack = self.referrals.acknowledge_referral(
            self.tree, referral_id, recipient_id, referral_digest, note=note
        )
        if self.faults.reset_clock_on_referral_or_ack:
            ref = next(r for r in self.store.load_referrals() if r.referral_id == referral_id)
            self._fault_shift_case_clock(ref.case_id)
            self.store.persist_side_state(
                self.tree,
                "fault_clock_reset_on_ack",
                {"case_id": ref.case_id, "referral_id": referral_id},
                sg07_bundle=self._make_sg07_bundle(),
            )
        return ack

    def monitor_deadlines(self) -> Tuple[DeadlineStatus, ...]:
        self._sync_after_postcommit_if_needed()
        return self.referrals.monitor_deadlines(self.tree)

    def advance_clock(self, as_of_ts: int) -> List[str]:
        self._reconcile_governance_inventory()
        sg07_snap = self._snapshot_sg07()
        try:
            new_ts = self._advance_ts(as_of_ts)
            self._sg07_last_ts = new_ts
            changed = advance_sg07_clocks(
                self._sg07_cases,
                self._sg07_grants,
                as_of_ts=new_ts,
                external_recipients=self.external_recipients,
                faults=self.faults,
            )
            self.store.persist_side_state(
                self.tree,
                "sg07_clock_advanced",
                {"as_of_ts": new_ts, "cases_transitioned": changed},
                sg07_bundle=self._make_sg07_bundle(),
            )
            return changed
        except BaseException:
            self._restore_sg07(sg07_snap)
            raise

    def acknowledge_sg07_case(
        self,
        case_id: str,
        recipient_id: str,
        note: str = "acknowledged",
        as_of_ts: Optional[int] = None,
    ) -> SG07ReviewCase:
        self._reconcile_governance_inventory()
        if case_id not in self._sg07_cases:
            raise ValueError(f"unknown SG07 case_id: {case_id!r}")
        case = self._sg07_cases[case_id]
        if case.status == "closed":
            raise ValueError(f"SG07 case {case_id!r} is already closed")
        recip = recipient_id.strip()
        if recip != case.recipient_id:
            raise SG07Error(f"recipient {recip!r} is not the active designated recipient ({case.recipient_id!r})")
        if recip in set(case.barred_actors):
            raise SG07Error(f"recipient {recip!r} is barred from SG07 case {case_id!r}")

        sg07_snap = self._snapshot_sg07()
        try:
            cur_ts = self._advance_ts(as_of_ts)
            self._sg07_last_ts = cur_ts
            new_ack = tuple(sorted(set(case.acknowledged_by) | {recip}))
            dl = case.deadline_ts
            adl = case.alt_deadline_ts
            if self.faults.sg07_reset_clock_on_delivery_or_skip_elapsed:
                dl = cur_ts + 48
                adl = cur_ts + 72
            updated = replace(case, acknowledged_by=new_ack, deadline_ts=dl, alt_deadline_ts=adl, note=note.strip())
            self._sg07_cases[case_id] = updated
            self.store.persist_side_state(
                self.tree,
                "sg07_case_acknowledged",
                {"case_id": case_id, "recipient_id": recip, "note": note.strip()},
                sg07_bundle=self._make_sg07_bundle(),
            )
            return updated
        except BaseException:
            self._restore_sg07(sg07_snap)
            raise

    def authorize_emergency_preservation(
        self,
        case_id: str,
        votes: Sequence[PanelVote],
        interval_round: int,
        *,
        requested_cap: Optional[Fraction] = None,
        beneficiary: Optional[Tuple[str, str]] = None,
        appointments: Optional[Sequence[PanelAppointment]] = None,
        as_of_ts: Optional[int] = None,
    ) -> EmergencyPreservationGrant:
        self._reconcile_governance_inventory()
        if case_id not in self._sg07_cases:
            raise ValueError(f"unknown SG07 case_id: {case_id!r}")
        case = self._sg07_cases[case_id]
        case_pres_recs = [
            self._sg07_records[rid] for rid in case.record_ids
            if rid in self._sg07_records
            and self._sg07_records[rid].decision_kind == "recognition"
            and self._sg07_records[rid].need_class == NeedClass.PRESERVATION.value
        ]
        if not case_pres_recs:
            raise SG07Error(f"SG07 case {case_id!r} has no preservation recognition record")
        pres_rec = case_pres_recs[0]

        sg07_snap = self._snapshot_sg07()
        try:
            cur_ts = self._advance_ts(as_of_ts)
            self._sg07_last_ts = cur_ts

            res_claimant, eff_amt, auth_dec_ids, auth_scope = resolve_effective_preservation_target(
                self.tree,
                case.obligation_id,
                max(interval_round, self.tree.state.round_num or 0),
                beneficiary=beneficiary,
            )

            # Bar stakeholders of all lapsed authorities in the case + the resolved beneficiary
            lapsed_auth_ids = {case.authority_id} | {r.authority_id for r in case_pres_recs}
            live_sh: Set[str] = set()
            for aid in lapsed_auth_ids:
                live_sh |= set(self.tree._stakeholders(aid))
            live_sh.add(res_claimant[0])
            live_sh.add(res_claimant[1])

            grant = _authorize_emergency_preservation(
                case=case,
                record=pres_rec,
                emergency_roster=self.emergency_roster,
                emergency_cap_fraction=self.emergency_cap_fraction,
                votes=votes,
                interval_round=interval_round,
                as_of_ts=cur_ts,
                last_committed_round=self.store.last_committed_round(),
                live_stakeholders=live_sh,
                requested_cap=requested_cap,
                appointments=appointments,
                quorum=self.quorum,
                existing_grants=self._sg07_grants,
                effective_pre_lapse_amount=eff_amt,
                resolved_beneficiary=res_claimant,
                authorized_decision_ids=auth_dec_ids,
                authority_scope=auth_scope,
                all_case_records=case_pres_recs,
                faults=self.faults,
            )
            self._sg07_grants[grant.grant_id] = grant
            self._sg07_cases[case_id] = replace(case, status="emergency_active", emergency_grant_used=True, provisional_ended=True)
            self.store.persist_side_state(
                self.tree,
                "emergency_preservation",
                {
                    "grant_id": grant.grant_id,
                    "case_id": case_id,
                    "beneficiary": list(grant.claimant),
                    "obligation_id": grant.obligation_id,
                    "authorized_decision_ids": list(grant.authorized_decision_ids),
                    "authority_scope": list(grant.authority_scope),
                    "cap_amount": grant.cap_amount,
                    "interval_round": interval_round,
                    "authorized_voters": list(grant.authorized_voters),
                    "original_yes_voters": list(grant.original_yes_voters),
                    "original_no_voters": list(grant.original_no_voters),
                    "recused_voters": list(grant.ballot_history[0].recused_voters) if grant.ballot_history else [],
                },
                sg07_bundle=self._make_sg07_bundle(),
            )
            return grant
        except BaseException:
            self._restore_sg07(sg07_snap)
            raise

    def revalidate_emergency_preservation(
        self,
        grant_id: str,
        votes: Sequence[PanelVote],
        *,
        requested_cap: Optional[Fraction] = None,
        appointments: Optional[Sequence[PanelAppointment]] = None,
        as_of_ts: Optional[int] = None,
    ) -> EmergencyPreservationGrant:
        self._reconcile_governance_inventory()
        if grant_id not in self._sg07_grants:
            raise ValueError(f"unknown emergency grant_id: {grant_id!r}")
        grant = self._sg07_grants[grant_id]
        if grant.case_id not in self._sg07_cases:
            raise ValueError(f"unknown SG07 case_id: {grant.case_id!r}")
        case = self._sg07_cases[grant.case_id]
        case_pres_recs = [
            self._sg07_records[rid] for rid in case.record_ids
            if rid in self._sg07_records
            and self._sg07_records[rid].decision_kind == "recognition"
            and self._sg07_records[rid].need_class == NeedClass.PRESERVATION.value
        ]
        sg07_snap = self._snapshot_sg07()
        try:
            cur_ts = self._advance_ts(as_of_ts)
            self._sg07_last_ts = cur_ts
            _cl, eff_amt, auth_dec_ids, auth_scope = resolve_effective_preservation_target(
                self.tree,
                grant.obligation_id,
                max(grant.interval_round, self.tree.state.round_num or 0),
                beneficiary=grant.claimant,
            )
            lapsed_auth_ids = {case.authority_id} | set(auth_scope) | {r.authority_id for r in case_pres_recs}
            live_sh: Set[str] = set()
            for aid in lapsed_auth_ids:
                if aid in self.tree.topology.nodes:
                    live_sh |= set(self.tree._stakeholders(aid))
            live_sh.add(grant.claimant[0])
            live_sh.add(grant.claimant[1])

            updated = _revalidate_emergency_preservation(
                case=case,
                grant=grant,
                emergency_roster=self.emergency_roster,
                emergency_cap_fraction=self.emergency_cap_fraction,
                votes=votes,
                as_of_ts=cur_ts,
                last_committed_round=self.store.last_committed_round(),
                live_stakeholders=live_sh,
                effective_pre_lapse_amount=eff_amt,
                authorized_decision_ids=auth_dec_ids,
                authority_scope=auth_scope,
                all_case_records=case_pres_recs,
                requested_cap=requested_cap,
                appointments=appointments,
                quorum=self.quorum,
                faults=self.faults,
            )
            self._sg07_grants[grant_id] = updated
            self._sg07_cases[case.case_id] = replace(
                case, status="emergency_active", emergency_grant_used=True, provisional_ended=True
            )
            self.store.persist_side_state(
                self.tree,
                "emergency_preservation_revalidated",
                {
                    "grant_id": updated.grant_id,
                    "case_id": case.case_id,
                    "beneficiary": list(updated.claimant),
                    "old_authority_scope": list(grant.authority_scope),
                    "new_authority_scope": list(updated.authority_scope),
                    "authorized_decision_ids": list(updated.authorized_decision_ids),
                    "cap_amount": updated.cap_amount,
                    "interval_round": updated.interval_round,
                    "authorized_voters": list(updated.authorized_voters),
                    "revalidation_seq": len(updated.ballot_history),
                    "revalidation_yes_voters": list(updated.ballot_history[-1].yes_voters) if updated.ballot_history else list(updated.authorized_voters),
                    "revalidation_no_voters": list(updated.ballot_history[-1].no_voters) if updated.ballot_history else list(updated.eligible_no_voters),
                    "revalidation_recused_voters": list(updated.ballot_history[-1].recused_voters) if updated.ballot_history else [],
                    "original_yes_voters": list(updated.original_yes_voters),
                    "original_no_voters": list(updated.original_no_voters),
                },
                sg07_bundle=self._make_sg07_bundle(),
            )
            return updated
        except BaseException:
            self._restore_sg07(sg07_snap)
            raise

    def independence_status(self) -> Dict[str, Any]:
        self._sync_after_postcommit_if_needed()
        return {
            "schema_version": SG07_SCHEMA_VERSION,
            "last_ts": self._sg07_last_ts,
            "records": dict(self._sg07_records),
            "cases": dict(self._sg07_cases),
            "open_cases": {k: v for k, v in self._sg07_cases.items() if v.status != "closed"},
            "grants": dict(self._sg07_grants),
            "attestations": dict(self._sg07_attestations),
        }

    def record_source_attestation(
        self,
        principal_id: str,
        purpose: str,
        jurisdiction: str,
        evidence_digest: str,
        payload_digest: str,
        attested_round: int,
        *,
        loss_id: Optional[str] = None,
        expires_at_ts: Optional[int] = None,
        delegated_by: Optional[str] = None,
        threat_key: Optional[str] = None,
        as_of_ts: Optional[int] = None,
    ) -> SourceAttestation:
        self._reconcile_governance_inventory()
        principal = (principal_id or "").strip()
        if not principal:
            raise ValueError("principal_id must be non-empty")
        if jurisdiction not in self.tree.topology.nodes:
            raise ValueError(f"unknown jurisdiction: {jurisdiction!r}")
        ev_dig = (evidence_digest or "").strip()
        att_id = canonical_digest_g({
            "principal_id": principal,
            "purpose": purpose,
            "loss_id": loss_id,
            "jurisdiction": jurisdiction,
            "evidence_digest": ev_dig,
            "payload_digest": payload_digest,
            "attested_round": attested_round,
            "expires_at_ts": expires_at_ts,
            "delegated_by": delegated_by,
        })
        if att_id in self._sg07_attestations:
            return self._sg07_attestations[att_id]

        sg07_snap = self._snapshot_sg07()
        try:
            cur_ts = self._advance_ts(as_of_ts)
            self._sg07_last_ts = cur_ts
            att = SourceAttestation(
                attestation_id=att_id,
                principal_id=principal,
                purpose=purpose,
                loss_id=loss_id,
                jurisdiction=jurisdiction,
                evidence_digest=ev_dig,
                payload_digest=payload_digest,
                attested_round=attested_round,
                recorded_at_ts=cur_ts,
                expires_at_ts=expires_at_ts,
                delegated_by=delegated_by,
                threat_key=threat_key,
            )
            self._sg07_attestations[att_id] = att
            self.store.persist_side_state(
                self.tree,
                "sg07_source_attested",
                {
                    "attestation_id": att_id,
                    "principal_id": principal,
                    "purpose": purpose,
                    "loss_id": loss_id,
                    "jurisdiction": jurisdiction,
                    "threat_key": threat_key,
                },
                sg07_bundle=self._make_sg07_bundle(),
            )
            return att
        except BaseException:
            self._restore_sg07(sg07_snap)
            raise

    def register_loss(self, *args: Any, **kwargs: Any) -> LossRecord:
        self._reconcile_governance_inventory()
        bound = inspect.signature(self.tree.register_loss).bind(*args, **kwargs)
        bound.apply_defaults()
        a = bound.arguments
        digs = tuple(dict.fromkeys(str(d).strip() for d in a["evidence_digests"] if str(d).strip()))
        ev_key = ",".join(sorted(digs))
        payload_dig = compute_source_payload_digest(
            "register_loss",
            loss_id=a["loss_id"].strip(),
            jurisdiction=a["jurisdiction"],
            evidence_digests=digs,
            ceiling=Fraction(a["ceiling"]),
            units=a["units"],
            finding=a["finding"],
            first_round=a["first_round"],
            last_round=a["last_round"],
        )
        validate_source_attestation(
            list(self._sg07_attestations.values()),
            principal_id=a["attested_by"],
            purpose="register_loss",
            jurisdiction=a["jurisdiction"],
            evidence_digest=ev_key,
            payload_digest=payload_dig,
            loss_id=a["loss_id"].strip(),
            as_of_ts=self._sg07_last_ts,
            faults=self.faults,
        )
        check_reciprocal_source_and_panel_conflicts(
            self.tree,
            purpose="register_loss",
            source_id=a["attested_by"],
            loss_id=a["loss_id"].strip(),
            evidence_digest=digs[0] if digs else None,
            panel_seats=_panel_seats(a["votes"]),
            jurisdiction=a["jurisdiction"],
            faults=self.faults,
        )
        rec = self.tree.register_loss(*args, **kwargs)
        self.store.persist_side_state(
            self.tree, "loss_registered", {"loss_id": rec.loss_id, "digest": rec.digest},
            sg07_bundle=self._make_sg07_bundle(),
        )
        return rec

    def attach_loss_evidence(self, *args: Any, **kwargs: Any) -> LossRecord:
        self._reconcile_governance_inventory()
        bound = inspect.signature(self.tree.attach_loss_evidence).bind(*args, **kwargs)
        bound.apply_defaults()
        a = bound.arguments
        lid = a["loss_id"]
        if lid not in self.tree.losses:
            raise ValueError(f"unknown loss_id {lid!r}")
        loss_rec = self.tree.losses[lid]
        ev_dig = str(a["evidence_digest"]).strip()
        payload_dig = compute_source_payload_digest(
            "attach_loss_evidence",
            loss_id=lid,
            jurisdiction=loss_rec.jurisdiction,
            evidence_digests=(ev_dig,),
        )
        validate_source_attestation(
            list(self._sg07_attestations.values()),
            principal_id=a["attested_by"],
            purpose="attach_loss_evidence",
            jurisdiction=loss_rec.jurisdiction,
            evidence_digest=ev_dig,
            payload_digest=payload_dig,
            loss_id=lid,
            as_of_ts=self._sg07_last_ts,
            faults=self.faults,
        )
        check_reciprocal_source_and_panel_conflicts(
            self.tree,
            purpose="attach_loss_evidence",
            source_id=a["attested_by"],
            loss_id=lid,
            evidence_digest=ev_dig,
            panel_seats=_panel_seats(a["votes"]),
            jurisdiction=loss_rec.jurisdiction,
            faults=self.faults,
        )
        rec = self.tree.attach_loss_evidence(*args, **kwargs)
        self.store.persist_side_state(
            self.tree, "loss_evidence_attached", {"loss_id": rec.loss_id, "digest": rec.digest},
            sg07_bundle=self._make_sg07_bundle(),
        )
        return rec

    def amend_loss_ceiling(self, *args: Any, **kwargs: Any) -> LossRecord:
        self._reconcile_governance_inventory()
        rec = self.tree.amend_loss_ceiling(*args, **kwargs)
        self.store.persist_side_state(
            self.tree, "loss_amended", {"loss_id": rec.loss_id, "digest": rec.digest},
            sg07_bundle=self._make_sg07_bundle(),
        )
        return rec

    def approve_effect(self, *args: Any, **kwargs: Any) -> EffectApproval:
        self._reconcile_governance_inventory()
        bound = inspect.signature(self.tree.approve_effect).bind(*args, **kwargs)
        bound.apply_defaults()
        a = bound.arguments
        most_norm = {k: Fraction(v) for k, v in a["most"].items()}
        payload_dig = compute_source_payload_digest(
            "approve_effect",
            loss_id=a["loss_id"],
            jurisdiction=a["jurisdiction"],
            finding=a["finding"],
            first_round=a["first_round"],
            last_round=a["last_round"],
            most=most_norm,
        )
        validate_source_attestation(
            list(self._sg07_attestations.values()),
            principal_id=a["attested_by"],
            purpose="approve_effect",
            jurisdiction=a["jurisdiction"],
            evidence_digest="",
            payload_digest=payload_dig,
            loss_id=a["loss_id"],
            as_of_ts=self._sg07_last_ts,
            faults=self.faults,
        )
        check_reciprocal_source_and_panel_conflicts(
            self.tree,
            purpose="approve_effect",
            source_id=a["attested_by"],
            loss_id=a["loss_id"],
            evidence_digest=None,
            panel_seats=_panel_seats(a["votes"]),
            jurisdiction=a["jurisdiction"],
            faults=self.faults,
        )
        app = self.tree.approve_effect(*args, **kwargs)
        self.store.persist_side_state(
            self.tree, "effect_approved", {"approval_id": app.approval_id, "digest": app.digest},
            sg07_bundle=self._make_sg07_bundle(),
        )
        return app

    def _check_persisted_review_bars(self, case_id: str, votes: Sequence[PanelVote], route: str) -> None:
        if self.faults.drop_review_bar_on_handoff:
            return
        if self.faults.enforce_bar_on_single_route_only and route == "panel_order":
            return
        bars = self.store.load_review_bars().get(case_id, ())
        if not bars:
            return
        barred_set = set(bars)
        violators = sorted(barred_set & set(_panel_seats(votes)))
        if violators:
            raise ValueError(
                f"SG06 monotone review bar: actors {violators} are permanently barred from {route} on case {case_id!r}"
            )

    def issue_panel_order(self, *args: Any, **kwargs: Any) -> PanelOrder:
        self._reconcile_governance_inventory()
        bound = inspect.signature(self.tree.issue_panel_order).bind(*args, **kwargs)
        bound.apply_defaults()
        case_id = bound.arguments.get("case_id")
        votes = bound.arguments.get("votes", ())
        exc = bound.arguments.get("exception")
        if isinstance(case_id, str) and votes:
            self._check_persisted_review_bars(case_id, votes, route="panel_order")
        if exc is not None:
            case_obj = self.tree._find_case(case_id, open_only=False) if isinstance(case_id, str) else None
            node_id = case_obj.node_id if case_obj is not None else ""
            ev_dig = (exc.evidence_digest or "").strip()
            inferred = self.tree._loss_for_digest(ev_dig) if ev_dig else None
            resolved_lid = exc.loss_id if exc.loss_id is not None else (inferred.loss_id if inferred is not None else None)
            payload_dig = compute_source_payload_digest(
                "panel_order_exception",
                loss_id=resolved_lid,
                jurisdiction=node_id,
                evidence_digests=(ev_dig,),
                ceiling=Fraction(exc.loss_prevented),
                finding=exc.finding,
                first_round=bound.arguments.get("first_round"),
                last_round=bound.arguments.get("last_round"),
                case_id=case_id,
            )
            validate_source_attestation(
                list(self._sg07_attestations.values()),
                principal_id=exc.attested_by,
                purpose="panel_order_exception",
                jurisdiction=node_id,
                evidence_digest=ev_dig,
                payload_digest=payload_dig,
                loss_id=resolved_lid,
                as_of_ts=self._sg07_last_ts,
                faults=self.faults,
            )
            check_reciprocal_source_and_panel_conflicts(
                self.tree,
                purpose="panel_order_exception",
                source_id=exc.attested_by,
                loss_id=resolved_lid,
                evidence_digest=ev_dig,
                panel_seats=_panel_seats((*votes, *exc.review_votes)),
                jurisdiction=node_id,
                faults=self.faults,
            )
        order = self.tree.issue_panel_order(*args, **kwargs)
        self.store.persist_side_state(
            self.tree, "panel_order_issued", {"order_id": order.order_id, "digest": order.digest},
            sg07_bundle=self._make_sg07_bundle(),
        )
        return order

    def withdraw_order(self, *args: Any, **kwargs: Any) -> Withdrawal:
        self._reconcile_governance_inventory()
        wd = self.tree.withdraw_order(*args, **kwargs)
        self.store.persist_side_state(
            self.tree, "order_withdrawn", {"digest": wd.digest},
            sg07_bundle=self._make_sg07_bundle(),
        )
        return wd

    def complete_review(
        self,
        case_id: str,
        outcome: str,
        votes: Sequence[PanelVote],
        authorized: Collection[str],
    ) -> CompletedReview:
        self._reconcile_governance_inventory()
        if self.faults.allow_local_fallback_on_timeout:
            case = self.tree._find_case(case_id, open_only=False)
            if case is not None:
                since = self.tree._waiting_since(case)
                current = self.tree.state.round_num or 0
                refs = [r for r in self.store.load_referrals() if r.case_id == case_id]
                unacked = any(r.status is not ReferralStatus.ACKNOWLEDGED for r in refs)
                if since is not None and current > case.due_after(since) and unacked:
                    voters = tuple(sorted({v.member_id for v in votes if v.approve and v.member_id in authorized}))
                    if len(voters) >= 2:
                        digest = canonical_digest({
                            "review": [case_id, outcome.strip(), current],
                            "votes": vote_terms(votes),
                            "authorized": sorted(authorized),
                            "counted": list(voters),
                        })
                        done = self.tree._complete(case, outcome.strip(), voters, digest)
                        self.store.persist_side_state(
                            self.tree,
                            "review_completed_fallback",
                            {"case_id": case_id, "voters": list(voters), "digest": done.digest},
                            sg07_bundle=self._make_sg07_bundle(),
                        )
                        return done

        self._check_persisted_review_bars(case_id, votes, route="complete_review")
        done = self.tree.complete_review(case_id, outcome, votes, authorized)
        self.store.persist_side_state(
            self.tree,
            "review_completed",
            {"case_id": case_id, "voters": list(done.voters), "digest": done.digest},
            sg07_bundle=self._make_sg07_bundle(),
        )
        return done

    def _check_new_authority_preservation(self, node_id: str, auth: Any) -> None:
        from stage_g.topology import _authority_effective_preservation

        topo = self.tree.topology
        next_round = (self.tree.state.round_num or 0) + 1
        dst_sub = set(topo.subtree[node_id])
        dst_pres = _authority_effective_preservation(auth, next_round)

        existing_pres: dict[tuple[Any, str], tuple[tuple[str, str], Fraction, Fraction]] = {}
        for anc_cid in [node_id] + list(topo.ancestors[node_id]):
            anc_node = topo.nodes[anc_cid]
            if anc_node.authority is None or anc_node.authority is auth:
                continue
            for slot_key, dec in _authority_effective_preservation(anc_node.authority, next_round).items():
                if isinstance(dec.claimant, tuple) and dec.claimant[0] in dst_sub:
                    flr = getattr(dec, "floor", Fraction(0))
                    prev = existing_pres.get(slot_key)
                    if prev is None:
                        existing_pres[slot_key] = (dec.claimant, dec.amount, flr)
                    else:
                        existing_pres[slot_key] = (dec.claimant, max(prev[1], dec.amount), max(prev[2], flr))

        covered_by_slots: dict[tuple[str, str], Fraction] = {}
        for _sk, (cl, amt, _flr) in existing_pres.items():
            covered_by_slots[cl] = covered_by_slots.get(cl, Fraction(0)) + amt

        unlogged_pres: dict[tuple[str, str], Fraction] = {}
        if self.tree.state.report is not None:
            for snid in dst_sub:
                nrep = self.tree.state.report.nodes.get(snid)
                if nrep is None:
                    continue
                for eid, award in nrep.awards.items():
                    full_need = max(award.recognized, award.preservation)
                    cl = (snid, eid)
                    if full_need > covered_by_slots.get(cl, Fraction(0)):
                        unlogged_pres[cl] = max(unlogged_pres.get(cl, Fraction(0)), full_need)

        for slot_key, (claimant, req_amt, req_floor) in existing_pres.items():
            got = dst_pres.get(slot_key)
            got_floor = getattr(got, "floor", Fraction(0)) if got is not None else Fraction(0)
            if got is None or got.claimant != claimant or got.amount < req_amt or got_floor < req_floor:
                raise ValueError(
                    f"creating recognition log on {node_id!r} would reduce or drop preservation "
                    f"({req_amt}, floor {req_floor}) for {claimant!r} ({slot_key[1]!r}) in force for round {next_round}"
                )

        for claimant, req_amt in unlogged_pres.items():
            dst_total = sum(
                (dec.amount for dec in dst_pres.values() if dec.claimant == claimant),
                Fraction(0),
            )
            if dst_total < req_amt:
                raise ValueError(
                    f"creating recognition log on {node_id!r} would reduce or drop counted preservation "
                    f"({req_amt}) for {claimant!r} in force for round {next_round}"
                )

    def _record_recognition_provenance(
        self,
        node_id: str,
        dec: RecognitionDecision,
        votes: Sequence[PanelVote],
        evidence_obj: Any,
        appointments: Optional[Sequence[PanelAppointment]],
        supersedes_id: Optional[str] = None,
    ) -> SG07PanelRecord:
        all_seats, yes_v, no_v, rec_v = resolve_seated_participation(
            votes, appointments=appointments, faults=self.faults
        )
        if not self.faults.sg07_track_approving_voters_only and appointments is None:
            all_seats = tuple(sorted(set(all_seats) | set(dec.reviewers)))
        lineage = f"{dec.need_class.value}:{dec.obligation_id}"
        rec = SG07PanelRecord(
            record_id=f"sg07:recognition:{node_id}:{dec.decision_id}",
            decision_kind="recognition",
            decision_id=dec.decision_id,
            authority_id=node_id,
            claimant_or_target=dec.claimant,
            need_class=dec.need_class.value,
            obligation_id=dec.obligation_id,
            all_seats=all_seats,
            approving_voters=yes_v if yes_v else tuple(dec.reviewers),
            dissenting_voters=no_v,
            recused_voters=rec_v,
            attested_by=(getattr(evidence_obj, "attested_by", "") or "").strip(),
            evidence_digest=dec.evidence_digest,
            decision_round=dec.round_num,
            effective_from_round=dec.round_num,
            valid_through=dec.valid_through,
            pre_lapse_amount=str(dec.amount),
            pre_lapse_floor=str(dec.floor),
            pre_lapse_viability=None,
            criterion_id=dec.criterion_id,
            pre_lapse_struck_from=None,
            lineage_key=lineage,
            supersedes_record_id=supersedes_id,
        )
        self._sg07_records[rec.record_id] = rec
        if dec.status is RecognitionStatus.RECOGNIZED:
            self._maybe_close_sg07_cases_for_lineage("recognition", lineage, rec, dec.round_num)
        return rec

    def _check_criterion_not_disputed(self, node_id: str, criterion_id: Optional[str]) -> None:
        if not criterion_id:
            return
        case_id = f"sg07_case:criterion_ruling:criterion:{criterion_id}"
        c = self._sg07_cases.get(case_id)
        if c is not None and c.status != "closed" and c.authority_id == node_id:
            raise SG07Error(
                f"criterion {criterion_id!r} on {node_id!r} has an unresolved lapsed ruling ({case_id!r}); "
                "obtain a fresh independent ruling before relying on it"
            )

    def ensure_authority(
        self,
        node_id: str,
        quorum: Optional[int] = None,
        initial_reviews: Sequence[Any] = (),
        *,
        appointments_by_index: Optional[Mapping[int, Sequence[PanelAppointment]]] = None,
        as_of_ts: Optional[int] = None,
    ) -> Any:
        self._reconcile_governance_inventory()
        if node_id not in self.tree.topology.nodes:
            raise ValueError(f"unknown holon node_id: {node_id!r}")
        holon = self.tree.topology.nodes[node_id]
        if holon.commons is None:
            raise ValueError(f"holon {node_id!r} has no commons and cannot hold a recognition log")
        if holon.authority is not None:
            if initial_reviews:
                raise ValueError(
                    f"holon {node_id!r} already has a recognition log; use review_recognition()"
                )
            return holon.authority

        sg07_snap = self._snapshot_sg07()
        q = self.quorum if quorum is None else quorum
        auth = SharedAuthority(node_id, quorum=q)
        review_sig = inspect.signature(auth.review)
        created_items: List[Tuple[RecognitionDecision, Sequence[PanelVote], Any, Optional[Sequence[PanelAppointment]]]] = []
        for idx, spec in enumerate(initial_reviews):
            if isinstance(spec, Mapping):
                b = review_sig.bind(**spec)
            else:
                b = review_sig.bind(*spec)
            b.apply_defaults()
            dec = auth.review(*b.args, **b.kwargs)
            appts = None if appointments_by_index is None else appointments_by_index.get(idx)
            created_items.append((dec, b.arguments["votes"], b.arguments["evidence"], appts))

        self._check_new_authority_preservation(node_id, auth)
        object.__setattr__(holon, "authority", auth)
        try:
            self._sg07_last_ts = self._advance_ts(as_of_ts)
            for dec, votes, ev, appts in created_items:
                self._record_recognition_provenance(node_id, dec, votes, ev, appts)
            self._sg07_known_inventory = compute_governance_inventory(self.tree)
            self.store.persist_side_state(
                self.tree,
                "authority_created",
                {"node_id": node_id, "quorum": q, "initial_review_count": len(auth.log)},
                sg07_bundle=self._make_sg07_bundle(),
            )
        except BaseException:
            object.__setattr__(holon, "authority", None)
            self._restore_sg07(sg07_snap)
            raise
        return auth

    def review_recognition(
        self,
        node_id: str,
        *args: Any,
        appointments: Optional[Sequence[PanelAppointment]] = None,
        as_of_ts: Optional[int] = None,
        **kwargs: Any,
    ) -> RecognitionDecision:
        self._reconcile_governance_inventory()
        if node_id not in self.tree.topology.nodes:
            raise ValueError(f"unknown holon node_id: {node_id!r}")
        holon = self.tree.topology.nodes[node_id]
        if holon.commons is None:
            raise ValueError(f"holon {node_id!r} has no commons and cannot hold a recognition log")

        bound = inspect.signature(SharedAuthority.review).bind(None, *args, **kwargs)
        bound.apply_defaults()
        crit_id = bound.arguments.get("criterion_id")
        if bound.arguments.get("need_class") is NeedClass.DISCRETIONARY:
            self._check_criterion_not_disputed(node_id, crit_id)

        sg07_snap = self._snapshot_sg07()
        if holon.authority is not None:
            auth_snap = _snapshot_authority(holon.authority)
            try:
                self._sg07_last_ts = self._advance_ts(as_of_ts)
                dec = holon.authority.review(*args, **kwargs)
                self._record_recognition_provenance(
                    node_id, dec, bound.arguments["votes"], bound.arguments["evidence"], appointments
                )
                self._sg07_known_inventory = compute_governance_inventory(self.tree)
                self.store.persist_side_state(
                    self.tree,
                    "recognition_reviewed",
                    {"node_id": node_id, "decision_id": dec.decision_id, "obligation_id": dec.obligation_id},
                    sg07_bundle=self._make_sg07_bundle(),
                )
                return dec
            except BaseException:
                _restore_authority(holon.authority, auth_snap)
                self._restore_sg07(sg07_snap)
                raise

        auth = SharedAuthority(node_id, quorum=self.quorum)
        dec = auth.review(*args, **kwargs)
        self._check_new_authority_preservation(node_id, auth)
        object.__setattr__(holon, "authority", auth)
        try:
            self._sg07_last_ts = self._advance_ts(as_of_ts)
            self._record_recognition_provenance(
                node_id, dec, bound.arguments["votes"], bound.arguments["evidence"], appointments
            )
            self._sg07_known_inventory = compute_governance_inventory(self.tree)
            self.store.persist_side_state(
                self.tree,
                "recognition_reviewed",
                {
                    "node_id": node_id,
                    "decision_id": dec.decision_id,
                    "obligation_id": dec.obligation_id,
                    "authority_created": True,
                },
                sg07_bundle=self._make_sg07_bundle(),
            )
            return dec
        except BaseException:
            object.__setattr__(holon, "authority", None)
            self._restore_sg07(sg07_snap)
            raise

    def appeal_recognition(
        self,
        node_id: str,
        *args: Any,
        appointments: Optional[Sequence[PanelAppointment]] = None,
        as_of_ts: Optional[int] = None,
        **kwargs: Any,
    ) -> RecognitionDecision:
        self._reconcile_governance_inventory()
        if node_id not in self.tree.topology.nodes:
            raise ValueError(f"unknown holon node_id: {node_id!r}")
        holon = self.tree.topology.nodes[node_id]
        if holon.authority is None:
            raise ValueError(f"holon {node_id!r} has no recognition log to appeal")

        bound = inspect.signature(SharedAuthority.appeal).bind(None, *args, **kwargs)
        bound.apply_defaults()
        if bound.arguments.get("need_class") is NeedClass.DISCRETIONARY:
            self._check_criterion_not_disputed(node_id, bound.arguments.get("criterion_id"))

        sg07_snap = self._snapshot_sg07()
        auth_snap = _snapshot_authority(holon.authority)
        try:
            self._sg07_last_ts = self._advance_ts(as_of_ts)
            dec = holon.authority.appeal(*args, **kwargs)
            sup_id = f"sg07:recognition:{node_id}:{dec.appeal_of}" if dec.appeal_of else None
            self._record_recognition_provenance(
                node_id, dec, bound.arguments["votes"], bound.arguments["evidence"], appointments, supersedes_id=sup_id
            )
            self._sg07_known_inventory = compute_governance_inventory(self.tree)
            self.store.persist_side_state(
                self.tree,
                "recognition_appealed",
                {"node_id": node_id, "decision_id": dec.decision_id, "appeal_of": dec.appeal_of},
                sg07_bundle=self._make_sg07_bundle(),
            )
            return dec
        except BaseException:
            _restore_authority(holon.authority, auth_snap)
            self._restore_sg07(sg07_snap)
            raise

    def reassess_recognition(
        self,
        node_id: str,
        *args: Any,
        appointments: Optional[Sequence[PanelAppointment]] = None,
        as_of_ts: Optional[int] = None,
        **kwargs: Any,
    ) -> RecognitionDecision:
        self._reconcile_governance_inventory()
        if node_id not in self.tree.topology.nodes:
            raise ValueError(f"unknown holon node_id: {node_id!r}")
        holon = self.tree.topology.nodes[node_id]
        if holon.authority is None:
            raise ValueError(f"holon {node_id!r} has no recognition log to reassess")

        bound = inspect.signature(SharedAuthority.reassess).bind(None, *args, **kwargs)
        bound.apply_defaults()
        sg07_snap = self._snapshot_sg07()
        auth_snap = _snapshot_authority(holon.authority)
        try:
            self._sg07_last_ts = self._advance_ts(as_of_ts)
            dec = holon.authority.reassess(*args, **kwargs)
            sup_id = f"sg07:recognition:{node_id}:{dec.appeal_of}" if dec.appeal_of else None
            self._record_recognition_provenance(
                node_id, dec, bound.arguments["votes"], bound.arguments["evidence"], appointments, supersedes_id=sup_id
            )
            self._sg07_known_inventory = compute_governance_inventory(self.tree)
            self.store.persist_side_state(
                self.tree,
                "recognition_reassessed",
                {"node_id": node_id, "decision_id": dec.decision_id, "obligation_id": dec.obligation_id},
                sg07_bundle=self._make_sg07_bundle(),
            )
            return dec
        except BaseException:
            _restore_authority(holon.authority, auth_snap)
            self._restore_sg07(sg07_snap)
            raise

    def adopt_criterion(
        self,
        node_id: str,
        criterion_id: str,
        text: str,
        round_num: int,
        *,
        as_of_ts: Optional[int] = None,
    ) -> Criterion:
        self._reconcile_governance_inventory()
        if node_id not in self.tree.topology.nodes:
            raise ValueError(f"unknown holon node_id: {node_id!r}")
        holon = self.tree.topology.nodes[node_id]
        if holon.authority is None:
            raise ValueError(f"holon {node_id!r} has no recognition log; create it first via ensure_authority()")
        sg07_snap = self._snapshot_sg07()
        auth_snap = _snapshot_authority(holon.authority)
        try:
            self._sg07_last_ts = self._advance_ts(as_of_ts)
            crit = holon.authority.adopt_criterion(criterion_id, text, round_num)
            self._sg07_known_inventory = compute_governance_inventory(self.tree)
            self.store.persist_side_state(
                self.tree,
                "criterion_adopted",
                {"node_id": node_id, "criterion_id": criterion_id, "round_num": round_num},
                sg07_bundle=self._make_sg07_bundle(),
            )
            return crit
        except BaseException:
            _restore_authority(holon.authority, auth_snap)
            self._restore_sg07(sg07_snap)
            raise

    def challenge_criterion(
        self,
        node_id: str,
        criterion_id: str,
        challenger: str,
        reason: str,
        reviewers: Sequence[Any],
        votes: Sequence[PanelVote],
        round_num: int,
        *,
        appointments: Optional[Sequence[PanelAppointment]] = None,
        as_of_ts: Optional[int] = None,
    ) -> CriterionRuling:
        self._reconcile_governance_inventory()
        if node_id not in self.tree.topology.nodes:
            raise ValueError(f"unknown holon node_id: {node_id!r}")
        holon = self.tree.topology.nodes[node_id]
        if holon.authority is None:
            raise ValueError(f"holon {node_id!r} has no recognition log")

        sg07_snap = self._snapshot_sg07()
        auth_snap = _snapshot_authority(holon.authority)
        try:
            self._sg07_last_ts = self._advance_ts(as_of_ts)
            auth = holon.authority
            lineage = f"criterion:{criterion_id}"
            case_id = f"sg07_case:criterion_ruling:{lineage}"
            open_case = self._sg07_cases.get(case_id)
            if open_case is not None and open_case.status != "closed" and criterion_id in auth.criteria and not auth.criteria[criterion_id].in_force(round_num):
                all_seats, yes_v, no_v, rec_v = resolve_seated_participation(
                    votes, appointments=appointments, faults=self.faults
                )
                overlap = set(all_seats) & set(open_case.barred_actors)
                if overlap and not self.faults.sg07_clear_lapse_on_conflicted_replacement:
                    raise SG07Error(f"barred actor(s) {sorted(overlap)} cannot re-rule on {case_id!r}")
                merits = evaluate_sg07_merits_panel(
                    votes, [r.verifier_id for r in reviewers], barred=open_case.barred_actors,
                    appointments=appointments, quorum=auth.quorum, faults=self.faults,
                )
                ruling = CriterionRuling(
                    f"{node_id}:crit{len(auth.rulings) + 1}",
                    criterion_id,
                    challenger,
                    merits.approved,
                    reason.strip(),
                    round_num,
                    merits.yes_voters,
                    canonical_digest(["sg07_reruling", criterion_id, challenger, round_num, list(all_seats)]),
                )
                auth.rulings.append(ruling)
                if not ruling.upheld and merits.approved is False and not merits.unresolved:
                    auth.criteria[criterion_id] = replace(auth.criteria[criterion_id], struck_from=None)
            else:
                ruling = auth.challenge_criterion(criterion_id, challenger, reason, reviewers, votes, round_num)
                all_seats, yes_v, no_v, rec_v = resolve_seated_participation(
                    votes, appointments=appointments, faults=self.faults
                )
                if not self.faults.sg07_track_approving_voters_only and appointments is None:
                    all_seats = tuple(sorted(set(all_seats) | set(ruling.reviewers)))

            rec = SG07PanelRecord(
                record_id=f"sg07:criterion_ruling:{node_id}:{ruling.ruling_id}",
                decision_kind="criterion_ruling",
                decision_id=ruling.ruling_id,
                authority_id=node_id,
                claimant_or_target=(challenger,),
                need_class=None,
                obligation_id=criterion_id,
                all_seats=all_seats,
                approving_voters=yes_v if yes_v else tuple(ruling.reviewers),
                dissenting_voters=no_v,
                recused_voters=rec_v,
                attested_by="",
                evidence_digest=ruling.basis_digest,
                decision_round=round_num,
                effective_from_round=round_num,
                valid_through=None,
                pre_lapse_amount=None,
                pre_lapse_floor=None,
                pre_lapse_viability=None,
                criterion_id=criterion_id,
                pre_lapse_struck_from=auth.criteria[criterion_id].struck_from if criterion_id in auth.criteria else None,
                lineage_key=lineage,
            )
            self._sg07_records[rec.record_id] = rec
            self._maybe_close_sg07_cases_for_lineage("criterion_ruling", lineage, rec, round_num)
            self._sg07_known_inventory = compute_governance_inventory(self.tree)
            self.store.persist_side_state(
                self.tree,
                "criterion_challenged",
                {"node_id": node_id, "ruling_id": ruling.ruling_id, "criterion_id": criterion_id, "upheld": ruling.upheld},
                sg07_bundle=self._make_sg07_bundle(),
            )
            return ruling
        except BaseException:
            _restore_authority(holon.authority, auth_snap)
            self._restore_sg07(sg07_snap)
            raise

    def find_viability(
        self,
        node_id: str,
        *args: Any,
        appointments: Optional[Sequence[PanelAppointment]] = None,
        as_of_ts: Optional[int] = None,
        **kwargs: Any,
    ) -> Optional[ViabilityFinding]:
        self._reconcile_governance_inventory()
        if node_id not in self.tree.topology.nodes:
            raise ValueError(f"unknown holon node_id: {node_id!r}")
        holon = self.tree.topology.nodes[node_id]
        if holon.authority is None:
            raise ValueError(f"holon {node_id!r} has no recognition log")

        bound = inspect.signature(SharedAuthority.find_viability).bind(None, *args, **kwargs)
        bound.apply_defaults()
        sg07_snap = self._snapshot_sg07()
        auth_snap = _snapshot_authority(holon.authority)
        try:
            self._sg07_last_ts = self._advance_ts(as_of_ts)
            finding = holon.authority.find_viability(*args, **kwargs)
            if finding is None:
                self._restore_sg07(sg07_snap)
                return None
            all_seats, yes_v, no_v, rec_v = resolve_seated_participation(
                bound.arguments["votes"], appointments=appointments, faults=self.faults
            )
            if not self.faults.sg07_track_approving_voters_only and appointments is None:
                all_seats = tuple(sorted(set(all_seats) | set(finding.reviewers)))
            lineage = f"viability:{finding.claimant[0]}/{finding.claimant[1]}:{finding.stated_minimum}"
            rec = SG07PanelRecord(
                record_id=f"sg07:viability:{node_id}:{finding.finding_id}",
                decision_kind="viability",
                decision_id=finding.finding_id,
                authority_id=node_id,
                claimant_or_target=finding.claimant,
                need_class=NeedClass.PRESERVATION.value,
                obligation_id=lineage,
                all_seats=all_seats,
                approving_voters=yes_v if yes_v else tuple(finding.reviewers),
                dissenting_voters=no_v,
                recused_voters=rec_v,
                attested_by=(getattr(bound.arguments["evidence"], "attested_by", "") or "").strip(),
                evidence_digest=finding.basis_digest,
                decision_round=finding.round_num,
                effective_from_round=finding.round_num,
                valid_through=None,
                pre_lapse_amount=str(finding.recognized),
                pre_lapse_floor=None,
                pre_lapse_viability=finding.viability.value,
                criterion_id=None,
                pre_lapse_struck_from=None,
                lineage_key=lineage,
            )
            self._sg07_records[rec.record_id] = rec
            self._maybe_close_sg07_cases_for_lineage("viability", lineage, rec, finding.round_num)
            self._sg07_known_inventory = compute_governance_inventory(self.tree)
            self.store.persist_side_state(
                self.tree,
                "viability_found",
                {"node_id": node_id, "finding_id": finding.finding_id, "viability": finding.viability.value},
                sg07_bundle=self._make_sg07_bundle(),
            )
            return finding
        except BaseException:
            _restore_authority(holon.authority, auth_snap)
            self._restore_sg07(sg07_snap)
            raise

    def issue_sanction(
        self,
        node_id: str,
        sanction_id: str,
        tier: SanctionTier,
        target_id: str,
        sponsor_id: str,
        evidence: EvidenceBundle,
        votes: Sequence[PanelVote],
        authorized_panelists: Collection[str],
        issued_round: int,
        ttl_rounds: int,
        target_is_sponsor: bool = False,
        verified_harm: Fraction = Fraction(0),
        restitution_amount: Fraction = Fraction(0),
        *,
        appointments: Optional[Sequence[PanelAppointment]] = None,
        as_of_ts: Optional[int] = None,
    ) -> SanctionOrder:
        self._reconcile_governance_inventory()
        if node_id not in self.tree.topology.nodes:
            raise ValueError(f"unknown holon node_id: {node_id!r}")
        gov = self.tree.topology.nodes[node_id].governance
        sanc = gov.sanctions

        if sanction_id in sanc.orders:
            return sanc.orders[sanction_id]

        barred = {target_id, sponsor_id} | set(self.tree._stakeholders(node_id))
        merits = evaluate_sg07_merits_panel(
            votes, authorized_panelists, barred=barred, appointments=appointments, quorum=self.quorum, faults=self.faults
        )
        if not merits.approved:
            raise PermissionError(f"SG07 sanction panel failed: {merits.reason}")

        sg07_snap = self._snapshot_sg07()
        gov_snap = _snapshot_governance(gov)
        try:
            self._sg07_last_ts = self._advance_ts(as_of_ts)
            order = sanc.issue_sanction(
                sanction_id=sanction_id,
                tier=tier,
                target_id=target_id,
                sponsor_id=sponsor_id,
                evidence=evidence,
                votes=votes,
                authorized_panelists=authorized_panelists,
                issued_round=issued_round,
                ttl_rounds=ttl_rounds,
                target_is_sponsor=target_is_sponsor,
                verified_harm=verified_harm,
                restitution_amount=restitution_amount,
            )
            all_seats, _y, _n, _r = resolve_seated_participation(
                votes, appointments=appointments, faults=self.faults
            )
            lineage = f"sanction:{node_id}:{sanction_id}"
            rec = SG07PanelRecord(
                record_id=f"sg07:sanction:{node_id}:{sanction_id}",
                decision_kind="sanction",
                decision_id=sanction_id,
                authority_id=node_id,
                claimant_or_target=(target_id, sponsor_id),
                need_class=None,
                obligation_id=sanction_id,
                all_seats=all_seats,
                approving_voters=merits.yes_voters,
                dissenting_voters=merits.no_voters,
                recused_voters=merits.recused_voters,
                attested_by="",
                evidence_digest=evidence.evidence_digest,
                decision_round=issued_round,
                effective_from_round=issued_round,
                valid_through=issued_round + ttl_rounds - 1,
                pre_lapse_amount=str(restitution_amount),
                pre_lapse_floor=None,
                pre_lapse_viability=None,
                criterion_id=None,
                pre_lapse_struck_from=None,
                lineage_key=lineage,
            )
            self._sg07_records[rec.record_id] = rec
            self._sg07_known_inventory = compute_governance_inventory(self.tree)
            self.store.persist_side_state(
                self.tree,
                "sg07_sanction_issued",
                {"node_id": node_id, "sanction_id": sanction_id, "tier": int(tier), "target_id": target_id},
                sg07_bundle=self._make_sg07_bundle(),
            )
            return order
        except BaseException:
            _restore_governance(gov, gov_snap)
            self._restore_sg07(sg07_snap)
            raise

    def overturn_sanction(
        self,
        node_id: str,
        sanction_id: str,
        votes: Sequence[PanelVote],
        authorized_panelists: Collection[str],
        appeal_round: int,
        *,
        appointments: Optional[Sequence[PanelAppointment]] = None,
        as_of_ts: Optional[int] = None,
    ) -> SanctionOrder:
        self._reconcile_governance_inventory()
        if node_id not in self.tree.topology.nodes:
            raise ValueError(f"unknown holon node_id: {node_id!r}")
        gov = self.tree.topology.nodes[node_id].governance
        sanc = gov.sanctions
        if sanction_id not in sanc.orders:
            raise ValueError(f"unknown sanction_id {sanction_id!r} on {node_id!r}")
        old = sanc.orders[sanction_id]
        if old.overturned:
            return old

        issue_rec = self._sg07_records.get(f"sg07:sanction:{node_id}:{sanction_id}")
        issuing_seats = set(issue_rec.all_seats) if issue_rec is not None else set()
        barred = {old.target_id, old.sponsor_id} | issuing_seats | set(self.tree._stakeholders(node_id))

        merits = evaluate_sg07_merits_panel(
            votes, authorized_panelists, barred=barred, appointments=appointments, quorum=self.quorum, faults=self.faults
        )
        if not merits.approved:
            raise PermissionError(f"SG07 overturn panel failed: {merits.reason}")

        sg07_snap = self._snapshot_sg07()
        gov_snap = _snapshot_governance(gov)
        try:
            self._sg07_last_ts = self._advance_ts(as_of_ts)
            updated = sanc.overturn_sanction(sanction_id, votes, authorized_panelists, appeal_round)
            all_seats, _y, _n, _r = resolve_seated_participation(
                votes, appointments=appointments, faults=self.faults
            )
            lineage = f"sanction:{node_id}:{sanction_id}"
            rec = SG07PanelRecord(
                record_id=f"sg07:sanction_overturn:{node_id}:{sanction_id}",
                decision_kind="sanction_overturn",
                decision_id=sanction_id,
                authority_id=node_id,
                claimant_or_target=(old.target_id, old.sponsor_id),
                need_class=None,
                obligation_id=sanction_id,
                all_seats=all_seats,
                approving_voters=merits.yes_voters,
                dissenting_voters=merits.no_voters,
                recused_voters=merits.recused_voters,
                attested_by="",
                evidence_digest=old.evidence_digest,
                decision_round=appeal_round,
                effective_from_round=appeal_round,
                valid_through=None,
                pre_lapse_amount=None,
                pre_lapse_floor=None,
                pre_lapse_viability=None,
                criterion_id=None,
                pre_lapse_struck_from=None,
                lineage_key=lineage,
                supersedes_record_id=issue_rec.record_id if issue_rec is not None else None,
            )
            self._sg07_records[rec.record_id] = rec
            self._maybe_close_sg07_cases_for_lineage("sanction", lineage, rec, appeal_round)
            self._sg07_known_inventory = compute_governance_inventory(self.tree)
            self.store.persist_side_state(
                self.tree,
                "sg07_sanction_overturned",
                {"node_id": node_id, "sanction_id": sanction_id, "appeal_round": appeal_round},
                sg07_bundle=self._make_sg07_bundle(),
            )
            return updated
        except BaseException:
            _restore_governance(gov, gov_snap)
            self._restore_sg07(sg07_snap)
            raise

    def persist_recognition(self, note: str = "recognition_updated") -> HostAuditEntry:
        self._reconcile_governance_inventory()
        return self.store.persist_side_state(
            self.tree, note, {"note": note}, sg07_bundle=self._make_sg07_bundle()
        )

    def verify_host(self) -> List[str]:
        self._sync_after_postcommit_if_needed()
        problems: List[str] = []
        anchor = self.store.read_checkpoint(self.tree.topology.version, self.tree.topology.root_id)
        if anchor is None:
            problems.append("missing external RootCheckpoint")
        else:
            problems.extend(self.tree.problems(anchor))
        audit_entries = self.store.load_audit_chain()
        problems.extend(verify_audit_chain(audit_entries))
        if not self.faults.sg07_skip_audit_table_digest_check:
            sg07_audits = [e for e in audit_entries if "sg07_independence_digest" in e.payload]
            if sg07_audits:
                act_ind, act_att = compute_sg07_digests(
                    self.store.load_sg07_panel_records(),
                    self.store.load_sg07_review_cases(),
                    self.store.load_sg07_emergency_grants(),
                    self.store.load_sg07_source_attestations(),
                    self.store.sg07_last_ts(),
                )
                if not hmac.compare_digest(act_ind, sg07_audits[-1].payload["sg07_independence_digest"]):
                    problems.append("SG07 independence digest mismatch")
                if "sg07_attestations_digest" in sg07_audits[-1].payload:
                    if not hmac.compare_digest(act_att, sg07_audits[-1].payload["sg07_attestations_digest"]):
                        problems.append("SG07 attestations digest mismatch")
        for gid, g in sorted(self.store.load_sg07_emergency_grants().items()):
            attr = Fraction(g.attributed_amount)
            if g.status == "used":
                if attr <= 0 or g.used_in_round != g.interval_round:
                    problems.append(f"grant {gid!r} marked used with inconsistent attribution/round")
            else:
                if attr != 0 or g.used_in_round is not None:
                    problems.append(f"grant {gid!r} status {g.status!r} has non-zero attribution or used_in_round")
            if g.ballot_history:
                if (
                    g.ballot_history[0].kind != "initial"
                    or g.ballot_history[0].yes_voters != g.original_yes_voters
                    or g.ballot_history[0].no_voters != g.original_no_voters
                ):
                    problems.append(f"grant {gid!r} ballot_history[0] disagrees with original issuance ballot")
                if [b.seq for b in g.ballot_history] != list(range(1, len(g.ballot_history) + 1)):
                    problems.append(f"grant {gid!r} ballot_history sequence numbers are not contiguous 1..N")
        if self._sg08_corrupted_reason is not None and not self.faults.sg08_skip_ecology_digest:
            problems.append(self._sg08_corrupted_reason)
        sg08_sv = self.store.sg08_schema_version()
        if sg08_sv is not None and sg08_sv != SG08_SCHEMA_VERSION:
            problems.append(f"unsupported SG08 schema version {sg08_sv!r}")
        if not self.faults.sg08_skip_ecology_digest:
            try:
                _loaded, db_anchor, _la = self._read_and_verify_persisted_sg08(in_tx=False)
            except (RecoveryError, StorageError, SG08Error) as exc:
                problems.append(str(exc))
            else:
                if (
                    db_anchor.audit_seq != self._sg08_anchor.audit_seq
                    or db_anchor.audit_hash != self._sg08_anchor.audit_hash
                ):
                    problems.append("stale handle: durable audit head advanced")
                if db_anchor.ecology_digest is not None:
                    if not hmac.compare_digest(self._current_ecology_digest(), db_anchor.ecology_digest):
                        problems.append("SG08 ecology digest mismatch")
        return problems

    def preview_topology_handoff(
        self,
        plan: TopologyHandoffPlan,
        dry_run_inputs: Mapping[str, NodeRoundInput],
        *,
        as_of_ts: Optional[int] = None,
    ) -> Dict[str, Any]:
        self._assert_handle_fresh(in_tx=False)
        self._reconcile_governance_inventory()
        live_state_digest = compute_state_digest(self.tree)
        live_ind_dig, live_att_dig = compute_sg07_digests(
            self._sg07_records, self._sg07_cases, self._sg07_grants, self._sg07_attestations, self._sg07_last_ts
        )
        cur_ts = self._sg07_last_ts if as_of_ts is None else int(as_of_ts)
        set_aside_ids = [
            (d.order_id, "preview")
            for d in plan.affected_orders
            if d.status == "set_aside_for_independent_review"
        ]
        next_round = (self.tree.state.round_num or 0) + 1
        sim_recs = copy.deepcopy(self._sg07_records)
        sim_cases = copy.deepcopy(self._sg07_cases)
        trial_clone = _clone_tree_isolated(self.tree)
        trial_new = reparent_tree(
            trial_clone, plan.moved_holon_id, plan.new_parent_id, set_aside_orders=set_aside_ids
        )
        sim_grants_p = copy.deepcopy(self._sg07_grants)
        sim_lapsed = apply_prospective_sg07_step(
            trial_new,
            dry_run_inputs,
            next_round,
            cur_ts,
            records=sim_recs,
            cases=sim_cases,
            grants=sim_grants_p,
            external_recipients=self.external_recipients,
            quorum=self.quorum,
            faults=self.faults,
            skip_sweep=self.faults.sg07_skip_proposed_handoff_sweep,
            skip_clocks=(self.faults.sg07_skip_proposed_handoff_sweep or self.faults.sg07_skip_clock_in_handoff_preview),
        )
        sim_repls = copy.deepcopy(self._sg08_replenishments)
        stakes_sim = extract_incoming_stakes(trial_new, dry_run_inputs)
        elig_aid_sim = sweep_pending_replenishments(
            trial_new,
            stakes_sim,
            next_round,
            sim_repls,
            quorum=self.quorum,
            faults=self.faults,
        )
        sg08_ctx = {
            "epoch": self.store.current_epoch() + 1,
            "envelopes": self._sg08_envelopes,
            "physical_ids": self._sg08_physical_ids,
            "eligible_aid_by_commons": elig_aid_sim,
            "unresolved_breach_phys_ids": self._unresolved_breach_phys_ids(),
        }
        proj, trial_report = compute_projected_settlement(
            self.tree,
            plan.moved_holon_id,
            plan.new_parent_id,
            dry_run_inputs,
            set_aside_orders=set_aside_ids,
            sg07_records=self._sg07_records,
            sg07_cases=self._sg07_cases,
            sg07_grants=self._sg07_grants,
            as_of_ts=cur_ts,
            external_recipients=self.external_recipients,
            quorum=self.quorum,
            faults=self.faults,
            sg08_context=sg08_ctx,
        )
        awards_summary = {
            nid: {e: (str(a.preservation), str(a.operating)) for e, a in sorted(nr.awards.items())}
            for nid, nr in sorted(trial_report.nodes.items())
        }
        sg07_bars = sorted({
            m for r in sim_recs.values() if r.lapsed_since_round is not None
            for m in set(r.all_seats) | ({r.attested_by} if r.attested_by else set())
        })
        eco_dig = self._current_ecology_digest()
        inv_repls = sorted(
            rid for rid, r in sim_repls.items()
            if r.status == "invalidated_scope_change" and self._sg08_replenishments[rid].status == "confirmed"
        )
        preview_digest = canonical_digest_g({
            "live_state_digest": live_state_digest,
            "sg07_independence_digest": live_ind_dig,
            "sg07_attestations_digest": live_att_dig,
            "sg08_ecology_digest": eco_dig,
            "sg08_invalidated_replenishments": inv_repls,
            "as_of_ts": cur_ts,
            "moved_holon_id": plan.moved_holon_id,
            "new_parent_id": plan.new_parent_id,
            "projected_settlement": proj,
            "awards_summary": awards_summary,
            "sg07_bars": sg07_bars,
        })
        return {
            "projected_settlement": proj,
            "awards_summary": awards_summary,
            "sg07_bars": sg07_bars,
            "lapsed_record_ids": sorted(r.record_id for r in sim_lapsed),
            "deadlines": {r.record_id: (r.deadline_ts, r.alt_deadline_ts) for r in sim_lapsed},
            "sg08_ecology_digest": eco_dig,
            "sg08_invalidated_replenishments": inv_repls,
            "preview_digest": preview_digest,
        }

    def apply_topology_handoff(
        self,
        plan: TopologyHandoffPlan,
        approvals: Sequence[PanelApproval],
        transaction_id: str,
        crash_hook: Optional[CrashHook] = None,
        dry_run_inputs: Optional[Mapping[str, NodeRoundInput]] = None,
        as_of_ts: Optional[int] = None,
        expected_preview_digest: Optional[str] = None,
        expected_ecology_digest: Optional[str] = None,
    ) -> HandoffReceipt:
        req_digest = canonical_digest_g({
            "plan": {
                "moved_holon_id": plan.moved_holon_id,
                "old_parent_id": plan.old_parent_id,
                "new_parent_id": plan.new_parent_id,
                "projected_settlement": dict(plan.projected_settlement),
                "discontinued_recognitions": list(plan.discontinued_recognitions),
                "affected_orders": [
                    (d.order_id, d.node_id, d.reason, d.status) for d in plan.affected_orders
                ],
                "recognition_verified_by_stage_f": plan.recognition_verified_by_stage_f,
                "note": plan.note,
            },
            "approvals": [
                (
                    a.holon_id,
                    list(a.voters),
                    a.handoff_digest,
                    [
                        (v.member_id, v.approve, v.conflicted, v.alternate_id, v.alternate_approve)
                        for v in a.votes
                    ],
                )
                for a in approvals
            ],
        })

        self._sync_after_postcommit_if_needed()
        if self._sg08_corrupted_reason is not None and not self.faults.sg08_skip_ecology_digest:
            raise RecoveryError(self._sg08_corrupted_reason)
        existing = self.store.get_handoff(transaction_id)
        if existing is not None:
            self._read_and_verify_persisted_sg08(in_tx=False)
            if hmac.compare_digest(existing["request_digest"], req_digest) or self.faults.accept_mutated_cross_epoch_retry:
                raw_rec = loads(existing["receipt_json"])
                return HandoffReceipt(
                    transaction_id=raw_rec["transaction_id"],
                    from_epoch=raw_rec["from_epoch"],
                    to_epoch=raw_rec["to_epoch"],
                    from_topology_version=raw_rec["from_topology_version"],
                    to_topology_version=raw_rec["to_topology_version"],
                    handoff_digest=raw_rec["handoff_digest"],
                    affected_orders_referred=tuple(raw_rec["affected_orders_referred"]),
                    outbox_path_map={k: (str(v[0]), str(v[1])) for k, v in raw_rec["outbox_path_map"].items()},
                    exhausted_case_referrals=tuple(raw_rec["exhausted_case_referrals"]),
                    host_projected_settlement=dict(raw_rec.get("host_projected_settlement", {})),
                )
            raise ValueError(f"handoff transaction {transaction_id!r} already committed with different contents")

        self._assert_handle_fresh(in_tx=False)
        self._reconcile_governance_inventory()
        cur_ts = self._advance_ts(as_of_ts)

        if expected_ecology_digest is not None and not hmac.compare_digest(
            expected_ecology_digest, self._current_ecology_digest()
        ):
            raise TopologyHandoffError("stale sg08_ecology_digest: ecology state changed before handoff commit")

        if expected_preview_digest is not None and not self.faults.sg07_skip_proposed_handoff_sweep:
            if dry_run_inputs is None:
                raise TopologyHandoffError("expected_preview_digest requires dry_run_inputs")
            live_prev = self.preview_topology_handoff(plan, dry_run_inputs, as_of_ts=cur_ts)
            if not hmac.compare_digest(live_prev["preview_digest"], expected_preview_digest):
                raise TopologyHandoffError(
                    "stale preview_digest: live state or governance decisions changed between preview and commit"
                )

        cur_epoch = self.store.current_epoch()
        final_ledger_head = self.tree.checkpoint().head_hash
        last_audit = self.store.last_audit_entry()
        audit_head = last_audit.entry_hash if last_audit is not None else "0" * 64
        persisted_snap = self.store.load_latest_snapshot()
        persisted_state_digest = canonical_digest_g(persisted_snap) if persisted_snap is not None else compute_state_digest(self.tree)

        input_val_tree = self.tree
        last_r = self.tree.state.round_num or 0
        if last_r > 0 and self.store.epoch_base_round() >= last_r:
            for ep in reversed(self.store.load_epochs()):
                if ep["sealed"] and ep["epoch_base_round"] < last_r <= (ep["epoch_end_round"] or 0):
                    if ep["parent_map_json"] != "{}":
                        input_val_tree = rebuild_tree_from_parent_map(self.tree, loads(ep["parent_map_json"]))
                    break

        set_aside_sim = [
            (d.order_id, "preview")
            for d in plan.affected_orders
            if d.status == "set_aside_for_independent_review"
        ]
        next_round_h = (self.tree.state.round_num or 0) + 1
        sim_repls_h = copy.deepcopy(self._sg08_replenishments)
        trial_h_clone = _clone_tree_isolated(self.tree)
        try:
            trial_h_new = reparent_tree(
                trial_h_clone, plan.moved_holon_id, plan.new_parent_id, set_aside_orders=set_aside_sim
            )
            stakes_h = extract_incoming_stakes(trial_h_new, dry_run_inputs or {})
            elig_aid_h = sweep_pending_replenishments(
                trial_h_new,
                stakes_h,
                next_round_h,
                sim_repls_h,
                quorum=self.quorum,
                faults=self.faults,
            )
        except Exception:
            elig_aid_h = {}
            sim_repls_h = copy.deepcopy(self._sg08_replenishments)

        sg08_ctx_h = {
            "epoch": cur_epoch + 1,
            "envelopes": self._sg08_envelopes,
            "physical_ids": self._sg08_physical_ids,
            "eligible_aid_by_commons": elig_aid_h,
            "unresolved_breach_phys_ids": self._unresolved_breach_phys_ids(),
        }

        handoff_digest, affected_map = validate_handoff(
            self.tree,
            plan,
            approvals,
            current_epoch=cur_epoch,
            final_ledger_head=final_ledger_head,
            audit_head=audit_head,
            persisted_state_digest=persisted_state_digest,
            authorized_roster=self.authorized_roster,
            quorum=self.quorum,
            dry_run_inputs=dry_run_inputs,
            input_validation_tree=input_val_tree,
            sg07_records=self._sg07_records,
            sg07_cases=self._sg07_cases,
            sg07_grants=self._sg07_grants,
            as_of_ts=cur_ts,
            external_recipients=self.external_recipients,
            faults=self.faults,
            sg08_context=sg08_ctx_h,
        )

        bars_map: dict[str, list[str]] = {}
        if not self.faults.drop_review_bar_on_handoff:
            raw_bars = collect_pre_handoff_review_bars(self.tree)
            existing_bars = self.store.load_review_bars()
            for cid in set(raw_bars) | set(existing_bars):
                merged = sorted(set(raw_bars.get(cid, set())) | set(existing_bars.get(cid, ())))
                if merged:
                    bars_map[cid] = merged

        old_tree = self.tree
        old_pmap = parent_map_from_tree(old_tree)
        set_aside_orders = [
            (d.order_id, handoff_digest)
            for d in plan.affected_orders
            if d.status == "set_aside_for_independent_review"
        ]
        new_tree = reparent_tree(
            old_tree,
            plan.moved_holon_id,
            plan.new_parent_id,
            drop_state_fault=self.faults.drop_state_on_handoff,
            reset_clock_fault=self.faults.reset_clock_on_handoff,
            rewrite_order_fault=self.faults.rewrite_affected_panel_order,
            set_aside_orders=set_aside_orders,
        )
        new_pmap = parent_map_from_tree(new_tree)

        outbox_path_map: dict[str, tuple[str, str]] = {}
        for ref in self.store.load_referrals():
            if ref.node_id in old_tree.topology.paths and ref.node_id in new_tree.topology.paths:
                old_p = str(old_tree.topology.paths[ref.node_id])
                new_p = str(new_tree.topology.paths[ref.node_id])
                if old_p != new_p:
                    outbox_path_map[ref.referral_id] = (old_p, new_p)

        affected_rows: list[tuple[str, str, str, str]] = []
        by_oid = {d.order_id: d for d in plan.affected_orders}
        for oid, reason in sorted(affected_map.items()):
            disp = by_oid.get(oid)
            nid = disp.node_id if disp is not None else next(o.node_id for o in old_tree.orders if o.order_id == oid)
            status = disp.status if disp is not None else "set_aside_for_independent_review"
            affected_rows.append((oid, nid, reason, status))

        host_proj: dict[str, Any] = {}
        if dry_run_inputs is not None and old_tree.state.round_num and old_tree.state.round_num > 0:
            host_proj, _ = compute_projected_settlement(
                old_tree, plan.moved_holon_id, plan.new_parent_id, dry_run_inputs,
                set_aside_orders=set_aside_orders,
                sg07_records=self._sg07_records,
                sg07_cases=self._sg07_cases,
                sg07_grants=self._sg07_grants,
                as_of_ts=cur_ts,
                external_recipients=self.external_recipients,
                quorum=self.quorum,
                faults=self.faults,
            )

        pre_anchor = self._sg08_anchor
        sg07_snap = self._snapshot_sg07()
        sg08_snap = self._snapshot_sg08()
        try:
            self._sg07_last_ts = cur_ts
            if not self.faults.sg07_skip_proposed_handoff_sweep:
                next_round = (old_tree.state.round_num or 0) + 1
                stakes = (
                    extract_incoming_stakes(new_tree, dry_run_inputs)
                    if dry_run_inputs is not None
                    else {k: set(v) for k, v in new_tree.state.participants.items()}
                )
                sweep_continuing_independence(
                    new_tree, stakes, next_round, cur_ts,
                    records=self._sg07_records,
                    cases=self._sg07_cases,
                    external_recipients=self.external_recipients,
                    grants=self._sg07_grants,
                    quorum=self.quorum,
                    faults=self.faults,
                )

            queued_referrals = list(
                self.referrals.build_round_referrals(
                    new_tree,
                    self.authorized_roster,
                    self.external_recipients,
                    quorum=self.quorum,
                    include_overflow=False,
                )
            )
            if set_aside_orders:
                from stage_g.referrals import compute_barred_set
                cur_r = old_tree.state.round_num or 0
                orders_by_id = {o.order_id: o for o in old_tree.orders}
                for oid, _hdig in set_aside_orders:
                    ord_obj = orders_by_id.get(oid)
                    if ord_obj is None:
                        continue
                    barred_set = (
                        set(ord_obj.voters)
                        | set(ord_obj.seats)
                        | set(ord_obj.exception_seats)
                        | set(old_tree._stakeholders(ord_obj.node_id))
                        | set(new_tree._stakeholders(ord_obj.node_id))
                        | set(bars_map.get(ord_obj.case_id, ()))
                    )
                    if ord_obj.exception is not None and ord_obj.exception.attested_by:
                        barred_set.add(ord_obj.exception.attested_by)
                    if ord_obj.loss_id is not None and ord_obj.loss_id in old_tree.losses:
                        loss_rec = old_tree.losses[ord_obj.loss_id]
                        barred_set |= (
                            set(loss_rec.seats)
                            | set(loss_rec.attested_sources)
                            | set(old_tree._loss_bar(loss_rec))
                            | set(old_tree._stakeholders(loss_rec.jurisdiction))
                            | set(new_tree._stakeholders(loss_rec.jurisdiction))
                        )
                        for app in old_tree.approvals:
                            if app.loss_id == ord_obj.loss_id:
                                barred_set |= set(app.seats)
                                if app.attested_by:
                                    barred_set.add(app.attested_by)
                    old_case = old_tree._find_case(ord_obj.case_id, open_only=False)
                    if old_case is not None:
                        barred_set |= compute_barred_set(old_tree, old_case, self.faults)
                    new_case = new_tree._find_case(ord_obj.case_id, open_only=False)
                    if new_case is not None:
                        barred_set |= compute_barred_set(new_tree, new_case, self.faults)
                    recip = next(
                        (r.strip() for r in self.external_recipients if r.strip() and r.strip() not in barred_set),
                        None,
                    )
                    status = ReferralStatus.PENDING_DISPATCH if recip is not None else ReferralStatus.ESCALATION_UNROUTABLE
                    ref_id = f"sg06-order-review:{transaction_id}:{oid}"
                    ref_digest = canonical_digest_g({
                        "kind": "sg06_order_set_aside_review",
                        "order_id": oid,
                        "case_id": ord_obj.case_id,
                        "node_id": ord_obj.node_id,
                        "handoff_digest": handoff_digest,
                    })
                    queued_referrals.append(
                        ReferralRecord(
                            referral_id=ref_id,
                            case_id=ord_obj.case_id,
                            node_id=ord_obj.node_id,
                            trigger=ReferralTrigger.ORDER_SET_ASIDE_REVIEW,
                            as_of_round=cur_r,
                            due_after_round=cur_r + 1,
                            recipient_id=recip,
                            status=status,
                            referral_digest=ref_digest,
                            barred_snapshot=tuple(sorted(barred_set)),
                        )
                    )

            receipt = HandoffReceipt(
                transaction_id=transaction_id,
                from_epoch=cur_epoch,
                to_epoch=cur_epoch + 1,
                from_topology_version=old_tree.topology.version,
                to_topology_version=new_tree.topology.version,
                handoff_digest=handoff_digest,
                affected_orders_referred=tuple(sorted(affected_map)),
                outbox_path_map=outbox_path_map,
                exhausted_case_referrals=tuple(r.referral_id for r in queued_referrals),
                host_projected_settlement=host_proj,
            )

            self._sg08_replenishments = sim_repls_h
            for pid, env in list(self._sg08_envelopes.items()):
                self._sg08_envelopes[pid] = replace(env, epoch=cur_epoch + 1)
            self._sg07_known_inventory = compute_governance_inventory(new_tree)
            self.store.commit_handoff(
                old_tree=old_tree,
                new_tree=new_tree,
                transaction_id=transaction_id,
                from_epoch=cur_epoch,
                to_epoch=cur_epoch + 1,
                handoff_digest=handoff_digest,
                request_digest=req_digest,
                parent_map_old=old_pmap,
                parent_map_new=new_pmap,
                review_bars=bars_map,
                outbox_path_map=outbox_path_map,
                host_projected_settlement=host_proj,
                sg07_bundle=self._make_sg07_bundle(),
                sg08_bundle=self._make_sg08_bundle(),
                affected_orders=affected_rows,
                referrals=queued_referrals,
                receipt={
                    "transaction_id": receipt.transaction_id,
                    "from_epoch": receipt.from_epoch,
                    "to_epoch": receipt.to_epoch,
                    "from_topology_version": receipt.from_topology_version,
                    "to_topology_version": receipt.to_topology_version,
                    "handoff_digest": receipt.handoff_digest,
                    "affected_orders_referred": list(receipt.affected_orders_referred),
                    "outbox_path_map": {k: [v[0], v[1]] for k, v in receipt.outbox_path_map.items()},
                    "exhausted_case_referrals": list(receipt.exhausted_case_referrals),
                    "host_projected_settlement": dict(receipt.host_projected_settlement),
                },
                crash_hook=crash_hook,
            )
            self.tree = new_tree
            if queued_referrals:
                self.referrals.dispatch_pending(current_round=self.tree.state.round_num or 0)
            return receipt
        except BaseException:
            committed_ours = self._handle_post_tx_exception(pre_anchor, sg08_snap)
            if not committed_ours:
                self._restore_sg07(sg07_snap)
            raise


    # -- SG08: Bounded-Uncertainty Regrowth Envelope & Live-Stock External Replenishment --------------

    def ecology_status(self) -> Dict[str, Any]:
        self._sync_after_postcommit_if_needed()
        return {
            "schema_version": self.store.sg08_schema_version(),
            "physical_ids": dict(self._sg08_physical_ids),
            "envelopes": dict(self._sg08_envelopes),
            "replenishments": dict(self._sg08_replenishments),
            "accounting": dict(self._sg08_accounting),
            "breaches": dict(self._sg08_breaches),
            "attestations": dict(self._sg08_attestations),
            "ecology_digest": self._current_ecology_digest(),
            "anchor": self._sg08_anchor,
        }

    def record_sg08_attestation(
        self,
        principal_id: str,
        purpose: str,
        physical_id: str,
        evidence_digest: str,
        payload_digest: str,
        attested_round: int,
        *,
        expires_at_ts: Optional[int] = None,
        as_of_ts: Optional[int] = None,
        crash_hook: Optional[CrashHook] = None,
    ) -> SG08Attestation:
        self._assert_handle_fresh(in_tx=False)
        principal = (principal_id or "").strip()
        if not principal:
            raise ValueError("principal_id must be non-empty")
        from stage_g.ecology import SG08_ATTESTATION_PURPOSES
        if purpose not in SG08_ATTESTATION_PURPOSES:
            raise ValueError(f"invalid SG08 attestation purpose: {purpose!r}")
        aid = canonical_digest_g({
            "principal_id": principal,
            "purpose": purpose,
            "physical_id": physical_id,
            "evidence_digest": evidence_digest.strip(),
            "payload_digest": payload_digest,
            "attested_round": attested_round,
            "expires_at_ts": expires_at_ts,
        })
        if aid in self._sg08_attestations:
            return self._sg08_attestations[aid]
        pre_anchor = self._sg08_anchor
        sg07_snap = self._snapshot_sg07()
        sg08_snap = self._snapshot_sg08()
        try:
            cur_ts = self._advance_ts(as_of_ts)
            self._sg07_last_ts = cur_ts
            att = SG08Attestation(
                attestation_id=aid,
                principal_id=principal,
                purpose=purpose,
                physical_id=physical_id,
                evidence_digest=evidence_digest.strip(),
                payload_digest=payload_digest,
                attested_round=attested_round,
                recorded_at_ts=cur_ts,
                expires_at_ts=expires_at_ts,
            )
            self._sg08_attestations[aid] = att
            self.store.persist_side_state(
                self.tree,
                "sg08_attested",
                {"attestation_id": aid, "principal_id": principal, "purpose": purpose, "physical_id": physical_id},
                sg07_bundle=self._make_sg07_bundle(),
                sg08_bundle=self._make_sg08_bundle(),
                crash_hook=crash_hook,
            )
            return att
        except BaseException:
            if not self._handle_post_tx_exception(pre_anchor, sg08_snap):
                self._restore_sg07(sg07_snap)
            raise

    def _validate_sg08_attestation(
        self,
        *,
        principal_id: str,
        purpose: str,
        physical_id: str,
        evidence_digest: str,
        payload_digest: str,
        as_of_ts: int,
    ) -> SG08Attestation:
        principal = (principal_id or "").strip()
        for att in reversed(list(self._sg08_attestations.values())):
            if att.principal_id != principal or att.purpose != purpose or att.physical_id != physical_id:
                continue
            if att.evidence_digest != evidence_digest.strip():
                continue
            if att.expires_at_ts is not None and as_of_ts > att.expires_at_ts:
                continue
            if hmac.compare_digest(att.payload_digest, payload_digest):
                return att
        raise SG08Error(
            f"missing or mismatched SG08 attestation for principal={principal!r}, "
            f"purpose={purpose!r}, physical_id={physical_id!r}"
        )

    def set_regrowth_envelope(
        self,
        commons_id: str,
        alpha: Fraction,
        evidence_digest: str,
        *,
        principal_id: str = "",
        votes: Sequence[PanelVote] = (),
        appointments: Optional[Sequence[PanelAppointment]] = None,
        as_of_ts: Optional[int] = None,
        crash_hook: Optional[CrashHook] = None,
    ) -> RegrowthEnvelope:
        self._assert_handle_fresh(in_tx=False)
        if commons_id not in self.tree.topology.nodes or self.tree.topology.nodes[commons_id].commons is None:
            raise ValueError(f"node {commons_id!r} has no commons")
        alpha_f = Fraction(alpha)
        if alpha_f < Fraction(0) or alpha_f > Fraction(1):
            raise ValueError("alpha must lie in [0, 1]")

        phys_id = self._sg08_physical_ids.setdefault(commons_id, f"phys:{commons_id}")
        old = self._sg08_envelopes.get(phys_id)
        old_alpha = old.alpha_frac if (old is not None and old.configured) else Fraction(1)
        has_breach = any(b.physical_id == phys_id and not b.resolved for b in self._sg08_breaches.values())
        is_relaxation = (old is not None and ((old.configured and alpha_f > old_alpha) or old.quarantined))

        pre_anchor = self._sg08_anchor
        sg07_snap = self._snapshot_sg07()
        sg08_snap = self._snapshot_sg08()
        try:
            cur_ts = self._advance_ts(as_of_ts)
            self._sg07_last_ts = cur_ts
            cur_round = self.tree.state.round_num or 0
            ballots = old.ballot_history if old is not None else ()

            if is_relaxation and not self.faults.sg08_unattested_relaxation:
                if has_breach:
                    raise SG08Error(
                        f"cannot relax envelope on {commons_id!r} while an unresolved sg08_envelope_breach exists"
                    )
                pdig = compute_sg08_payload_digest(
                    "sg08_relax_envelope",
                    {
                        "physical_id": phys_id,
                        "old_alpha": str(old_alpha),
                        "new_alpha": str(alpha_f),
                        "evidence_digest": evidence_digest.strip(),
                    },
                )
                self._validate_sg08_attestation(
                    principal_id=principal_id,
                    purpose="sg08_relax_envelope",
                    physical_id=phys_id,
                    evidence_digest=evidence_digest,
                    payload_digest=pdig,
                    as_of_ts=cur_ts,
                )
                barred = set(self.tree._stakeholders(commons_id)) | (
                    {principal_id.strip()} if principal_id.strip() else set()
                )
                merits = evaluate_sg07_merits_panel(
                    votes,
                    self.authorized_roster,
                    barred=barred,
                    appointments=appointments,
                    quorum=self.quorum,
                    faults=self.faults,
                )
                if not merits.approved:
                    failed_b = SG08BallotEntry(
                        kind="failed_attempt",
                        seq=len(ballots) + 1,
                        yes_voters=merits.yes_voters,
                        no_voters=merits.no_voters,
                        recused_voters=merits.recused_voters,
                        approved=False,
                        reason=merits.reason,
                        scope_digest=phys_id,
                        cap_or_alpha=str(alpha_f),
                        voted_at_ts=cur_ts,
                    )
                    if old is not None:
                        self._sg08_envelopes[phys_id] = replace(old, ballot_history=ballots + (failed_b,))
                        self.store.persist_side_state(
                            self.tree,
                            "sg08_envelope_relaxation_failed",
                            {
                                "physical_id": phys_id,
                                "proposed_alpha": str(alpha_f),
                                "reason": merits.reason,
                                "yes_voters": list(merits.yes_voters),
                                "no_voters": list(merits.no_voters),
                            },
                            sg07_bundle=self._make_sg07_bundle(),
                            sg08_bundle=self._make_sg08_bundle(),
                        )
                    raise SG08Error(f"envelope relaxation panel failed: {merits.reason}")
                ballots = ballots + (
                    SG08BallotEntry(
                        kind="relaxation",
                        seq=len(ballots) + 1,
                        yes_voters=merits.yes_voters,
                        no_voters=merits.no_voters,
                        recused_voters=merits.recused_voters,
                        approved=True,
                        reason=merits.reason,
                        scope_digest=phys_id,
                        cap_or_alpha=str(alpha_f),
                        voted_at_ts=cur_ts,
                    ),
                )

            eco_now = self.tree.state.nodes[commons_id].commons
            pol_now = self.tree.topology.nodes[commons_id].commons.policy  # type: ignore[union-attr]
            f_viable, f_gmin, f_thresh = floor_viability_diagnostic(eco_now, pol_now, alpha_f, self.faults)  # type: ignore[arg-type]

            env = RegrowthEnvelope(
                physical_id=phys_id,
                node_id=commons_id,
                epoch=self.store.current_epoch(),
                alpha=str(alpha_f),
                configured=True,
                evidence_digest=evidence_digest.strip(),
                effective_from_round=cur_round + 1,
                revision=(old.revision + 1) if old is not None else 1,
                quarantined=has_breach,
                floor_viable=f_viable,
                floor_growth_min=str(f_gmin),
                floor_threshold=str(f_thresh),
                ballot_history=ballots,
            )
            self._sg08_envelopes[phys_id] = env
            self.store.persist_side_state(
                self.tree,
                "sg08_envelope_updated",
                {
                    "physical_id": phys_id,
                    "commons_id": commons_id,
                    "alpha": str(alpha_f),
                    "is_relaxation": is_relaxation,
                    "quarantined": env.quarantined,
                    "floor_viable": f_viable,
                    "floor_growth_min": str(f_gmin),
                    "floor_threshold": str(f_thresh),
                },
                sg07_bundle=self._make_sg07_bundle(),
                sg08_bundle=self._make_sg08_bundle(),
                crash_hook=crash_hook,
            )
            return env
        except BaseException:
            if not self._handle_post_tx_exception(pre_anchor, sg08_snap):
                self._restore_sg07(sg07_snap)
            raise

    def authorize_live_replenishment(
        self,
        replenishment_id: str,
        commons_id: str,
        amount: Fraction,
        target_round: int,
        source_id: str,
        evidence_digest: str,
        votes: Sequence[PanelVote],
        *,
        target_pool: str = "live_stock",
        appointments: Optional[Sequence[PanelAppointment]] = None,
        as_of_ts: Optional[int] = None,
        crash_hook: Optional[CrashHook] = None,
    ) -> ExternalReplenishment:
        self._assert_handle_fresh(in_tx=False)
        if target_pool != "live_stock":
            raise SG08Error(
                f"direct {target_pool!r} external replenishment is deferred pending a separate ledger-contract ruling"
            )
        if commons_id not in self.tree.topology.nodes or self.tree.topology.nodes[commons_id].commons is None:
            raise ValueError(f"node {commons_id!r} has no commons")
        amt = Fraction(amount)
        if amt <= Fraction(0):
            raise ValueError("replenishment amount must be positive")
        prior = self._sg08_replenishments.get(replenishment_id)
        if prior is not None and prior.status != "authorization_failed":
            raise SG08Error(f"duplicate replenishment_id {replenishment_id!r}")
        last_r = self.store.last_committed_round()
        if target_round != last_r + 1:
            raise ValueError(f"replenishment target_round {target_round} must equal next unsettled round {last_r + 1}")

        phys_id = self._sg08_physical_ids.setdefault(commons_id, f"phys:{commons_id}")
        auth_scope, subtree_snap, sdig = compute_scope_for_commons(self.tree, commons_id)

        if prior is not None and (
            prior.physical_id != phys_id
            or prior.commons_id != commons_id
            or prior.target_pool != target_pool
            or prior.source_id != source_id.strip()
            or prior.evidence_digest != evidence_digest.strip()
            or prior.requested_amount != str(amt)
            or prior.target_round != target_round
            or prior.scope_digest != sdig
        ):
            raise SG08Error("changed replenishment proposal requires a new ID")
        history = prior.ballot_history if prior is not None else ()

        pre_anchor = self._sg08_anchor
        sg07_snap = self._snapshot_sg07()
        sg08_snap = self._snapshot_sg08()
        try:
            cur_ts = self._advance_ts(as_of_ts)
            self._sg07_last_ts = cur_ts
            pdig = compute_sg08_payload_digest(
                "sg08_authorize_replenishment",
                {
                    "replenishment_id": replenishment_id,
                    "physical_id": phys_id,
                    "target_pool": target_pool,
                    "amount": str(amt),
                    "target_round": target_round,
                    "scope_digest": sdig,
                    "evidence_digest": evidence_digest.strip(),
                },
            )
            self._validate_sg08_attestation(
                principal_id=source_id,
                purpose="sg08_authorize_replenishment",
                physical_id=phys_id,
                evidence_digest=evidence_digest,
                payload_digest=pdig,
                as_of_ts=cur_ts,
            )
            barred = set(self.tree._stakeholders(commons_id)) | {source_id.strip()}
            merits = evaluate_sg07_merits_panel(
                votes,
                self.authorized_roster,
                barred=barred,
                appointments=appointments,
                quorum=self.quorum,
                faults=self.faults,
            )
            if not merits.approved and self.faults.sg08_drop_failed_initial_ballot:
                raise SG08Error(f"replenishment authorization failed: {merits.reason}")

            init_ballot = SG08BallotEntry(
                kind="initial" if merits.approved else "failed_attempt",
                seq=len(history) + 1,
                yes_voters=merits.yes_voters,
                no_voters=merits.no_voters,
                recused_voters=merits.recused_voters,
                approved=merits.approved,
                reason=merits.reason,
                scope_digest=sdig,
                cap_or_alpha=str(amt),
                voted_at_ts=cur_ts,
            )
            rec = ExternalReplenishment(
                replenishment_id=replenishment_id,
                physical_id=phys_id,
                commons_id=commons_id,
                target_pool=target_pool,
                source_id=source_id.strip(),
                evidence_digest=evidence_digest.strip(),
                requested_amount=str(amt),
                target_round=target_round,
                scope_digest=sdig,
                authority_scope=auth_scope,
                subtree_snapshot=subtree_snap,
                authorized_voters=merits.yes_voters if merits.approved else (),
                original_yes_voters=merits.yes_voters if merits.approved else (),
                original_no_voters=merits.no_voters if merits.approved else (),
                eligible_no_voters=merits.no_voters if merits.approved else (),
                ballot_history=history + (init_ballot,),
                status="confirmed" if merits.approved else "authorization_failed",
                authorized_at_ts=cur_ts if merits.approved else 0,
            )
            self._sg08_replenishments[replenishment_id] = rec
            self.store.persist_side_state(
                self.tree,
                "sg08_replenishment_authorized" if merits.approved else "sg08_replenishment_authorization_failed",
                {
                    "replenishment_id": replenishment_id,
                    "commons_id": commons_id,
                    "physical_id": phys_id,
                    "requested_amount": str(amt),
                    "target_round": target_round,
                    "scope_digest": sdig,
                    "ballot_seq": init_ballot.seq,
                    "reason": merits.reason,
                    "recused_voters": list(merits.recused_voters),
                    "yes_voters": list(merits.yes_voters),
                    "no_voters": list(merits.no_voters),
                },
                sg07_bundle=self._make_sg07_bundle(),
                sg08_bundle=self._make_sg08_bundle(),
                crash_hook=crash_hook,
            )
        except BaseException:
            if not self._handle_post_tx_exception(pre_anchor, sg08_snap):
                self._restore_sg07(sg07_snap)
            raise
        if not merits.approved:
            raise SG08Error(f"replenishment authorization failed: {merits.reason}")
        return rec

    def revalidate_live_replenishment(
        self,
        replenishment_id: str,
        votes: Sequence[PanelVote],
        source_id: str,
        evidence_digest: str,
        *,
        requested_amount: Optional[Fraction] = None,
        appointments: Optional[Sequence[PanelAppointment]] = None,
        as_of_ts: Optional[int] = None,
        crash_hook: Optional[CrashHook] = None,
    ) -> ExternalReplenishment:
        self._assert_handle_fresh(in_tx=False)
        if replenishment_id not in self._sg08_replenishments:
            raise ValueError(f"unknown replenishment_id: {replenishment_id!r}")
        old = self._sg08_replenishments[replenishment_id]
        if old.status != "invalidated_scope_change" or old.executed_round is not None:
            raise SG08Error(
                f"only an unused scope-invalidated replenishment may be revalidated "
                f"(status={old.status!r}, executed_round={old.executed_round!r})"
            )
        if source_id.strip() != old.source_id:
            raise SG08Error(
                f"replenishment revalidation requires original source {old.source_id!r}, got {source_id.strip()!r}"
            )
        last_r = self.store.last_committed_round()
        if old.target_round != last_r + 1:
            raise ValueError(
                f"replenishment target_round {old.target_round} is no longer the next unsettled round ({last_r + 1})"
            )
        new_amt = (
            Fraction(old.requested_amount)
            if requested_amount is None
            else min(Fraction(requested_amount), Fraction(old.requested_amount))
        )
        if new_amt <= Fraction(0):
            raise ValueError("revalidated amount must be positive")

        auth_scope, subtree_snap, new_sdig = compute_scope_for_commons(self.tree, old.commons_id)
        pre_anchor = self._sg08_anchor
        sg07_snap = self._snapshot_sg07()
        sg08_snap = self._snapshot_sg08()
        try:
            cur_ts = self._advance_ts(as_of_ts)
            self._sg07_last_ts = cur_ts
            pdig = compute_sg08_payload_digest(
                "sg08_revalidate_replenishment",
                {
                    "replenishment_id": replenishment_id,
                    "physical_id": old.physical_id,
                    "old_scope_digest": old.scope_digest,
                    "new_scope_digest": new_sdig,
                    "amount": str(new_amt),
                    "target_round": old.target_round,
                    "evidence_digest": evidence_digest.strip(),
                },
            )
            self._validate_sg08_attestation(
                principal_id=source_id,
                purpose="sg08_revalidate_replenishment",
                physical_id=old.physical_id,
                evidence_digest=evidence_digest,
                payload_digest=pdig,
                as_of_ts=cur_ts,
            )
            barred = set(self.tree._stakeholders(old.commons_id)) | {old.source_id}
            merits = evaluate_sg07_merits_panel(
                votes,
                self.authorized_roster,
                barred=barred,
                appointments=appointments,
                quorum=self.quorum,
                faults=self.faults,
            )
            if not merits.approved:
                failed_entry = SG08BallotEntry(
                    kind="failed_attempt",
                    seq=len(old.ballot_history) + 1,
                    yes_voters=merits.yes_voters,
                    no_voters=merits.no_voters,
                    recused_voters=merits.recused_voters,
                    approved=False,
                    reason=merits.reason,
                    scope_digest=new_sdig,
                    cap_or_alpha=str(new_amt),
                    voted_at_ts=cur_ts,
                )
                self._sg08_replenishments[replenishment_id] = replace(
                    old, ballot_history=old.ballot_history + (failed_entry,)
                )
                self.store.persist_side_state(
                    self.tree,
                    "sg08_replenishment_revalidation_failed",
                    {
                        "replenishment_id": replenishment_id,
                        "seq": failed_entry.seq,
                        "reason": merits.reason,
                        "yes_voters": list(merits.yes_voters),
                        "no_voters": list(merits.no_voters),
                        "status": old.status,
                    },
                    sg07_bundle=self._make_sg07_bundle(),
                    sg08_bundle=self._make_sg08_bundle(),
                    crash_hook=crash_hook,
                )
                raise SG08Error(f"replenishment revalidation failed: {merits.reason}")

            ok_entry = SG08BallotEntry(
                kind="revalidation",
                seq=len(old.ballot_history) + 1,
                yes_voters=merits.yes_voters,
                no_voters=merits.no_voters,
                recused_voters=merits.recused_voters,
                approved=True,
                reason=merits.reason,
                scope_digest=new_sdig,
                cap_or_alpha=str(new_amt),
                voted_at_ts=cur_ts,
            )
            updated = replace(
                old,
                requested_amount=str(new_amt),
                scope_digest=new_sdig,
                authority_scope=auth_scope,
                subtree_snapshot=subtree_snap,
                authorized_voters=merits.yes_voters,
                eligible_no_voters=merits.no_voters,
                ballot_history=old.ballot_history + (ok_entry,),
                status="confirmed",
                invalidation_reason=None,
            )
            self._sg08_replenishments[replenishment_id] = updated
            self.store.persist_side_state(
                self.tree,
                "sg08_replenishment_revalidated",
                {
                    "replenishment_id": replenishment_id,
                    "seq": ok_entry.seq,
                    "old_scope_digest": old.scope_digest,
                    "new_scope_digest": new_sdig,
                    "amount": str(new_amt),
                    "yes_voters": list(merits.yes_voters),
                    "no_voters": list(merits.no_voters),
                    "original_yes_voters": list(old.original_yes_voters),
                    "original_no_voters": list(old.original_no_voters),
                },
                sg07_bundle=self._make_sg07_bundle(),
                sg08_bundle=self._make_sg08_bundle(),
                crash_hook=crash_hook,
            )
            return updated
        except BaseException:
            if not self._handle_post_tx_exception(pre_anchor, sg08_snap):
                self._restore_sg07(sg07_snap)
            raise

    def record_stock_observation(
        self,
        commons_id: str,
        round_num: int,
        observed_close: Fraction,
        principal_id: str,
        evidence_digest: str,
        *,
        as_of_ts: Optional[int] = None,
        crash_hook: Optional[CrashHook] = None,
    ) -> Tuple[Fraction, Optional[SG08EnvelopeBreach]]:
        self._assert_handle_fresh(in_tx=False)
        key = f"r{round_num}:{commons_id}"
        if key not in self._sg08_accounting:
            raise ValueError(f"no SG08 round accounting for {key!r}")
        acc = self._sg08_accounting[key]
        phys_id = acc.physical_id
        obs = Fraction(observed_close)
        pre_anchor = self._sg08_anchor
        sg07_snap = self._snapshot_sg07()
        sg08_snap = self._snapshot_sg08()
        try:
            cur_ts = self._advance_ts(as_of_ts)
            self._sg07_last_ts = cur_ts
            pdig = compute_sg08_payload_digest(
                "sg08_observe_stock",
                {
                    "physical_id": phys_id,
                    "round_num": round_num,
                    "observed_close": str(obs),
                    "evidence_digest": evidence_digest.strip(),
                },
            )
            self._validate_sg08_attestation(
                principal_id=principal_id,
                purpose="sg08_observe_stock",
                physical_id=phys_id,
                evidence_digest=evidence_digest,
                payload_digest=pdig,
                as_of_ts=cur_ts,
            )
            x_post = Fraction(acc.post_extraction_stock)
            q_w = Fraction(acc.realized_weather)
            aid = Fraction(acc.credited_live_aid)
            if self.faults.sg08_count_aid_as_growth:
                inferred = obs - x_post - q_w
            else:
                inferred = obs - x_post - q_w - aid

            exp_min = Fraction(acc.lower_growth_min)
            breach: Optional[SG08EnvelopeBreach] = None
            is_breach = inferred < exp_min
            if is_breach:
                bid = f"sg08_breach:{phys_id}:r{round_num}"
                breach = SG08EnvelopeBreach(
                    breach_id=bid,
                    physical_id=phys_id,
                    commons_id=commons_id,
                    round_num=round_num,
                    observed_close=str(obs),
                    post_extraction_stock=acc.post_extraction_stock,
                    realized_weather=acc.realized_weather,
                    credited_live_aid=acc.credited_live_aid,
                    inferred_growth=str(inferred),
                    expected_min_growth=acc.lower_growth_min,
                    evidence_digest=evidence_digest.strip(),
                    principal_id=principal_id.strip(),
                    recorded_at_ts=cur_ts,
                    resolved=False,
                )
                self._sg08_breaches[bid] = breach
                if phys_id in self._sg08_envelopes:
                    self._sg08_envelopes[phys_id] = replace(self._sg08_envelopes[phys_id], quarantined=True)
                else:
                    eco_now = self.tree.state.nodes[commons_id].commons
                    pol_now = self.tree.topology.nodes[commons_id].commons.policy  # type: ignore[union-attr]
                    fv, fg, ft = floor_viability_diagnostic(eco_now, pol_now, Fraction(1), self.faults)  # type: ignore[arg-type]
                    self._sg08_envelopes[phys_id] = RegrowthEnvelope(
                        physical_id=phys_id,
                        node_id=commons_id,
                        epoch=self.store.current_epoch(),
                        alpha="1",
                        configured=False,
                        evidence_digest="",
                        effective_from_round=round_num + 1,
                        revision=0,
                        quarantined=True,
                        floor_viable=fv,
                        floor_growth_min=str(fg),
                        floor_threshold=str(ft),
                    )

            self._sg08_accounting[key] = replace(
                acc,
                inferred_growth=str(inferred),
                observed_close=str(obs),
                breach_recorded=is_breach,
            )
            self.store.persist_side_state(
                self.tree,
                "sg08_envelope_breach" if is_breach else "sg08_stock_observed",
                {
                    "commons_id": commons_id,
                    "physical_id": phys_id,
                    "round_num": round_num,
                    "observed_close": str(obs),
                    "inferred_growth": str(inferred),
                    "expected_min_growth": acc.lower_growth_min,
                    "breach": is_breach,
                },
                sg07_bundle=self._make_sg07_bundle(),
                sg08_bundle=self._make_sg08_bundle(),
                crash_hook=crash_hook,
            )
            return inferred, breach
        except BaseException:
            if not self._handle_post_tx_exception(pre_anchor, sg08_snap):
                self._restore_sg07(sg07_snap)
            raise
