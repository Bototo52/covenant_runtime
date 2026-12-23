"""Stage E v0.1 11-case acceptance and fault-injection suite (SE01-SE11, 11 distinct switches)."""
from __future__ import annotations

import csv
from dataclasses import dataclass, replace
from fractions import Fraction
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from typing import Callable, List

from stage_b.models import AssignmentClaim, EntityRoundInput
from stage_b.verification import PanelVote
from stage_c.drift_detector import DriftDetector
from stage_c.evidence_vault import CommitRevealEvidenceVault
from stage_c.meta_auditor import MetaAuditor
from stage_c.stage_b_bridge import StageBCBridge
from stage_d.appeals import EvidenceBundle
from stage_d.sanctions import SanctionEngine, SanctionTier
from stage_d.stage_bcd_bridge import StageBCDBridge
from stage_e.capacity_controller import (
    ControllerFaultConfig,
    ControllerPolicy,
    EmergencyStatus,
)
from stage_e.counterfactual import (
    CounterfactualFaultConfig,
    run_four_regime_counterfactual,
)
from stage_e.ecology import (
    EcologyFaultConfig,
    EcosystemState,
    apply_ecological_step,
    piecewise_logistic_growth,
)
from stage_e.stage_bcde_bridge import (
    BridgeFaultConfig,
    StageEBridge,
    compute_extraction_delta,
)

PANEL = frozenset({"P1", "P2", "P3", "P4"})
VOTES_ISSUE = (PanelVote("P1", True), PanelVote("P2", True))
VOTES_APPEAL = (PanelVote("P3", True), PanelVote("P4", True))


@dataclass(frozen=True)
class StageECase:
    case_id: str
    title: str
    run: Callable[[bool], None]


def _make_bcd() -> tuple[CommitRevealEvidenceVault, SanctionEngine, StageBCDBridge]:
    v = CommitRevealEvidenceVault()
    bc = StageBCBridge(v, MetaAuditor("cfg"), DriftDetector())
    eng = SanctionEngine()
    return v, eng, StageBCDBridge(bc, eng)


def _entity(eid: str, p: int = 2, o: int = 8, v: int = 8, w: int = 10, indiv: bool = False) -> EntityRoundInput:
    return EntityRoundInput(
        entity_id=eid,
        account_id=eid,
        preservation_cost=Fraction(p),
        discretionary_need=Fraction(w),
        assignments=(AssignmentClaim(f"{eid}1", "work", Fraction(o), Fraction(v), Fraction(v)),),
        preservation_indivisible=indiv,
    )


def case_se01(fault: bool) -> None:
    """SE01: Ecological floor protection at S=62 (H<=2, X=60 before growth) and S=59 (H=0, stock preserved)."""
    _, _, bcd = _make_bcd()
    eco = EcosystemState(Fraction(62), Fraction(0), Fraction(120), Fraction(60), Fraction(0))
    pol = ControllerPolicy(conservation_target=Fraction(60), max_flow=Fraction(15, 2))
    br = StageEBridge(bcd, eco, pol, controller_faults=ControllerFaultConfig(borrow_next_growth=fault))

    # High demand with P=0 so extraction hits safe harvest budget H=2
    rep = br.run_round(1, [_entity("A", p=0, o=8, v=8, w=20), _entity("B", p=0, o=8, v=8, w=20)])
    assert rep.budget.safe_harvest_budget == Fraction(2)
    assert rep.ecological_step.extraction <= Fraction(2)
    assert rep.ecological_step.post_extraction_stock == Fraction(60)

    # Opening below floor (S=59 < 60): prohibit extraction and preserve observed stock without clamping
    _, _, bcd2 = _make_bcd()
    eco_low = EcosystemState(Fraction(59), Fraction(0), Fraction(120), Fraction(60), Fraction(0))
    br2 = StageEBridge(bcd2, eco_low, pol, controller_faults=ControllerFaultConfig(borrow_next_growth=fault))
    rep2 = br2.run_round(1, [_entity("A", p=0, o=8, v=8, w=20)])
    assert rep2.ecological_step.extraction == Fraction(0)
    assert rep2.ecological_step.post_extraction_stock == Fraction(59)


