"""SG06: Versioned topology handoff (re-parent only) over unmodified Stage F v0.25 (RC4)."""
from __future__ import annotations

from dataclasses import dataclass, replace
from fractions import Fraction
import hmac
from types import MappingProxyType
from typing import Any, Collection, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from stage_b.models import NeedClass
from stage_b.verification import PanelVote
from stage_d.sanctions import evaluate_sanction_panel
from stage_f.coupling import HolonTree, PanelOrder, TreeState, Withdrawal, _panel_seats
from stage_f.holon import Case, Holon, NodeRoundInput
from stage_f.recognition import RecognitionStatus, SharedAuthority
from stage_g.codec import canonical_digest_g, dumps, loads, restore_tree, snapshot_tree
from stage_g.faults import StageGFaults

__all__ = [
    "TopologyHandoffError",
    "VALID_DISPOSITION_STATUSES",
    "AffectedOrderDisposition",
    "PanelApproval",
    "TopologyHandoffPlan",
    "EpochRecord",
    "HandoffReceipt",
    "parent_map_from_tree",
    "reparent_tree",
    "rebuild_tree_from_parent_map",
    "required_approval_holons",
    "compute_handoff_digest",
    "compute_state_digest",
    "compute_projected_settlement",
    "detect_affected_orders",
    "collect_pre_handoff_review_bars",
    "validate_handoff",
]

VALID_DISPOSITION_STATUSES = frozenset({
    "still_applies",
    "set_aside_for_independent_review",
})


class TopologyHandoffError(RuntimeError):
    """Fail-closed error raised when a topology handoff violates SG06 invariants."""


@dataclass(frozen=True)
class AffectedOrderDisposition:
    """Explicit disposition for an affected PanelOrder (strict two-status enum)."""
    order_id: str
    node_id: str
    reason: str
    status: str = "set_aside_for_independent_review"


@dataclass(frozen=True)
class PanelApproval:
    """Independent panel approval over the canonical handoff_digest using real PanelVotes."""
    holon_id: str
    voters: Tuple[str, ...]
    handoff_digest: str
    votes: Tuple[PanelVote, ...] = ()


@dataclass(frozen=True)
class TopologyHandoffPlan:
    """Declarative re-parenting handoff plan (SG06 RC4)."""
    moved_holon_id: str
    old_parent_id: str
    new_parent_id: str
    projected_settlement: Mapping[str, Any]
    discontinued_recognitions: Tuple[str, ...] = ()
    affected_orders: Tuple[AffectedOrderDisposition, ...] = ()
    recognition_verified_by_stage_f: bool = True
    note: str = ""


@dataclass(frozen=True)
class EpochRecord:
    epoch: int
    topology_version: str
    root_id: str
    parent_map: Mapping[str, Optional[str]]
    epoch_base_round: int
    epoch_end_round: Optional[int]
    terminal_root_hash: Optional[str]
    handoff_digest: Optional[str]
    sealed: bool


@dataclass(frozen=True)
class HandoffReceipt:
    transaction_id: str
    from_epoch: int
    to_epoch: int
    from_topology_version: str
    to_topology_version: str
    handoff_digest: str
    affected_orders_referred: Tuple[str, ...]
    outbox_path_map: Mapping[str, Tuple[str, str]]
    exhausted_case_referrals: Tuple[str, ...]
    host_projected_settlement: Mapping[str, Any] = MappingProxyType({})


def parent_map_from_tree(tree: HolonTree) -> Dict[str, Optional[str]]:
    pmap: Dict[str, Optional[str]] = {tree.topology.root_id: None}
    for parent_id, kids in tree.topology.children.items():
        for kid in kids:
            pmap[kid] = parent_id
    return pmap


def rebuild_tree_from_parent_map(
    base_tree: HolonTree,
    parent_map: Mapping[str, Optional[str]],
) -> HolonTree:
    children_by_parent: Dict[str, List[str]] = {nid: [] for nid in parent_map}
    root_id: Optional[str] = None
    for nid, pid in parent_map.items():
        if pid is None:
            root_id = nid
        else:
            children_by_parent[pid].append(nid)
    if root_id is None:
        raise TopologyHandoffError("parent_map has no root node")

    def _build_holon(nid: str) -> Holon:
        orig = base_tree.topology.nodes[nid]
        new_kids = tuple(_build_holon(cid) for cid in children_by_parent[nid])
        return replace(orig, children=new_kids)

    return HolonTree(_build_holon(root_id), faults=base_tree.faults)


