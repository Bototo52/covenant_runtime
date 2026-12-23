"""Unified Stage G v0.1 host orchestrator wrapping frozen Stage F v0.24 HolonTree."""
from __future__ import annotations

from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from types import MappingProxyType
from typing import Any, Callable, Collection, List, Mapping, Optional, Sequence, Tuple

from stage_b.verification import PanelVote
from stage_f.coupling import (
    CompletedReview,
    ContinuityException,
    EffectApproval,
    HolonTree,
    LossRecord,
    PanelOrder,
    RoundReport,
    Withdrawal,
)
from stage_f.holon import NodeRoundInput
from stage_f.ledger import RootCheckpoint, canonical_digest
from stage_f.recognition import EntityKey, vote_terms
from stage_g.codec import (
    AckRecord,
    HostAuditEntry,
    ReferralRecord,
    ReferralStatus,
    verify_audit_chain,
)
from stage_g.faults import StageGFaults
from stage_g.recovery import RecoveredState, RecoveryError, lookup_replay, recover_host
from stage_g.referrals import (
    DeadlineStatus,
    DispatchFn,
    InMemoryTransport,
    ReferralController,
    ReferralError,
)
import inspect
from stage_g.storage import CrashHook, DurableSync, HostStore
from stage_g.codec import canonical_digest_g, loads
from stage_g.topology import (
    AffectedOrderDisposition,
    HandoffReceipt,
    PanelApproval,
    TopologyHandoffError,
    TopologyHandoffPlan,
    collect_pre_handoff_review_bars,
    compute_projected_settlement,
    compute_state_digest,
    rebuild_tree_from_parent_map,
    parent_map_from_tree,
    reparent_tree,
    validate_handoff,
)

__all__ = ["StageGHost"]