def case_se02(fault: bool) -> None:
    """SE02: Exact piecewise-logistic growth G(0)=G(K)=0, X+G(X)<=K, exact non-binary fractions."""
    ef = EcologyFaultConfig(use_float_growth=fault)
    assert piecewise_logistic_growth(Fraction(0), Fraction(120), ef) == Fraction(0)
    assert piecewise_logistic_growth(Fraction(120), Fraction(120), ef) == Fraction(0)
    assert piecewise_logistic_growth(Fraction(63), Fraction(120), ef) == Fraction(117, 16)
    assert piecewise_logistic_growth(Fraction(1, 3), Fraction(120), ef) == Fraction(1, 16)
    assert piecewise_logistic_growth(Fraction(1, 7), Fraction(120), ef) == Fraction(3, 112)
    for x in (Fraction(0), Fraction(1, 7), Fraction(30), Fraction(60), Fraction(90), Fraction(120)):
        g = piecewise_logistic_growth(x, Fraction(120), ef)
        assert Fraction(0) <= g <= Fraction(120) - x


def case_se03(fault: bool) -> None:
    """SE03: Conservation of mass — actual total_spent (22), not budget (30), is extracted."""
    v, _, bcd = _make_bcd()
    v.commit_probe("p", "A1", v.compute_commitment("bench", "s"), 1)
    v.unseal_and_verify("p", "A", "bench", "s", False, 2, 4)

    eco = EcosystemState(Fraction(350), Fraction(0), Fraction(640), Fraction(100), Fraction(0))
    pol = ControllerPolicy(conservation_target=Fraction(320), max_flow=Fraction(40))
    br = StageEBridge(bcd, eco, pol, bridge_faults=BridgeFaultConfig(deduct_full_budget_instead_of_spent=fault))

    rep = br.run_round(2, [_entity("A"), _entity("B")])
    assert rep.budget.safe_harvest_budget == Fraction(30)
    assert rep.allocation.total_spent == Fraction(22)
    assert rep.ecological_step.extraction == Fraction(22)
    assert rep.ecological_step.post_extraction_stock == Fraction(328)
    assert rep.ecological_step.growth == Fraction(79, 2)
    assert rep.ecological_step.closing_stock == Fraction(735, 2)
    assert rep.ecological_step.conservation_holds()


def case_se04(fault: bool) -> None:
    """SE04: Physical reserve deposit, shock absorption, and preservation-only draw."""
    ef = EcologyFaultConfig(free_reserve_deposit=fault)
    _, _, bcd = _make_bcd()
    eco = EcosystemState(Fraction(70), Fraction(1), Fraction(120), Fraction(20), Fraction(3))
    pol = ControllerPolicy(conservation_target=Fraction(60), max_flow=Fraction(15, 2))
    br = StageEBridge(bcd, eco, pol, ecology_faults=ef)

    # Round 1: deliver 5, explicitly deposit 2, growth 117/16, shock -165/16 -> S=60, B=3
    r1 = br.run_round(
        1,
        [_entity("A", p=2, o=3, v=3, w=0)],
        requested_deposit=Fraction(2),
        requested_shock=Fraction(-165, 16),
    )
    assert r1.ecological_step.extraction == Fraction(7)
    assert r1.ecological_step.growth == Fraction(117, 16)
    assert r1.ecological_step.closing_stock == Fraction(60)
    assert r1.ecological_step.closing_reserve == Fraction(3)
    assert r1.ecological_step.conservation_holds()

    # Round 2: H=0, P=3 -> draw 3 from reserve, E=0, growth 15/2 -> S=135/2, B=0
    r2 = br.run_round(2, [_entity("A", p=3, o=0, v=0, w=0)])
    assert r2.budget.safe_harvest_budget == Fraction(0)
    assert r2.ecological_step.reserve_draw == Fraction(3)
    assert r2.ecological_step.extraction == Fraction(0)
    assert r2.ecological_step.closing_stock == Fraction(135, 2)
    assert r2.ecological_step.closing_reserve == Fraction(0)
    assert r2.ecological_step.conservation_holds()


