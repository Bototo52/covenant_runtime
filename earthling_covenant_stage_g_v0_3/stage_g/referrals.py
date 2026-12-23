"""SG03-SG05: External referral detection, independence verification, dispatch, acks, and deadline monitor."""
from __future__ import annotations

from dataclasses import dataclass, replace
import hmac
from typing import Any, Callable, Collection, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from stage_f.coupling import HolonTree
from stage_f.holon import Case
from stage_g.codec import (
    AckRecord,
    ReferralRecord,
    ReferralStatus,
    ReferralTrigger,
    canonical_digest_g,
)
from stage_g.faults import StageGFaults
from stage_g.storage import HostStore

__all__ = [
    "ReferralError",
    "DeadlineStatus",
    "InMemoryTransport",
    "ReferralController",
]

DispatchFn = Callable[[ReferralRecord], None]


class ReferralError(PermissionError):
    """Raised when referral routing, independence, or acknowledgment checks fail."""


@dataclass(frozen=True)
class DeadlineStatus:
    """Read-only SG05 deadline view for a pending review case."""
    case_id: str
    node_id: str
    case_kind: str
    waiting_since_round: int
    current_round: int
    due_after_round: int
    overdue: bool
    referral_ids: Tuple[str, ...]
    referral_status: Optional[ReferralStatus]
    acknowledged: bool


class InMemoryTransport:
    """Deterministic in-memory transport recording every dispatched referral."""

    def __init__(self, fail_next: int = 0) -> None:
        self.sent: List[ReferralRecord] = []
        self.fail_next = fail_next

    def __call__(self, referral: ReferralRecord) -> None:
        if self.fail_next > 0:
            self.fail_next -= 1
            raise RuntimeError(f"simulated transport failure for {referral.referral_id}")
        self.sent.append(referral)


def _ledger_and_historical_bar(tree: HolonTree, case: Case) -> Set[str]:
    """Barred parties from ledger `review_exclusions` and historical `case.acts` (without current-round stakes)."""
    since = tree._waiting_since(case)
    if since is None:
        return set()

    barred: Set[str] = set()
    # 1. Static ledger review_exclusions from causal_review records on case.node_id for rounds >= since
    chain = tree.state.records.get(case.node_id, ())
    for rec in chain:
        if rec.round_num < since:
            continue
        for entry in rec.payload.get("causal_review", ()):
            if entry.get("case") == case.kind.value:
                barred.update(entry.get("review_exclusions", ()))

    # 2. Historical participants recorded in case.acts (seats, sources, stake-at-application)
    empty_stakes: Mapping[str, Collection[str]] = {}
    for r, kind, name in case.acts:
        if r < since:
            continue
        if kind == "stake":
            barred.add(name)
        elif kind == "order":
            o = next((o for o in tree.orders if o.order_id == name), None)
            if o is not None:
                barred.update(o.seats)
                barred.update(o.exception_seats)
                if o.exception is not None:
                    barred.add(o.exception.attested_by)
                barred.update(tree._stakeholders(o.node_id, empty_stakes))
                if o.loss_id in tree.losses:
                    barred.update(tree._stakeholders(tree.losses[o.loss_id].jurisdiction, empty_stakes))
        elif kind == "approval":
            a = next((a for a in tree.approvals if a.approval_id == name), None)
            if a is not None:
                barred.update(a.seats)
                barred.add(a.attested_by)
        elif kind == "loss":
            loss = tree.losses.get(name)
            if loss is not None:
                barred.update(loss.attested_sources)
                barred.update(loss.seats)
                barred.update(tree._stakeholders(loss.jurisdiction, empty_stakes))
    return barred


def _current_stakeholders_bar(tree: HolonTree, case: Case) -> Set[str]:
    """Parties holding a current stake in `case.node_id` or any holon referenced by pending `case.acts`."""
    barred: Set[str] = set(tree._stakeholders(case.node_id))
    since = tree._waiting_since(case)
    if since is None:
        return barred
    for r, kind, name in case.acts:
        if r < since:
            continue
        if kind == "order":
            o = next((o for o in tree.orders if o.order_id == name), None)
            if o is not None:
                barred.update(tree._stakeholders(o.node_id))
                if o.loss_id in tree.losses:
                    barred.update(tree._stakeholders(tree.losses[o.loss_id].jurisdiction))
        elif kind == "loss":
            loss = tree.losses.get(name)
            if loss is not None:
                barred.update(tree._stakeholders(loss.jurisdiction))
    return barred


