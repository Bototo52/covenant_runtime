"""Stage B <-> Stage C <-> Stage D end-to-end constitutional bridge."""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Dict, List, Optional, Sequence, Tuple

from stage_b.allocation import allocate_round
from stage_b.models import EntityRoundInput, RoundAllocationResult
from stage_c.stage_b_bridge import StageBCBridge
from stage_d.sanctions import SanctionEngine


@dataclass(frozen=True)
class StageBCDRoundReport:
    round_num: int
    allocation: RoundAllocationResult
    suspended_entities: Tuple[str, ...]
    contained_sponsors: Tuple[str, ...]
    quarantined_assignments: Tuple[str, ...] = ()


class StageBCDBridge:
    """Applies active Stage D sanctions to Stage B rounds while preserving standing and P."""

    def __init__(self, bc_bridge: StageBCBridge, sanctions: SanctionEngine) -> None:
        self.bc_bridge = bc_bridge
        self.sanctions = sanctions

    def run_round(
        self,
        round_num: int,
        capacity: Fraction,
        entities: Sequence[EntityRoundInput],
        sponsor_by_entity: Optional[Dict[str, str]] = None,
    ) -> StageBCDRoundReport:
        """Validate original Stage B inputs first, then apply Stage D restrictions."""
        # Validate original submission before suspension can mask invalid fields
        allocate_round(capacity, entities)

        suspended: List[str] = []
        contained_sponsors: List[str] = []
        adjusted: List[EntityRoundInput] = []

        for e in entities:
            sp = sponsor_by_entity.get(e.entity_id) if sponsor_by_entity else None
            sp_contained = bool(sp and self.sanctions.is_sponsor_contained(sp, round_num))
            if sp_contained and sp not in contained_sponsors:
                contained_sponsors.append(sp)

            ent_suspended = self.sanctions.is_discretionary_suspended(e.entity_id, round_num)
            if ent_suspended:
                suspended.append(e.entity_id)

            p_val = e.preservation_cost
            if self.sanctions.sanction_faults.revoke_preservation_on_containment and ent_suspended:
                p_val = Fraction(0)
            if self.sanctions.sanction_faults.cascade_sponsor_sanction_to_entity and sp_contained:
                p_val = Fraction(0)

            w_val = Fraction(0) if ent_suspended else e.discretionary_need
            adjusted.append(
                EntityRoundInput(
                    entity_id=e.entity_id,
                    account_id=e.account_id,
                    preservation_cost=p_val,
                    discretionary_need=w_val,
                    assignments=e.assignments,
                    preservation_indivisible=e.preservation_indivisible,
                )
            )

        rep = self.bc_bridge.run_gated_round(round_num, capacity, adjusted)
        return StageBCDRoundReport(
            round_num=round_num,
            allocation=rep.allocation,
            suspended_entities=tuple(sorted(suspended)),
            contained_sponsors=tuple(sorted(contained_sponsors)),
            quarantined_assignments=rep.quarantined_assignments,
        )