def case_se05(fault: bool) -> None:
    """SE05: Scarcity priority preservation at C=20, 16, 4 (P full, W=0, operating shortfalls 0, 2, 8)."""
    bf = BridgeFaultConfig(pay_discretionary_before_operating=fault)
    for cap, expected_each in ((20, 10), (16, 8), (4, 2)):
        _, _, bcd = _make_bcd()
        eco = EcosystemState(Fraction(320 + cap), Fraction(0), Fraction(640), Fraction(100), Fraction(0))
        pol = ControllerPolicy(conservation_target=Fraction(320), max_flow=Fraction(40))
        br = StageEBridge(bcd, eco, pol, bridge_faults=bf)
        rep = br.run_round(1, [_entity("A"), _entity("B")])
        assert rep.allocation.allocations == {"A": Fraction(expected_each), "B": Fraction(expected_each)}
        assert sum(rep.allocation.preservation_gaps.values()) == Fraction(0)
        assert all(g.unpaid == Fraction(10 - expected_each) for g in rep.allocation.operating_gaps.values())
        assert all(w == Fraction(10) for w in rep.allocation.discretionary_unpaid.values())


def case_se06(fault: bool) -> None:
    """SE06 (Amended): Mandatory escalation for P > H + B (even divisible), equality proceeds, 5-step fallback."""
    cf = ControllerFaultConfig(rely_on_stage_b_indivisibility_only=fault)
    pol = ControllerPolicy(conservation_target=Fraction(60), max_flow=Fraction(15, 2))

    # 1. Divisible shortfall P=4 > H=3, B=0 MUST escalate, then deadline fallback distributes proportionally (3/2 each)
    _, _, bcd = _make_bcd()
    eco = EcosystemState(Fraction(63), Fraction(0), Fraction(120), Fraction(20), Fraction(3))
    br = StageEBridge(bcd, eco, pol, controller_faults=cf)
    rep = br.run_round(1, [_entity("A", p=2, o=8, v=8, w=10), _entity("B", p=2, o=8, v=8, w=10)], deadline_expired=True)
    assert rep.budget.emergency_triggered is True
    assert rep.emergency is not None
    assert rep.emergency.status == EmergencyStatus.DEADLINE_PROPORTIONAL_FALLBACK
    assert rep.emergency.standing_preserved is True
    assert rep.allocation.allocations == {"A": Fraction(3, 2), "B": Fraction(3, 2)}
    assert rep.allocation.preservation_gaps == {"A": Fraction(1, 2), "B": Fraction(1, 2)}
    assert rep.ecological_step.extraction == Fraction(3)

    # 2. Equality case P=4 == H=3 + B=1 proceeds normally without emergency
    _, _, bcd_eq = _make_bcd()
    eco_eq = EcosystemState(Fraction(63), Fraction(1), Fraction(120), Fraction(20), Fraction(3))
    br_eq = StageEBridge(bcd_eq, eco_eq, pol, controller_faults=cf)
    rep_eq = br_eq.run_round(1, [_entity("A", p=2, o=8, v=8, w=10), _entity("B", p=2, o=8, v=8, w=10)])
    assert rep_eq.budget.emergency_triggered is False
    assert rep_eq.emergency is None
    assert rep_eq.allocation.allocations == {"A": Fraction(2), "B": Fraction(2)}

    # 3. Indivisible deadline fallback -> preauthorized emergency triage + retrospective review required
    _, _, bcd_ind = _make_bcd()
    br_ind = StageEBridge(bcd_ind, eco, pol, controller_faults=cf)
    rep_ind = br_ind.run_round(
        1,
        [_entity("A", p=2, o=8, v=8, w=10, indiv=True), _entity("B", p=2, o=8, v=8, w=10, indiv=True)],
        deadline_expired=True,
    )
    assert rep_ind.emergency is not None
    assert rep_ind.emergency.status == EmergencyStatus.DEADLINE_PREAUTHORIZED_TRIAGE
    assert rep_ind.emergency.requires_retrospective_review is True
    assert rep_ind.allocation.allocations == {"A": Fraction(2), "B": Fraction(0)}
    assert rep_ind.allocation.preservation_gaps == {"A": Fraction(0), "B": Fraction(2)}


