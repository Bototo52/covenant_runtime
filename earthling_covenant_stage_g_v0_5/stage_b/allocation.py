"""Stage B v1.0 three-pass allocation rule built on Stage A v0.2.1."""
from __future__ import annotations

from fractions import Fraction
import math
from numbers import Real
from types import MappingProxyType
from typing import Dict, List, Mapping, Sequence, Set, Tuple

import stage_a_kernel_v0_2_1 as stage_a
from stage_b.models import (
    AssignmentClaim,
    AssignmentGap,
    EntityRoundInput,
    FaultConfig,
    RoundAllocationResult,
)

_EXACT_INT_MAX = Fraction(1 << 53)


def _to_exact(name: str, value: object, clamp: bool = False) -> Fraction:
    if isinstance(value, bool) or not isinstance(value, (Real, Fraction)):
        if clamp:
            return Fraction(0)
        raise ValueError(f"{name} must be a real number")
    if isinstance(value, (int, Fraction)):
        frac = Fraction(value)
        if frac < 0:
            if clamp:
                return Fraction(0)
            raise ValueError(f"{name} must be non-negative")
        return frac
    num = float(value)
    if not math.isfinite(num) or num < 0.0:
        if clamp:
            return Fraction(0)
        raise ValueError(f"{name} must be finite and non-negative")
    return Fraction(num)


def _exact_allocate_pass(
    cap: Fraction,
    floors: Mapping[str, Fraction],
    bids: Mapping[str, Fraction],
) -> Dict[str, Fraction]:
    """Validate via Stage A v0.2.1 when binary64-exact; compute exact rational shares."""
    if (
        cap <= _EXACT_INT_MAX
        and all(v <= _EXACT_INT_MAX for v in floors.values())
        and all(v <= _EXACT_INT_MAX for v in bids.values())
    ):
        stage_a.allocate(
            float(cap),
            {k: float(v) for k, v in floors.items()},
            {k: float(v) for k, v in bids.items()},
        )
    need = sum(floors.values(), Fraction(0))
    if need > cap:
        return {k: (v * cap / need if need else Fraction(0)) for k, v in floors.items()}
    surplus = cap - need
    demands = {k: max(Fraction(0), bids[k] - floors[k]) for k in floors}
    total_d = sum(demands.values(), Fraction(0))
    ratio = surplus / total_d if total_d > surplus else Fraction(1)
    return {k: floors[k] + demands[k] * ratio for k in floors}


