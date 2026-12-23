"""Run with PYTHONPATH=. python3 -B /path/to/test_review_clock.py"""
from fractions import Fraction as F
import unittest
from refusal_examples import fresh, panel, SharedAuthority, NeedClass, evidence

class Clock(unittest.TestCase):
    def test_01_active_refusal_blocks_fresh_request(self):
        for rnd in (4,5):
            self.assertEqual(fresh(False,rnd)[1],"blocked")

    def test_02_failed_reassessment_cannot_advance_fresh_filing_date(self):
        for rnd in (4,5):
            with self.subTest(rnd=rnd):
                self.assertEqual(fresh(True,rnd),fresh(False,rnd))

    def test_03_fresh_supported_review_available_after_expiry(self):
        for failed in (False,True):
            self.assertEqual(fresh(failed,6),({}, "recognized", F(3)))

    def test_04_expiry_alone_does_not_restore_pending_status(self):
        for rnd in (4,5,6):
            for failed in (False,True):
                self.assertEqual(fresh(failed,rnd)[0],{})

    def test_05_no_refusal_no_extra_wait(self):
        for failed in (False,True):
            self.assertEqual(fresh(failed,4,False)[1],"recognized")

    def test_06_underlying_refusal_remains_appealable_by_id(self):
        a = SharedAuthority("root")
        key = (("A", "a"), NeedClass.DISCRETIONARY, "duty")
        a.review(*key, F(1), evidence(1), *panel("R1", "R2"), 1, valid_through=3)
        refused = a.appeal(*key, F(3), evidence(1,False), *panel("R3", "R4"), 2, valid_through=5)
        failed = a.reassess("duty", evidence(0,False), *panel("R5", "R6"), 3)
        self.assertEqual(a.latest_for(*key),failed)
        try:
            result = a.appeal(*key, F(3), evidence(3), *panel("R7", "R8"), 4,
                              decision_id=refused.decision_id, valid_through=9)
        except ValueError as err:
            self.fail(f"Original refusal cannot be appealed by its decision ID ({err})")
        self.assertEqual(result.appeal_of, refused.decision_id)
        self.assertEqual(result.amount,3)

if __name__ == '__main__':
    unittest.main(verbosity=2)
