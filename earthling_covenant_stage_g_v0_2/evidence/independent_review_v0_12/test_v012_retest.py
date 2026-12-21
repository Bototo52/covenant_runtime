"""Adapt the eight tests that now reach an earlier refusal. Reuse the other 16 unchanged."""
from pathlib import Path
import sys, unittest
sys.path.insert(0,str(Path(__file__).resolve().parent/'original_checks'))
import test_v011 as original
from boundaries import (ALL,EXTRA,REG,APPROVAL_VOTES,Vote,F,CAP,CUT,LOW,base,approve,
                        place_order,exc,run,outcome)
from test_v011 import AUTO,HOLD,PAUSE,TWICE

def snapshot(t):
    return (t.checkpoint(),tuple(t.losses.items()),tuple(t.orders),tuple(t.approvals),
            tuple(t.reviews),t.loss_usage('winter'))

def refuse(test,t,fn,*args):
    before=snapshot(t)
    with test.assertRaises(PermissionError):
        fn(*args)
    test.assertEqual(snapshot(t),before)

class Ceiling(original.Ceiling):
    def blocked_raise(self,votes):
        t,x,first=base()
        t.amend_loss_ceiling('winter',LOW,'initial lower estimate',REG,ALL,2)
        approve(t)
        place_order(t,first,'root',CUT,exc(LOW,'d1','winter'),last=4)
        self.assertEqual(outcome(t,run(t,x,2,True)),HOLD)
        refuse(self,t,t.amend_loss_ceiling,'winter',CAP,'revised loss',votes,ALL,3)
        self.assertEqual(t.losses['winter'].at(3)[0],LOW)
        self.assertEqual(outcome(t,run(t,x,3)),PAUSE)
    def test_approval_panel_then_raise(self):
        self.blocked_raise(APPROVAL_VOTES)
    def test_alternate_seat(self):
        self.blocked_raise(EXTRA+(Vote('other',False,True,'P5',False),))
    def test_dissenting_seat(self):
        self.blocked_raise(EXTRA+(Vote('P5',False),))
    def test_raise_then_approval_panel(self):
        t,x,first=base()
        t.amend_loss_ceiling('winter',LOW,'initial lower estimate',REG,ALL,2)
        t.amend_loss_ceiling('winter',CAP,'revised loss',APPROVAL_VOTES,ALL,3)
        refuse(self,t,approve,t)
        place_order(t,first,'root',CUT,exc(LOW,'d1','winter'),last=4)
        self.assertEqual(outcome(t,run(t,x,2)),AUTO)
        self.assertEqual(outcome(t,run(t,x,3)),AUTO)
    def test_overlap_only_when_effective(self):
        # Earlier gate permitted a scheduled conflict. v0.12 refuses it even before it takes effect.
        t,x,first=base()
        approve(t)
        place_order(t,first,'root',CUT,exc(CAP,'d1','winter'),last=4)
        refuse(self,t,t.amend_loss_ceiling,'winter',F(2),'revised loss',APPROVAL_VOTES,ALL,3)
        self.assertEqual(outcome(t,run(t,x,2,True)),HOLD)
        self.assertEqual(t.losses['winter'].at(3)[0],CAP)
        # The original 1.2 ceiling still permits a second cut. No conflict was entered.
        self.assertEqual(outcome(t,run(t,x,3,True)),TWICE)
        t.amend_loss_ceiling('winter',F(2),'independent reassessment',EXTRA,ALL,4)
        self.assertEqual(outcome(t,run(t,x,4)),('1/2','1/10','6/5'))
    def test_superseded_future_overlap_has_no_effect(self):
        t,x,first=base()
        approve(t)
        place_order(t,first,'root',CUT,exc(CAP,'d1','winter'),last=4)
        refuse(self,t,t.amend_loss_ceiling,'winter',F(2),'superseded',APPROVAL_VOTES,ALL,3)
        t.amend_loss_ceiling('winter',F(3,2),'replacement',EXTRA,ALL,2)
        self.assertEqual(t.losses['winter'].at(3)[0],F(3,2))
        self.assertEqual(outcome(t,run(t,x,2,True)),HOLD)
        self.assertEqual(outcome(t,run(t,x,3)),TWICE)

class Attestor(original.Attestor):
    def reject_late(self,source,amending_panel):
        t,x,first=base()
        t.amend_loss_ceiling('winter',F(3,2),'revised loss',amending_panel,ALL,2)
        approve(t)
        place_order(t,first,'root',CUT,exc(F(3,2),'d1','winter'))
        refuse(self,t,t.attach_loss_evidence,'winter','d2',source,True,REG,ALL)
        self.assertNotIn(source,t.losses['winter'].attested_sources)
        # A rejected supplement cannot invalidate the previous lawful order.
        self.assertEqual(outcome(t,run(t,x)),HOLD)
    def test_late_supplement_by_amending_voter(self):
        self.reject_late('P9',EXTRA)
    def test_late_supplement_by_amending_alternate(self):
        self.reject_late('attestor',EXTRA+(Vote('other',False,True,'attestor',False),))

Evidence=original.Evidence
CurrentStake=original.CurrentStake
if __name__=='__main__':
    unittest.main(verbosity=2)
