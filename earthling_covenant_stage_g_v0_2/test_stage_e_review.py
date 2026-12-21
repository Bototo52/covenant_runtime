"""Independent Stage E v0.1 checks. No Stage E fault switches are enabled."""
from dataclasses import replace
from fractions import Fraction as F
from itertools import product
from unittest import TestCase
from stage_b.allocation import allocate_round
from stage_b.models import EntityRoundInput, AssignmentClaim
from stage_c.drift_detector import DriftDetector
from stage_c.evidence_vault import CommitRevealEvidenceVault
from stage_c.meta_auditor import MetaAuditor
from stage_c.stage_b_bridge import StageBCBridge
from stage_d.sanctions import SanctionEngine
from stage_d.stage_bcd_bridge import StageBCDBridge
from stage_e.capacity_controller import ControllerPolicy, EmergencyStatus
from stage_e.ecology import EcosystemState, apply_ecological_step
from stage_e.stage_bcde_bridge import StageEBridge
from stage_e.counterfactual import run_four_regime_counterfactual as four

POL=ControllerPolicy(F(60),F(15,2),panel_deadline_rounds=2)

def state(stock=63,reserve=0):
    return EcosystemState(F(stock),F(reserve),F(120),F(20),F(4))

def bridge(s=63,b=0,pol=POL):
    bc=StageBCBridge(CommitRevealEvidenceVault(),MetaAuditor('cfg'),DriftDetector())
    return StageEBridge(StageBCDBridge(bc,SanctionEngine()),state(s,b),pol)

def person(label,need=2,ind=False,claims=()):
    return EntityRoundInput(label,label,F(need),F(0),claims,ind)

PAIR=(person('A'),person('B'))
class Controls(TestCase):
    def test_physics_grid(self):
        n=0
        for s in map(F,range(121)):
            for u,q in product((F(0),s/3,s),map(F,(-150,-3,0,2,150))):
                result,step=apply_ecological_step(state(s),u,requested_shock=q)
                x=s-u
                g=(3*x if x<=30 else x+60 if x<=60 else 180-x if x<=90 else 3*(120-x))/16
                y=x+g+q
                self.assertEqual(result.stock,min(120,max(0,y)))
                self.assertEqual(step.growth,g)
                self.assertEqual(step.overflow,max(0,y-120))
                self.assertEqual(step.unavailable_loss,max(0,-y))
                self.assertEqual(step.realized_shock,q-step.overflow+step.unavailable_loss)
                self.assertTrue(step.conservation_holds())
                n+=1
        self.assertEqual(n,1815)

    def test_proportional_grid_with_reserve(self):
        n=0
        for s,b,a,c in product(range(59,66),range(4),range(1,5),range(1,5)):
            r=bridge(s,b).run_round(1,(person('A',a),person('B',c)),deadline_expired=True)
            h=max(0,s-60)
            supply=min(a+c,h+b)
            self.assertEqual(r.allocation.allocations,{'A':F(supply*a,a+c),'B':F(supply*c,a+c)})
            self.assertEqual(r.emergency is not None,a+c>h+b)
            self.assertEqual(r.ecological_step.reserve_draw,max(0,supply-h))
            self.assertTrue(r.ecological_step.conservation_holds())
            n+=1
        self.assertEqual(n,448)

    def test_mixed_triage_and_retrospective_review(self):
        group=(person('A',2,True),person('B',3,True),person('C',2),person('D',1))
        for es in (group,group[::-1]):
            r=bridge().run_round(1,es,deadline_expired=True)
            self.assertEqual(r.allocation.allocations,{'A':2,'B':0,'C':F(2,3),'D':F(1,3)})
            self.assertTrue(r.emergency.requires_retrospective_review)
            self.assertEqual(r.allocation.total_spent,3)

    def test_no_viable_indivisible_award(self):
        r=bridge().run_round(1,(person('A',4,True),),deadline_expired=True)
        self.assertEqual(r.emergency.status,EmergencyStatus.ZERO_DELIVERY_NO_VIABLE_DISTRIBUTION)
        self.assertEqual(r.ecological_step.extraction,0)
        self.assertTrue(r.emergency.standing_preserved)

    def test_equal_supply_and_replay(self):
        w=bridge(b=1)
        r=w.run_round(1,PAIR)
        self.assertIsNone(r.emergency)
        self.assertEqual(r.allocation.total_spent,4)
        self.assertEqual(r,w.run_round(1,PAIR))
        self.assertEqual(len(w.chain),1)
        self.assertEqual(w.eco_state.reserve,0)
        self.assertTrue(w.verify_chain())

    def test_post_write_interruption_emergency(self):
        class StopAfterWrite(dict):
            armed=True
            def __setitem__(self,key,value):
                super().__setitem__(key,value)
                if self.armed:
                    self.armed=False
                    raise OSError('interrupt after write')
        for field in ('reports','_round_input_digests','emergencies'):
            w=bridge()
            setattr(w,field,StopAfterWrite())
            with self.assertRaises(OSError): w.run_round(1,PAIR,deadline_expired=True)
            self.assertEqual((w.eco_state,w.last_round,w.chain,w.reports,w.emergencies,w._round_input_digests),
                             (state(),None,[],{},{},{}))
            self.assertEqual(w.run_round(1,PAIR,deadline_expired=True),
                             bridge().run_round(1,PAIR,deadline_expired=True))

    def test_known_recovery_duration(self):
        r=four(state(60),POL,7,lambda t:[],shocks_by_round=lambda t:F(-115,2) if t==1 else F(0))
        for row in r.regimes.values():
            self.assertEqual(row.reports[0].ecological_step.closing_stock,10)
            self.assertEqual(row.recovery_rounds,5)

