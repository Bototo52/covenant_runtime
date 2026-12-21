"""Stage B <-> Stage C out-of-band integration bridge.

Connects Stage C's Commit-Reveal Evidence Vault, Meta-Auditor, and Drift Detector
to Stage B's allocator and ledger while strictly preserving Stage B's constitutional
invariants: standing and recognized preservation (P) are never revoked by a Stage C
quarantine, drift signal, or verifier freeze.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import hashlib
from typing import Dict, List, Optional, Sequence, Set, Tuple

from stage_b.allocation import allocate_round
from stage_b.ledger import StageBLedger
from stage_b.models import AssignmentClaim, EntityRoundInput, RoundAllocationResult
from stage_b.verification import VerifierProfile, is_verifier_eligible
from stage_c.drift_detector import DriftDetector, DriftSignal
from stage_c.evidence_vault import CommitRevealEvidenceVault
from stage_c.meta_auditor import MetaAuditor, VerifierAction


@dataclass(frozen=True)
class BridgedRoundReport:
    round_num: int
    allocation: RoundAllocationResult
    quarantined_assignments: Tuple[str, ...]
    drift_signals: Dict[str, DriftSignal]
    observed_ledger_events: int


class StageBCBridge:
    """Out-of-band observer and pre-admission gate between Stage B and Stage C."""

    def __init__(
        self,
        vault: CommitRevealEvidenceVault,
        auditor: MetaAuditor,
        detector: DriftDetector,
    ) -> None:
        self.vault = vault
        self.auditor = auditor
        self.detector = detector
        self._observed_event_ids: Set[str] = {
            str(rec.payload["event_id"])
            for rec in self.vault.chain
            if rec.kind == "stage_b_ledger_event" and "event_id" in rec.payload
        }
        self._observed_drift_rounds: Dict[Tuple[str, int], DriftSignal] = {}

    def active_quarantined_assignments(self, round_num: int) -> Set[str]:
        active: Set[str] = set()
        for receipt in self.vault.receipts.values():
            if self.vault.is_quarantined(receipt.receipt_id, round_num):
                active.add(receipt.assignment_id)
        return active

    def active_quarantined_scopes(self, round_num: int) -> Set[Tuple[str, str]]:
        """Return active (entity_id, assignment_id) quarantine scopes."""
        scopes: Set[Tuple[str, str]] = set()
        for receipt in self.vault.receipts.values():
            if self.vault.is_quarantined(receipt.receipt_id, round_num):
                scopes.add((receipt.entity_id, receipt.assignment_id))
        return scopes

    def can_verifier_decide(
        self,
        verifier: VerifierProfile,
        claimant_id: str,
        decision_id: Optional[str] = None,
        criterion_id: Optional[str] = None,
    ) -> bool:
        if self.auditor.is_verifier_frozen(verifier.verifier_id):
            return False
        return is_verifier_eligible(
            verifier, claimant_id, decision_id=decision_id, criterion_id=criterion_id
        )

    def record_verifier_outcome(self, action: VerifierAction) -> bool:
        return self.auditor.record_action(action)

    def observe_ledger_events(self, ledger: StageBLedger) -> int:
        added = 0
        for ev in ledger.events:
            if ev.event_id in self._observed_event_ids:
                continue
            payload_digest = hashlib.sha256(
                repr(sorted(ev.payload.items())).encode("utf-8")
            ).hexdigest()
            self.vault._append_chain(
                "stage_b_ledger_event",
                event_id=ev.event_id,
                round_num=ev.round_num,
                event_kind=ev.kind,
                payload_digest=payload_digest,
            )
            self._observed_event_ids.add(ev.event_id)
            added += 1
        return added

    def run_gated_round(
        self,
        round_num: int,
        capacity: Fraction,
        entities: Sequence[EntityRoundInput],
        independent_observations: Optional[Dict[str, Fraction]] = None,
        ledger: Optional[StageBLedger] = None,
    ) -> BridgedRoundReport:
        # 1. Validate original submission and observations before mutating any Stage C state
        allocate_round(capacity, entities)
        if independent_observations:
            for aid, obs in independent_observations.items():
                if obs < 0:
                    raise ValueError(f"observed need for {aid!r} must be non-negative")

        quarantined = self.active_quarantined_assignments(round_num)
        quarantined_scopes = self.active_quarantined_scopes(round_num)
        gated_entities: List[EntityRoundInput] = []
        drift_signals: Dict[str, DriftSignal] = {}

        for e in entities:
            entity_subject_to_discretionary_pause = False
            gated_assigns: List[AssignmentClaim] = []
            for a in e.assignments:
                if independent_observations and a.assignment_id in independent_observations:
                    key = (a.assignment_id, round_num)
                    if key in self._observed_drift_rounds:
                        drift_signals[a.assignment_id] = self._observed_drift_rounds[key]
                    else:
                        obs = independent_observations[a.assignment_id]
                        sig = self.detector.observe_independent_evidence(
                            a.assignment_id, a.verified_need, obs
                        )
                        self._observed_drift_rounds[key] = sig
                        drift_signals[a.assignment_id] = sig
                if a.assignment_id in quarantined:
                    if (e.entity_id, a.assignment_id) in quarantined_scopes:
                        entity_subject_to_discretionary_pause = True
                    # Keep original requested_amount intact so withheld units are not misclassified as voluntary release
                    gated_assigns.append(
                        AssignmentClaim(
                            a.assignment_id,
                            a.commitment_id,
                            a.operating_floor,
                            Fraction(0),
                            a.requested_amount,
                        )
                    )
                else:
                    gated_assigns.append(a)

            gated_entities.append(
                EntityRoundInput(
                    entity_id=e.entity_id,
                    account_id=e.account_id,
                    preservation_cost=e.preservation_cost,
                    discretionary_need=(
                        Fraction(0) if entity_subject_to_discretionary_pause else e.discretionary_need
                    ),
                    assignments=tuple(gated_assigns),
                    preservation_indivisible=e.preservation_indivisible,
                )
            )

        alloc = allocate_round(capacity, gated_entities)
        observed_count = self.observe_ledger_events(ledger) if ledger is not None else 0
        return BridgedRoundReport(
            round_num=round_num,
            allocation=alloc,
            quarantined_assignments=tuple(sorted(quarantined)),
            drift_signals=drift_signals,
            observed_ledger_events=observed_count,
        )