def reparent_tree(
    tree: HolonTree,
    moved_holon_id: str,
    new_parent_id: str,
    *,
    drop_state_fault: bool = False,
    reset_clock_fault: bool = False,
    rewrite_order_fault: bool = False,
    set_aside_orders: Sequence[Tuple[str, str]] = (),
) -> HolonTree:
    pmap = parent_map_from_tree(tree)
    pmap[moved_holon_id] = new_parent_id
    new_tree = rebuild_tree_from_parent_map(tree, pmap)

    new_tree.orders = list(tree.orders)
    if rewrite_order_fault and new_tree.orders:
        new_tree.orders[0] = replace(new_tree.orders[0], node_id=new_parent_id)

    new_tree.reviews = list(tree.reviews)
    new_tree.losses = dict(tree.losses)
    new_tree.approvals = list(tree.approvals)
    new_tree.withdrawals = dict(tree.withdrawals)

    cur_round = tree.state.round_num or 0
    for oid, hdigest in set_aside_orders:
        if oid not in new_tree.withdrawals:
            new_tree.withdrawals[oid] = Withdrawal(
                round_num=cur_round,
                reason=f"sg06_set_aside_for_independent_review:{hdigest}",
                voters=(),
                digest=hdigest,
            )

    if drop_state_fault:
        new_tree.losses = {}
        new_tree.withdrawals = {}

    old_state = tree.state
    new_nodes = dict(old_state.nodes)
    if reset_clock_fault:
        for nid, nstate in list(new_nodes.items()):
            shifted_open = []
            for c in nstate.open_cases:
                if c.events:
                    shifted_open.append(
                        replace(
                            c,
                            events=tuple(r + 1 for r in c.events),
                            acts=tuple((r + 1, k, n) for r, k, n in c.acts),
                        )
                    )
                else:
                    shifted_open.append(c)
            new_nodes[nid] = replace(nstate, open_cases=tuple(shifted_open))

    fresh_records = MappingProxyType({nid: () for nid in new_tree.topology.nodes})
    new_tree._state = TreeState(
        round_num=old_state.round_num,
        nodes=MappingProxyType(new_nodes),
        records=fresh_records,
        input_digest=old_state.input_digest,
        transaction_id=old_state.transaction_id,
        report=old_state.report,
        participants=old_state.participants,
        lapsed=old_state.lapsed,
    )
    return new_tree


def _clone_tree_isolated(tree: HolonTree) -> HolonTree:
    """Create a fully isolated deep clone of `tree` via the lossless Stage G snapshot codec."""
    def _fresh_holon(nid: str) -> Holon:
        orig = tree.topology.nodes[nid]
        kids = tuple(_fresh_holon(cid) for cid in tree.topology.children[nid])
        auth = SharedAuthority(nid) if orig.authority is not None else None
        return Holon(node_id=nid, children=kids, commons=orig.commons, authority=auth)
    cloned = HolonTree(_fresh_holon(tree.topology.root_id), faults=tree.faults)
    restore_tree(cloned, loads(dumps(snapshot_tree(tree))))
    return cloned


