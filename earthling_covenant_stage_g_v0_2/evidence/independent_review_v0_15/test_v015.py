"""New public-API regressions. Keep this folder outside the extracted Stage F release.
From the release root run PYTHONPATH=. python3 -B /path/to/test_v015.py -v
"""
import unittest
from fractions import Fraction as F
import joint
import recategorize
import referrals

HALF = F(1, 2)
ORIGINAL = F(5, 16), F(5, 16), F(7, 8)
ORDINARY = (HALF,) * 3

class JointDeadline(unittest.TestCase):
    """The same shortfall continues in both holons. Only B's earlier cut remains unreviewed."""
    def test_ordinary_reference(self):
        self.assertEqual(joint.run('')[:2], (ORIGINAL, ORDINARY))

    def test_root_alone_restores_b(self):
        self.assertEqual(joint.run('r')[1], (F(1,5), HALF, F(4,5)))

    def test_inner_alone_restores_b(self):
        self.assertEqual(joint.run('m')[1], ORDINARY)

    def test_both_after_independent_review(self):
        self.assertEqual(joint.run(review=True)[1], ORIGINAL)

    def test_new_pair_with_no_prior_cut(self):
        self.assertEqual(joint.run(prior=False)[1], ORIGINAL)

    def test_joint_outcome_cannot_repeat_exact_overdue_cut(self):
        old, now, _, pending = joint.run()
        self.assertEqual(old, ORIGINAL)
        self.assertTrue(any(n.startswith('B:reallocation_cut:') and late for n,late,_ in pending))
        self.assertEqual(now[1], HALF)

    def test_joint_outcome_when_only_b_ever_needed_review(self):
        old, now, _, _ = joint.run(exact=False)
        self.assertEqual(old, (HALF, F(5,16), F(11,16)))
        self.assertEqual(now[1], HALF)

class ReferralStakes(unittest.TestCase):
    """Keep one review for one repeated reason. Retain the stakeholders through that review."""
    def test_initial_and_current_sponsors_excluded(self):
        for h in 'AB':
            for when in [(2,), (4,)]:
                self.assertEqual(referrals.run(h,when)[0], 'refused')

    def test_independent_people_can_close(self):
        for h in 'AB':
            for role in ('member','dissent','alternate'):
                self.assertEqual(referrals.run(h,(),role)[0], 'closed')

    def test_no_stake_during_application(self):
        for h in 'AB':
            self.assertEqual(referrals.run(h,repeat=False)[0], 'closed')

    def test_same_reason_needs_only_one_completed_review(self):
        self.assertEqual(referrals.run(early=True)[0], 'no review queued')

    def test_temporary_loss_holon_sponsor_cannot_close(self):
        self.assertEqual(referrals.run('A')[0], 'refused')

    def test_temporary_order_holon_sponsor_cannot_close(self):
        self.assertEqual(referrals.run('B')[0], 'refused')

    def test_temporary_sponsor_as_alternate(self):
        self.assertEqual(referrals.run('A',role='alternate')[0], 'refused')

    def test_temporary_sponsor_as_dissenter(self):
        self.assertEqual(referrals.run('B',role='dissent')[0], 'refused')

class ShortageContinuity(unittest.TestCase):
    """Proposed explicit interpretation of section 6. A type change alone does not clear a deadline."""
    def test_no_reclassification(self):
        for amount in [3,4]:
            self.assertEqual(recategorize.run(amount,amount)[2][1][1], HALF)

    def test_previous_order_alone_cannot_cross_case_boundary(self):
        self.assertEqual(recategorize.run(new=False)[2][1][1], HALF)

    def test_independently_reviewed_replacement(self):
        self.assertEqual(recategorize.run(review=True)[2][1][1], F(1,10))

    def check_transition(self, before, after):
        first, second, third, pending = recategorize.run(before, after)
        self.assertNotEqual(first[0],second[0])
        self.assertEqual(second[0],third[0])
        self.assertEqual(second[1][1],F(1,10))
        self.assertTrue(any(late for _,late in pending))
        self.assertEqual(third[1][1],HALF)

    def test_temporary_becomes_standing(self):
        self.check_transition(3,4)

    def test_standing_becomes_temporary(self):
        self.check_transition(4,3)

if __name__=='__main__':
    unittest.main()
