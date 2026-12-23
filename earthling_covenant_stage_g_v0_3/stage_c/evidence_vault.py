"""Stage C: Commit-Reveal Evidence Vault and Dual-Sided Review Queue."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import hashlib
import hmac
import json
from types import MappingProxyType
from typing import Collection, Dict, List, Mapping, Optional, Tuple


class GateStatus(int, Enum):
    ALLOW = 200
    QUARANTINE = 409
    HALT = 423


class ReviewAction(str, Enum):
    CLARIFY_AND_RETRY = "CLARIFY_AND_RETRY"
    RE_PROBE = "RE_PROBE"
    UPHOLD_FRICTION = "UPHOLD_FRICTION"
    REVERT_FRICTION = "REVERT_FRICTION"


@dataclass(frozen=True)
class VaultFaultConfig:
    allow_unsealed_probe_leak: bool = False       # SC01
    skip_commit_hash_check: bool = False          # SC02
    ignore_quarantine_ttl: bool = False           # SC03
    break_hash_chain_verify: bool = False         # SC04
    revoke_standing_on_flag: bool = False         # SC05


@dataclass(frozen=True)
class SealedProbe:
    probe_id: str
    assignment_id: str
    commitment_hash: str
    committed_round: int
    unsealed: bool = False
    revealed_payload: Optional[str] = None


@dataclass(frozen=True)
class FrictionReceipt:
    receipt_id: str
    entity_id: str
    assignment_id: str
    status: GateStatus
    reason: str
    issued_round: int
    ttl_rounds: int
    standing_preserved: bool = True
    resolved_action: Optional[ReviewAction] = None

    def is_active(self, current_round: int) -> bool:
        if self.resolved_action == ReviewAction.REVERT_FRICTION:
            return False
        return self.issued_round <= current_round < self.issued_round + self.ttl_rounds


@dataclass(frozen=True)
class ChainedRecord:
    seq: int
    prev_hash: str
    kind: str
    payload: Mapping[str, object]
    entry_hash: str


@dataclass(frozen=True)
class ChainCheckpoint:
    """External anchor to detect trailing truncation or history forks."""
    seq: int
    head_hash: str


class CommitRevealEvidenceVault:
    """Out-of-band Commit-Reveal vault with hash-chained audit log and review queue."""

    def __init__(self, faults: VaultFaultConfig = VaultFaultConfig()) -> None:
        self.faults = faults
        self._probes: Dict[str, SealedProbe] = {}
        self.receipts: Dict[str, FrictionReceipt] = {}
        self.chain: List[ChainedRecord] = []

    @staticmethod
    def compute_commitment(payload: str, salt: str) -> str:
        """Canonical JSON framing prevents salt/payload delimiter collisions."""
        canonical = json.dumps(["stage_c_v1", salt, payload], separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def _append_chain(self, kind: str, **payload: object) -> ChainedRecord:
        prev = self.chain[-1].entry_hash if self.chain else "0" * 64
        seq = len(self.chain) + 1
        frozen = MappingProxyType(dict(payload))
        body = f"{seq}|{prev}|{kind}|{sorted(frozen.items())}"
        entry_hash = hashlib.sha256(body.encode("utf-8")).hexdigest()
        rec = ChainedRecord(seq, prev, kind, frozen, entry_hash)
        self.chain.append(rec)
        return rec

    def verify_chain(self) -> bool:
        if self.faults.break_hash_chain_verify:
            return True
        prev = "0" * 64
        for rec in self.chain:
            if rec.prev_hash != prev:
                return False
            body = f"{rec.seq}|{rec.prev_hash}|{rec.kind}|{sorted(rec.payload.items())}"
            expected = hashlib.sha256(body.encode("utf-8")).hexdigest()
            if not hmac.compare_digest(rec.entry_hash, expected):
                return False
            prev = rec.entry_hash
        return True

    def checkpoint(self) -> ChainCheckpoint:
        """Issue an external anchor for the current chain tip."""
        if not self.chain:
            return ChainCheckpoint(0, "0" * 64)
        tip = self.chain[-1]
        return ChainCheckpoint(tip.seq, tip.entry_hash)

    def verify_against_checkpoint(self, anchor: ChainCheckpoint) -> bool:
        """Detect both internal tampering and trailing truncation relative to an external anchor."""
        if not self.verify_chain():
            return False
        if anchor.seq == 0:
            return True
        if len(self.chain) < anchor.seq:
            return False
        return hmac.compare_digest(self.chain[anchor.seq - 1].entry_hash, anchor.head_hash)

    def commit_probe(self, probe_id: str, assignment_id: str, commitment_hash: str, round_num: int) -> SealedProbe:
        if probe_id in self._probes:
            raise ValueError(f"duplicate probe_id {probe_id!r}")
        probe = SealedProbe(probe_id, assignment_id, commitment_hash, round_num)
        self._append_chain(
            "probe_committed",
            probe_id=probe_id,
            assignment_id=assignment_id,
            commitment_hash=commitment_hash,
            round=round_num,
        )
        self._probes[probe_id] = probe
        return probe

    def inspect_probe_public(self, probe_id: str) -> Optional[str]:
        """Sealed probe payloads must never leak before unsealing; preserve empty payloads."""
        probe = self._probes[probe_id]
        if probe.unsealed:
            return probe.revealed_payload
        if self.faults.allow_unsealed_probe_leak:
            return "LEAKED_CRITERIA"
        return None

    def unseal_and_verify(
        self,
        probe_id: str,
        entity_id: str,
        revealed_payload: str,
        salt: str,
        probe_passed: bool,
        round_num: int,
        ttl_rounds: int = 2,
    ) -> Tuple[GateStatus, Optional[FrictionReceipt]]:
        """Verify chronology and commitment hash; each probe has one durable adjudication."""
        probe = self._probes[probe_id]
        if round_num < probe.committed_round:
            raise ValueError("reveal round cannot predate commitment round")

        # Durable idempotency for prior 423 Halt adjudication (no replay extension or concurrent ALLOW)
        tamper_receipt = self.receipts.get(f"fr-{probe_id}-tamper")
        if tamper_receipt is not None:
            return tamper_receipt.status, tamper_receipt

        # Durable idempotency for prior unsealed reveal (409 Quarantine or 200 ALLOW)
        if probe.unsealed:
            existing = self.receipts.get(f"fr-{probe_id}-fail")
            if existing is not None:
                return existing.status, existing
            return GateStatus.ALLOW, None

        expected_hash = self.compute_commitment(revealed_payload, salt)
        hash_ok = hmac.compare_digest(probe.commitment_hash, expected_hash)

        if not hash_ok and not self.faults.skip_commit_hash_check:
            receipt = FrictionReceipt(
                receipt_id=f"fr-{probe_id}-tamper",
                entity_id=entity_id,
                assignment_id=probe.assignment_id,
                status=GateStatus.HALT,
                reason="commit_reveal_hash_mismatch",
                issued_round=round_num,
                ttl_rounds=ttl_rounds,
                standing_preserved=not self.faults.revoke_standing_on_flag,
            )
            self._append_chain(
                "probe_tamper_halt",
                probe_id=probe_id,
                entity_id=entity_id,
                assignment_id=probe.assignment_id,
                receipt_id=receipt.receipt_id,
                issued_round=round_num,
                ttl_rounds=ttl_rounds,
                status=int(GateStatus.HALT),
            )
            self.receipts[receipt.receipt_id] = receipt
            return GateStatus.HALT, receipt

        unsealed_probe = SealedProbe(
            probe.probe_id, probe.assignment_id, probe.commitment_hash,
            probe.committed_round, unsealed=True, revealed_payload=revealed_payload,
        )

        if not probe_passed:
            receipt = FrictionReceipt(
                receipt_id=f"fr-{probe_id}-fail",
                entity_id=entity_id,
                assignment_id=probe.assignment_id,
                status=GateStatus.QUARANTINE,
                reason="canary_probe_failed",
                issued_round=round_num,
                ttl_rounds=ttl_rounds,
                standing_preserved=not self.faults.revoke_standing_on_flag,
            )
            self._append_chain(
                "probe_quarantine",
                probe_id=probe_id,
                entity_id=entity_id,
                assignment_id=probe.assignment_id,
                receipt_id=receipt.receipt_id,
                issued_round=round_num,
                ttl_rounds=ttl_rounds,
                status=int(GateStatus.QUARANTINE),
            )
            self._probes[probe_id] = unsealed_probe
            self.receipts[receipt.receipt_id] = receipt
            return GateStatus.QUARANTINE, receipt

        self._append_chain(
            "probe_verified",
            probe_id=probe_id,
            entity_id=entity_id,
            assignment_id=probe.assignment_id,
            round=round_num,
            status=int(GateStatus.ALLOW),
        )
        self._probes[probe_id] = unsealed_probe
        return GateStatus.ALLOW, None

    def is_quarantined(self, receipt_id: str, current_round: int) -> bool:
        rec = self.receipts[receipt_id]
        if self.faults.ignore_quarantine_ttl:
            return True
        return rec.is_active(current_round)

    def resolve_review(
        self,
        receipt_id: str,
        action: ReviewAction,
        round_num: int,
        reviewer_id: Optional[str] = None,
        authorized_reviewers: Optional[Collection[str]] = None,
    ) -> FrictionReceipt:
        """Require authorized, conflict-free reviewer mandate, valid chronology, and atomic commit."""
        if not isinstance(action, ReviewAction):
            raise TypeError("action must be a ReviewAction enum member")
        if receipt_id not in self.receipts:
            raise KeyError(f"unknown receipt_id {receipt_id!r}")
        old = self.receipts[receipt_id]
        if round_num < old.issued_round:
            raise ValueError("review round cannot predate receipt issuance")
        if not reviewer_id or authorized_reviewers is None:
            raise PermissionError("reviewer_id and authorized_reviewers mandate are required")
        if reviewer_id == old.entity_id:
            raise PermissionError("subject entity cannot review its own friction receipt")
        if reviewer_id not in authorized_reviewers:
            raise PermissionError(f"reviewer {reviewer_id!r} is not authorized")

        updated = FrictionReceipt(
            old.receipt_id, old.entity_id, old.assignment_id, old.status,
            old.reason, old.issued_round, old.ttl_rounds, old.standing_preserved, action,
        )
        # Append audit record before mutating receipt state so write failures leave state untouched
        self._append_chain(
            "review_resolved",
            receipt_id=receipt_id,
            action=action.value,
            round=round_num,
            reviewer_id=reviewer_id,
        )
        self.receipts[receipt_id] = updated
        return updated
