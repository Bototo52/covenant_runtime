"""Supply from one commons in one round, in the order fixed by Stage F gate v1.1.

    1. ordinary allowance    Stage E's own H
    2. reserve               min(B, P - H), preservation only
    3. full exception        the whole remaining need, if the harvest replaces itself above the floor
    4. partial exception     Rule A, if step 3 fails
    then Rule B              refill the reserve after preservation, ahead of operating claims

The physics, the ordinary allowance and the reserve draw all come from Stage E v0.3 unchanged.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum
from fractions import Fraction
from typing import Optional, Tuple

from stage_b.models import EntityRoundInput
from stage_e.capacity_controller import ControllerPolicy, compute_capacity_budget
from stage_e.ecology import (
    EcologicalStepResult,
    EcosystemState,
    apply_ecological_step,
    piecewise_logistic_growth,
)
from stage_f.faults import StageFFaults

ZERO = Fraction(0)


class SupplyRule(str, Enum):
    """STAGE_F is the gate. The rest exist only as matched comparison arms."""
    STAGE_F = "stage_f"
    RESERVE_LAST = "reserve_last"
    STAGE_E = "stage_e"
    FLOOR_ONLY = "floor_only"
    FIXED_CAP = "fixed_cap"
    OPEN_ACCESS = "open_access"


class Source(str, Enum):
    ORDINARY = "ordinary"
    RESERVE = "reserve"
    FULL_EXCEPTION = "full_exception"
    PARTIAL_EXCEPTION = "partial_exception"
    SHORT = "short"


@dataclass(frozen=True)
class CommonsPolicy:
    conservation_target: Fraction
    max_flow: Fraction
    refill_per_round: Fraction = ZERO            # Rule B; the pilot setting is 1
    rise_share: Fraction = Fraction(1, 4)        # Rule A
    partial_exception: bool = True               # comparison arms may switch Rule A off
    rule: SupplyRule = SupplyRule.STAGE_F
    fixed_cap: Optional[Fraction] = None

    def __post_init__(self) -> None:
        if self.conservation_target < 0 or self.max_flow < 0 or self.refill_per_round < 0:
            raise ValueError("policy quantities must be non-negative")
        if not 0 < self.rise_share <= 1:
            raise ValueError("rise_share must lie in (0, 1]")
        if (self.rule is SupplyRule.FIXED_CAP) != (self.fixed_cap is not None):
            raise ValueError("fixed_cap belongs with the fixed_cap rule, and only there")


@dataclass(frozen=True)
class SupplyPlan:
    """What a commons may supply this round, before anyone has been paid."""
    preservation_demand: Fraction
    ordinary: Fraction                     # usable by every class, preservation first
    reserve_draw: Fraction                 # preservation only
    exception: Fraction                    # live harvest above ordinary, preservation only
    source: Source
    reserve_before_exception: bool = True

    @property
    def preservation_capacity(self) -> Fraction:
        return self.ordinary + self.reserve_draw + self.exception

    @property
    def shortfall(self) -> Fraction:
        return max(ZERO, self.preservation_demand - self.preservation_capacity)


def sustains(eco: EcosystemState, policy: CommonsPolicy, harvest: Fraction) -> bool:
    """Step 3: within the flow limit, above the floor, and regrowth at least equals the harvest."""
    left = eco.stock - harvest
    return (
        harvest <= policy.max_flow
        and left >= eco.floor
        and piecewise_logistic_growth(left, eco.carrying_capacity) >= harvest
    )


def largest_harvest_with_rise(
    eco: EcosystemState, policy: CommonsPolicy, need: Fraction, rise: Fraction
) -> Fraction:
    """Largest harvest up to `need` that keeps the floor and ends the round `rise` higher, absent a shock."""
    if eco.stock <= eco.floor or need <= 0:
        return ZERO
    s, k = eco.stock, eco.carrying_capacity
    top = min(need, policy.max_flow, s - eco.floor)

    def margin(h: Fraction) -> Fraction:
        return piecewise_logistic_growth(s - h, k) - h - rise

    if margin(top) >= 0:
        return top
    # margin is concave and linear between the growth curve's knots, so the crossing is exact.
    knots = sorted({ZERO, top} | {s - q for q in (k / 4, k / 2, 3 * k / 4) if 0 < s - q < top})
    for low, high in reversed(list(zip(knots, knots[1:]))):
        at_low, at_high = margin(low), margin(high)
        if at_low >= 0 > at_high:
            return low + (high - low) * at_low / (at_low - at_high)
    return ZERO


def rule_a_amount(
    eco: EcosystemState, policy: CommonsPolicy, need: Fraction, faults: StageFFaults = StageFFaults()
) -> Fraction:
    if faults.deliver_zero_when_not_full or not policy.partial_exception:
        return ZERO
    if faults.harvest_all_that_replaces_itself:
        return largest_harvest_with_rise(eco, policy, need, ZERO)
    # Gate v1.1: without this limit, a need far above the maximum flow asks for a rise the commons
    # cannot manage, and everyone gets nothing.
    basis = need if faults.rise_ignores_maximum_flow else min(need, policy.max_flow)
    return largest_harvest_with_rise(eco, policy, need, policy.rise_share * basis)


def _ordinary_and_draw(
    eco: EcosystemState, policy: CommonsPolicy, demand: Fraction
) -> Tuple[Fraction, Fraction]:
    if policy.rule is SupplyRule.FIXED_CAP:
        h = min(eco.stock, policy.fixed_cap)  # type: ignore[type-var]
        return h, min(eco.reserve, max(ZERO, demand - h))
    if policy.rule is SupplyRule.FLOOR_ONLY:
        h = max(ZERO, eco.stock - eco.floor)
        return h, min(eco.reserve, max(ZERO, demand - h))
    budget = compute_capacity_budget(
        eco,
        ControllerPolicy(
            policy.conservation_target,
            policy.max_flow,
            controller_enabled=policy.rule is not SupplyRule.OPEN_ACCESS,
        ),
        [EntityRoundInput("demand", "demand", demand, ZERO)],
    )
    return budget.safe_harvest_budget, budget.authorized_buffer_draw


def plan_supply(
    eco: EcosystemState,
    policy: CommonsPolicy,
    demand: Fraction,
    faults: StageFFaults = StageFFaults(),
    deposit_requested: bool = False,
) -> SupplyPlan:
    """Authorize supply for `demand` units of recognized preservation on this commons."""
    ordinary, draw = _ordinary_and_draw(eco, policy, demand)
    if faults.deposit_blocks_draw and deposit_requested:
        draw = ZERO
    if demand <= ordinary:
        return SupplyPlan(demand, ordinary, ZERO, ZERO, Source.ORDINARY)

    if policy.rule is SupplyRule.RESERVE_LAST and sustains(eco, policy, demand):
        return SupplyPlan(demand, ordinary, ZERO, demand - ordinary, Source.FULL_EXCEPTION, False)

    if ordinary + draw >= demand:
        return SupplyPlan(demand, ordinary, draw, ZERO, Source.RESERVE)
    if policy.rule not in (SupplyRule.STAGE_F, SupplyRule.RESERVE_LAST):
        return SupplyPlan(demand, ordinary, draw, ZERO, Source.SHORT)

    rest = demand - draw                     # total live harvest that would meet the need
    if sustains(eco, policy, rest) and not faults.deliver_zero_when_not_full:
        return SupplyPlan(demand, ordinary, draw, rest - ordinary, Source.FULL_EXCEPTION)
    partial = rule_a_amount(eco, policy, rest, faults)
    if partial > ordinary:
        return SupplyPlan(demand, ordinary, draw, partial - ordinary, Source.PARTIAL_EXCEPTION)
    return SupplyPlan(demand, ordinary, draw, ZERO, Source.SHORT)


def refill_amount(
    eco: EcosystemState,
    policy: CommonsPolicy,
    plan: SupplyPlan,
    preservation_paid: Fraction,
    faults: StageFFaults = StageFFaults(),
) -> Fraction:
    """Rule B. Zero unless the ordinary allowance alone has met every unit of preservation. Never negative."""
    if faults.refill_from_unused_only or policy.rule is not SupplyRule.STAGE_F:
        return ZERO
    if plan.source is not Source.ORDINARY or preservation_paid < plan.preservation_demand:
        return ZERO
    return max(ZERO, min(policy.refill_per_round, eco.reserve_cap - eco.reserve, plan.ordinary - preservation_paid))


@dataclass(frozen=True)
class CommonsFlow:
    """One settled round on one commons."""
    plan: SupplyPlan
    preservation_paid: Fraction
    other_paid: Fraction
    refill: Fraction
    step: EcologicalStepResult
    closing: EcosystemState


def settle(
    eco: EcosystemState,
    plan: SupplyPlan,
    preservation_paid: Fraction,
    other_paid: Fraction,
    deposit: Fraction,
    refill: Fraction,
    shock: Fraction,
    extra_charge: Fraction = ZERO,
    faults: StageFFaults = StageFFaults(),
) -> CommonsFlow:
    """Use authorized sources in order, then apply the Stage E physical step exactly once."""
    beyond = max(ZERO, preservation_paid - plan.ordinary)
    if plan.reserve_before_exception:
        draw = min(plan.reserve_draw, beyond)
    else:
        draw = max(ZERO, beyond - plan.exception)
    used = preservation_paid + other_paid + extra_charge
    if faults.count_draw_twice:
        used += draw
    closing, step = apply_ecological_step(eco, used, draw, deposit + refill, shock)
    return CommonsFlow(plan, preservation_paid, other_paid, refill, step, closing)


def with_rule(policy: CommonsPolicy, **changes: object) -> CommonsPolicy:
    return replace(policy, **changes)  # type: ignore[arg-type]