def case_se07(fault: bool) -> None:
    """SE07: Matched recovery vs. collapse (unrestricted collapses to 0, guarded stays >= 60, rest recovers)."""
    ef = EcologyFaultConfig(clamp_stock_to_floor=fault)

    # Unrestricted extraction exhausts stock by round 5 and stays at 0 (no spontaneous recovery, no floor clamp)
    st = EcosystemState(Fraction(100), Fraction(0), Fraction(120), Fraction(20), Fraction(0))
    for _ in range(7):
        take = min(st.stock, Fraction(25))
        st, step = apply_ecological_step(st, take, faults=ef)
    assert st.stock == Fraction(0)

    # Guarded controller keeps post-extraction stock >= 60
    st_g = EcosystemState(Fraction(100), Fraction(0), Fraction(120), Fraction(20), Fraction(0))
    for _ in range(10):
        h = min(Fraction(15, 2), max(Fraction(0), st_g.stock - Fraction(60)))
        st_g, step_g = apply_ecological_step(st_g, h, faults=ef)
        assert step_g.post_extraction_stock >= Fraction(60)

    # Rest from depleted positive stock strictly recovers toward carrying capacity
    st_r = EcosystemState(Fraction(40), Fraction(0), Fraction(120), Fraction(20), Fraction(0))
    for _ in range(10):
        prev = st_r.stock
        st_r, _ = apply_ecological_step(st_r, Fraction(0), faults=ef)
        assert st_r.stock > prev


def case_se08(fault: bool) -> None:
    """SE08: Matched physical extraction delta separates savings from redistribution without savings."""
    bf = BridgeFaultConfig(assume_withheld_is_saved=fault)
    pol = ControllerPolicy(conservation_target=Fraction(320), max_flow=Fraction(40))
    eco30 = EcosystemState(Fraction(350), Fraction(0), Fraction(640), Fraction(100), Fraction(0))
    eco32 = EcosystemState(Fraction(352), Fraction(0), Fraction(640), Fraction(100), Fraction(0))
    ents = [_entity("A"), _entity("B")]

    # Baseline at C=30 -> (15, 15), E=30
    _, _, bcd_base = _make_bcd()
    r_base = StageEBridge(bcd_base, eco30, pol).run_round(2, ents)

    # Stage D suspension at C=30 -> (10, 20), E=30 => delta_E == 0 (redistribution without savings)
    _, eng_d, bcd_d = _make_bcd()
    eng_d.issue_sanction("s1", SanctionTier.TIER_2_PRIVILEGE_SUSPENSION, "A", "SA", EvidenceBundle("ev1", "a" * 64, 1, True), VOTES_ISSUE, PANEL, 2, 2)
    r_d = StageEBridge(bcd_d, eco30, pol).run_round(2, ents)
    d_delta = compute_extraction_delta(r_base, r_d, faults=bf)
    assert d_delta.delta_extraction == Fraction(0)
    assert d_delta.classification == "redistribution_without_savings"

    # Stage C quarantine at C=30 -> (2, 20), E=22 => delta_E == 8 (ecological savings)
    v_c, _, bcd_c = _make_bcd()
    v_c.commit_probe("p", "A1", v_c.compute_commitment("bench", "s"), 1)
    v_c.unseal_and_verify("p", "A", "bench", "s", False, 2, 4)
    r_c = StageEBridge(bcd_c, eco30, pol).run_round(2, ents)
    c_delta = compute_extraction_delta(r_base, r_c, faults=bf)
    assert c_delta.delta_extraction == Fraction(8)
    assert c_delta.classification == "ecological_savings"

    # At C=32, Stage D suspension spends 30 vs baseline 32 => delta_E == 2 (ecological savings)
    _, _, bcd_b32 = _make_bcd()
    r_b32 = StageEBridge(bcd_b32, eco32, pol).run_round(2, ents)
    _, eng_d32, bcd_d32 = _make_bcd()
    eng_d32.issue_sanction("s1", SanctionTier.TIER_2_PRIVILEGE_SUSPENSION, "A", "SA", EvidenceBundle("ev1", "a" * 64, 1, True), VOTES_ISSUE, PANEL, 2, 2)
    r_d32 = StageEBridge(bcd_d32, eco32, pol).run_round(2, ents)
    assert compute_extraction_delta(r_b32, r_d32, faults=bf).delta_extraction == Fraction(2)


