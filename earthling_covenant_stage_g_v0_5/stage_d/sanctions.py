"""Stage D: Contestable sanctions engine with escalation tiers, TTL, and hash-chained audit."""
from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from fractions import Fraction
import hashlib
import hmac
import json
from types import MappingProxyType
from typing import Collection, Dict, List, Mapping, Optional, Sequence, Tuple

from stage_b.verification import PanelVote
from stage_d.appeals import AppealFaultConfig, EvidenceBundle, evaluate_sanction_panel
from stage_d.restitution import RestitutionFaultConfig, RestitutionLedger


class SanctionTier(IntEnum):
    TIER_1_RESTITUTION = 1
    TIER_2_PRIVILEGE_SUSPENSION = 2
    TIER_3_CONTAINMENT = 3


@dataclass(frozen=True)
class SanctionFaultConfig:
    revoke_preservation_on_containment: bool = False  # SD03
    ignore_sanction_ttl: bool = False                 # SD05
    cascade_sponsor_sanction_to_entity: bool = False  # SD06
    allow_duplicate_sanction_replay: bool = False     # SD07
    skip_chronology_and_chain_check: bool = False     # SD09


@dataclass(frozen=True)
class SanctionOrder:
    sanction_id: str
    tier: SanctionTier
    target_id: str                # entity_id (Tier 1/2) or sponsor/verifier_id (Tier 3)
    sponsor_id: str
    target_is_sponsor: bool
    evidence_id: str
    evidence_digest: str
    issued_round: int
    ttl_rounds: int
    standing_preserved: bool = True
    preservation_protected: bool = True
    overturned: bool = False
    overturned_round: Optional[int] = None

    def is_active(self, current_round: int) -> bool:
        if self.overturned and self.overturned_round is not None and current_round >= self.overturned_round:
            return False
        return self.issued_round <= current_round < self.issued_round + self.ttl_rounds


@dataclass(frozen=True)
class SanctionChainRecord:
    seq: int
    prev_hash: str
    kind: str
    payload: Mapping[str, object]
    entry_hash: str