def allocate_round(
    capacity: Real | Fraction,
    entities: Sequence[EntityRoundInput],
    faults: FaultConfig = FaultConfig(),
) -> RoundAllocationResult:
    """Execute one Stage B allocation round: Preservation -> Operating Floors -> Surplus."""
    cap = _to_exact("capacity", capacity, clamp=faults.clamp_invalid_inputs)
    ids = [e.entity_id for e in entities]
    if not faults.allow_duplicate_entity_id and len(set(ids)) != len(ids):
        raise ValueError("duplicate entity_id in round")

    # Normalize all inputs to exact Fractions and reject duplicates/contradictions.
    norm_entities: List[EntityRoundInput] = []
    seen_assignments: Set[str] = set()
    p_map: Dict[str, Fraction] = {}
    w_map: Dict[str, Fraction] = {}
    for e in entities:
        p_val = _to_exact(f"P[{e.entity_id}]", e.preservation_cost, clamp=faults.clamp_invalid_inputs)
        w_val = _to_exact(f"W[{e.entity_id}]", e.discretionary_need, clamp=faults.clamp_invalid_inputs)
        p_map[e.entity_id] = p_val
        w_map[e.entity_id] = w_val
        norm_assigns: List[AssignmentClaim] = []
        for a in e.assignments:
            if not faults.allow_duplicate_entity_id and a.assignment_id in seen_assignments:
                raise ValueError(f"duplicate assignment_id {a.assignment_id!r}")
            seen_assignments.add(a.assignment_id)
            o_val = _to_exact(f"O[{a.assignment_id}]", a.operating_floor, clamp=faults.clamp_invalid_inputs)
            v_val = _to_exact(f"V[{a.assignment_id}]", a.verified_need, clamp=faults.clamp_invalid_inputs)
            req_val = (
                None
                if a.requested_amount is None
                else _to_exact(f"req[{a.assignment_id}]", a.requested_amount, clamp=faults.clamp_invalid_inputs)
            )
            if faults.silence_creates_evidence and req_val is None:
                v_val = o_val
            eff_req = o_val if req_val is None else req_val
            if v_val > eff_req:
                raise ValueError(f"verified_need exceeds effective request for {a.assignment_id!r}")
            norm_assigns.append(
                AssignmentClaim(a.assignment_id, a.commitment_id, o_val, v_val, req_val)
            )
        norm_entities.append(
            EntityRoundInput(
                e.entity_id,
                e.account_id,
                p_val,
                w_val,
                tuple(norm_assigns),
                e.preservation_indivisible,
            )
        )

    # Planted fault B14: Stage A shortcut on aggregate V alone.
    if faults.use_stage_a_shortcut_on_aggregate_v:
        agg_floors = {
            e.entity_id: p_map[e.entity_id]
            + sum((a.operating_floor for a in e.assignments), Fraction(0))
            for e in norm_entities
        }
        agg_bids = {
            e.entity_id: p_map[e.entity_id]
            + w_map[e.entity_id]
            + sum((a.verified_need for a in e.assignments), Fraction(0))
            for e in norm_entities
        }
        alloc_all = _exact_allocate_pass(cap, agg_floors, agg_bids)
        zero = MappingProxyType({eid: Fraction(0) for eid in ids})
        return RoundAllocationResult(
            False, MappingProxyType(alloc_all), zero, MappingProxyType({}),
            zero, zero, zero, sum(alloc_all.values(), Fraction(0)),
        )

    # --- STEP 1: PRESERVATION ---
    total_p = sum(p_map.values(), Fraction(0))
    if total_p > cap:
        any_indivisible = any(
            e.preservation_indivisible and p_map[e.entity_id] > 0 for e in norm_entities
        )
        if any_indivisible and not faults.select_indivisible_by_order:
            zero = MappingProxyType({eid: Fraction(0) for eid in ids})
            return RoundAllocationResult(
                True, zero, MappingProxyType(p_map), MappingProxyType({}),
                zero, zero, zero, Fraction(0),
            )

    if faults.ration_total_floors_one_pass:
        combined = {
            e.entity_id: p_map[e.entity_id]
            + sum((min(a.operating_floor, a.verified_need) for a in e.assignments), Fraction(0))
            for e in norm_entities
        }
        alloc_all = _exact_allocate_pass(cap, combined, combined)
        zero = MappingProxyType({eid: Fraction(0) for eid in ids})
        return RoundAllocationResult(
            False, MappingProxyType(alloc_all), zero, MappingProxyType({}),
            zero, zero, zero, sum(alloc_all.values(), Fraction(0)),
        )

    alloc_p = _exact_allocate_pass(cap, p_map, p_map)
    p_gaps = {eid: max(Fraction(0), p_map[eid] - alloc_p[eid]) for eid in ids}
    rem_after_p = max(Fraction(0), cap - sum(alloc_p.values(), Fraction(0)))

    # --- STEP 2: SUPPORTED OPERATING FLOORS ---
    op_priority: Dict[str, Fraction] = {eid: Fraction(0) for eid in ids}
    op_surplus_demand: Dict[str, Fraction] = {eid: Fraction(0) for eid in ids}
    surplus_demand: Dict[str, Fraction] = {eid: w_map[eid] for eid in ids}

    if faults.pool_account_totals_for_min:
        by_acct: Dict[str, List[EntityRoundInput]] = {}
        for e in norm_entities:
            by_acct.setdefault(e.account_id, []).append(e)
        for members in by_acct.values():
            sum_o = sum((a.operating_floor for m in members for a in m.assignments), Fraction(0))
            sum_v = sum((a.verified_need for m in members for a in m.assignments), Fraction(0))
            op_priority[members[0].entity_id] = min(sum_o, sum_v)
            op_surplus_demand[members[0].entity_id] = max(Fraction(0), sum_v - sum_o)
            surplus_demand[members[0].entity_id] += op_surplus_demand[members[0].entity_id]
    elif faults.pool_entity_totals_for_min:
        for e in norm_entities:
            sum_o = sum((a.operating_floor for a in e.assignments), Fraction(0))
            sum_v = sum((a.verified_need for a in e.assignments), Fraction(0))
            op_priority[e.entity_id] = min(sum_o, sum_v)
            op_surplus_demand[e.entity_id] = max(Fraction(0), sum_v - sum_o)
            surplus_demand[e.entity_id] += op_surplus_demand[e.entity_id]
    elif faults.pool_commitment_totals_for_min:
        for e in norm_entities:
            by_comm: Dict[str, Tuple[Fraction, Fraction]] = {}
            for a in e.assignments:
                o_acc, v_acc = by_comm.get(a.commitment_id, (Fraction(0), Fraction(0)))
                by_comm[a.commitment_id] = (o_acc + a.operating_floor, v_acc + a.verified_need)
            for sum_o, sum_v in by_comm.values():
                op_priority[e.entity_id] += min(sum_o, sum_v)
                extra_op = max(Fraction(0), sum_v - sum_o)
                op_surplus_demand[e.entity_id] += extra_op
                surplus_demand[e.entity_id] += extra_op
    else:
        for e in norm_entities:
            for a in e.assignments:
                op_priority[e.entity_id] += min(a.operating_floor, a.verified_need)
                extra_op = max(Fraction(0), a.verified_need - a.operating_floor)
                op_surplus_demand[e.entity_id] += extra_op
                surplus_demand[e.entity_id] += extra_op
            if faults.treat_w_as_operating:
                sum_o = sum((a.operating_floor for a in e.assignments), Fraction(0))
                idle_o = max(Fraction(0), sum_o - op_priority[e.entity_id])
                promoted = min(idle_o, w_map[e.entity_id])
                op_priority[e.entity_id] += promoted
                surplus_demand[e.entity_id] -= promoted

    alloc_op = _exact_allocate_pass(rem_after_p, op_priority, op_priority)
    rem_after_op = max(Fraction(0), rem_after_p - sum(alloc_op.values(), Fraction(0)))

    # --- STEP 3: SURPLUS (W + verified V above O) ---
    zero_floors = {eid: Fraction(0) for eid in ids}
    alloc_surplus = _exact_allocate_pass(rem_after_op, zero_floors, surplus_demand)

    total_alloc = {eid: alloc_p[eid] + alloc_op[eid] + alloc_surplus[eid] for eid in ids}

    # --- GAP ACCOUNTING (R08 + distinct operating/discretionary surplus gaps) ---
    op_gaps: Dict[str, AssignmentGap] = {}
    for e in norm_entities:
        ent_prio = op_priority[e.entity_id]
        op_ratio = (alloc_op[e.entity_id] / ent_prio) if ent_prio > 0 else Fraction(1)
        for a in e.assignments:
            req = a.effective_request()
            released = max(Fraction(0), a.operating_floor - req)
            unsupported = max(Fraction(0), min(a.operating_floor, req) - a.verified_need)
            supported_floor = min(a.operating_floor, a.verified_need)
            unpaid = supported_floor - (supported_floor * op_ratio)
            if faults.merge_all_unpaid_as_verified_gap:
                op_gaps[a.assignment_id] = AssignmentGap(
                    Fraction(0), Fraction(0), released + unsupported + unpaid
                )
            else:
                op_gaps[a.assignment_id] = AssignmentGap(released, unsupported, unpaid)

    surplus_unpaid: Dict[str, Fraction] = {}
    op_surplus_unpaid: Dict[str, Fraction] = {}
    disc_unpaid: Dict[str, Fraction] = {}
    for eid in ids:
        tot_d = surplus_demand[eid]
        unp = max(Fraction(0), tot_d - alloc_surplus[eid])
        surplus_unpaid[eid] = unp
        if tot_d > 0:
            op_surplus_unpaid[eid] = unp * (op_surplus_demand[eid] / tot_d)
            disc_unpaid[eid] = unp * (w_map[eid] / tot_d)
        else:
            op_surplus_unpaid[eid] = Fraction(0)
            disc_unpaid[eid] = Fraction(0)

    return RoundAllocationResult(
        halted_for_panel=False,
        allocations=MappingProxyType(total_alloc),
        preservation_gaps=MappingProxyType(p_gaps),
        operating_gaps=MappingProxyType(op_gaps),
        surplus_unpaid=MappingProxyType(surplus_unpaid),
        operating_surplus_unpaid=MappingProxyType(op_surplus_unpaid),
        discretionary_unpaid=MappingProxyType(disc_unpaid),
        total_spent=sum(total_alloc.values(), Fraction(0)),
    )
