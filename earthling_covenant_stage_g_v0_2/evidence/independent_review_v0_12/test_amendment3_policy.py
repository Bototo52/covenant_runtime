"""Proposed gate checks. These express additional judgments and are separate from the 24 retests."""
from dataclasses import replace
from pathlib import Path
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parent/'original_checks'))
from boundaries import (F, ALL, EXTRA, CAP, CUT, PLAIN, APPROVAL_VOTES, APPEAL_VOTES, Vote,
                        base, approve, place_order, exc,run,outcome,ceiling,CaseKind)
from authority_cases import VOTES

class IndependentCeiling(unittest.TestCase):
    def disallow(self,votes):
        # Require refusal of a self-enabling increase after an order is filed.
        # This fixture has a 0.7 ceiling, 0.4 spent and 0.4 at issue.
        from boundaries import LOW,REG
        t,x,first=base()
        t.amend_loss_ceiling('winter',LOW,'lower estimate',REG,ALL,2)
        approve(t)
        place_order(t,first,'root',CUT,exc(LOW,'d1','winter'),last=4)
        self.assertEqual(outcome(t,run(t,x,2,True)),('1/2','1/10','2/5'))
        try:
            t.amend_loss_ceiling('winter',CAP,'revised estimate',votes,ALL,3)
        except PermissionError:
            pass
        self.assertEqual(outcome(t,run(t,x,3)),('1/2','1/2','2/5'))
    def test_order_panel_cannot_enable_second_cut(self):
        self.disallow(VOTES)
    def test_second_panel_cannot_enable_second_cut(self):
        self.disallow(APPEAL_VOTES)
    def test_single_overlapping_seat_cannot_enable_second_cut(self):
        self.disallow(EXTRA+(Vote('P1',False),))
    def test_independent_raise(self):
        self.assertEqual(ceiling(EXTRA)[0],('1/2','1/10','4/5'))
    def test_no_raise(self):
        self.assertEqual(ceiling(None)[0],('1/2','1/2','2/5'))

class Review(unittest.TestCase):
    def closure(self,votes):
        t,x,first=base()
        place_order(t,first,'root',PLAIN,None)
        rep=run(t,x)
        self.assertEqual(outcome(t,rep),('9/10','1/10','0'))
        case=next(c for c,_ in t.review_queue() if c.kind==CaseKind.REALLOCATION_CUT)
        self.assertEqual(case.node_id,'B')
        try:
            t.complete_review(case.case_id,'assessed the cut',votes,ALL)
        except PermissionError:
            pass
        return case.case_id in [c.case_id for c,_ in t.review_queue()]
    def test_authors_cannot_close_the_review(self):
        self.assertTrue(self.closure(VOTES))
    def test_alternate_cannot_close_the_review(self):
        self.assertTrue(self.closure(EXTRA+(Vote('other',False,True,'P1',False),)))
    def test_fresh_panel_can_close_the_review(self):
        self.assertFalse(self.closure(EXTRA))

class Restoration(unittest.TestCase):
    def path(self,stake,renew):
        t,x,first=base()
        approve(t)
        place_order(t,first,'root',CUT,exc(CAP,'d1','winter'),last=6)
        start={**x,'B':replace(x['B'],sponsors={'b':stake})}
        history=[]
        for r in (2,3,4):
            if r==4 and renew:
                t.approve_effect('winter','B',{('B','b'):F(2,5)},'independent renewal','clinic',True,
                                 EXTRA,ALL,4,6)
            result=run(t,start if r==2 else x,r,stake!='P5' and r<4)
            history.append(outcome(t,result)[1:])
        print('sponsor',stake,'fresh approval',renew,'rounds 2,3,4 (B delivery, debit to date)',history,flush=True)
        return history
    def test_no_new_approval_no_restart(self):
        self.assertEqual(self.path('P5',False),[('1/2','0')]*3)
    def test_fresh_approval_restores_prospectively(self):
        self.assertEqual(self.path('P5',True),[('1/2','0')]*2+[('1/10','2/5')])
    def test_unrelated_sponsor(self):
        self.assertEqual(self.path('other',False),[('1/10','2/5'),('1/10','4/5'),('1/2','4/5')])

if __name__=='__main__':
    unittest.main(verbosity=2)
