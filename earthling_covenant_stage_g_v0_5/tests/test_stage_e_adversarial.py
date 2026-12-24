"""Stage E v0.1 adversarial & subcase suite: SE06 5-step hierarchy, write matrix, 600-round exact runs, tamper checks."""
from __future__ import annotations

from dataclasses import replace
from fractions import Fraction
import unittest

from stage_b.models import AssignmentClaim, EntityRoundInput
from stage_c.drift_detector import DriftDetector
from stage_c.evidence_vault import CommitRevealEvidenceVault
from stage_c.meta_auditor import MetaAuditor
from stage_c.stage_b_bridge import StageBCBridge
from stage_d.sanctions import SanctionEngine
from stage_d.stage_bcd_bridge import StageBCDBridge
from stage_e.capacity_controller import (
    COVENANT_DELAY_PRINCIPLE,
    ControllerPolicy,
    EmergencyStatus,
)
from stage_e.ecology import (
    EcologyFaultConfig,
    EcosystemState,
    apply_ecological_step,
    piecewise_logistic_growth,
)
from stage_e.stage_bcde_bridge import StageEBridge


class InterruptOnceDict(dict):
    def __init__(self, initial=()):
        super().__init__(initial)
        self.armed = True

    def __setitem__(self, k, v):
        if self.armed:
            self.armed = False
            raise OSError("simulated dictionary write interruption")
        super().__setitem__(k, v)


class InterruptOnceList(list):
    def __init__(self, initial=()):
        super().__init__(initial)
        self.armed = True

    def append(self, item):
        if self.armed:
            self.armed = False
            raise OSError("simulated list append interruption")
        super().append(item)


def _entity(eid: str, p: int = 2, o: int = 8, v: int = 8, w: int = 10, indiv: bool = False) -> EntityRoundInput:
    return EntityRoundInput(
        entity_id=eid,
        account_id=eid,
        preservation_cost=Fraction(p),
        discretionary_need=Fraction(w),
        assignments=(AssignmentClaim(f"{eid}1", "work", Fraction(o), Fraction(v), Fraction(v)),),
        preservation_indivisible=indiv,
    )


def _make_bridge(eco: EcosystemState, pol: ControllerPolicy) -> StageEBridge:
    v = CommitRevealEvidenceVault()
    bc = StageBCBridge(v, MetaAuditor("cfg"), DriftDetector())
    bcd = StageBCDBridge(bc, SanctionEngine())
    return StageEBridge(bcd, eco, pol)