def compute_projected_settlement(
    tree: HolonTree,
    moved_holon_id: str,
    new_parent_id: str,
    dry_run_inputs: Mapping[str, NodeRoundInput],
    set_aside_orders: Sequence[Tuple[str, str]] = (),
    *,
    sg07_records: Optional[Mapping[str, Any]] = None,
    sg07_cases: Optional[Mapping[str, Any]] = None,
    sg07_grants: Optional[Mapping[str, Any]] = None,
    as_of_ts: int = 0,
    external_recipients: Sequence[str] = (),
    quorum: int = 2,
    faults: StageGFaults = StageGFaults(),
    sg08_context: Optional[Mapping[str, Any]] = None,
) -> Tuple[Dict[str, Any], Any]:
    """Run an isolated dry-run of the next round using the shared SG07 prospective step (B2)."""
    next_round = (tree.state.round_num or 0) + 1
    trial_copy = _clone_tree_isolated(tree)
    trial_new = reparent_tree(
        trial_copy, moved_holon_id, new_parent_id, set_aside_orders=set_aside_orders
    )
    if sg07_records is not None and sg07_cases is not None and sg07_grants is not None:
        import copy as _copy
        from stage_g.independence import (
            apply_prospective_sg07_step,
            sg07_effective_context,
        )
        sim_recs = _copy.deepcopy(dict(sg07_records))
        sim_cases = _copy.deepcopy(dict(sg07_cases))
        sim_grants = _copy.deepcopy(dict(sg07_grants))
        apply_prospective_sg07_step(
            trial_new,
            dry_run_inputs,
            next_round,
            as_of_ts,
            records=sim_recs,
            cases=sim_cases,
            grants=sim_grants,
            external_recipients=external_recipients,
            quorum=quorum,
            faults=faults,
            skip_sweep=faults.sg07_skip_proposed_handoff_sweep,
            skip_clocks=(faults.sg07_skip_proposed_handoff_sweep or faults.sg07_skip_clock_in_handoff_preview),
        )
        with sg07_effective_context(trial_new, sim_recs, sim_cases, sim_grants, as_of_ts, faults=faults):
            if sg08_context is not None:
                from stage_g.ecology import sg08_isolated_round_context
                with sg08_isolated_round_context(
                    trial_new,
                    round_num=next_round,
                    epoch=int(sg08_context["epoch"]),
                    envelopes=sg08_context["envelopes"],
                    physical_ids=sg08_context["physical_ids"],
                    eligible_aid_by_commons=sg08_context.get("eligible_aid_by_commons", {}),
                    accounting_out={},
                    aid_allocations_out={},
                    unresolved_breach_phys_ids=sg08_context.get("unresolved_breach_phys_ids", ()),
                    faults=faults,
                ):
                    trial_report = trial_new.run_round(next_round, dry_run_inputs, transaction_id=f"dry-run-{next_round}")
            else:
                trial_report = trial_new.run_round(next_round, dry_run_inputs, transaction_id=f"dry-run-{next_round}")
    else:
        if sg08_context is not None:
            from stage_g.ecology import sg08_isolated_round_context
            with sg08_isolated_round_context(
                trial_new,
                round_num=next_round,
                epoch=int(sg08_context["epoch"]),
                envelopes=sg08_context["envelopes"],
                physical_ids=sg08_context["physical_ids"],
                eligible_aid_by_commons=sg08_context.get("eligible_aid_by_commons", {}),
                accounting_out={},
                aid_allocations_out={},
                unresolved_breach_phys_ids=sg08_context.get("unresolved_breach_phys_ids", ()),
                faults=faults,
            ):
                trial_report = trial_new.run_round(next_round, dry_run_inputs, transaction_id=f"dry-run-{next_round}")
        else:
            trial_report = trial_new.run_round(next_round, dry_run_inputs, transaction_id=f"dry-run-{next_round}")
    projection: Dict[str, Any] = {}
    if tree.state.report is not None:
        for nid in sorted(trial_report.nodes):
            before_n = tree.state.report.nodes.get(nid)
            after_n = trial_report.nodes[nid]
            before_p = {k: str(w.preservation) for k, w in before_n.awards.items()} if before_n else {}
            after_p = {k: str(w.preservation) for k, w in after_n.awards.items()}
            if before_p == after_p:
                projection[nid] = "unchanged"
            else:
                projection[nid] = {
                    k: f"{before_p.get(k, '0')}->{after_p.get(k, '0')}"
                    for k in sorted(set(before_p) | set(after_p))
                }
    return projection, trial_report


def required_approval_holons(
    tree: HolonTree,
    moved_holon_id: str,
    old_parent_id: str,
    new_parent_id: str,
) -> Tuple[str, ...]:
    old_anc = set(tree.topology.ancestors[old_parent_id]) | {old_parent_id}
    newly_burdened: List[str] = []
    for anc in tree.topology.ancestors[new_parent_id]:
        if anc not in old_anc:
            newly_burdened.append(anc)
    req = [moved_holon_id, old_parent_id, new_parent_id]
    for anc in newly_burdened:
        if anc not in req:
            req.append(anc)
    return tuple(req)


def compute_state_digest(tree: HolonTree) -> str:
    return canonical_digest_g(snapshot_tree(tree))


def compute_handoff_digest(
    plan: TopologyHandoffPlan,
    current_epoch: int,
    final_ledger_head: str,
    audit_head: str,
    state_digest: str,
) -> str:
    payload = {
        "sg06_handoff_v1": True,
        "plan": {
            "moved_holon_id": plan.moved_holon_id,
            "old_parent_id": plan.old_parent_id,
            "new_parent_id": plan.new_parent_id,
            "projected_settlement": dict(plan.projected_settlement),
            "discontinued_recognitions": list(plan.discontinued_recognitions),
            "affected_orders": [
                {
                    "order_id": d.order_id,
                    "node_id": d.node_id,
                    "reason": d.reason,
                    "status": d.status,
                }
                for d in plan.affected_orders
            ],
            "recognition_verified_by_stage_f": plan.recognition_verified_by_stage_f,
            "note": plan.note,
        },
        "current_epoch": current_epoch,
        "final_ledger_head": final_ledger_head,
        "audit_head": audit_head,
        "state_digest": state_digest,
    }
    return canonical_digest_g(payload)


def _authority_effective_preservation(authority: Any, next_round: int) -> Dict[Tuple[Any, str], Any]:
    slots: Dict[Tuple[Any, str], Any] = {}
    by_slot = getattr(authority, "_by_slot", None)
    if isinstance(by_slot, dict):
        for slot_key in by_slot:
            need_class, obligation_id = slot_key
            if need_class is not NeedClass.PRESERVATION:
                continue
            eff = authority.effective(need_class, obligation_id, next_round)
            if eff is not None and eff.status is RecognitionStatus.RECOGNIZED and eff.round_num <= next_round:
                slots[slot_key] = eff
    return slots


