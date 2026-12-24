"""Independent follow-up for Stage E v0.2. Run alongside test_stage_e_review.py."""
from dataclasses import replace
from fractions import Fraction as F
from itertools import product
from unittest import TestCase
from test_stage_e_review import bridge, PAIR, POL, state, person, four, EmergencyStatus
from stage_b.verification import PanelVote
from stage_d.appeals import EvidenceBundle
from stage_d.sanctions import SanctionTier

def snapshot(w):
    return (w.eco_state,w.last_round,tuple(w.chain),dict(w.reports),dict(w.emergencies),
            dict(w._round_input_digests),dict(w._pending_rounds))

def decide(w):
    return w.run_round(1,PAIR,requested_shock=F(-1,3),deadline_expired=False,
        panel_allocations={'A':F(2),'B':F(1)},panel_reason='Continuity review',decision_ref='panel-1')

class Once(dict):
    """Interrupt just after a dictionary update. The second write succeeds."""
    def __init__(self,base,event):
        super().__init__(base)
        self.event=event
    def fail(self,event):
        if self.event==event:
            self.event=None
            raise OSError('interrupted after '+event)
    def __setitem__(self,k,v):
        super().__setitem__(k,v)
        self.fail('set')
    def pop(self,k,*args):
        v=super().pop(k,*args)
        self.fail('pop')
        return v

class Controls(TestCase):
    def test_pending_freeze_retry_and_settle_grid(self):
        count=0
        for stock,reserve,q in product(range(58,64),range(4),(F(0),F(-100),F(1,7),F(120))):
            h=max(0,stock-60)
            if h+reserve>=4: continue
            w=bridge(stock,reserve)
            pending=w.run_round(1,PAIR,requested_shock=q,deadline_expired=False)
            self.assertEqual(pending.emergency.status,EmergencyStatus.PENDING_PANEL)
            self.assertEqual(w.eco_state,state(stock,reserve))
            self.assertEqual(w.checkpoint().seq,0)
            self.assertEqual(w.run_round(1,PAIR,requested_shock=q,deadline_expired=False),pending)
            with self.assertRaises(ValueError):
                w.run_round(1,PAIR,requested_shock=q-1,deadline_expired=True)
            with self.assertRaises(ValueError):
                w.run_round(2,PAIR)
            done=w.run_round(1,PAIR,requested_shock=q,deadline_expired=True)
            self.assertEqual(done.allocation.total_spent,h+reserve)
            self.assertEqual(done.ecological_step.extraction,h)
            self.assertEqual(done.ecological_step.reserve_draw,reserve)
            self.assertEqual(done.ecological_step.requested_shock,q)
            self.assertTrue(done.ecological_step.conservation_holds())
            self.assertEqual(snapshot(w)[-1],{})
            self.assertEqual(w.run_round(1,PAIR,requested_shock=q,deadline_expired=True),done)
            self.assertEqual(len(w.chain),1)
            self.assertTrue(w.verify_chain())
            count+=1
        self.assertEqual(count,72)

    def test_pending_open_rollback(self):
        for field in ('_pending_rounds','emergencies'):
            w=bridge()
            before=snapshot(w)
            setattr(w,field,Once(getattr(w,field),'set'))
            with self.assertRaises(OSError):
                w.run_round(1,PAIR,deadline_expired=False)
            self.assertEqual(snapshot(w),before)
            r=w.run_round(1,PAIR,deadline_expired=False)
            self.assertEqual(r.emergency.status,EmergencyStatus.PENDING_PANEL)

    def test_resolution_rollback_after_writes(self):
        def opened():
            w=bridge(61,2)
            w.run_round(1,PAIR,requested_shock=F(-1,3),deadline_expired=False)
            return w
        ref=opened()
        expected=decide(ref)
        for field in ('reports','emergencies','_round_input_digests','_pending_rounds'):
            w=opened()
            before=snapshot(w)
            setattr(w,field,Once(getattr(w,field),'pop' if field=='_pending_rounds' else 'set'))
            with self.assertRaises(OSError): decide(w)
            self.assertEqual(snapshot(w),before)
            self.assertEqual(decide(w),expected)
            self.assertEqual(decide(w),expected)
            self.assertEqual(snapshot(w),snapshot(ref))

    def test_rejected_panel_award_leaves_case_resolvable(self):
        w=bridge()
        w.run_round(1,PAIR,requested_shock=F(-1,3),deadline_expired=False)
        before=snapshot(w)
        for award in ({'A':F(0)},{'C':F(1)},{'A':F(2),'B':F(2)}):
            with self.assertRaises(ValueError):
                w.run_round(1,PAIR,requested_shock=F(-1,3),deadline_expired=False,
                            panel_allocations=award,panel_reason='Decision')
            self.assertEqual(snapshot(w),before)
        self.assertEqual(decide(w).ecological_step.closing_stock,F(135,2)-F(1,3))

    def test_materialized_inputs_are_sampled_once(self):
        seen=[]
        shocks=[]
        def people(t):
            seen.append(t)
            return [person('Q',len(seen))]
        def shock(t):
            shocks.append(t)
            return F(-len(shocks),5)
        result=four(state(100),POL,4,people,shocks_by_round=shock)
        self.assertEqual(seen,[1,2,3,4])
        self.assertEqual(seen,shocks)
        for r in result.regimes.values():
            self.assertEqual([x.budget.recognized_preservation for x in r.reports],seen)
            self.assertEqual([x.ecological_step.requested_shock for x in r.reports],[F(-i,5) for i in seen])

    def test_zero_at_close_then_recovery(self):
        result=four(state(60),POL,2,lambda t:[],shocks_by_round=lambda t:F(-120 if t==1 else 25))
        for r in result.regimes.values():
            self.assertEqual((r.stock_survived,r.final_stock_positive,r.first_zero_round,
                              r.first_breach_round,r.recovery_rounds),(False,True,1,1,1))

