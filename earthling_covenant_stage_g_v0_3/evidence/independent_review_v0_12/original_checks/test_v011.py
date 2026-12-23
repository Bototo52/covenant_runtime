"""Fresh Stage F regressions. Run with PYTHONPATH=. from the release root."""
from dataclasses import replace
import unittest
from boundaries import (ALL, EXTRA, APPROVAL_VOTES, REG, F, Vote, CAP, CUT,
                        base, approve, place_order, exc, run, outcome,
                        ceiling, evidence, sponsor)

AUTO=('1/2','1/2','0')
HOLD=('1/2','1/10','2/5')
PAUSE=('1/2','1/2','2/5')
TWICE=('1/2','1/10','4/5')

class Ceiling(unittest.TestCase):
    def test_no_new_authority(self):
        self.assertEqual(ceiling(None)[0],PAUSE)
    def test_independent_authority(self):
        self.assertEqual(ceiling(EXTRA)[0],TWICE)
    def test_approval_panel_then_raise(self):
        self.assertEqual(ceiling(APPROVAL_VOTES,'after')[0],PAUSE)
    def test_raise_then_approval_panel(self):
        self.assertEqual(ceiling(APPROVAL_VOTES,'before')[0],PAUSE)
    def test_dissenting_seat(self):
        self.assertEqual(ceiling(APPROVAL_VOTES,role='no')[0],PAUSE)
    def test_alternate_seat(self):
        self.assertEqual(ceiling(APPROVAL_VOTES,role='alternate')[0],PAUSE)
    def test_overlap_only_when_effective(self):
        t,x,first=base()
        approve(t)
        place_order(t,first,'root',CUT,exc(CAP,'d1','winter'),last=4)
        t.amend_loss_ceiling('winter',F(2),'revised loss',APPROVAL_VOTES,ALL,3)
        self.assertEqual(outcome(t,run(t,x,2,True)),HOLD)
        self.assertEqual(outcome(t,run(t,x,3)),PAUSE)
        t.amend_loss_ceiling('winter',F(2),'independent reassessment',EXTRA,ALL,4)
        self.assertEqual(outcome(t,run(t,x,4)),TWICE)
    def test_superseded_future_overlap_has_no_effect(self):
        t,x,first=base()
        approve(t)
        place_order(t,first,'root',CUT,exc(CAP,'d1','winter'),last=4)
        t.amend_loss_ceiling('winter',F(2),'superseded',APPROVAL_VOTES,ALL,3)
        t.amend_loss_ceiling('winter',F(3,2),'replacement',EXTRA,ALL,2)
        self.assertEqual(outcome(t,run(t,x,2,True)),HOLD)
        self.assertEqual(outcome(t,run(t,x,3)),TWICE)

class Evidence(unittest.TestCase):
    def test_seen_pair_is_idempotent(self):
        ref=evidence(None,None)
        self.assertEqual(ref[0],HOLD)
        self.assertEqual(evidence('d1','lab'),ref)
        self.assertEqual(evidence('d2','lab2'),ref)
    def test_brand_new_document_counts(self):
        self.assertEqual(evidence('d3','lab2')[:3],(AUTO,True,True))
    def test_new_pair_changes_checkpoint(self):
        self.assertNotEqual(evidence('d1','lab2')[3],evidence(None,None)[3])
    def test_new_pair_after_approval(self):
        self.assertEqual(evidence('d1','lab2')[:3],(AUTO,True,True))
    def test_other_new_pair_before_approval(self):
        self.assertEqual(evidence('d2','lab',early=True)[:3],(AUTO,True,True))

class Attestor(unittest.TestCase):
    def test_supplement_first_blocks_amendment(self):
        t,x,first=base()
        t.attach_loss_evidence('winter','d2','P9',True,REG,ALL)
        with self.assertRaises(PermissionError):
            t.amend_loss_ceiling('winter',F(3,2),'revised loss',EXTRA,ALL,2)
    def late(self,source,amending_panel=EXTRA):
        t,x,first=base()
        t.amend_loss_ceiling('winter',F(3,2),'revised loss',amending_panel,ALL,2)
        approve(t)
        place_order(t,first,'root',CUT,exc(F(3,2),'d1','winter'))
        t.attach_loss_evidence('winter','d2',source,True,REG,ALL)
        return outcome(t,run(t,x))
    def test_late_supplement_by_amending_voter(self):
        self.assertEqual(self.late('P9'),AUTO)
    def test_late_supplement_by_amending_alternate(self):
        panel=EXTRA+(Vote('other',False,True,'attestor',False),)
        self.assertEqual(self.late('attestor',panel),AUTO)
    def test_late_independent_supplement(self):
        self.assertEqual(self.late('lab2'),HOLD)

class CurrentStake(unittest.TestCase):
    """Proposed interpretation. Authority must still be independent when it changes delivery."""
    def test_new_independent_sponsor(self):
        self.assertEqual(sponsor('independentSponsor',when=3)[1][:3],('1/10','2/5',True))
    def test_sponsor_is_approver_in_same_round(self):
        self.assertEqual(sponsor('P5')[0][:3],('1/2','0',True))
    def test_approver_becomes_loss_holon_sponsor(self):
        self.assertEqual(sponsor('P5',child='A',when=3)[1][:3],('1/2','0',True))
    def test_ordinary_order_member_now_a_sponsor(self):
        self.assertEqual(sponsor('P1',plain=True)[0][:3],('1/2','0',True))
    def test_second_panel_member_becomes_sponsor(self):
        self.assertEqual(sponsor('P3',when=3)[1][:3],('1/2','0',True))
    def test_approval_attestor_becomes_sponsor(self):
        self.assertEqual(sponsor('clinic',when=3)[1][:3],('1/2','0',True))
    def test_order_first_applies_after_stake_already_on_record(self):
        t,x,first=base()
        approve(t)
        place_order(t,first,'root',CUT,exc(CAP,'d1','winter'),first=3,last=3)
        x={**x,'B':replace(x['B'],sponsors={'b':'P5'})}
        self.assertEqual(outcome(t,run(t,x,2)),AUTO)
        self.assertIn('P5',t.state.participants['B'])
        with self.assertRaises(PermissionError):
            t.approve_effect('winter','B',{('B','b'):F(2,5)},'same cut','clinic',True,
                             APPROVAL_VOTES,ALL,3,9)
        self.assertEqual(outcome(t,run(t,x,3)),AUTO)

if __name__=='__main__':
    unittest.main(verbosity=2)
