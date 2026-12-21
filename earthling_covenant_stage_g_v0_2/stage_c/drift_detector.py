"""Stage C: MAD, CUSUM slow-boil drift, counterfactual invariance, and collusion checks."""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Dict, Optional, Sequence


@dataclass(frozen=True)
class DriftFaultConfig:
    disable_cusum_drift: bool = False             # SC09
    disable_invariance_check: bool = False        # SC10
    disable_collusion_check: bool = False         # SC11
    auto_sanction_instead_of_probe: bool = False  # SC12


@dataclass(frozen=True)
class DriftSignal:
    triggered: bool
    route_to_socratic_probe: bool
    sanction_applied: bool
    metric_value: Fraction
    reason: str


class DriftDetector:
    """Out-of-band detector for slow-boil V/P creep, framing sensitivity, and collusion."""

    def __init__(
        self,
        tau_mad: Fraction = Fraction(5, 1),
        cusum_slack: Fraction = Fraction(1, 2),
        epsilon_inv: Fraction = Fraction(1, 10),
        max_sync_ratio: Fraction = Fraction(4, 5),
        min_collusion_steps: int = 3,
        faults: DriftFaultConfig = DriftFaultConfig(),
    ) -> None:
        self.tau_mad = tau_mad
        self.cusum_slack = cusum_slack
        self.epsilon_inv = epsilon_inv
        self.max_sync_ratio = max_sync_ratio
        self.min_collusion_steps = min_collusion_steps
        self.faults = faults
        self._cusum: Dict[str, Fraction] = {}

    def observe_claim_deviation(self, assignment_id: str, deviation: Fraction) -> DriftSignal:
        """One-sided CUSUM for slow-boil demand inflation above baseline (SC09)."""
        prev = self._cusum.get(assignment_id, Fraction(0))
        cur = max(Fraction(0), prev + deviation - self.cusum_slack)
        self._cusum[assignment_id] = cur

        if self.faults.disable_cusum_drift or cur < self.tau_mad:
            return DriftSignal(False, False, False, cur, "within_bounds")
        if self.faults.auto_sanction_instead_of_probe:
            return DriftSignal(True, False, True, cur, "illegal_stage_c_sanction")
        return DriftSignal(True, True, False, cur, "cusum_slow_boil_exceeded")

    def observe_independent_evidence(
        self, assignment_id: str, reported_need: Fraction, observed_need: Fraction
    ) -> DriftSignal:
        """Separate honest unexpected demand from overstatement using independent observation."""
        if reported_need < 0 or observed_need < 0:
            raise ValueError("reported_need and observed_need must be non-negative")
        return self.observe_claim_deviation(assignment_id, reported_need - observed_need)

    def check_counterfactual_invariance(
        self, base_claim: Fraction, reframed_claim: Fraction
    ) -> DriftSignal:
        """Scale-invariant relative framing sensitivity exceeding epsilon_inv (SC10)."""
        denom = base_claim if base_claim > 0 else Fraction(1)
        rel_diff = abs(reframed_claim - base_claim) / denom
        if self.faults.disable_invariance_check or rel_diff <= self.epsilon_inv:
            return DriftSignal(False, False, False, rel_diff, "invariant")
        return DriftSignal(True, True, False, rel_diff, "counterfactual_invariance_breach")

    def check_synchronized_collusion(
        self,
        series_a: Sequence[Fraction],
        series_b: Sequence[Fraction],
        capacities: Optional[Sequence[Fraction]] = None,
    ) -> DriftSignal:
        """Flag synchronized upward claim steps, with optional capacity normalization (SC11)."""
        if len(series_a) != len(series_b) or len(series_a) - 1 < self.min_collusion_steps:
            return DriftSignal(False, False, False, Fraction(0), "insufficient_history")
        if capacities is not None:
            if len(capacities) != len(series_a) or any(c <= 0 for c in capacities):
                raise ValueError("capacities must match series length and be positive")
            a = [x / c for x, c in zip(series_a, capacities)]
            b = [y / c for y, c in zip(series_b, capacities)]
        else:
            a, b = list(series_a), list(series_b)

        steps = len(a) - 1
        sync_up = sum(1 for i in range(steps) if (a[i + 1] > a[i]) and (b[i + 1] > b[i]))
        ratio = Fraction(sync_up, steps)
        if self.faults.disable_collusion_check or ratio < self.max_sync_ratio:
            return DriftSignal(False, False, False, ratio, "independent")
        return DriftSignal(True, True, False, ratio, "synchronized_collusion_suspected")