def compute_barred_set(tree: HolonTree, case: Case, faults: StageGFaults = StageGFaults()) -> Set[str]:
    """Combine ledger/historical exclusions and current stakeholders per SG04 & Amendment 3 section 4."""
    barred: Set[str] = set()
    if not faults.route_to_barred_recipient:
        barred |= _ledger_and_historical_bar(tree, case)
    if not faults.skip_current_stake_check:
        barred |= _current_stakeholders_bar(tree, case)
    if not faults.route_to_barred_recipient and not faults.skip_current_stake_check:
        # Guarantee full parity with Stage F's review_eligibility barred set
        barred |= set(tree.review_eligibility(case.case_id, ())["barred"])
    return barred


def _find_case(tree: HolonTree, case_id: str) -> Optional[Case]:
    return tree._find_case(case_id, open_only=False)


class ReferralController:
    """Host-side SG03-SG05 controller for referral outbox generation, dispatch, acks, and deadlines."""

    def __init__(
        self,
        store: HostStore,
        transport: Optional[DispatchFn] = None,
        faults: StageGFaults = StageGFaults(),
    ) -> None:
        self.store = store
        self.transport: DispatchFn = transport if transport is not None else InMemoryTransport()
        self.faults = faults

    def select_recipient(
        self,
        tree: HolonTree,
        case: Case,
        external_recipients: Sequence[str],
    ) -> Tuple[Optional[str], Tuple[str, ...]]:
        """Select the first independent external recipient, or None if none are eligible."""
        barred = compute_barred_set(tree, case, self.faults)
        if not self.faults.route_to_barred_recipient and not self.faults.drop_review_bar_on_handoff:
            barred |= set(self.store.load_review_bars().get(case.case_id, ()))
        barred_tuple = tuple(sorted(barred))
        seen: Set[str] = set()
        for raw in external_recipients:
            cand = raw.strip()
            if not cand or cand in seen:
                continue
            seen.add(cand)
            if cand not in barred:
                return cand, barred_tuple
        return None, barred_tuple

    def _make_referral(
        self,
        tree: HolonTree,
        case: Case,
        trigger: ReferralTrigger,
        as_of_round: int,
        due_after_round: int,
        external_recipients: Sequence[str],
        existing_count: int,
    ) -> ReferralRecord:
        recipient, barred_snapshot = self.select_recipient(tree, case, external_recipients)
        status = (
            ReferralStatus.PENDING_DISPATCH
            if recipient is not None
            else ReferralStatus.ESCALATION_UNROUTABLE
        )
        seq_num = existing_count + 1
        referral_id = f"ref:{case.case_id}:{trigger.value}:r{as_of_round}:{seq_num}"
        referral_digest = canonical_digest_g({
            "referral_id": referral_id,
            "case_id": case.case_id,
            "node_id": case.node_id,
            "trigger": trigger.value,
            "as_of_round": as_of_round,
            "due_after_round": due_after_round,
            "barred_snapshot": list(barred_snapshot),
            "recipient_id": recipient,
        })
        return ReferralRecord(
            referral_id=referral_id,
            case_id=case.case_id,
            node_id=case.node_id,
            trigger=trigger,
            as_of_round=as_of_round,
            due_after_round=due_after_round,
            barred_snapshot=barred_snapshot,
            recipient_id=recipient,
            status=status,
            referral_digest=referral_digest,
        )

    def build_round_referrals(
        self,
        tree: HolonTree,
        authorized_roster: Collection[str],
        external_recipients: Sequence[str],
        quorum: int = 2,
        include_overflow: bool = True,
    ) -> List[ReferralRecord]:
        """Determine new SG03 referrals to persist atomically with the round or roster update."""
        round_num = tree.state.round_num
        if round_num is None:
            return []

        existing = self.store.load_referrals()
        count = len(existing)
        # Active referrals keyed by (case_id, trigger, due_after_round) prevent duplicate spam
        # while allowing an ESCALATION_UNROUTABLE case to route once an eligible recipient is configured.
        active_keys: Set[Tuple[str, ReferralTrigger, int]] = {
            (r.case_id, r.trigger, r.due_after_round)
            for r in existing
            if r.status is not ReferralStatus.ESCALATION_UNROUTABLE
        }
        unroutable_keys: Set[Tuple[str, ReferralTrigger, int]] = {
            (r.case_id, r.trigger, r.due_after_round)
            for r in existing
            if r.status is ReferralStatus.ESCALATION_UNROUTABLE
        }

        created: List[ReferralRecord] = []

        def maybe_add(case: Case, trigger: ReferralTrigger, due_after: int) -> None:
            nonlocal count
            key = (case.case_id, trigger, due_after)
            if key in active_keys:
                return
            candidate_rec, _ = self.select_recipient(tree, case, external_recipients)
            if key in unroutable_keys and candidate_rec is None:
                # Already recorded as ESCALATION_UNROUTABLE for this review window
                return
            ref = self._make_referral(tree, case, trigger, round_num, due_after, external_recipients, count)
            count += 1
            created.append(ref)
            if ref.status is ReferralStatus.ESCALATION_UNROUTABLE:
                unroutable_keys.add(key)
            else:
                active_keys.add(key)

        # 1. SG03 Panel Exhaustion via Stage F's review_eligibility()
        for case, overdue in tree.review_queue():
            persisted_bars = set(self.store.load_review_bars().get(case.case_id, ())) if not self.faults.drop_review_bar_on_handoff else set()
            effective_roster = tuple(m for m in authorized_roster if m not in persisted_bars)
            elig = tree.review_eligibility(case.case_id, effective_roster, quorum=quorum)
            if elig["escalate_now"]:
                if self.faults.delay_exhaustion_referral_until_overdue and not overdue:
                    continue
                due_after = int(elig["referral"]["due_after_round"])
                maybe_add(case, ReferralTrigger.PANEL_EXHAUSTED, due_after)

        # 2. SG03 Computational Overflow (>12 admissible orders) from latest ledger causal_review
        if include_overflow and not self.faults.drop_overflow_referral:
            for node_id in sorted(tree.topology.nodes):
                chain = tree.state.records.get(node_id, ())
                if not chain:
                    continue
                latest = chain[-1]
                if latest.round_num != round_num:
                    continue
                for entry in latest.payload.get("causal_review", ()):
                    if not entry.get("escalated"):
                        continue
                    kind_val = entry.get("case")
                    # Locate the matching open/closed case waiting for review on this node
                    state_node = tree.state.nodes[node_id]
                    match_case = next(
                        (
                            c
                            for c in state_node.open_cases + state_node.closed_cases
                            if c.kind.value == kind_val and tree._waiting_since(c) is not None
                        ),
                        None,
                    )
                    if match_case is None:
                        continue
                    since = tree._waiting_since(match_case)
                    assert since is not None
                    maybe_add(match_case, ReferralTrigger.COMPUTATIONAL_OVERFLOW, match_case.due_after(since))

        return created

    def dispatch_pending(self, current_round: Optional[int] = None) -> List[ReferralRecord]:
        """Deliver all PENDING_DISPATCH outbox referrals through the configured transport."""
        dispatched: List[ReferralRecord] = []
        pending = self.store.load_referrals(status=ReferralStatus.PENDING_DISPATCH)
        for ref in pending:
            self.transport(ref)
            next_status = (
                ReferralStatus.ACKNOWLEDGED
                if self.faults.treat_dispatch_as_acknowledged
                else ReferralStatus.DISPATCHED
            )
            updated = replace(ref, status=next_status)
            self.store.update_referral(
                updated,
                "referral_dispatched",
                current_round if current_round is not None else ref.as_of_round,
                {
                    "referral_id": updated.referral_id,
                    "case_id": updated.case_id,
                    "recipient_id": updated.recipient_id,
                    "referral_digest": updated.referral_digest,
                    "status": updated.status,
                },
            )
            dispatched.append(updated)
        return dispatched

    def acknowledge_referral(
        self,
        tree: HolonTree,
        referral_id: str,
        recipient_id: str,
        referral_digest: str,
        note: str = "acknowledged",
    ) -> AckRecord:
        """Record a digest-bound acknowledgment from an independent external recipient (SG04)."""
        if not note or not note.strip():
            raise ValueError("acknowledgment requires a non-empty note")
        all_refs = self.store.load_referrals()
        ref = next((r for r in all_refs if r.referral_id == referral_id), None)
        if ref is None:
            raise ValueError(f"unknown referral_id: {referral_id!r}")
        if ref.status is ReferralStatus.ESCALATION_UNROUTABLE:
            raise ReferralError(f"cannot acknowledge unroutable referral {referral_id!r}")
        if ref.status is ReferralStatus.ACKNOWLEDGED:
            raise ValueError(f"referral {referral_id!r} is already acknowledged")
        if ref.recipient_id != recipient_id:
            raise ReferralError(
                f"acknowledgment recipient {recipient_id!r} does not match designated recipient {ref.recipient_id!r}"
            )

        # Re-verify independence at acknowledgment time (both snapshot and current stakes)
        case = _find_case(tree, ref.case_id)
        if case is not None:
            current_bar = compute_barred_set(tree, case, self.faults)
            if recipient_id in current_bar:
                raise ReferralError(f"recipient {recipient_id!r} is barred from acknowledging {ref.case_id!r}")
        if not self.faults.route_to_barred_recipient and recipient_id in ref.barred_snapshot:
            raise ReferralError(f"recipient {recipient_id!r} appears in barred_snapshot for {ref.case_id!r}")

        if not self.faults.accept_mismatched_ack_digest:
            if not hmac.compare_digest(referral_digest, ref.referral_digest):
                raise ReferralError(
                    f"acknowledgment referral_digest mismatch for {referral_id!r}"
                )

        ack_round = tree.state.round_num or ref.as_of_round
        existing_acks = self.store.load_acks()
        ack_id = f"ack:{referral_id}:{len(existing_acks) + 1}"
        clean_note = note.strip()
        ack_digest = canonical_digest_g({
            "ack_id": ack_id,
            "referral_id": referral_id,
            "referral_digest": referral_digest,
            "recipient_id": recipient_id,
            "acknowledged_round": ack_round,
            "note": clean_note,
        })
        ack = AckRecord(
            ack_id=ack_id,
            referral_id=referral_id,
            referral_digest=referral_digest,
            recipient_id=recipient_id,
            acknowledged_round=ack_round,
            note=clean_note,
            ack_digest=ack_digest,
        )
        updated_ref = replace(ref, status=ReferralStatus.ACKNOWLEDGED)
        self.store.record_acknowledgment(ack, updated_ref)
        return ack

    def monitor_deadlines(self, tree: HolonTree) -> Tuple[DeadlineStatus, ...]:
        """Read-only SG05 monitor over all pending review cases and their referral/ack states."""
        current_round = tree.state.round_num or 0
        all_refs = self.store.load_referrals()
        all_acks = self.store.load_acks()
        ack_ref_ids = {a.referral_id for a in all_acks}

        statuses: List[DeadlineStatus] = []
        for case, overdue in tree.review_queue():
            since = tree._waiting_since(case)
            assert since is not None
            due = case.due_after(since)
            case_refs = [r for r in all_refs if r.case_id == case.case_id]
            latest_status = case_refs[-1].status if case_refs else None
            # A referral counts as genuinely acknowledged only when backed by an AckRecord
            # (unless the SG04 fault treat_dispatch_as_acknowledged marks status ACKNOWLEDGED).
            acknowledged = any(
                r.status is ReferralStatus.ACKNOWLEDGED and (
                    r.referral_id in ack_ref_ids or self.faults.treat_dispatch_as_acknowledged
                )
                for r in case_refs
            )
            statuses.append(
                DeadlineStatus(
                    case_id=case.case_id,
                    node_id=case.node_id,
                    case_kind=case.kind.value,
                    waiting_since_round=since,
                    current_round=current_round,
                    due_after_round=due,
                    overdue=overdue,
                    referral_ids=tuple(r.referral_id for r in case_refs),
                    referral_status=latest_status,
                    acknowledged=acknowledged,
                )
            )
        return tuple(statuses)