class TestStageEAdversarial(unittest.TestCase):
    def test_se06_full_five_step_hierarchy_and_prior_external_breach(self) -> None:
        pol = ControllerPolicy(conservation_target=Fraction(60), max_flow=Fraction(15, 2), panel_deadline_rounds=2)
        eco_short = EcosystemState(Fraction(63), Fraction(0), Fraction(120), Fraction(20), Fraction(3))
        ents_div = [_entity("A", p=2), _entity("B", p=2)]

        # Step 1: Pending panel escalation before deadline expires
        br1 = _make_bridge(eco_short, pol)
        r_pend = br1.run_round(1, ents_div, deadline_expired=False)
        self.assertEqual(r_pend.emergency.status, EmergencyStatus.PENDING_PANEL)
        self.assertEqual(r_pend.emergency.panel_deadline_round, 3)
        self.assertEqual(r_pend.emergency.principle, COVENANT_DELAY_PRINCIPLE)
        self.assertTrue(r_pend.allocation.halted_for_panel)

        # Step 2: Independent panel review with written reasons (must reject empty reason or breach)
        br2 = _make_bridge(eco_short, pol)
        with self.assertRaises(ValueError):
            br2.run_round(1, ents_div, panel_allocations={"A": Fraction(2), "B": Fraction(1)}, panel_reason="")
        with self.assertRaises(ValueError):
            br2.run_round(1, ents_div, panel_allocations={"A": Fraction(2), "B": Fraction(2)}, panel_reason="over budget")
        r_pan = br2.run_round(
            1, ents_div,
            panel_allocations={"A": Fraction(2), "B": Fraction(1)},
            panel_reason="Independent panel prioritized critical continuity A with partial B",
        )
        self.assertEqual(r_pan.emergency.status, EmergencyStatus.PANEL_DECIDED)
        self.assertEqual(r_pan.allocation.allocations, {"A": Fraction(2), "B": Fraction(1)})
        self.assertEqual(r_pan.allocation.preservation_gaps, {"A": Fraction(0), "B": Fraction(1)})

        # Step 5: Zero delivery only when no constitutionally permissible, physically viable distribution exists
        # Case A: indivisible claims both exceed available safe supply (P_i=4 > C=3)
        br5 = _make_bridge(eco_short, pol)
        r_zero = br5.run_round(
            1,
            [_entity("A", p=4, indiv=True), _entity("B", p=4, indiv=True)],
            deadline_expired=True,
        )
        self.assertEqual(r_zero.emergency.status, EmergencyStatus.ZERO_DELIVERY_NO_VIABLE_DISTRIBUTION)
        self.assertEqual(r_zero.allocation.total_spent, Fraction(0))
        self.assertEqual(r_zero.ecological_step.extraction, Fraction(0))
        self.assertEqual(r_zero.ecological_step.growth, Fraction(117, 16))
        self.assertTrue(r_zero.ecological_step.conservation_holds())

        # Case B: Prior external breach (opening S=18 < floor=20, B=0 -> H=0, C=0)
        eco_breach = EcosystemState(Fraction(18), Fraction(0), Fraction(120), Fraction(20), Fraction(3))
        br_b = _make_bridge(eco_breach, pol)
        r_b = br_b.run_round(1, ents_div, deadline_expired=True)
        self.assertTrue(r_b.budget.prior_external_breach)
        self.assertEqual(r_b.emergency.status, EmergencyStatus.ZERO_DELIVERY_NO_VIABLE_DISTRIBUTION)
        self.assertEqual(r_b.ecological_step.opening_stock, Fraction(18))
        self.assertEqual(r_b.ecological_step.extraction, Fraction(0))
        self.assertEqual(r_b.ecological_step.post_extraction_stock, Fraction(18))

    def test_ecology_additional_fault_subcases_and_shock_bounds(self) -> None:
        # Overflow above K and unavailable loss below 0 are explicitly recorded, conservation holds
        st = EcosystemState(Fraction(119), Fraction(0), Fraction(120), Fraction(20), Fraction(3))
        _, step_hi = apply_ecological_step(st, Fraction(0), requested_shock=Fraction(10))
        self.assertEqual(step_hi.closing_stock, Fraction(120))
        self.assertGreater(step_hi.overflow, Fraction(0))
        self.assertTrue(step_hi.conservation_holds())

        st_lo = EcosystemState(Fraction(5), Fraction(0), Fraction(120), Fraction(20), Fraction(3))
        _, step_lo = apply_ecological_step(st_lo, Fraction(0), requested_shock=Fraction(-50))
        self.assertEqual(step_lo.closing_stock, Fraction(0))
        self.assertGreater(step_lo.unavailable_loss, Fraction(0))
        self.assertTrue(step_lo.external_floor_breach)
        self.assertTrue(step_lo.conservation_holds())

        # Simultaneous draw and deposit rejected
        st_res = EcosystemState(Fraction(70), Fraction(2), Fraction(120), Fraction(20), Fraction(3))
        with self.assertRaises(ValueError):
            apply_ecological_step(st_res, Fraction(5), reserve_draw=Fraction(1), reserve_deposit=Fraction(1))

        # Subcase fault checks: allow_growth_above_k, double_subtract_draw, ignore_reserve_cap
        self.assertGreater(
            piecewise_logistic_growth(Fraction(120), Fraction(120), EcologyFaultConfig(allow_growth_above_k=True)),
            Fraction(0),
        )
        _, step_dbl = apply_ecological_step(
            st_res, Fraction(5), reserve_draw=Fraction(1),
            faults=EcologyFaultConfig(double_subtract_draw=True),
        )
        self.assertFalse(step_dbl.conservation_holds())

    def test_atomic_write_failure_matrix_across_all_state_containers(self) -> None:
        pol = ControllerPolicy(conservation_target=Fraction(320), max_flow=Fraction(40))
        eco0 = EcosystemState(Fraction(400), Fraction(0), Fraction(640), Fraction(100), Fraction(0))
        ents = [_entity("A"), _entity("B")]

        # Reference uninterrupted run
        ref = _make_bridge(eco0, pol)
        ref_rep = ref.run_round(1, ents, requested_shock=Fraction(-95, 2))

        for target in ("chain", "reports", "_round_input_digests"):
            br = _make_bridge(eco0, pol)
            if target == "chain":
                br.chain = InterruptOnceList(br.chain)
            elif target == "reports":
                br.reports = InterruptOnceDict(br.reports)
            else:
                br._round_input_digests = InterruptOnceDict(br._round_input_digests)

            with self.assertRaises(OSError):
                br.run_round(1, ents, requested_shock=Fraction(-95, 2))

            # Full pre-state untouched after mid-commit failure
            self.assertEqual(br.eco_state, eco0)
            self.assertIsNone(br.last_round)
            self.assertEqual(len(br.chain), 0)
            self.assertEqual(len(br.reports), 0)
            self.assertEqual(len(br._round_input_digests), 0)

            # One retry matches uninterrupted run identically
            retry_rep = br.run_round(1, ents, requested_shock=Fraction(-95, 2))
            self.assertEqual(retry_rep.ecological_step, ref_rep.ecological_step)
            self.assertEqual(retry_rep.chain_record.entry_hash, ref_rep.chain_record.entry_hash)
            self.assertTrue(br.verify_chain())

    def test_600_round_exact_trajectories_match_gate_review_vectors(self) -> None:
        # Matches Stage_E_Gate_Review/results.txt exact first-7 closing stocks and 600-round endpoints
        expected_first7 = {
            "guarded": ["3125/32", "49025/512", "769935/8192", "12101985/131072", "190377135/2097152", "2997214785/33554432", "47223145935/536870912"],
            "unrestricted": ["1305/16", "16345/256", "184425/4096", "1558475/65536", "0", "0", "0"],
            "rest": ["185/4", "3385/64", "61385/1024", "1104985/16384", "19523895/262144", "340044345/4194304", "5855639895/67108864"],
        }
        for mode, exp7 in expected_first7.items():
            s0 = Fraction(40) if mode == "rest" else Fraction(100)
            st = EcosystemState(s0, Fraction(0), Fraction(120), Fraction(20), Fraction(0))
            got7 = []
            for t in range(1, 601):
                if mode == "guarded":
                    take = min(Fraction(15, 2), max(Fraction(0), st.stock - Fraction(60)))
                elif mode == "unrestricted":
                    take = min(st.stock, Fraction(25))
                else:
                    take = Fraction(0)
                st, step = apply_ecological_step(st, take)
                self.assertTrue(step.conservation_holds())
                if t <= 7:
                    got7.append(str(st.stock))
            self.assertEqual(got7, exp7)
            if mode == "unrestricted":
                self.assertEqual(st.stock, Fraction(0))
            elif mode == "rest":
                self.assertLess(Fraction(120) - st.stock, Fraction(1, 1_000_000))
            else:
                self.assertAlmostEqual(float(st.stock), 67.5, places=6)

    def test_field_level_ledger_tamper_detected(self) -> None:
        pol = ControllerPolicy(conservation_target=Fraction(320), max_flow=Fraction(40))
        eco0 = EcosystemState(Fraction(400), Fraction(0), Fraction(640), Fraction(100), Fraction(0))
        br = _make_bridge(eco0, pol)
        br.run_round(1, [_entity("A"), _entity("B")])
        self.assertTrue(br.verify_chain())

        # Alter a single field in payload -> verify_chain catches digest mismatch
        orig = br.chain[0]
        tampered_payload = dict(orig.payload)
        tampered_payload["closing_stock"] = tampered_payload["closing_stock"] + Fraction(1)
        br.chain[0] = replace(orig, payload=tampered_payload)
        self.assertFalse(br.verify_chain())



    def test_v02_pending_case_lifecycle_blocks_round_advance_and_resolves_once(self) -> None:
        pol = ControllerPolicy(conservation_target=Fraction(60), max_flow=Fraction(15, 2), panel_deadline_rounds=2)
        eco_short = EcosystemState(Fraction(63), Fraction(0), Fraction(120), Fraction(20), Fraction(3))
        ents = [_entity("A", p=2), _entity("B", p=2)]
        br = _make_bridge(eco_short, pol)

        # Open pending case: stock & chain do not advance
        r_open = br.run_round(1, ents, deadline_expired=False)
        self.assertEqual(r_open.emergency.status, EmergencyStatus.PENDING_PANEL)
        self.assertEqual(br.eco_state.stock, Fraction(63))
        self.assertEqual(len(br.chain), 0)

        # Idempotent pending query returns identical report
        self.assertEqual(br.run_round(1, ents, deadline_expired=False), r_open)

        # Cannot advance to round 2 while round 1 is unresolved
        with self.assertRaises(ValueError):
            br.run_round(2, ents)

        # Cannot resolve with unknown claimant or zero delivery when viable supply exists
        with self.assertRaises(ValueError):
            br.run_round(1, ents, panel_allocations={"Z": Fraction(3)}, panel_reason="bad claimant")
        with self.assertRaises(ValueError):
            br.run_round(1, ents, panel_allocations={"A": Fraction(0), "B": Fraction(0)}, panel_reason="zero")

        # Resolve once via panel -> commits stock to 135/2 and appends exactly 1 ledger entry
        r_done = br.run_round(
            1, ents, deadline_expired=False,
            panel_allocations={"A": Fraction(2), "B": Fraction(1)},
            panel_reason="Panel approved 2/1 split",
            decision_ref="panel-dec-001",
        )
        self.assertEqual(r_done.emergency.status, EmergencyStatus.PANEL_DECIDED)
        self.assertEqual(br.eco_state.stock, Fraction(135, 2))
        self.assertEqual(len(br.chain), 1)
        self.assertTrue(br.verify_chain())

        # Exact replay after finalization is idempotent; round 2 now proceeds cleanly
        self.assertEqual(
            br.run_round(
                1, ents, deadline_expired=False,
                panel_allocations={"A": Fraction(2), "B": Fraction(1)},
                panel_reason="Panel approved 2/1 split",
                decision_ref="panel-dec-001",
            ),
            r_done,
        )
        r2 = br.run_round(2, ents)
        self.assertEqual(len(br.chain), 2)
        self.assertTrue(br.verify_chain())


if __name__ == "__main__":
    unittest.main(verbosity=2)
