"""Stage B v1.0 data models. Standard library only."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from fractions import Fraction
from typing import Mapping, Optional, Tuple


class NeedClass(str, Enum):
    PRESERVATION = "preservation"
    OPERATING = "operating"
    DISCRETIONARY = "discretionary"


@dataclass(frozen=True)
class FaultConfig:
    """Explicit switches for allocation acceptance-plan fault-injection checks."""
    ration_total_floors_one_pass: bool = False        # B11
    select_indivisible_by_order: bool = False         # B12
    silence_creates_evidence: bool = False            # B13
    use_stage_a_shortcut_on_aggregate_v: bool = False # B14
    pool_account_totals_for_min: bool = False         # B03, B04, M1
    pool_entity_totals_for_min: bool = False          # C1, C2, M3
    pool_commitment_totals_for_min: bool = False      # C7
    treat_w_as_operating: bool = False                # R03
    allow_duplicate_entity_id: bool = False           # R06
    merge_all_unpaid_as_verified_gap: bool = False    # R08
    clamp_invalid_inputs: bool = False                # R09


@dataclass(frozen=True)
class StandingRecord:
    entity_id: str
    active: bool = True


@dataclass(frozen=True)
class AdmissionRecord:
    entity_id: str
    account_id: str
    parent_id: Optional[str] = None
    verified_identity: bool = True


@dataclass(frozen=True)
class AssignmentClaim:
    assignment_id: str
    commitment_id: str
    operating_floor: Fraction
    verified_need: Fraction
    requested_amount: Optional[Fraction] = None

    def effective_request(self) -> Fraction:
        return self.operating_floor if self.requested_amount is None else self.requested_amount


@dataclass(frozen=True)
class EntityRoundInput:
    entity_id: str
    account_id: str
    preservation_cost: Fraction
    discretionary_need: Fraction
    assignments: Tuple[AssignmentClaim, ...] = ()
    preservation_indivisible: bool = False


@dataclass(frozen=True)
class AssignmentGap:
    released: Fraction
    unsupported: Fraction
    unpaid: Fraction


@dataclass(frozen=True)
class RoundAllocationResult:
    halted_for_panel: bool
    allocations: Mapping[str, Fraction]
    preservation_gaps: Mapping[str, Fraction]
    operating_gaps: Mapping[str, AssignmentGap]
    surplus_unpaid: Mapping[str, Fraction]
    operating_surplus_unpaid: Mapping[str, Fraction]
    discretionary_unpaid: Mapping[str, Fraction]
    total_spent: Fraction