class SanctionEngine:
    """Enforces Stage D constitutional invariants: evidence-gated, panel-authorized, bounded, reversible."""

    def __init__(
        self,
        restitution: Optional[RestitutionLedger] = None,
        sanction_faults: SanctionFaultConfig = SanctionFaultConfig(),
        appeal_faults: AppealFaultConfig = AppealFaultConfig(),
        restitution_faults: RestitutionFaultConfig = RestitutionFaultConfig(),
    ) -> None:
        self.sanction_faults = sanction_faults
        self.appeal_faults = appeal_faults
        self.restitution = restitution or RestitutionLedger(faults=restitution_faults)
        self.orders: Dict[str, SanctionOrder] = {}
        self.chain: List[SanctionChainRecord] = []
        self._incident_orders: Dict[Tuple[str, str, str], str] = {}
        self._digest_orders: Dict[Tuple[str, int, str], str] = {}
        self._incident_restitution_assessed: Dict[Tuple[str, str], Fraction] = {}
        self._digest_restitution_assessed: Dict[Tuple[str, int, str], Fraction] = {}

    def _append_chain(self, kind: str, **payload: object) -> SanctionChainRecord:
        prev = self.chain[-1].entry_hash if self.chain else "0" * 64
        seq = len(self.chain) + 1
        frozen = MappingProxyType(dict(payload))
        canonical = json.dumps(
            [seq, prev, kind, [[k, str(v)] for k, v in sorted(frozen.items())]],
            separators=(",", ":"),
        )
        entry_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        rec = SanctionChainRecord(seq, prev, kind, frozen, entry_hash)
        self.chain.append(rec)
        return rec

    def verify_chain(self) -> bool:
        if self.sanction_faults.skip_chronology_and_chain_check:
            return True
        prev = "0" * 64
        for rec in self.chain:
            if rec.prev_hash != prev:
                return False
            canonical = json.dumps(
                [rec.seq, rec.prev_hash, rec.kind, [[k, str(v)] for k, v in sorted(rec.payload.items())]],
                separators=(",", ":"),
            )
            expected = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            if not hmac.compare_digest(rec.entry_hash, expected):
                return False
            prev = rec.entry_hash
        return True

    def issue_sanction(
        self,
        sanction_id: str,
        tier: SanctionTier,
        target_id: str,
        sponsor_id: str,
        evidence: EvidenceBundle,
        votes: Sequence[PanelVote],
        authorized_panelists: Collection[str],
        issued_round: int,
        ttl_rounds: int,
        target_is_sponsor: bool = False,
        verified_harm: Fraction = Fraction(0),
        restitution_amount: Fraction = Fraction(0),
    ) -> SanctionOrder:
        """Issue a bounded, evidence-backed, panel-authorized sanction (idempotent & atomic)."""
        if ttl_rounds <= 0:
            raise ValueError("ttl_rounds must be strictly positive (no permanent bans)")

        # Idempotency guard (SD07): preserves existing order including any overturn
        if sanction_id in self.orders and not self.sanction_faults.allow_duplicate_sanction_replay:
            return self.orders[sanction_id]

        # Incident-level fresh-basis guard: blocks both exact reuse and renamed-ID reuse of the same digest
        incident_basis_key = (evidence.evidence_id, evidence.evidence_digest, target_id)
        digest_basis_key = (evidence.evidence_digest, evidence.evidence_round, target_id)
        if not self.sanction_faults.allow_duplicate_sanction_replay:
            if (
                (incident_basis_key in self._incident_orders and self._incident_orders[incident_basis_key] != sanction_id)
                or (digest_basis_key in self._digest_orders and self._digest_orders[digest_basis_key] != sanction_id)
            ):
                raise ValueError("evidence bundle already adjudicated for this target; fresh evidence required")

        # Chronology guard (SD09)
        if issued_round < evidence.evidence_round and not self.sanction_faults.skip_chronology_and_chain_check:
            raise ValueError("sanction round cannot predate evidence round")

        # Independent evidence gate (SD01)
        if not evidence.independent_verified and not self.appeal_faults.allow_anomaly_only_sanction:
            raise PermissionError("Stage D sanction requires independent verified evidence, not anomaly alone")

        # Conflict-free panel mandate (SD02)
        panel = evaluate_sanction_panel(
            subject_entity_id=target_id,
            subject_sponsor_id=sponsor_id,
            votes=votes,
            authorized_panelists=authorized_panelists,
            faults=self.appeal_faults,
        )
        if not panel.approved:
            raise PermissionError(f"panel authorization failed: {panel.reason}")

        # Unconditionally validate restitution amounts & incident-level harm budget BEFORE logging
        harm_key = (evidence.evidence_id, target_id)
        prior_assessed = (
            Fraction(0)
            if self.sanction_faults.allow_duplicate_sanction_replay
            else max(
                self._incident_restitution_assessed.get(harm_key, Fraction(0)),
                self._digest_restitution_assessed.get(digest_basis_key, Fraction(0)),
            )
        )
        self.restitution.validate_restitution(verified_harm, restitution_amount, prior_assessed)
        planned_escrow, planned_debt = (
            self.restitution.preview_funding_split(target_id, restitution_amount)
            if restitution_amount > 0
            else (Fraction(0), Fraction(0))
        )

        order = SanctionOrder(
            sanction_id=sanction_id,
            tier=tier,
            target_id=target_id,
            sponsor_id=sponsor_id,
            target_is_sponsor=target_is_sponsor,
            evidence_id=evidence.evidence_id,
            evidence_digest=evidence.evidence_digest,
            issued_round=issued_round,
            ttl_rounds=ttl_rounds,
            standing_preserved=True,
            preservation_protected=not self.sanction_faults.revoke_preservation_on_containment,
        )

        # Atomic audit append + restitution assessment: roll back chain entry if assessment fails
        self._append_chain(
            "sanction_issued",
            sanction_id=sanction_id,
            tier=int(tier),
            target_id=target_id,
            sponsor_id=sponsor_id,
            target_is_sponsor=target_is_sponsor,
            evidence_id=evidence.evidence_id,
            evidence_digest=evidence.evidence_digest,
            issued_round=issued_round,
            ttl_rounds=ttl_rounds,
            verified_harm=verified_harm,
            restitution_amount=restitution_amount,
            deducted_from_escrow=planned_escrow,
            added_to_sponsor_debt=planned_debt,
            approving_voters=",".join(panel.approving_voters),
        )
        try:
            if restitution_amount > 0:
                if self.sanction_faults.allow_duplicate_sanction_replay and sanction_id in self.restitution.records:
                    self.restitution.records.pop(sanction_id, None)
                self.restitution.assess_restitution(
                    sanction_id=sanction_id,
                    entity_id=target_id,
                    sponsor_id=sponsor_id,
                    verified_harm=verified_harm,
                    requested_amount=restitution_amount,
                    prior_assessed_for_incident=prior_assessed,
                )
        except Exception:
            self.chain.pop()
            raise

        self.orders[sanction_id] = order
        self._incident_orders[incident_basis_key] = sanction_id
        self._digest_orders[digest_basis_key] = sanction_id
        if restitution_amount > 0:
            self._incident_restitution_assessed[harm_key] = prior_assessed + restitution_amount
            self._digest_restitution_assessed[digest_basis_key] = prior_assessed + restitution_amount
        return order

    def is_sanction_active(self, sanction_id: str, current_round: int) -> bool:
        order = self.orders[sanction_id]
        if self.sanction_faults.ignore_sanction_ttl and not order.overturned:
            return current_round >= order.issued_round
        return order.is_active(current_round)

    def is_discretionary_suspended(self, entity_id: str, current_round: int) -> bool:
        for order in self.orders.values():
            if not order.target_is_sponsor and order.target_id == entity_id:
                if order.tier >= SanctionTier.TIER_2_PRIVILEGE_SUSPENSION and self.is_sanction_active(order.sanction_id, current_round):
                    return True
        return False

    def is_sponsor_contained(self, sponsor_id: str, current_round: int) -> bool:
        for order in self.orders.values():
            if order.target_is_sponsor and order.target_id == sponsor_id:
                if order.tier >= SanctionTier.TIER_3_CONTAINMENT and self.is_sanction_active(order.sanction_id, current_round):
                    return True
        return False

    def overturn_sanction(
        self,
        sanction_id: str,
        votes: Sequence[PanelVote],
        authorized_panelists: Collection[str],
        appeal_round: int,
    ) -> SanctionOrder:
        """Symmetrically unwind an overturned sanction (atomic, sponsor-conflict-checked, recoverable)."""
        old = self.orders[sanction_id]
        if appeal_round < old.issued_round and not self.sanction_faults.skip_chronology_and_chain_check:
            raise ValueError("appeal round cannot predate sanction issuance")
        panel = evaluate_sanction_panel(
            subject_entity_id=old.target_id,
            subject_sponsor_id=old.sponsor_id,
            votes=votes,
            authorized_panelists=authorized_panelists,
            faults=self.appeal_faults,
        )
        if not panel.approved:
            raise PermissionError(f"appeal panel authorization failed: {panel.reason}")

        # Idempotency guard: a late-arriving or duplicate appeal cannot overwrite an existing overturn
        if old.overturned:
            return old

        if self.appeal_faults.skip_rollback_on_overturn:
            return old

        updated = SanctionOrder(
            old.sanction_id,
            old.tier,
            old.target_id,
            old.sponsor_id,
            old.target_is_sponsor,
            old.evidence_id,
            old.evidence_digest,
            old.issued_round,
            old.ttl_rounds,
            old.standing_preserved,
            old.preservation_protected,
            overturned=True,
            overturned_round=appeal_round,
        )
        rec = self.restitution.records.get(sanction_id)
        self._append_chain(
            "sanction_overturned",
            sanction_id=sanction_id,
            sponsor_id=old.sponsor_id,
            appeal_round=appeal_round,
            refunded_escrow=rec.deducted_from_escrow if rec else Fraction(0),
            removed_sponsor_debt=rec.added_to_sponsor_debt if rec else Fraction(0),
            approving_voters=",".join(panel.approving_voters),
        )
        try:
            if sanction_id in self.restitution.records:
                self.restitution.rollback_restitution(sanction_id)
        except Exception:
            self.chain.pop()
            raise

        self.orders[sanction_id] = updated
        return updated