class Boundaries(TestCase):
    def test_pending_deposit_cannot_strand_a_viable_distribution(self):
        # No harvest headroom, three units physically stored, four needed.
        w=bridge(60,3)
        try:
            w.run_round(1,PAIR,requested_deposit=F(1),deadline_expired=False)
        except ValueError:
            self.assertEqual(snapshot(w),snapshot(bridge(60,3)))
            w.run_round(1,PAIR,deadline_expired=False)
        failures=[]
        for dep in (1,0):
            try:
                done=w.run_round(1,PAIR,requested_deposit=F(dep),deadline_expired=True)
            except ValueError as exc:
                failures.append(str(exc))
                continue
            self.assertEqual(done.ecological_step.reserve_draw,3)
            self.assertEqual(done.allocation.total_spent,3)
            self.assertEqual(len(w.chain),1)
            return
        self.fail(f'Both original and corrected submissions failed: {failures}')

    def test_suspension_that_changes_gap_is_visible_in_emergency_record(self):
        group=[replace(PAIR[0],discretionary_need=F(10)),PAIR[1]]
        base=bridge().run_round(1,group)
        w=bridge()
        w.bcd_bridge.sanctions.issue_sanction('order',SanctionTier.TIER_2_PRIVILEGE_SUSPENSION,
             'A','SA',EvidenceBundle('case','d'*64,1,True),
             (PanelVote('p1',True),PanelVote('p2',True)),{'p1','p2'},1,2)
        case=w.run_round(1,group)
        self.assertEqual((base.allocation.discretionary_unpaid['A'],case.allocation.discretionary_unpaid['A']),(10,0))
        self.assertNotEqual(base.chain_record.entry_hash,case.chain_record.entry_hash,
                            'The restriction changed the gap from 10 to 0 without changing the record')

    def test_pending_history_retained_when_decision_is_finalized(self):
        # Proposed audit expectation. One stock entry suffices if it links the pending event.
        w=bridge()
        w.run_round(1,PAIR,requested_shock=F(-1,3),deadline_expired=False)
        a=decide(w)
        b=decide(bridge())
        self.assertEqual(a.ecological_step,b.ecological_step)
        self.assertNotEqual(a.chain_record.entry_hash,b.chain_record.entry_hash,
                            'Pending then decided and immediate decision left identical histories')

    def test_same_round_replenishment_does_not_hide_exhaustion(self):
        # Continuous survival includes X after extraction and before a closing shock.
        group=[replace(person('A',4),discretionary_need=F(21))]
        r=four(state(25),POL,1,lambda t:group,shocks_by_round=lambda t:F(25)).regimes['A']
        self.assertEqual((r.reports[0].ecological_step.post_extraction_stock,r.final_stock),(0,25))
        self.assertEqual((r.stock_survived,r.min_stock,r.first_zero_round),(False,0,1))