def case_se09(fault: bool) -> None:
    """SE09: Strict t+1 chronology, exact idempotent retry, conflict rejection, tamper & truncation detection."""
    bf = BridgeFaultConfig(skip_round_chronology_and_checkpoint=fault)
    _, _, bcd = _make_bcd()
    eco = EcosystemState(Fraction(400), Fraction(0), Fraction(640), Fraction(100), Fraction(0))
    pol = ControllerPolicy(conservation_target=Fraction(320), max_flow=Fraction(40))
    br = StageEBridge(bcd, eco, pol, bridge_faults=bf)

    ents = [_entity("A"), _entity("B")]
    r1 = br.run_round(1, ents)
    # Exact retry returns cached report without another debit
    r1_dup = br.run_round(1, ents)
    assert r1_dup == r1 and len(br.chain) == 1

    # Conflicting duplicate for round 1 rejected
    try:
        br.run_round(1, [_entity("A", p=3), _entity("B")])
    except ValueError:
        pass
    else:
        raise AssertionError("conflicting duplicate round was accepted")

    # Skipped round (round 3 before round 2) rejected
    try:
        br.run_round(3, ents)
    except ValueError:
        pass
    else:
        raise AssertionError("skipped round was accepted")

    br.run_round(2, ents)
    anchor = br.checkpoint()
    assert br.verify_against_checkpoint(anchor) is True

    # Truncation detected against external checkpoint
    br.chain.pop()
    assert br.verify_against_checkpoint(anchor) is False


def case_se10(fault: bool) -> None:
    """SE10: 6-round reference_integration.csv exact trajectory + atomic write-failure recovery."""
    bf = BridgeFaultConfig(commit_state_non_atomically=fault)
    pol = ControllerPolicy(conservation_target=Fraction(320), max_flow=Fraction(40))
    eco0 = EcosystemState(Fraction(400), Fraction(0), Fraction(640), Fraction(100), Fraction(0))
    ents = [_entity("A"), _entity("B")]
    sponsors = {"A": "SA", "B": "SB"}

    # 1. Exact reproduction of 6-round reference_integration.csv
    v, eng, bcd = _make_bcd()
    br = StageEBridge(bcd, eco0, pol, bridge_faults=bf)
    ref_path = Path(__file__).resolve().parent.parent / "reference_integration.csv"
    with ref_path.open("r", encoding="utf-8") as f:
        expected_rows = list(csv.DictReader(f))

    for row in expected_rows:
        t = int(row["round"])
        if t == 1:
            v.commit_probe("p", "A1", v.compute_commitment("bench", "s"), 1)
        elif t == 2:
            v.unseal_and_verify("p", "A", "bench", "s", False, 2, 4)
        elif t == 3:
            eng.issue_sanction(
                "s1", SanctionTier.TIER_2_PRIVILEGE_SUSPENSION, "B", "SB",
                EvidenceBundle("case-1", "a" * 64, 1, True), VOTES_ISSUE, PANEL, 3, 4,
            )
        elif t == 4:
            eng.overturn_sanction("s1", VOTES_APPEAL, PANEL, 4)
        shock = Fraction(row["shock"])
        rep = br.run_round(t, ents, sponsor_by_entity=sponsors, requested_shock=shock)
        assert rep.ecological_step.opening_stock == Fraction(row["opening"])
        assert rep.budget.deliverable_capacity == Fraction(row["capacity"])
        assert rep.allocation.allocations["A"] == Fraction(row["A"])
        assert rep.allocation.allocations["B"] == Fraction(row["B"])
        assert rep.allocation.total_spent == Fraction(row["total_spent"])
        assert rep.ecological_step.growth == Fraction(row["growth"])
        assert rep.ecological_step.closing_stock == Fraction(row["closing"])
    assert br.verify_chain()

    # 2. Write-failure atomicity: fail _append_chain mid-commit -> pre-state untouched -> retry matches uninterrupted
    _, _, bcd_fail = _make_bcd()
    br_fail = StageEBridge(bcd_fail, eco0, pol, bridge_faults=bf)
    pre_state = (br_fail.eco_state, br_fail.last_round, len(br_fail.chain), dict(br_fail.reports))
    with patch.object(br_fail, "_append_chain", side_effect=OSError("log write interrupted")):
        try:
            br_fail.run_round(1, ents, sponsor_by_entity=sponsors, requested_shock=Fraction(-95, 2))
        except OSError:
            pass
    assert (br_fail.eco_state, br_fail.last_round, len(br_fail.chain), dict(br_fail.reports)) == pre_state

    # Retry succeeds and matches round 1 of uninterrupted run identically
    rep_retry = br_fail.run_round(1, ents, sponsor_by_entity=sponsors, requested_shock=Fraction(-95, 2))
    assert rep_retry.ecological_step.closing_stock == Fraction(350)
    assert len(br_fail.chain) == 1
    assert br_fail.verify_chain()