def _authority_effective_operating(authority: Any, next_round: int) -> Dict[Tuple[Any, str], Any]:
    slots: Dict[Tuple[Any, str], Any] = {}
    by_slot = getattr(authority, "_by_slot", None)
    if isinstance(by_slot, dict):
        for slot_key in by_slot:
            need_class, obligation_id = slot_key
            if need_class is NeedClass.PRESERVATION:
                continue
            eff = authority.effective(need_class, obligation_id, next_round)
            if eff is not None and eff.status is RecognitionStatus.RECOGNIZED and eff.round_num <= next_round:
                slots[slot_key] = eff
    return slots


def _authority_entity_ids(authority: Any) -> Set[str]:
    entities: Set[str] = set()
    slots_of = getattr(authority, "_slots_of", None)
    if isinstance(slots_of, dict):
        for claimant in slots_of:
            if isinstance(claimant, tuple) and len(claimant) == 2:
                nid, eid = claimant
                entities.add(eid)
                entities.add(f"{nid}/{eid}")
            elif isinstance(claimant, str):
                entities.add(claimant)
    return entities


def _subtree_claimants(tree: HolonTree, holon_id: str) -> Set[str]:
    sub_nodes = set(tree.topology.subtree[holon_id])
    members: Set[str] = set()
    for nid in sub_nodes:
        holon = tree.topology.nodes[nid]
        if holon.authority is not None:
            members.update(_authority_entity_ids(holon.authority))
    for nid, parts in tree.state.participants.items():
        if nid in sub_nodes:
            members.update(parts)
    return members


def _subtree_claimant_keys(tree: HolonTree, holon_id: str) -> Set[Tuple[str, str]]:
    sub_nodes = set(tree.topology.subtree[holon_id])
    keys: Set[Tuple[str, str]] = set()
    for nid in tree.topology.nodes:
        holon = tree.topology.nodes[nid]
        if holon.authority is not None:
            for claimant in getattr(holon.authority, "_slots_of", {}):
                if isinstance(claimant, tuple) and len(claimant) == 2 and claimant[0] in sub_nodes:
                    keys.add(claimant)
    for nid, parts in tree.state.participants.items():
        if nid in sub_nodes:
            for p in parts:
                if "/" in p:
                    pn, pe = p.split("/", 1)
                    if pn in sub_nodes:
                        keys.add((pn, pe))
                else:
                    keys.add((nid, p))
    return keys


def _holon_stakeholders(tree: HolonTree, holon_ids: Collection[str]) -> Set[str]:
    stakeholders: Set[str] = set()
    for hid in holon_ids:
        stakeholders.update(tree._stakeholders(hid))
        stakeholders.update(_subtree_claimants(tree, hid))
    return stakeholders


def detect_affected_orders(
    tree: HolonTree,
    moved_holon_id: str,
    old_parent_id: str,
    new_parent_id: str,
) -> Dict[str, str]:
    moved_keys = _subtree_claimant_keys(tree, moved_holon_id)
    moved_claimants = _subtree_claimants(tree, moved_holon_id)
    moved_nodes = set(tree.topology.subtree[moved_holon_id])
    next_round = (tree.state.round_num or 0) + 1
    affected: Dict[str, str] = {}
    for order in tree.orders:
        if order.order_id in tree.withdrawals or order.last_round < next_round:
            continue
        reasons: List[str] = []
        names_mover = False
        for k in order.allocations.keys():
            if isinstance(k, tuple) and len(k) == 2:
                if k in moved_keys or k[0] in moved_nodes:
                    names_mover = True
                    break
            elif k in moved_claimants:
                names_mover = True
                break
        if names_mover:
            reasons.append("names_moved_claimant")
        if order.node_id == old_parent_id:
            reasons.append("old_parent_shortage_affected")
        panelists = set(order.voters) | set(order.seats)
        if order.node_id == new_parent_id and (panelists & moved_claimants):
            reasons.append("panelist_conflicted")
        if reasons:
            affected[order.order_id] = ",".join(reasons)
    return affected


def collect_pre_handoff_review_bars(tree: HolonTree) -> Dict[str, Set[str]]:
    waiting_ids = {c.case_id for c, _overdue in tree.review_queue()}
    reviewed_ids = {r.case_id for r in tree.reviews}
    bars: Dict[str, Set[str]] = {}
    for nid, nstate in tree.state.nodes.items():
        open_ids = {c.case_id for c in nstate.open_cases}
        all_cases: Tuple[Case, ...] = tuple(nstate.open_cases) + tuple(nstate.closed_cases)
        for case in all_cases:
            if case.case_id not in open_ids and case.case_id not in waiting_ids and case.case_id in reviewed_ids:
                continue
            barred: Set[str] = set()
            barred.update(tree._stakeholders(nid))
            barred.update(_subtree_claimants(tree, nid))
            for _r, _kind, actor in case.acts:
                if isinstance(actor, str):
                    barred.add(actor)
            for order in tree.orders:
                if order.case_id == case.case_id:
                    barred.update(order.voters)
                    barred.update(order.seats)
            if barred:
                bars[case.case_id] = barred
    return bars


