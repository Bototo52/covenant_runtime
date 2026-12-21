"""Run the original reviewer fixtures with assertions instead of reading printed output."""
from contextlib import redirect_stdout
from fractions import Fraction as F
from io import StringIO
from unittest import TestCase
from unittest.mock import patch
from review_0241 import cases


def outcomes(name):
    rows = []
    with patch.object(cases, 'show', lambda label,s,r,auto: rows.append((s,r))), redirect_stdout(StringIO()):
        cases.CASES[name]()
    return rows


class Amendment6(TestCase):
    def test_pre_settlement_replay(self):
        s = cases.build(cases.P1, cases.IN1, cases.AUTO1, cases.NEED1, F(3), {}, {"P1":F(2)})
        self.assertEqual(s._solo_debit, {})
        # Seed one admitted order without calling settle, which resets the cache.
        s.admissible['x'] = cases.order('P1','L',cases.P_HOLD)
        with patch.object(s, '_over_budget', wraps=s._over_budget) as group:
            r = s.replay({'x'})
        group.assert_called_once()
        self.assertEqual(set(group.call_args.args[0]), {'x'})
        self.assertEqual(dict(r.applied), {'x':'P1'})
        self.assertEqual(r.uses['x'].counted,F(1,2))

    def breach(self,name):
        (s,r), = outcomes(name)
        self.assertEqual(dict(r.applied),{'c':'A','x':'P1'})
        self.assertIn('combined debits',r.aside['y'])
        self.assertEqual(s._limit('c',r.uses['c']),F(3,4))
        self.assertEqual(sum(u.counted for u in r.uses.values() if u.loss=='L'),F(1,2))
        self.assertEqual(s.replay(set(s.admissible)).paid,r.paid)
        return s,r

    def test_C5(self):
        s,r = self.breach('c5')
        self.assertEqual(set(r.aside),{'y'})
        self.assertEqual(s.ceilings['A'],F(3,4))

    def test_C9(self):
        s,r = self.breach('c9')
        self.assertEqual(s.protections['L',cases.g1],F(3,4))
        self.assertEqual(set(r.aside),{'g','y'})
        self.assertEqual(s.ceilings['A'],s.ceilings['S'])

    def two_losses(self,name):
        (s,r), = outcomes(name)
        self.assertEqual(dict(r.applied),{'x':'P1','y':'Q1'})
        self.assertEqual({u.loss for u in r.uses.values()},{'L1'})
        self.assertEqual(sum(u.counted for u in r.uses.values()),F(1))
        self.assertEqual(r.paid,s.replay({'x','y'}).paid)
        return r

    def test_C4(self):
        self.two_losses('c4')

    def test_C4b(self):
        r = self.two_losses('c4b')
        self.assertIn('disagree',r.aside['c'])

    def test_C8(self):
        self.two_losses('c8')

    def test_C10(self):
        # A later pass can hide a missed referral after the disagreement.
        # Inspect the actual first joint decision as well as the final result.
        decisions = []
        original = cases.Orders._over_budget
        def observe(solver, uses, used):
            result = original(solver, uses, used)
            if not solver._solo and {'c','c2'} <= set(uses):
                decisions.append(set(result))
            return result
        with patch.object(cases.Orders, '_over_budget', observe):
            r = self.two_losses('c10')
        self.assertEqual(decisions,[{'w','z'},{'c','c2'}])
        self.assertIn('disagree',r.aside['z'])
        self.assertIn('combined debits',r.aside['c'])

    def test_controls(self):
        expected = {'c1':[{'A'}],'c2':[set()],'c3':[set()],
                    'c6':[{'A'},{'A','P1','S'}],'c7':[{'P1','S'}]}
        for name,sets in expected.items():
            with self.subTest(case=name):
                self.assertEqual([set(r.applied.values()) for _,r in outcomes(name)],sets)