class StageGHost:
    """Crash-safe durable host and SG03-SG05 referral controller over an unmodified Stage F HolonTree."""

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
    ) -> None:
        self.tree = tree
        self.store = store
        self.authorized_roster: Tuple[str, ...] = tuple(sorted(set(authorized_roster)))
        self.external_recipients: Tuple[str, ...] = tuple(external_recipients)
        self.quorum = quorum
        self.faults = faults
        self.referrals = ReferralController(store, transport=transport, faults=faults)
        self.recovered = recovered
        self.boot_dispatch_error: Optional[Exception] = None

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
    ) -> "StageGHost":
        """Open (or cold-boot recover) a StageGHost, verify anchors/chains, and drain pending outbox rows."""
        store = HostStore(db_path, checkpoint_path, faults=faults, sync=sync)
        try:
            recovered = recover_host(tree_factory, store, faults=faults)
        except BaseException:
            store.close()
            raise
        host = cls(
            tree=recovered.tree,
            store=store,
            authorized_roster=authorized_roster,
            external_recipients=external_recipients,
            transport=transport,
            quorum=quorum,
            faults=faults,
            recovered=recovered,
        )
        # Re-dispatch any PENDING_DISPATCH outbox entries left from a crash after DB commit.
        # Transport outages must NOT block cold boot: durable pending referrals remain queued for retry.
        try:
            host.referrals.dispatch_pending(current_round=host.tree.state.round_num)
        except Exception as exc:
            host.boot_dispatch_error = exc
        return host

    def close(self) -> None:
        self.store.close()

    @property
    def checkpoint(self) -> RootCheckpoint:
        return self.tree.checkpoint()

    # -- SG05 planted fault helper (never runs when reset_clock_on_referral_or_ack is False) ----------

    def _fault_shift_case_clock(self, case_id: str) -> None:
        """SG05 planted fault: shift a case's latest event and acts forward by +1 round."""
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

    # -- Core round execution (SG01 + SG02 + SG03 + SG04) ---------------------------------------------

    def run_round(
        self,
        round_num: int,
        inputs: Mapping[str, NodeRoundInput],
        transaction_id: Optional[str] = None,
        crash_hook: Optional[CrashHook] = None,
    ) -> RoundReport:
        """Execute a round atomically, persist state + outbox referrals, and dispatch externally."""
        replayed = lookup_replay(
            self.store, self.tree, round_num, inputs, transaction_id=transaction_id, faults=self.faults
        )
        if replayed is not None:
            # Drain any pending outbox referrals on idempotent retry without mutating settled state
            self.referrals.dispatch_pending(current_round=self.tree.state.round_num)
            return replayed

        prev_state = self.tree._state
        report = self.tree.run_round(round_num, inputs, transaction_id=transaction_id)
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

        try:
            self.store.commit_round(self.tree, referrals=queued_referrals, crash_hook=crash_hook)
        except BaseException:
            # If DB commit rolled back before publishing, restore in-memory tree state cleanly
            if self.store.last_committed_round() < round_num:
                self.tree._state = prev_state
            raise

        self.referrals.dispatch_pending(current_round=round_num)
        return report

    # -- Roster & external recipient updates (SG03 + SG04) --------------------------------------------

    def update_roster(self, authorized_roster: Collection[str]) -> List[ReferralRecord]:
        """Update the host's local authorized roster and immediately trigger any newly exhausted referrals."""
        self.authorized_roster = tuple(sorted(set(authorized_roster)))
        queued = self.referrals.build_round_referrals(
            self.tree,
            self.authorized_roster,
            self.external_recipients,
            quorum=self.quorum,
            include_overflow=False,
        )
        if self.faults.reset_clock_on_referral_or_ack and queued:
            for ref in queued:
                self._fault_shift_case_clock(ref.case_id)
        self.store.persist_side_state(
            self.tree,
            "roster_updated",
            {"authorized_roster": list(self.authorized_roster), "referrals_queued": [r.referral_id for r in queued]},
            referrals=queued,
        )
        self.referrals.dispatch_pending(current_round=self.tree.state.round_num)
        return queued

    def update_external_recipients(self, external_recipients: Sequence[str]) -> List[ReferralRecord]:
        """Update designated external recipients and route any previously unroutable open cases."""
        self.external_recipients = tuple(external_recipients)
        queued = self.referrals.build_round_referrals(
            self.tree,
            self.authorized_roster,
            self.external_recipients,
            quorum=self.quorum,
            include_overflow=True,
        )
        self.store.persist_side_state(
            self.tree,
            "external_recipients_updated",
            {
                "external_recipients": list(self.external_recipients),
                "referrals_queued": [r.referral_id for r in queued],
            },
            referrals=queued,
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
        """Record a digest-bound acknowledgment from an external recipient (SG04)."""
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
            )
        return ack

    def monitor_deadlines(self) -> Tuple[DeadlineStatus, ...]:
        """Read-only SG05 deadline view across all open review cases."""
        return self.referrals.monitor_deadlines(self.tree)

    # -- Durable proxies for post-round Stage F governance decisions ----------------------------------

    def register_loss(self, *args: Any, **kwargs: Any) -> LossRecord:
        rec = self.tree.register_loss(*args, **kwargs)
        self.store.persist_side_state(self.tree, "loss_registered", {"loss_id": rec.loss_id, "digest": rec.digest})
        return rec

    def attach_loss_evidence(self, *args: Any, **kwargs: Any) -> LossRecord:
        rec = self.tree.attach_loss_evidence(*args, **kwargs)
        self.store.persist_side_state(self.tree, "loss_evidence_attached", {"loss_id": rec.loss_id, "digest": rec.digest})
        return rec

    def amend_loss_ceiling(self, *args: Any, **kwargs: Any) -> LossRecord:
        rec = self.tree.amend_loss_ceiling(*args, **kwargs)
        self.store.persist_side_state(self.tree, "loss_amended", {"loss_id": rec.loss_id, "digest": rec.digest})
        return rec

    def approve_effect(self, *args: Any, **kwargs: Any) -> EffectApproval:
        app = self.tree.approve_effect(*args, **kwargs)
        self.store.persist_side_state(
            self.tree, "effect_approved", {"approval_id": app.approval_id, "digest": app.digest}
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
        from stage_f.coupling import _panel_seats
        barred_set = set(bars)
        violators = sorted(barred_set & set(_panel_seats(votes)))
        if violators:
            raise ValueError(
                f"SG06 monotone review bar: actors {violators} are permanently barred from {route} on case {case_id!r}"
            )

    def issue_panel_order(self, *args: Any, **kwargs: Any) -> PanelOrder:
        bound = inspect.signature(self.tree.issue_panel_order).bind(*args, **kwargs)
        case_id = bound.arguments.get("case_id")
        votes = bound.arguments.get("votes", ())
        if isinstance(case_id, str) and votes:
            self._check_persisted_review_bars(case_id, votes, route="panel_order")
        order = self.tree.issue_panel_order(*args, **kwargs)
        self.store.persist_side_state(
            self.tree, "panel_order_issued", {"order_id": order.order_id, "digest": order.digest}
        )
        return order

    def withdraw_order(self, *args: Any, **kwargs: Any) -> Withdrawal:
        wd = self.tree.withdraw_order(*args, **kwargs)
        self.store.persist_side_state(self.tree, "order_withdrawn", {"digest": wd.digest})
        return wd

    def complete_review(
        self,
        case_id: str,
        outcome: str,
        votes: Sequence[PanelVote],
        authorized: Collection[str],
    ) -> CompletedReview:
        """Close a review independently through Stage F and persist durably (SG05 non-bypass)."""
        if self.faults.allow_local_fallback_on_timeout:
            # SG05 planted fault: allow a barred local panel to close an overdue unacknowledged referral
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
                        )
                        return done

        self._check_persisted_review_bars(case_id, votes, route="complete_review")
        done = self.tree.complete_review(case_id, outcome, votes, authorized)
        self.store.persist_side_state(
            self.tree,
            "review_completed",
            {"case_id": case_id, "voters": list(done.voters), "digest": done.digest},
        )
        return done

    def _check_new_authority_preservation(self, node_id: str, auth: Any) -> None:
        """Refuse attaching a new SharedAuthority if anyone already recognized or counted under `node_id` would lose preservation."""
        from stage_b.models import NeedClass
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

    def ensure_authority(
        self,
        node_id: str,
        quorum: Optional[int] = None,
        initial_reviews: Sequence[Any] = (),
    ) -> Any:
        """Attach and durably persist a node's first Stage F SharedAuthority recognition log atomically.

        All `initial_reviews` (each a dict of kwargs or a tuple/list of positional args for
        `SharedAuthority.review()`) are applied on a staged log before attaching. If anyone
        already recognized or counted under `node_id` would lose preservation or floor, the
        call raises `ValueError` and leaves no recognition log attached or persisted.
        """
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
        from stage_f.recognition import SharedAuthority
        q = self.quorum if quorum is None else quorum
        auth = SharedAuthority(node_id, quorum=q)
        for spec in initial_reviews:
            if isinstance(spec, Mapping):
                auth.review(**spec)
            else:
                auth.review(*spec)
        self._check_new_authority_preservation(node_id, auth)
        object.__setattr__(holon, "authority", auth)
        try:
            self.store.persist_side_state(
                self.tree,
                "authority_created",
                {"node_id": node_id, "quorum": q, "initial_review_count": len(auth.log)},
            )
        except BaseException:
            object.__setattr__(holon, "authority", None)
            raise
        return auth

    def review_recognition(self, node_id: str, *args: Any, **kwargs: Any) -> Any:
        """Run Stage F SharedAuthority.review() on `node_id` (guarding first-log creation) and persist."""
        if node_id not in self.tree.topology.nodes:
            raise ValueError(f"unknown holon node_id: {node_id!r}")
        holon = self.tree.topology.nodes[node_id]
        if holon.commons is None:
            raise ValueError(f"holon {node_id!r} has no commons and cannot hold a recognition log")
        if holon.authority is not None:
            dec = holon.authority.review(*args, **kwargs)
            self.store.persist_side_state(
                self.tree,
                "recognition_reviewed",
                {"node_id": node_id, "decision_id": dec.decision_id, "obligation_id": dec.obligation_id},
            )
            return dec
        from stage_f.recognition import SharedAuthority
        auth = SharedAuthority(node_id, quorum=self.quorum)
        dec = auth.review(*args, **kwargs)
        self._check_new_authority_preservation(node_id, auth)
        object.__setattr__(holon, "authority", auth)
        try:
            self.store.persist_side_state(
                self.tree,
                "recognition_reviewed",
                {
                    "node_id": node_id,
                    "decision_id": dec.decision_id,
                    "obligation_id": dec.obligation_id,
                    "authority_created": True,
                },
            )
        except BaseException:
            object.__setattr__(holon, "authority", None)
            raise
        return dec

    def persist_recognition(self, note: str = "recognition_updated") -> HostAuditEntry:
        """Persist changes made directly on Holon SharedAuthority instances."""
        return self.store.persist_side_state(self.tree, note, {"note": note})

    def verify_host(self) -> List[str]:
        """Verify Stage F ledger chains against external anchor AND Stage G host audit chain."""
        problems: List[str] = []
        anchor = self.store.read_checkpoint(self.tree.topology.version, self.tree.topology.root_id)
        if anchor is None:
            problems.append("missing external RootCheckpoint")
        else:
            problems.extend(self.tree.problems(anchor))
        problems.extend(verify_audit_chain(self.store.load_audit_chain()))
        return problems

    def apply_topology_handoff(
        self,
        plan: TopologyHandoffPlan,
        approvals: Sequence[PanelApproval],
        transaction_id: str,
        crash_hook: Optional[CrashHook] = None,
        dry_run_inputs: Optional[Mapping[str, NodeRoundInput]] = None,
    ) -> HandoffReceipt:
        import hmac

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

        existing = self.store.get_handoff(transaction_id)
        if existing is not None:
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
            faults=self.faults,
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
                old_tree, plan.moved_holon_id, plan.new_parent_id, dry_run_inputs, set_aside_orders=set_aside_orders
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
            from stage_g.codec import ReferralTrigger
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