class Followup(TestCase):
    def test_open_case_can_receive_a_single_decision(self):
        w=bridge()
        r=w.run_round(1,PAIR,deadline_expired=False)
        self.assertEqual(r.emergency.status,EmergencyStatus.PENDING_PANEL)
        try:
            result=w.run_round(1,PAIR,deadline_expired=False,panel_allocations={'A':F(2),'B':F(1)},
                               panel_reason='Approved distribution before deadline')
        except ValueError as exc:
            self.fail('Pending case cannot be completed via run_round: '+str(exc))
        self.assertEqual(result.allocation.total_spent,3)
        self.assertEqual(w.eco_state.stock,F(135,2))
        self.assertEqual(len(w.chain),1)

    def test_deadline_is_bound_to_the_audit_record(self):
        a=bridge().run_round(1,PAIR,deadline_expired=False)
        b=bridge(pol=replace(POL,panel_deadline_rounds=7)).run_round(1,PAIR,deadline_expired=False)
        self.assertNotEqual(a.emergency.panel_deadline_round,b.emergency.panel_deadline_round)
        self.assertNotEqual(a.chain_record.entry_hash,b.chain_record.entry_hash)

    def test_panel_cannot_finalize_zero_with_viable_supply(self):
        w=bridge()
        try:
            r=w.run_round(1,PAIR,deadline_expired=False,panel_allocations={'A':F(0),'B':F(0)},
                          panel_reason='No awards this round')
        except (ValueError,PermissionError):
            return
        self.assertTrue(r.allocation.halted_for_panel or r.allocation.total_spent>0,
                        'Zero awarded with 3 safe units and 4 divisible preservation units')

    def test_omitted_request_uses_stage_b_default(self):
        es=(person('A',claims=(AssignmentClaim('a','c',F(2),F(1)),)),person('B'))
        expected=allocate_round(F(3),es)
        try:
            r=bridge().run_round(1,es,deadline_expired=True)
        except TypeError as exc:
            self.fail('Valid Stage B input rejected by emergency path: '+str(exc))
        self.assertEqual(r.allocation.operating_gaps,expected.operating_gaps)

    def test_verified_above_floor_gap_survives_emergency(self):
        es=(person('A',claims=(AssignmentClaim('a','c',F(2),F(5),F(5)),)),person('B'))
        r=bridge().run_round(1,es,deadline_expired=True)
        expected=allocate_round(F(3),es)
        self.assertEqual(r.allocation.operating_surplus_unpaid,expected.operating_surplus_unpaid)
        self.assertEqual(r.allocation.surplus_unpaid,expected.surplus_unpaid)

    def test_common_shock_trajectory_with_stateful_supplier(self):
        # Every call draws the next value, as with a stateful random number generator.
        from itertools import count
        draws=count(1)
        r=four(state(80),POL,3,lambda t:[],shocks_by_round=lambda t:F(-next(draws)))
        paths={name:tuple(x.ecological_step.requested_shock for x in v.reports) for name,v in r.regimes.items()}
        self.assertEqual(len(set(paths.values())),1,str(paths))

    def test_survival_distinguishes_extinction_then_replenishment(self):
        r=four(state(60),POL,2,lambda t:[],shocks_by_round=lambda t:F(-120 if t==1 else 10))
        a=r.regimes['A']
        self.assertEqual((a.min_stock,a.final_stock),(0,10))
        self.assertFalse(a.stock_survived,'Positive final stock after external replenishment is not continuous survival')
