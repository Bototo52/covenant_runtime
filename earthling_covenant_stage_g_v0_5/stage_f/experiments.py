"""SF10b matched disturbances, SF07 matched savings, and the nonblocking SF11 feedback check.

The shared-stock runner below uses the same plan_supply, refill_amount and settle functions as the
full engine. It skips identities, governance and the ledger, which never bind in these fixtures.
The adversarial suite checks that both give identical stock paths.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
import itertools
from typing import Dict, List, Mapping, Optional, Tuple

from stage_e.ecology import EcosystemState
from stage_e.stage_bcde_bridge import ExtractionDelta, canonical_digest
from stage_f.coupling import RoundReport
from stage_f.faults import StageFFaults
from stage_f.supply import CommonsPolicy, SupplyRule, plan_supply, refill_amount, settle

ZERO = Fraction(0)
ROUNDS = 600
Schedule = Tuple[Tuple[int, int], ...]                       # ((round, loss), ...)


def _policy(rule: SupplyRule, **kw) -> CommonsPolicy:
    return CommonsPolicy(Fraction(60), Fraction(15, 2), rule=rule, **kw)


ARMS: Dict[str, CommonsPolicy] = {
    "uncoupled": _policy(SupplyRule.OPEN_ACCESS),
    "fixed_6": _policy(SupplyRule.FIXED_CAP, fixed_cap=Fraction(6)),
    "fixed_4.5": _policy(SupplyRule.FIXED_CAP, fixed_cap=Fraction(9, 2)),
    "floor_only": _policy(SupplyRule.FLOOR_ONLY),
    "stage_e": _policy(SupplyRule.STAGE_E),
    "reserve_last": _policy(SupplyRule.RESERVE_LAST),
    "stage_f_without_refill": _policy(SupplyRule.STAGE_F),
    "stage_f": _policy(SupplyRule.STAGE_F, refill_per_round=Fraction(1)),
}


def review_schedules() -> List[Schedule]:
    """The policy review's 99 single and 15 double losses."""
    sizes, rounds = (40, 50, 52, 53, 54, 56, 60, 65, 70), (1, 3, 6, 8, 10, 11, 12, 14, 20, 30, 100)
    return ([((t, q),) for t in rounds for q in sizes]
            + [((6, 52), (t, q)) for t in (8, 10, 12) for q in (10, 15, 20, 25, 30)])


def spaced_schedules() -> List[Schedule]:
    """72 pairs of losses, 5 to 200 rounds apart."""
    return [((6, a), (6 + gap, b)) for gap in (5, 10, 20, 40, 80, 200)
            for a, b in itertools.product((44, 52, 60), (35, 40, 44, 48))]


@dataclass(frozen=True)
class Outcome:
    arm: str
    schedule: Schedule
    shock_digest: str                                         # what this arm was actually exposed to
    opening_assets: Fraction
    unmet_preservation: Fraction
    short_rounds: int
    worst_round_preservation: Fraction
    preservation: Fraction
    operating: Fraction
    surplus: Fraction
    extraction: Fraction
    minimum_stock: Fraction
    first_zero_round: Optional[int]
    rounds_to_target: Optional[int]                           # after the last loss
    closing_stock: Fraction
    closing_reserve: Fraction

    @property
    def agency_service(self) -> Fraction:
        return self.operating + self.surplus


@lru_cache(maxsize=None)
def run_arm(
    arm: str,
    schedule: Schedule,
    reserve: Fraction = Fraction(16),
    faults: StageFFaults = StageFFaults(),
    rounds: int = ROUNDS,
) -> Outcome:
    """Two children, each asking for 2 preservation, 2 operating and 2 surplus every round."""
    if faults.redraw_shocks_per_arm:                           # each arm gets its own weather
        shift = sorted(ARMS).index(arm)
        schedule = tuple((t, q - shift) for t, q in schedule)
    if faults.extra_assets_for_one_arm and arm == "stage_f":
        reserve += 4
    policy = ARMS[arm]
    eco = EcosystemState(Fraction(100), reserve, Fraction(120), Fraction(20), max(reserve, Fraction(16)))
    assets = eco.stock + eco.reserve
    shocks = {t: Fraction(-q) for t, q in schedule}
    last_shock = max(shocks, default=0)
    need = ask_o = ask_s = Fraction(4)
    unmet = paid_p = paid_o = paid_s = taken = ZERO
    worst, low, short, zero, back = need, eco.stock, 0, None, None
    t = 1
    while t <= rounds:
        plan = plan_supply(eco, policy, need)
        p = min(need, plan.preservation_capacity)
        refill = refill_amount(eco, policy, plan, p)
        left = ZERO if plan.shortfall > 0 else max(ZERO, plan.ordinary - p - refill)
        o = min(ask_o, left)
        s = min(ask_s, left - o)
        flow = settle(eco, plan, p, o + s, ZERO, refill, shocks.get(t, ZERO))
        # Once nothing changes and no loss is still to come, the remaining rounds are identical.
        n = rounds - t + 1 if flow.closing == eco and t > last_shock else 1
        unmet, short = unmet + n * (need - p), short + n * (p < need)
        paid_p, paid_o, paid_s = paid_p + n * p, paid_o + n * o, paid_s + n * s
        taken += n * flow.step.extraction
        worst = min(worst, p)
        here = min(flow.step.post_extraction_stock, flow.step.closing_stock)
        low = min(low, here)
        if here == 0 and zero is None:
            zero = t
        if back is None and t > last_shock and flow.step.closing_stock >= policy.conservation_target:
            back = t - last_shock
        eco, t = flow.closing, t + n
    return Outcome(arm, schedule, canonical_digest([list(x) for x in schedule]), assets, unmet, short, worst,
                   paid_p, paid_o, paid_s, taken, low, zero, back, eco.stock, eco.reserve)


def matched_run(schedule: Schedule, arms: Tuple[str, ...] = tuple(ARMS),
                faults: StageFFaults = StageFFaults()) -> Dict[str, Outcome]:
    return {a: run_arm(a, schedule, faults=faults) for a in arms}


def matched_extraction_delta(
    baseline: RoundReport, intervention: RoundReport, commons_id: str, faults: StageFFaults = StageFFaults()
) -> ExtractionDelta:
    """SF07: what a restriction saved on a commons is the change in physical harvest, nothing else."""
    before = baseline.nodes[commons_id].flow.step.extraction            # type: ignore[union-attr]
    after = intervention.nodes[commons_id].flow.step.extraction         # type: ignore[union-attr]
    if faults.count_withheld_as_saved:
        after = before - sum((a.withheld for r in intervention.nodes.values() for a in r.awards.values()), ZERO)
    delta = before - after
    label = ("ecological_savings" if delta > 0
             else "redistribution_without_savings" if delta == 0 else "increased_extraction")
    return ExtractionDelta(before, after, delta, label)


def budget_feedback(operating_awards: Tuple[Fraction, ...], opening_budget: Fraction,
                    rho: Fraction = Fraction(1, 2), k: Fraction = Fraction(1),
                    frozen: bool = False) -> List[Tuple[Fraction, int]]:
    """SF11, nonblocking. Work budget M' = (1 - rho) M + rho k x, then optional tasks scheduled = floor(M').

    A budget proxy. It supports no claim about cognition.
    """
    out, m = [], opening_budget
    for x in operating_awards:
        if not frozen:
            m = (1 - rho) * m + rho * k * x
        out.append((m, int(m)))
    return out