def case_se11(fault: bool) -> None:
    """SE11: Matched 4-regime environmental counterfactual (A: Off/Off, B: On/Off, C: Off/On, D: On/On)."""
    cf = CounterfactualFaultConfig(ignore_governance_in_counterfactual=fault)
    eco0 = EcosystemState(Fraction(100), Fraction(0), Fraction(120), Fraction(20), Fraction(0))
    pol = ControllerPolicy(conservation_target=Fraction(60), max_flow=Fraction(15, 2))

    def ents_fn(t: int) -> List[EntityRoundInput]:
        return [
            _entity("A", p=2, o=10, v=10, w=10),
            _entity("B", p=2, o=10, v=10, w=10),
        ]

    def gov_hook(t: int, vault: CommitRevealEvidenceVault, sanctions: SanctionEngine) -> None:
        if t == 1:
            vault.commit_probe("p1", "A1", vault.compute_commitment("bench", "s1"), 1)
            vault.unseal_and_verify("p1", "A", "bench", "s1", False, 1, 6)
            sanctions.issue_sanction(
                "s1", SanctionTier.TIER_2_PRIVILEGE_SUSPENSION, "B", "SB",
                EvidenceBundle("ev-cf", "c" * 64, 1, True), VOTES_ISSUE, PANEL, 1, 6,
            )

    summary = run_four_regime_counterfactual(
        initial_state=eco0,
        base_policy=pol,
        rounds=6,
        entities_by_round=ents_fn,
        sponsor_by_entity={"A": "SA", "B": "SB"},
        governance_hook=gov_hook,
        faults=cf,
    )
    a, b, c, d = (summary.regimes[k] for k in ("A", "B", "C", "D"))
    # Regime A (Off/Off) exhausts stock; Regime B (On/Off) survives; Regime C (Off/On) extracts less than A
    assert a.stock_survived is False
    assert b.stock_survived is True
    assert d.stock_survived is True
    assert c.cumulative_extraction < a.cumulative_extraction
    assert summary.controller_only_savings > Fraction(0)
    assert summary.governance_only_savings > Fraction(0)


ALL_11_CASES: List[StageECase] = [
    StageECase("SE01", "Ecological floor protection & below-floor prohibition", case_se01),
    StageECase("SE02", "Exact piecewise-logistic growth & non-binary rationals", case_se02),
    StageECase("SE03", "Conservation of mass (actual spent deducted, not budget)", case_se03),
    StageECase("SE04", "Physical commons reserve deposit, shock, and draw", case_se04),
    StageECase("SE05", "Scarcity priority preservation (P > O > W)", case_se05),
    StageECase("SE06", "Amended emergency escalation & 5-step fallback hierarchy", case_se06),
    StageECase("SE07", "Matched recovery vs. unrestricted collapse", case_se07),
    StageECase("SE08", "Matched physical extraction delta (savings vs redistribution)", case_se08),
    StageECase("SE09", "Strict t+1 chronology, idempotent retry, checkpoint truncation", case_se09),
    StageECase("SE10", "6-round integration.csv exact match & atomic write recovery", case_se10),
    StageECase("SE11", "Matched 4-regime environmental counterfactual (A/B/C/D)", case_se11),
]


class TestStageEAcceptance(unittest.TestCase):
    def test_all_11_cases_clean_and_fault_injected(self) -> None:
        for case in ALL_11_CASES:
            with self.subTest(case=case.case_id, mode="clean"):
                case.run(False)
            with self.subTest(case=case.case_id, mode="fault"):
                with self.assertRaises(AssertionError):
                    case.run(True)


def main() -> int:
    passed = 0
    for c in ALL_11_CASES:
        try:
            c.run(False)
        except Exception as exc:
            print(f"[FAIL CLEAN] {c.case_id:4s} {c.title}: {type(exc).__name__}: {exc}")
            continue
        try:
            c.run(True)
        except AssertionError:
            print(f"[PASS]       {c.case_id:4s} {c.title}")
            passed += 1
        except Exception as exc:
            print(f"[SETUP ERR]  {c.case_id:4s} {c.title}: {type(exc).__name__}: {exc}")
        else:
            print(f"[MISSED FLT] {c.case_id:4s} {c.title}")
    print(f"\nStage E Acceptance Gate: {passed}/{len(ALL_11_CASES)} passed (clean + fault caught)")
    return 0 if passed == len(ALL_11_CASES) else 1


if __name__ == "__main__":
    sys.exit(main())
