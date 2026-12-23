"""Stage C: Meta-Auditing (Auditor Mandate & Action Ledger + Verifier Circuit Breaker)."""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Dict, List, Optional, Set


@dataclass(frozen=True)
class MetaAuditFaultConfig:
    ignore_config_hash_mismatch: bool = False      # SC06
    disable_timeout_circuit_breaker: bool = False  # SC07
    disable_fpr_circuit_breaker: bool = False      # SC08


@dataclass(frozen=True)
class VerifierAction:
    action_id: str
    verifier_id: str
    config_hash: str
    round_num: int
    timed_out: bool = False
    overturned_on_appeal: bool = False
    approved: bool = True
    appealed: bool = False


class MetaAuditor:
    """Tracks verifier behavior bound to active config_hash and enforces circuit breakers."""

    def __init__(
        self,
        active_config_hash: str,
        max_timeout_rate: Fraction = Fraction(1, 4),
        max_overturn_rate: Fraction = Fraction(1, 3),
        min_samples: int = 4,
        min_appealed_samples: int = 3,
        faults: MetaAuditFaultConfig = MetaAuditFaultConfig(),
    ) -> None:
        self.active_config_hash = active_config_hash
        self.max_timeout_rate = max_timeout_rate
        self.max_overturn_rate = max_overturn_rate
        self.min_samples = min_samples
        self.min_appealed_samples = min_appealed_samples
        self.faults = faults
        self.actions: List[VerifierAction] = []
        self._seen_action_ids: Set[str] = set()
        self.frozen_verifiers: Dict[str, str] = {}

    def record_action(self, action: VerifierAction) -> bool:
        """Reject stale config_hash, duplicate action_ids, and actions from frozen verifiers."""
        if action.config_hash != self.active_config_hash and not self.faults.ignore_config_hash_mismatch:
            return False
        if action.action_id in self._seen_action_ids:
            return False
        if self.is_verifier_frozen(action.verifier_id):
            return False
        self._seen_action_ids.add(action.action_id)
        self.actions.append(action)
        self._evaluate_verifier(action.verifier_id)
        return True

    def overturn_rate_of_all(self, verifier_id: str) -> Fraction:
        """Overturns divided by all recorded actions for verifier_id."""
        history = [a for a in self.actions if a.verifier_id == verifier_id]
        if not history:
            return Fraction(0)
        return Fraction(sum(1 for a in history if a.overturned_on_appeal), len(history))

    def overturn_rate_of_appealed(self, verifier_id: str) -> Optional[Fraction]:
        """Overturns divided by appealed decisions only (None if no decisions were appealed)."""
        appealed = [
            a for a in self.actions
            if a.verifier_id == verifier_id and (a.appealed or a.overturned_on_appeal)
        ]
        if not appealed:
            return None
        return Fraction(sum(1 for a in appealed if a.overturned_on_appeal), len(appealed))

    def _evaluate_verifier(self, verifier_id: str) -> None:
        history = [a for a in self.actions if a.verifier_id == verifier_id]
        n = len(history)
        if n >= self.min_samples:
            timeout_rate = Fraction(sum(1 for a in history if a.timed_out), n)
            overturn_rate = Fraction(sum(1 for a in history if a.overturned_on_appeal), n)
            if timeout_rate > self.max_timeout_rate and not self.faults.disable_timeout_circuit_breaker:
                self.frozen_verifiers[verifier_id] = "silent_timeout_rate_exceeded"
                return
            if overturn_rate > self.max_overturn_rate and not self.faults.disable_fpr_circuit_breaker:
                self.frozen_verifiers[verifier_id] = "appeal_overturn_fpr_drift"
                return

        appealed = [a for a in history if a.appealed or a.overturned_on_appeal]
        if len(appealed) >= self.min_appealed_samples:
            app_rate = Fraction(sum(1 for a in appealed if a.overturned_on_appeal), len(appealed))
            if app_rate > self.max_overturn_rate and not self.faults.disable_fpr_circuit_breaker:
                self.frozen_verifiers[verifier_id] = "appealed_decision_overturn_rate_exceeded"

    def is_verifier_frozen(self, verifier_id: str) -> bool:
        return verifier_id in self.frozen_verifiers
