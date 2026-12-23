"""Stage E: Protective capacity controller and amended SE06 ecological emergency hierarchy.

Constitutional principle embedded in SE06:
"Administrative delay shall never constitute sufficient justification for the
preventable loss of an Earthling's continuity."

Amended SE06 Escalation & Fallback Hierarchy whenever sum(P_i) > H_t + B_t:
1. Immediate escalation whenever recognized preservation exceeds available safe supply
   (regardless of whether preservation claims are divisible).
2. Independent panel review with written reasons and a binding deadline.
3. Proportional emergency distribution if the deadline expires and preservation is divisible.
4. Preauthorized emergency triage for indivisible preservation, subject to independent
   retrospective review.
5. Zero delivery only when no constitutionally permissible, physically viable distribution exists.

Throughout any emergency, standing remains intact, unmet preservation remains recorded,
and the ecological extraction boundary remains strictly binding.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from fractions import Fraction
from types import MappingProxyType
from typing import Dict, Mapping, Optional, Sequence

from stage_b.models import EntityRoundInput
from stage_e.ecology import EcosystemState, piecewise_logistic_growth


COVENANT_DELAY_PRINCIPLE = (
    "Administrative delay shall never constitute sufficient justification "
    "for the preventable loss of an Earthling's continuity."
)


class EmergencyStatus(str, Enum):
    NONE = "NONE"
    PENDING_PANEL = "PENDING_PANEL"
    PANEL_DECIDED = "PANEL_DECIDED"
    DEADLINE_PROPORTIONAL_FALLBACK = "DEADLINE_PROPORTIONAL_FALLBACK"
    DEADLINE_PREAUTHORIZED_TRIAGE = "DEADLINE_PREAUTHORIZED_TRIAGE"
    ZERO_DELIVERY_NO_VIABLE_DISTRIBUTION = "ZERO_DELIVERY_NO_VIABLE_DISTRIBUTION"


@dataclass(frozen=True)
class ControllerFaultConfig:
    borrow_next_growth: bool = False                   # SE01
    rely_on_stage_b_indivisibility_only: bool = False  # SE06
    reject_equality_case: bool = False                 # SE06 subcase


@dataclass(frozen=True)
class ControllerPolicy:
    conservation_target: Fraction     # L, with S_min <= L <= K
    max_flow: Fraction                # Peak sustainable harvest flow (e.g. K/16)
    controller_enabled: bool = True
    panel_deadline_rounds: int = 1

    def __post_init__(self) -> None:
        if self.conservation_target < 0:
            raise ValueError("conservation_target must be non-negative")
        if self.max_flow < 0:
            raise ValueError("max_flow must be non-negative")
        if self.panel_deadline_rounds <= 0:
            raise ValueError("panel_deadline_rounds must be positive")


@dataclass(frozen=True)
class CapacityBudget:
    safe_harvest_budget: Fraction          # H
    authorized_buffer_draw: Fraction       # d = min(B, max(0, P - H))
    deliverable_capacity: Fraction         # C = H + d
    recognized_preservation: Fraction      # P = sum(P_i)
    preservation_shortfall: Fraction       # max(0, P - (H + B))
    emergency_triggered: bool
    prior_external_breach: bool


@dataclass(frozen=True)
class EmergencyResolution:
    case_id: str
    round_num: int
    status: EmergencyStatus
    recognized_preservation: Fraction
    available_safe_supply: Fraction
    deficit: Fraction
    panel_deadline_round: int
    allocations: Mapping[str, Fraction]
    preservation_gaps: Mapping[str, Fraction]
    total_delivered: Fraction
    standing_preserved: bool = True
    requires_retrospective_review: bool = False
    written_reason: str = ""
    decision_ref: Optional[str] = None
    principle: str = COVENANT_DELAY_PRINCIPLE


def has_viable_lawful_distribution(
    available: Fraction,
    entities: Sequence[EntityRoundInput],
) -> bool:
    """Return True iff at least one entity can lawfully receive positive preservation within available supply."""
    if available <= 0:
        return False
    for e in entities:
        if e.preservation_cost <= 0:
            continue
        if not e.preservation_indivisible or e.preservation_cost <= available:
            return True
    return False


def compute_capacity_budget(
    eco: EcosystemState,
    policy: ControllerPolicy,
    entities: Sequence[EntityRoundInput],
    faults: ControllerFaultConfig = ControllerFaultConfig(),
) -> CapacityBudget:
    """Compute safe harvest budget H, preservation-only buffer draw d, and emergency trigger."""
    total_p = sum((e.preservation_cost for e in entities), Fraction(0))
    prior_breach = eco.stock < eco.floor

    if not policy.controller_enabled:
        h = eco.stock
    else:
        floor_headroom = max(Fraction(0), eco.stock - eco.floor)
        target_headroom = max(Fraction(0), eco.stock - policy.conservation_target)
        h = min(floor_headroom, policy.max_flow, target_headroom)
        if faults.borrow_next_growth:
            h = h + piecewise_logistic_growth(eco.stock, eco.carrying_capacity)

    d = min(eco.reserve, max(Fraction(0), total_p - h))
    c = h + d
    max_safe_supply = h + eco.reserve
    shortfall = max(Fraction(0), total_p - max_safe_supply)

    if faults.rely_on_stage_b_indivisibility_only:
        has_indivisible = any(e.preservation_indivisible and e.preservation_cost > 0 for e in entities)
        emergency_triggered = shortfall > 0 and has_indivisible
    elif faults.reject_equality_case:
        emergency_triggered = total_p >= max_safe_supply and total_p > 0
    else:
        emergency_triggered = total_p > max_safe_supply

    return CapacityBudget(
        safe_harvest_budget=h,
        authorized_buffer_draw=d,
        deliverable_capacity=c,
        recognized_preservation=total_p,
        preservation_shortfall=shortfall,
        emergency_triggered=emergency_triggered,
        prior_external_breach=prior_breach,
    )


def resolve_ecological_emergency(
    case_id: str,
    round_num: int,
    budget: CapacityBudget,
    entities: Sequence[EntityRoundInput],
    policy: ControllerPolicy,
    panel_allocations: Optional[Mapping[str, Fraction]] = None,
    panel_reason: Optional[str] = None,
    deadline_expired: bool = True,
    decision_ref: Optional[str] = None,
) -> EmergencyResolution:
    """Apply the amended SE06 5-step hierarchy when sum(P_i) > H + B."""
    available = budget.deliverable_capacity
    total_p = budget.recognized_preservation
    deficit = max(Fraction(0), total_p - available)
    deadline_round = round_num + policy.panel_deadline_rounds

    # Step 2: Explicit independent panel decision with written reasons
    if panel_allocations is not None:
        if not panel_reason or not panel_reason.strip():
            raise ValueError("independent panel emergency decision requires written_reason")
        known_ids = {e.entity_id for e in entities}
        unknown_ids = sorted(set(panel_allocations.keys()) - known_ids)
        if unknown_ids:
            raise ValueError(f"unknown claimant(s) in panel_allocations: {unknown_ids}")

        allocs: Dict[str, Fraction] = {}
        gaps: Dict[str, Fraction] = {}
        spent = Fraction(0)
        for e in entities:
            amt = Fraction(panel_allocations.get(e.entity_id, Fraction(0)))
            if amt < 0 or amt > e.preservation_cost:
                raise ValueError(f"panel emergency award for {e.entity_id!r} outside [0, P_i]")
            if e.preservation_indivisible and amt not in (Fraction(0), e.preservation_cost):
                raise ValueError(f"panel emergency award violates indivisibility for {e.entity_id!r}")
            allocs[e.entity_id] = amt
            gaps[e.entity_id] = e.preservation_cost - amt
            spent += amt
        if spent > available:
            raise ValueError("panel emergency allocation cannot breach ecological safe supply")
        if spent == 0 and has_viable_lawful_distribution(available, entities):
            raise ValueError(
                "panel cannot finalize zero delivery when a constitutionally permissible, "
                "physically viable preservation distribution exists"
            )
        return EmergencyResolution(
            case_id=case_id,
            round_num=round_num,
            status=(
                EmergencyStatus.PANEL_DECIDED
                if spent > 0
                else EmergencyStatus.ZERO_DELIVERY_NO_VIABLE_DISTRIBUTION
            ),
            recognized_preservation=total_p,
            available_safe_supply=available,
            deficit=deficit,
            panel_deadline_round=deadline_round,
            allocations=MappingProxyType(allocs),
            preservation_gaps=MappingProxyType(gaps),
            total_delivered=spent,
            standing_preserved=True,
            requires_retrospective_review=False,
            written_reason=panel_reason.strip(),
            decision_ref=decision_ref,
        )

    # Step 1: Pending panel escalation before deadline expires
    if not deadline_expired:
        allocs = {e.entity_id: Fraction(0) for e in entities}
        gaps = {e.entity_id: e.preservation_cost for e in entities}
        return EmergencyResolution(
            case_id=case_id,
            round_num=round_num,
            status=EmergencyStatus.PENDING_PANEL,
            recognized_preservation=total_p,
            available_safe_supply=available,
            deficit=deficit,
            panel_deadline_round=deadline_round,
            allocations=MappingProxyType(allocs),
            preservation_gaps=MappingProxyType(gaps),
            total_delivered=Fraction(0),
            standing_preserved=True,
            requires_retrospective_review=False,
            written_reason="escalated_pending_independent_panel_review",
            decision_ref=decision_ref,
        )

    # Deadline expired -> Steps 3, 4, or 5
    has_indivisible = any(e.preservation_indivisible and e.preservation_cost > 0 for e in entities)
    allocs = {e.entity_id: Fraction(0) for e in entities}
    gaps = {e.entity_id: e.preservation_cost for e in entities}

    if available <= 0:
        return EmergencyResolution(
            case_id=case_id,
            round_num=round_num,
            status=EmergencyStatus.ZERO_DELIVERY_NO_VIABLE_DISTRIBUTION,
            recognized_preservation=total_p,
            available_safe_supply=available,
            deficit=deficit,
            panel_deadline_round=deadline_round,
            allocations=MappingProxyType(allocs),
            preservation_gaps=MappingProxyType(gaps),
            total_delivered=Fraction(0),
            standing_preserved=True,
            requires_retrospective_review=False,
            written_reason="no_physically_viable_safe_supply",
            decision_ref=decision_ref,
        )

    if not has_indivisible:
        # Step 3: Proportional emergency distribution for divisible preservation
        spent = Fraction(0)
        for e in entities:
            if e.preservation_cost > 0 and total_p > 0:
                share = available * e.preservation_cost / total_p
                allocs[e.entity_id] = share
                gaps[e.entity_id] = e.preservation_cost - share
                spent += share
        return EmergencyResolution(
            case_id=case_id,
            round_num=round_num,
            status=EmergencyStatus.DEADLINE_PROPORTIONAL_FALLBACK,
            recognized_preservation=total_p,
            available_safe_supply=available,
            deficit=deficit,
            panel_deadline_round=deadline_round,
            allocations=MappingProxyType(allocs),
            preservation_gaps=MappingProxyType(gaps),
            total_delivered=spent,
            standing_preserved=True,
            requires_retrospective_review=False,
            written_reason="panel_deadline_expired_divisible_proportional_emergency_distribution",
            decision_ref=decision_ref,
        )

    # Step 4: Preauthorized emergency triage for indivisible preservation
    rem = available
    indiv_claims = sorted(
        (e for e in entities if e.preservation_indivisible and e.preservation_cost > 0),
        key=lambda e: (e.preservation_cost, e.entity_id),
    )
    for e in indiv_claims:
        if e.preservation_cost <= rem:
            allocs[e.entity_id] = e.preservation_cost
            gaps[e.entity_id] = Fraction(0)
            rem -= e.preservation_cost

    div_claims = [e for e in entities if not e.preservation_indivisible and e.preservation_cost > 0]
    div_total = sum((e.preservation_cost for e in div_claims), Fraction(0))
    if rem > 0 and div_total > 0:
        div_budget = min(rem, div_total)
        for e in div_claims:
            share = div_budget * e.preservation_cost / div_total
            allocs[e.entity_id] = share
            gaps[e.entity_id] = e.preservation_cost - share
            rem -= share

    spent = sum(allocs.values(), Fraction(0))
    if spent == 0:
        return EmergencyResolution(
            case_id=case_id,
            round_num=round_num,
            status=EmergencyStatus.ZERO_DELIVERY_NO_VIABLE_DISTRIBUTION,
            recognized_preservation=total_p,
            available_safe_supply=available,
            deficit=deficit,
            panel_deadline_round=deadline_round,
            allocations=MappingProxyType(allocs),
            preservation_gaps=MappingProxyType(gaps),
            total_delivered=Fraction(0),
            standing_preserved=True,
            requires_retrospective_review=True,
            written_reason="no_constitutionally_permissible_physically_viable_distribution",
            decision_ref=decision_ref,
        )

    return EmergencyResolution(
        case_id=case_id,
        round_num=round_num,
        status=EmergencyStatus.DEADLINE_PREAUTHORIZED_TRIAGE,
        recognized_preservation=total_p,
        available_safe_supply=available,
        deficit=deficit,
        panel_deadline_round=deadline_round,
        allocations=MappingProxyType(allocs),
        preservation_gaps=MappingProxyType(gaps),
        total_delivered=spent,
        standing_preserved=True,
        requires_retrospective_review=True,
        written_reason="panel_deadline_expired_preauthorized_indivisible_triage_pending_retrospective_review",
        decision_ref=decision_ref,
    )
