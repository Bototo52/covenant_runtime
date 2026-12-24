"""Proposed Amendment 3 acceptance checks for independent review of one shared cut.
This is a policy interpretation for confirmation, distinct from the published two-order checks.
"""
import unittest
from fractions import Fraction as F
from cross_review import run


class ReviewOverlap(unittest.TestCase):
    def test_cross_review_must_not_clear_shared_cut(self):
        rows=run('cross')
        self.assertEqual(rows[0][1:3], ((F(3,5),0), F(2,5)))
        self.assertEqual(rows[-1][1:3], ((F(1,2),F(1,2)),F(4,5)))
        self.assertEqual(dict(rows[0][3]), {'root':'refused','mid':'refused'})

    def test_same_panel_is_refused(self):
        self.assertEqual(dict(run('same')[0][3]),{'root':'refused','mid':'refused'})

    def test_no_review_pauses_both(self):
        self.assertEqual(run('none')[-1][1:3], ((F(1,2),F(1,2)),F(4,5)))

    def test_independent_review_is_sufficient(self):
        rows=run('independent')
        self.assertEqual(dict(rows[0][3]),{'root':'accepted','mid':'accepted'})
        self.assertEqual(rows[-1][1:3],((F(3,5),0),F(6,5)))


if __name__=='__main__':
    unittest.main(verbosity=2)