def _count_strict_majority_no_votes(
    subject_id: str,
    votes: Sequence[PanelVote],
    roster_set: Set[str],
    approving_voters: Sequence[str],
) -> int:
    """Count distinct authorized, non-conflicted individuals voting NO (parity with evaluate_sanction_panel)."""
    forbidden: Set[str] = {subject_id}
    for v in votes:
        if v.conflicted:
            forbidden.add(v.member_id)
    approved_set = set(approving_voters)
    seen_seats: Set[str] = set()
    no_individuals: Set[str] = set()
    for v in votes:
        if v.member_id in seen_seats:
            continue
        if v.conflicted or v.member_id in forbidden:
            if (
                v.alternate_id is not None
                and not v.alternate_approve
                and v.alternate_id not in forbidden
                and v.alternate_id in roster_set
                and v.alternate_id not in approved_set
            ):
                seen_seats.add(v.member_id)
                no_individuals.add(v.alternate_id)
        elif (
            not v.approve
            and v.member_id in roster_set
            and v.member_id not in approved_set
        ):
            seen_seats.add(v.member_id)
            no_individuals.add(v.member_id)
    return len(no_individuals)


def validate_handoff(
    tree: HolonTree,
    plan: TopologyHandoffPlan,
    approvals: Sequence[PanelApproval],
    *,
    current_epoch: int,
    final_ledger_head: str,
    audit_head: str,
    persisted_state_digest: str,
    authorized_roster: Collection[str] = (),
    quorum: int = 2,
    dry_run_inputs: Optional[Mapping[str, NodeRoundInput]] = None,
    input_validation_tree: Optional[HolonTree] = None,
    sg07_records: Optional[Mapping[str, Any]] = None,
    sg07_cases: Optional[Mapping[str, Any]] = None,
    sg07_grants: Optional[Mapping[str, Any]] = None,
    as_of_ts: int = 0,
    external_recipients: Sequence[str] = (),
    faults: StageGFaults = StageGFaults(),
    sg08_context: Optional[Mapping[str, Any]] = None,
) -> Tuple[str, Dict[str, str]]:
    """Validate all SG06 RC4 preconditions and return `(handoff_digest, affected_orders_map)`."""
    topo = tree.topology
    if plan.moved_holon_id not in topo.nodes:
        raise TopologyHandoffError(f"moved_holon_id {plan.moved_holon_id!r} not in topology")
    if plan.moved_holon_id == topo.root_id:
        raise TopologyHandoffError("cannot re-parent the root holon")
    if plan.new_parent_id not in topo.nodes:
        raise TopologyHandoffError(f"new_parent_id {plan.new_parent_id!r} not in topology")
    pmap = parent_map_from_tree(tree)
    actual_old_parent = pmap.get(plan.moved_holon_id)
    if actual_old_parent != plan.old_parent_id:
        raise TopologyHandoffError(
            f"old_parent_id mismatch: plan has {plan.old_parent_id!r}, actual is {actual_old_parent!r}"
        )
    if plan.new_parent_id == plan.old_parent_id:
        raise TopologyHandoffError("new_parent_id must differ from old_parent_id")
    if plan.new_parent_id in topo.subtree[plan.moved_holon_id]:
        raise TopologyHandoffError(
            f"cyclic re-parenting: {plan.new_parent_id!r} is inside subtree of {plan.moved_holon_id!r}"
        )

    in_memory_digest = compute_state_digest(tree)
    if not hmac.compare_digest(in_memory_digest, persisted_state_digest):
        raise TopologyHandoffError(
            "in-memory host state differs from last persisted state; persist changes before handoff"
        )

    if not plan.projected_settlement:
        raise TopologyHandoffError(
            "plan must include projected_settlement disclosing preservation changes for movers and existing members"
        )

    if not plan.recognition_verified_by_stage_f:
        raise TopologyHandoffError(
            "all recognition in the plan must pass Stage F evidence and review; host may not create it"
        )

    next_round = (tree.state.round_num or 0) + 1

    # Protect everyone's FULL preservation need (movers + existing members, whether or not dst has a log)
    # and require disclosure of ALL operating/discretionary losses (movers + existing members).
    if not faults.skip_preservation_recognition_check:
        moved_nodes = set(topo.subtree[plan.moved_holon_id])
        old_anc = set(topo.ancestors[plan.old_parent_id]) | {plan.old_parent_id}
        newly_joined = [plan.new_parent_id] + [
            anc for anc in topo.ancestors[plan.new_parent_id] if anc not in old_anc
        ]
        def _merge_req(target: Dict[Tuple[Any, str], Tuple[Tuple[str, str], Fraction, Fraction]],
                       slot_key: Tuple[Any, str], dec: Any) -> None:
            amt = dec.amount
            flr = getattr(dec, "floor", Fraction(0))
            prev = target.get(slot_key)
            if prev is None:
                target[slot_key] = (dec.claimant, amt, flr)
            else:
                target[slot_key] = (dec.claimant, max(prev[1], amt), max(prev[2], flr))

        mover_pres: Dict[Tuple[Any, str], Tuple[Tuple[str, str], Fraction, Fraction]] = {}
        mover_other: Dict[Tuple[Any, str], Tuple[Tuple[str, str], Fraction, Fraction]] = {}
        for src_cid in [plan.old_parent_id] + list(topo.ancestors[plan.old_parent_id]):
            src_node = topo.nodes[src_cid]
            if src_node.commons is None or src_node.authority is None:
                continue
            for slot_key, dec in _authority_effective_preservation(src_node.authority, next_round).items():
                if isinstance(dec.claimant, tuple) and dec.claimant[0] in moved_nodes:
                    _merge_req(mover_pres, slot_key, dec)
            for slot_key, dec in _authority_effective_operating(src_node.authority, next_round).items():
                if isinstance(dec.claimant, tuple) and dec.claimant[0] in moved_nodes:
                    _merge_req(mover_other, slot_key, dec)

        disclosed = set(plan.discontinued_recognitions)
        for dst_cid in newly_joined:
            dst_node = topo.nodes[dst_cid]
            if dst_node.commons is None:
                continue  # Holon with no commons cannot give recognition
            dst_auth = dst_node.authority
            dst_pres = _authority_effective_preservation(dst_auth, next_round) if dst_auth is not None else {}
            dst_other = _authority_effective_operating(dst_auth, next_round) if dst_auth is not None else {}

            for slot_key, (claimant, req_amt, req_floor) in mover_pres.items():
                got = dst_pres.get(slot_key)
                got_floor = getattr(got, "floor", Fraction(0)) if got is not None else Fraction(0)
                if got is None or got.claimant != claimant or got.amount < req_amt or got_floor < req_floor:
                    raise TopologyHandoffError(
                        f"newly joined commons {dst_cid!r} has not recognized full preservation "
                        f"{req_amt} (floor {req_floor}) for {claimant!r} ({slot_key[1]!r}) in force for round {next_round}"
                    )

            dst_sub = set(topo.subtree[dst_cid])
            existing_pres: Dict[Tuple[Any, str], Tuple[Tuple[str, str], Fraction, Fraction]] = {}
            existing_other: Dict[Tuple[Any, str], Tuple[Tuple[str, str], Fraction, Fraction]] = {}
            for anc_cid in [dst_cid] + list(topo.ancestors[dst_cid]):
                anc_node = topo.nodes[anc_cid]
                if anc_node.authority is None:
                    continue
                for slot_key, dec in _authority_effective_preservation(anc_node.authority, next_round).items():
                    if isinstance(dec.claimant, tuple) and dec.claimant[0] in dst_sub:
                        _merge_req(existing_pres, slot_key, dec)
                for slot_key, dec in _authority_effective_operating(anc_node.authority, next_round).items():
                    if isinstance(dec.claimant, tuple) and dec.claimant[0] in dst_sub:
                        _merge_req(existing_other, slot_key, dec)

            covered_by_slots: Dict[Tuple[str, str], Fraction] = {}
            for _sk, (cl, amt, _flr) in existing_pres.items():
                covered_by_slots[cl] = covered_by_slots.get(cl, Fraction(0)) + amt

            unlogged_pres: Dict[Tuple[str, str], Fraction] = {}
            if tree.state.report is not None:
                for snid in dst_sub:
                    nrep = tree.state.report.nodes.get(snid)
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
                    raise TopologyHandoffError(
                        f"existing member {claimant!r} in {dst_cid!r} would lose or have reduced "
                        f"preservation ({req_amt}, floor {req_floor}) for {slot_key[1]!r} because {dst_cid!r} has not recognized the full need"
                    )

            for claimant, req_amt in unlogged_pres.items():
                dst_total = sum(
                    (dec.amount for dec in dst_pres.values() if dec.claimant == claimant),
                    Fraction(0),
                )
                if dst_total < req_amt:
                    raise TopologyHandoffError(
                        f"existing member {claimant!r} in {dst_cid!r} would lose or have reduced "
                        f"preservation ({req_amt}) because {dst_cid!r} has not recognized the full need"
                    )

            combined_other: Dict[Tuple[Any, str], Tuple[Tuple[str, str], Fraction, Fraction]] = dict(mover_other)
            for sk, (cl, amt, flr) in existing_other.items():
                prev = combined_other.get(sk)
                if prev is None:
                    combined_other[sk] = (cl, amt, flr)
                else:
                    combined_other[sk] = (cl, max(prev[1], amt), max(prev[2], flr))

            for slot_key, (_cl, req_amt, req_floor) in combined_other.items():
                got = dst_other.get(slot_key)
                got_amt = got.amount if got is not None else Fraction(0)
                got_floor = getattr(got, "floor", Fraction(0)) if got is not None else Fraction(0)
                if got is None or got_amt < req_amt or got_floor < req_floor:
                    if slot_key[1] not in disclosed:
                        raise TopologyHandoffError(
                            f"undisclosed operating/discretionary recognition loss for {slot_key[1]!r} at {dst_cid!r} "
                            f"(amount {req_amt}->{got_amt}, floor {req_floor}->{got_floor})"
                        )

    # Strict affected-orders validation (reject unaffected or nonexistent orders)
    affected_map = detect_affected_orders(
        tree, plan.moved_holon_id, plan.old_parent_id, plan.new_parent_id
    )
    orders_by_id = {o.order_id: o for o in tree.orders}
    listed_ids: Set[str] = set()
    for disp in plan.affected_orders:
        if disp.status not in VALID_DISPOSITION_STATUSES:
            raise TopologyHandoffError(
                f"invalid affected order disposition status {disp.status!r}; "
                f"must be one of {sorted(VALID_DISPOSITION_STATUSES)}"
            )
        if disp.order_id not in affected_map:
            raise TopologyHandoffError(
                f"plan lists unaffected or nonexistent panel order {disp.order_id!r}"
            )
        if disp.order_id in orders_by_id and disp.node_id != orders_by_id[disp.order_id].node_id:
            raise TopologyHandoffError(
                f"affected order {disp.order_id!r} node_id {disp.node_id!r} != actual {orders_by_id[disp.order_id].node_id!r}"
            )
        listed_ids.add(disp.order_id)
    missing_orders = set(affected_map) - listed_ids
    if missing_orders:
        raise TopologyHandoffError(
            f"plan omits affected panel orders: {sorted(missing_orders)}"
        )

    # Mandatory dry run once a round has settled; verify projection & still_applies
    if tree.state.round_num and tree.state.round_num > 0:
        if dry_run_inputs is None:
            raise TopologyHandoffError("dry_run_inputs are mandatory once a round has settled")
        val_tree = input_validation_tree if input_validation_tree is not None else tree
        if tree.state.input_digest:
            check_dig = val_tree._validate(
                tree.state.round_num,
                dry_run_inputs,
                tree.state.transaction_id or f"round-{tree.state.round_num}",
            )
            if not hmac.compare_digest(check_dig, tree.state.input_digest):
                raise TopologyHandoffError("dry_run_inputs do not match last committed round input_digest")
        set_aside_ids = [
            (d.order_id, "dry_run")
            for d in plan.affected_orders
            if d.status == "set_aside_for_independent_review"
        ]
        host_proj, trial_report = compute_projected_settlement(
            tree, plan.moved_holon_id, plan.new_parent_id, dry_run_inputs, set_aside_orders=set_aside_ids,
            sg07_records=sg07_records, sg07_cases=sg07_cases, sg07_grants=sg07_grants,
            as_of_ts=as_of_ts, external_recipients=external_recipients, quorum=quorum, faults=faults,
            sg08_context=sg08_context,
        )
        if not faults.skip_preservation_recognition_check:
            for nid, claimed in plan.projected_settlement.items():
                if nid not in host_proj:
                    raise TopologyHandoffError(
                        f"projected_settlement references unknown node {nid!r}"
                    )
                if claimed != host_proj[nid]:
                    raise TopologyHandoffError(
                        f"projected_settlement for {nid!r} ({claimed!r}) does not match dry run ({host_proj[nid]!r})"
                    )
            for nid, expected_val in host_proj.items():
                if expected_val != "unchanged" and nid not in plan.projected_settlement:
                    raise TopologyHandoffError(
                        f"projected_settlement omits preservation change for node {nid!r} ({expected_val})"
                    )
        future_still = [
            disp for disp in plan.affected_orders
            if disp.status == "still_applies" and orders_by_id[disp.order_id].first_round > next_round
        ]
        reports_by_round: Dict[int, Any] = {next_round: trial_report}
        if future_still:
            max_r = max(orders_by_id[d.order_id].first_round for d in future_still)
            if max_r - next_round > 200:
                raise TopologyHandoffError(
                    f"future order start round {max_r} exceeds dry-run horizon ({next_round + 200})"
                )
            fut_copy = _clone_tree_isolated(tree)
            fut_new = reparent_tree(
                fut_copy, plan.moved_holon_id, plan.new_parent_id, set_aside_orders=set_aside_ids
            )
            for r_i in range(next_round, max_r + 1):
                if sg08_context is not None:
                    from stage_g.ecology import sg08_isolated_round_context
                    with sg08_isolated_round_context(
                        fut_new,
                        round_num=r_i,
                        epoch=int(sg08_context["epoch"]),
                        envelopes=sg08_context["envelopes"],
                        physical_ids=sg08_context["physical_ids"],
                        eligible_aid_by_commons=sg08_context.get("eligible_aid_by_commons", {}) if r_i == next_round else {},
                        accounting_out={},
                        aid_allocations_out={},
                        unresolved_breach_phys_ids=sg08_context.get("unresolved_breach_phys_ids", ()),
                        faults=faults,
                    ):
                        reports_by_round[r_i] = fut_new.run_round(
                            r_i, dry_run_inputs, transaction_id=f"dry-run-{r_i}"
                        )
                else:
                    reports_by_round[r_i] = fut_new.run_round(
                        r_i, dry_run_inputs, transaction_id=f"dry-run-{r_i}"
                    )
        for disp in plan.affected_orders:
            if disp.status == "still_applies":
                target_r = max(next_round, orders_by_id[disp.order_id].first_round)
                applied_id = reports_by_round[target_r].nodes[disp.node_id].panel_order_applied
                if applied_id != disp.order_id:
                    raise TopologyHandoffError(
                        f"affected order {disp.order_id!r} marked 'still_applies' did not apply in dry run at round {target_r} (applied={applied_id!r})"
                    )
        if not hmac.compare_digest(compute_state_digest(tree), in_memory_digest):
            raise TopologyHandoffError("internal error: dry run mutated live tree state")

    handoff_digest = compute_handoff_digest(
        plan, current_epoch, final_ledger_head, audit_head, in_memory_digest
    )

    # Real Stage F panel rules + strict majority (yes > no, yes >= quorum)
    if not faults.skip_handoff_authorization:
        roster_set = {m for m in authorized_roster if isinstance(m, str) and m.strip()}
        if not roster_set:
            raise TopologyHandoffError("authorized_roster is empty; handoff refused")

        req_holons = list(
            required_approval_holons(tree, plan.moved_holon_id, plan.old_parent_id, plan.new_parent_id)
        )
        if faults.skip_ancestor_panel_approval:
            req_holons = [plan.moved_holon_id, plan.old_parent_id, plan.new_parent_id]

        by_holon: Dict[str, PanelApproval] = {}
        for app in approvals:
            if app.holon_id in by_holon:
                raise TopologyHandoffError(f"duplicate approval for holon {app.holon_id!r}")
            by_holon[app.holon_id] = app

        missing_panels = [h for h in req_holons if h not in by_holon]
        if missing_panels:
            raise TopologyHandoffError(f"missing required panel approvals for holons: {missing_panels}")

        all_affected_stakeholders = _holon_stakeholders(tree, req_holons)
        seen_seats: Set[str] = set()
        for hid in req_holons:
            app = by_holon[hid]
            if not faults.accept_stale_handoff_approval:
                if not hmac.compare_digest(app.handoff_digest, handoff_digest):
                    raise TopologyHandoffError(
                        f"stale or mismatched handoff_digest in approval for {hid!r}"
                    )
            if not app.votes:
                raise TopologyHandoffError(f"panel approval for {hid!r} has no PanelVotes attached")
            seats = set(_panel_seats(app.votes))
            for seat in seats:
                if not isinstance(seat, str) or not seat.strip():
                    raise TopologyHandoffError(f"blank or invalid panelist ID in approval for {hid!r}")
            if seats & all_affected_stakeholders:
                raise TopologyHandoffError(
                    f"prohibited stakeholder(s) {sorted(seats & all_affected_stakeholders)} seated on panel for {hid!r}"
                )
            overlap = seen_seats & seats
            if overlap:
                raise TopologyHandoffError(
                    f"panelists {sorted(overlap)} sit on more than one handoff panel (disjointness violated)"
                )
            panel = evaluate_sanction_panel(hid, None, app.votes, roster_set)
            if not panel.approved or len(panel.approving_voters) < quorum:
                raise TopologyHandoffError(
                    f"panel authorization failed for {hid!r}: {panel.reason}"
                )
            yes_count = len(panel.approving_voters)
            no_count = _count_strict_majority_no_votes(hid, app.votes, roster_set, panel.approving_voters)
            if yes_count <= no_count:
                raise TopologyHandoffError(
                    f"panel for {hid!r} failed strict majority ({yes_count} yes vs {no_count} no)"
                )
            seen_seats.update(seats)

    return handoff_digest, affected_map
