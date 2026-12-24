"""Independent release checks. Run from the Stage F directory using
PYTHONPATH=. python3 -B /path/to/test_v016.py -v

SiblingScope and EffectiveCeiling cover published rules. CrossTierProposal is
separate because the current text does not define the handoff between two
different authorities in the same uninterrupted claimant shortage.
"""
from fractions import Fraction as F
import unittest

from neighbors import compare
from ceilings import sibling
from tiers import change

HALF = F(1, 2)
SHARE = F(3, 4)
BOTH = ('A', 'B')


class SiblingScope(unittest.TestCase):
    """Gate 1.2 Rule C, supply held in one holon cannot change an outside payment."""
    def test_without_orders(self):
        self.assertEqual(compare(mode='none')[:4], ((SHARE, SHARE), F(3,2), 0, 0))

    def test_either_order_alone(self):
        self.assertEqual(compare(mode='hold')[:4], ((HALF, SHARE), F(5,4), F(1,4), F(1,4)))
        self.assertEqual(compare(mode='other')[:4], ((SHARE, SHARE), F(3,2), 0, 0))

    def test_exception_settled_last(self):
        self.assertEqual(compare('Z')[:4], ((HALF, SHARE), F(5,4), F(1,4), F(1,4)))

    def test_filing_order_neutral(self):
        for holder in 'AZ':
            self.assertEqual(compare(holder,'HB'), compare(holder,'BH'))

    def test_holon_name_neutral(self):
        self.assertEqual(compare('A'), compare('Z'))

    def test_b_keeps_ordinary_award(self):
        self.assertEqual(compare('A')[0], (HALF, SHARE))

    def test_extraction_excludes_withheld_supply(self):
        awards, extraction, usage, kept, applied = compare('A')
        self.assertEqual(applied, ('hold','ordinary'))
        self.assertEqual(kept, usage)
        self.assertEqual(sum(awards), extraction)
        self.assertEqual(extraction + kept, F(3,2))

    def test_partial_other_order_still_cannot_redirect_withholding(self):
        self.assertEqual(compare('A','BH',bid=F(1,4))[0], (HALF, SHARE))


class EffectiveCeiling(unittest.TestCase):
    """Gate 1.3 Decision 3 with Amendment 3 section 3."""
    def test_shared_low_ceiling_sets_both_aside(self):
        self.assertEqual(sibling('both')[1:], ((1,1), F(2,5), BOTH, BOTH))

    def test_independent_rise_applies_to_both(self):
        self.assertEqual(sibling('neither')[1:], ((F(4,5),)*2, F(4,5), (), ()))

    def test_alone_each_can_afford_its_own_debit(self):
        for n in 'AB':
            row = sibling('A',directions=n)
            self.assertEqual(row[2:], (F(3,5), (), ()))
            self.assertEqual(row[1]['AB'.index(n)], F(4,5))

    def test_mixed_ceiling_requires_both_to_wait(self):
        self.assertEqual(sibling('A')[1], (1,1))

    def test_mixed_ceiling_requires_both_referrals(self):
        self.assertEqual(sibling('B','BA')[3:], (BOTH,BOTH))

    def test_rejected_batch_cannot_add_loss_debit(self):
        self.assertEqual(sibling('A','BA')[2], F(2,5))

    def test_equal_to_lower_ceiling_also_requires_both_to_wait(self):
        self.assertEqual(sibling('B',low=F(4,5))[1:], ((1,1), F(2,5), BOTH, BOTH))

    def test_disagreement_even_with_room_under_both_limits(self):
        self.assertEqual(sibling('A',low=F(9,10))[1:], ((1,1), F(2,5), BOTH, BOTH))


class CrossTierProposal(unittest.TestCase):
    """Proposed interpretation of Amendment 3 section 6."""
    def test_same_level_waits(self):
        for h in ('root','mid'):
            self.assertEqual(change(h,h), (HALF, True, (None,None)))

    def test_no_replacement_restores_payment(self):
        self.assertEqual(change('root',None), (HALF, True, (None,None)))

    def test_independent_review_allows_handoff(self):
        for src,dst in [('mid','root'),('root','mid')]:
            self.assertEqual(change(src,dst,reviewed=True)[:2], (F(1,10), False))

    def test_downward_handoff_waits_for_review(self):
        self.assertEqual(change('root','mid')[:2], (HALF,True))

    def test_upward_handoff_waits_for_review(self):
        self.assertEqual(change('mid','root')[:2], (HALF,True))


if __name__=='__main__':
    unittest.main(verbosity=2)
