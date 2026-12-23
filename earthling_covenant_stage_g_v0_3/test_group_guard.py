"""Synthetic group tests supplement the live two-loss paths in test_amendment6."""
from fractions import Fraction as F
import unittest
from stage_f.orders import Orders, Use

class DefensiveGuard(unittest.TestCase):
    def check_group(self, limits, solo, expected):
        s = Orders.__new__(Orders)
        s.ceilings = limits
        s.ancestors = {n: (n,) for n in limits}
        s._standing = {}
        s.protections = {}
        s._solo_debit = {(n,'L'): F(n in solo) for n in limits}
        uses = {n: Use(n,'L',F(1,2),F(1,2),F(1,2),()) for n in limits}
        self.assertEqual(set(s._over_budget(uses, {})),set(expected))

    def test_all_zero_at_limit(self):
        self.check_group(dict(a=1,b=1),'','ab')

    def test_all_zero_below_limit(self):
        self.check_group(dict(a=2,b=2),'','')

    def test_only_zero_remains_after_split(self):
        self.check_group(dict(a=2,b=3,c=1,d=1),'ab','ab')

    def test_zero_does_not_force_split(self):
        self.check_group(dict(a=2,b=F(3,2)),'a','')

    def test_spared_limit_still_binds_at_equality(self):
        self.check_group(dict(a=2,b=1),'a','a')
