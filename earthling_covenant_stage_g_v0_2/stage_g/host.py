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
from stage_g.storage import CrashHook, DurableSync, HostStore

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

    def issue_panel_order(self, *args: Any, **kwargs: Any) -> PanelOrder:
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

        done = self.tree.complete_review(case_id, outcome, votes, authorized)
        self.store.persist_side_state(
            self.tree,
            "review_completed",
            {"case_id": case_id, "voters": list(done.voters), "digest": done.digest},
        )
        return done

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
