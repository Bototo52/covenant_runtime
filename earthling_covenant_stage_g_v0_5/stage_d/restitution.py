"""Stage D: Exact-Fraction restitution clawback, proportionality caps, and rollback credits."""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Dict, Tuple


@dataclass(frozen=True)
class RestitutionFaultConfig:
    ignore_proportionality_cap: bool = False  # SD04


@dataclass(frozen=True)
class RestitutionRecord:
    sanction_id: str
    entity_id: str
    sponsor_id: str
    verified_harm: Fraction
    assessed_amount: Fraction
    deducted_from_escrow: Fraction
    added_to_sponsor_debt: Fraction
    rolled_back: bool = False


class RestitutionLedger:
    """Tracks bounded restitution assessments and symmetric rollback credits."""

    def __init__(
        self,
        max_penalty_multiplier: Fraction = Fraction(3, 2),
        faults: RestitutionFaultConfig = RestitutionFaultConfig(),
    ) -> None:
        if max_penalty_multiplier < 1:
            raise ValueError("max_penalty_multiplier must be >= 1")
        self.max_penalty_multiplier = max_penalty_multiplier
        self.faults = faults
        self.escrow_balances: Dict[str, Fraction] = {}
        self.sponsor_restitution_debt: Dict[str, Fraction] = {}
        self.records: Dict[str, RestitutionRecord] = {}

    def validate_restitution(
        self,
        verified_harm: Fraction,
        requested_amount: Fraction,
        prior_assessed_for_incident: Fraction = Fraction(0),
    ) -> None:
        """Validate non-negativity and incident-level proportionality cap without mutating state."""
        if verified_harm < 0 or requested_amount < 0:
            raise ValueError("restitution amounts must be non-negative")
        cap = verified_harm * self.max_penalty_multiplier
        if prior_assessed_for_incident + requested_amount > cap and not self.faults.ignore_proportionality_cap:
            raise ValueError(
                f"cumulative restitution {prior_assessed_for_incident + requested_amount} "
                f"exceeds proportionality cap {cap}"
            )

    def preview_funding_split(self, entity_id: str, requested_amount: Fraction) -> Tuple[Fraction, Fraction]:
        """Compute (deducted_from_escrow, added_to_sponsor_debt) without mutating balances."""
        avail_escrow = self.escrow_balances.get(entity_id, Fraction(0))
        from_escrow = min(avail_escrow, requested_amount)
        to_debt = requested_amount - from_escrow
        return from_escrow, to_debt

    def assess_restitution(
        self,
        sanction_id: str,
        entity_id: str,
        sponsor_id: str,
        verified_harm: Fraction,
        requested_amount: Fraction,
        prior_assessed_for_incident: Fraction = Fraction(0),
    ) -> RestitutionRecord:
        """Apply bounded restitution atomically across escrow and sponsor debt; idempotent."""
        self.validate_restitution(verified_harm, requested_amount, prior_assessed_for_incident)
        if sanction_id in self.records:
            return self.records[sanction_id]

        had_escrow = entity_id in self.escrow_balances
        prev_escrow = self.escrow_balances.get(entity_id, Fraction(0))
        from_escrow = min(prev_escrow, requested_amount)
        to_debt = requested_amount - from_escrow
        prev_debt = self.sponsor_restitution_debt.get(sponsor_id, Fraction(0))

        self.escrow_balances[entity_id] = prev_escrow - from_escrow
        try:
            self.sponsor_restitution_debt[sponsor_id] = prev_debt + to_debt
        except Exception:
            if had_escrow:
                self.escrow_balances[entity_id] = prev_escrow
            else:
                self.escrow_balances.pop(entity_id, None)
            raise

        rec = RestitutionRecord(
            sanction_id=sanction_id,
            entity_id=entity_id,
            sponsor_id=sponsor_id,
            verified_harm=verified_harm,
            assessed_amount=requested_amount,
            deducted_from_escrow=from_escrow,
            added_to_sponsor_debt=to_debt,
            rolled_back=False,
        )
        self.records[sanction_id] = rec
        return rec

    def rollback_restitution(self, sanction_id: str) -> RestitutionRecord:
        """Symmetrically unwind slashed escrow and sponsor debt atomically on appeal reversal."""
        rec = self.records[sanction_id]
        if rec.rolled_back:
            return rec

        had_escrow = rec.entity_id in self.escrow_balances
        prev_escrow = self.escrow_balances.get(rec.entity_id, Fraction(0))
        prev_debt = self.sponsor_restitution_debt.get(rec.sponsor_id, Fraction(0))

        self.escrow_balances[rec.entity_id] = prev_escrow + rec.deducted_from_escrow
        try:
            self.sponsor_restitution_debt[rec.sponsor_id] = max(
                Fraction(0), prev_debt - rec.added_to_sponsor_debt
            )
        except Exception:
            if had_escrow:
                self.escrow_balances[rec.entity_id] = prev_escrow
            else:
                self.escrow_balances.pop(rec.entity_id, None)
            raise

        updated = RestitutionRecord(
            rec.sanction_id,
            rec.entity_id,
            rec.sponsor_id,
            rec.verified_harm,
            rec.assessed_amount,
            rec.deducted_from_escrow,
            rec.added_to_sponsor_debt,
            rolled_back=True,
        )
        self.records[sanction_id] = updated
        return updated
