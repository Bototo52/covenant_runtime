"""Tests of adopted Amendment 3 §§2,4,5,6. No policy changes required."""
import unittest
from probe import history,referral,renew,registrar,world,settle,order,votes,active,Kind,ROSTER,F

class Supersession(unittest.TestCase):
    def test_withdrawal_ends_new_order(self):
        self.assertEqual(history('withdraw')[1][:2],('1/2',None))
    def test_withdrawal_does_not_resurrect_predecessor_after_end_date(self):
        self.assertEqual(history('withdraw')[2][:2],('1/2',None))
    def test_lapse_does_not_resurrect_predecessor_after_end_date(self):
        self.assertEqual(history('lapse')[2][:2],('1/2',None))
    def test_new_vote_can_still_take_effect_after_withdrawal(self):
        t,x,c=world()
        order(t,c,'long')
        order(t,c,'new',last=3,people='ST',terms={('A','a'):F(4,5),('B','b'):F(1,5)})
        self.assertEqual(settle(t,x,2)[0],'1/5')
        t.withdraw_order('new','withdrawn',votes('ST'),ROSTER)
        self.assertEqual(settle(t,x,3),('1/2',None))
        for case,_ in active(t,Kind.REALLOCATION_CUT):
            t.complete_review(case.case_id,'reviewed',votes('QR'),ROSTER)
        order(t,c,'fresh',first=4,people='KL')
        self.assertEqual(settle(t,x,4),('1/10','fresh'))

class Referral(unittest.TestCase):
    def test_sponsor_at_decision_time_is_ineligible(self):
        self.assertEqual(referral(2,'A','S'),'refused')
    def test_sponsor_now_in_order_holon_is_ineligible(self):
        self.assertEqual(referral(3,'B','S'),'refused')
    def test_sponsor_now_in_loss_holon_is_ineligible(self):
        self.assertEqual(referral(3,'A','S'),'refused')
    def test_unrelated_reviewer_can_close(self):
        self.assertEqual(referral(3,'A','T'),'closed')

class Baseline(unittest.TestCase):
    def test_unreviewed_ordinary_order_waits(self):
        self.assertEqual([v[1] for v in renew(False,'single')],['1/10']+['1/2']*5)
    def test_unreviewed_exception_waits_and_stops_charging(self):
        rows=renew(True,'single')
        self.assertEqual([v[1] for v in rows],['1/10']*2+['1/2']*4)
        self.assertEqual([v[-1] for v in rows],['2/5']+['4/5']*5)
    def test_reviewed_orders_continue(self):
        for excused in (False,True):
            self.assertEqual([v[1] for v in renew(excused,'review')],['1/10']*6)
    def test_registrars_alone_are_barred_on_both_panels(self):
        for side in (False,True):
            self.assertEqual(registrar(second=side),('1/2',None))
            self.assertEqual(registrar(confirms='QR',second=side),('1/2',None))
    def test_fresh_order_panels_allowed(self):
        for side in (False,True):
            self.assertEqual(registrar('MN',second=side),('1/10','o'))

if __name__=='__main__':unittest.main(verbosity=2)
