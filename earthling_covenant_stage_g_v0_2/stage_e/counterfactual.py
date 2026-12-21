"""Stage E (SE11): Matched 4-regime environmental counterfactual experiment runner.

Evaluates identical materialized exogenous conditions (demands and shocks) across four regimes:
    Regime A: Ecological controller OFF, Governance interventions OFF
    Regime B: Ecological controller ON,  Governance interventions OFF
    Regime C: Ecological controller OFF, Governance interventions ON
    Regime D: Ecological controller ON,  Governance interventions ON
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from stage_b.models import EntityRoundInput
from stage_c.drift_detector import DriftDetector
from stage_c.evidence_vault import CommitRevealEvidenceVault
from stage_c.meta_auditor import MetaAuditor
from stage_c.stage_b_bridge import StageBCBridge
from stage_d.sanctions import SanctionEngine
from stage_d.stage_bcd_bridge import StageBCDBridge
from stage_e.capacity_controller import ControllerPolicy
from stage_e.ecology import EcosystemState
from stage_e.stage_bcde_bridge import StageEBridge, StageECycleReport


@dataclass(frozen=True)
class CounterfactualFaultConfig:
    ignore_governance_in_counterfactual: bool = False  # SE11


@dataclass(frozen=True)
class RegimeOutcome:
    regime: str
    controller_enabled: bool
    governance_enabled: bool
    stock_survived: bool                 # Continuous survival: min_stock > 0 across the entire horizon
    final_stock_positive: bool           # Terminal stock > 0 (separate from continuous survival)
    min_stock: Fraction
    final_stock: Fraction
    floor_breaches: int
    first_breach_round: Optional[int]
    first_zero_round: Optional[int]
    cumulative_extraction: Fraction
    cumulative_preservation_deficit: Fraction
    emergency_count: int
    recovery_rounds: Optional[int]
    reports: Tuple[StageECycleReport, ...]


@dataclass(frozen=True)
class CounterfactualSummary:
    regimes: Dict[str, RegimeOutcome]
    controller_only_savings: Fraction      # E_A - E_B
    governance_only_savings: Fraction      # E_A - E_C
    combined_savings: Fraction             # E_A - E_D
    synergy_savings: Fraction              # (E_A - E_D) - ((E_A - E_B) + (E_A - E_C))


GovernanceHook = Callable[[int, CommitRevealEvidenceVault, SanctionEngine], None]


def run_four_regime_counterfactual(
    initial_state: EcosystemState,
    base_policy: ControllerPolicy,
    rounds: int,
    entities_by_round: Callable[[int], Sequence[EntityRoundInput]],
    shocks_by_round: Optional[Callable[[int], Fraction]] = None,
    sponsor_by_entity: Optional[Dict[str, str]] = None,
    governance_hook: Optional[GovernanceHook] = None,
    faults: CounterfactualFaultConfig = CounterfactualFaultConfig(),
) -> CounterfactualSummary:
    """Run identical materialized environmental conditions across Regimes A, B, C, and D."""
    materialized_entities: Dict[int, Tuple[EntityRoundInput, ...]] = {
        t: tuple(entities_by_round(t)) for t in range(1, rounds + 1)
    }
    materialized_shocks: Dict[int, Fraction] = {
        t: (Fraction(shocks_by_round(t)) if shocks_by_round is not None else Fraction(0))
        for t in range(1, rounds + 1)
    }

    regime_specs = (
        ("A", False, False),
        ("B", True, False),
        ("C", False, True),
        ("D", True, True),
    )
    outcomes: Dict[str, RegimeOutcome] = {}

    for name, ctrl_on, gov_on in regime_specs:
        vault = CommitRevealEvidenceVault()
        bc = StageBCBridge(vault, MetaAuditor("cfg"), DriftDetector())
        sanctions = SanctionEngine()
        bcd = StageBCDBridge(bc, sanctions)
        pol = ControllerPolicy(
            conservation_target=base_policy.conservation_target,
            max_flow=base_policy.max_flow,
            controller_enabled=ctrl_on,
            panel_deadline_rounds=base_policy.panel_deadline_rounds,
        )
        bridge = StageEBridge(bcd, initial_state, pol)

        reports: List[StageECycleReport] = []
        min_stock = initial_state.stock
        floor_breaches = 0
        cum_extraction = Fraction(0)
        cum_p_deficit = Fraction(0)
        emergencies = 0
        first_breach_round: Optional[int] = None
        first_zero_round: Optional[int] = None
        recovery_rounds: Optional[int] = None

        for t in range(1, rounds + 1):
            if gov_on and governance_hook is not None and not faults.ignore_governance_in_counterfactual:
                governance_hook(t, vault, sanctions)

            ents = materialized_entities[t]
            shock = materialized_shocks[t]
            rep = bridge.run_round(t, ents, sponsor_by_entity=sponsor_by_entity, requested_shock=shock)
            reports.append(rep)

            s_post = rep.ecological_step.post_extraction_stock
            s_close = rep.ecological_step.closing_stock
            round_min = min(s_post, s_close)
            if round_min < min_stock:
                min_stock = round_min
            if round_min == 0 and first_zero_round is None:
                first_zero_round = t
            if rep.ecological_step.external_floor_breach:
                floor_breaches += 1
                if first_breach_round is None:
                    first_breach_round = t
            elif first_breach_round is not None and recovery_rounds is None:
                recovery_rounds = t - first_breach_round

            cum_extraction += rep.ecological_step.extraction
            cum_p_deficit += sum(rep.allocation.preservation_gaps.values(), Fraction(0))
            if rep.emergency is not None:
                emergencies += 1

        final_stock = reports[-1].ecological_step.closing_stock if reports else initial_state.stock
        outcomes[name] = RegimeOutcome(
            regime=name,
            controller_enabled=ctrl_on,
            governance_enabled=gov_on,
            stock_survived=(min_stock > 0),
            final_stock_positive=(final_stock > 0),
            min_stock=min_stock,
            final_stock=final_stock,
            floor_breaches=floor_breaches,
            first_breach_round=first_breach_round,
            first_zero_round=first_zero_round,
            cumulative_extraction=cum_extraction,
            cumulative_preservation_deficit=cum_p_deficit,
            emergency_count=emergencies,
            recovery_rounds=recovery_rounds,
            reports=tuple(reports),
        )

    e_a = outcomes["A"].cumulative_extraction
    e_b = outcomes["B"].cumulative_extraction
    e_c = outcomes["C"].cumulative_extraction
    e_d = outcomes["D"].cumulative_extraction
    ctrl_sav = e_a - e_b
    gov_sav = e_a - e_c
    comb_sav = e_a - e_d
    return CounterfactualSummary(
        regimes=outcomes,
        controller_only_savings=ctrl_sav,
        governance_only_savings=gov_sav,
        combined_savings=comb_sav,
        synergy_savings=comb_sav - (ctrl_sav + gov_sav),
    )
