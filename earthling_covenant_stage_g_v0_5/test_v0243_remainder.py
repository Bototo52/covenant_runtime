"""v0.24.3 ruling (Sal, 19 December 2026): after orders are referred for disagreeing on a
loss's effective ceiling, the remaining orders on that loss are checked against the group
limit only after they are re-settled without the referred orders, not in the same pass.

Run from the extracted release root:  python3 -B -m unittest -v test_v0243_remainder
Uses the reviewer fixtures shipped in review_0241/cases.py.

Expected on v0.24.2: test_C11_remainder_waits_for_resettlement and
test_C11_first_decision_refers_only_the_disagreement fail; the other tests pass.
Expected on v0.24.3: all pass.
"""
from contextlib import redirect_stdout
from fractions import Fraction as F
from io import StringIO
from unittest import TestCase
from unittest.mock import patch

from review_0241 import cases
from review_0241.cases import F, H, e1, e2, dd, ww, order, s2, P_HOLD, REALLOC


def c11():
    """P1 and Q1 (ceiling 1) hold supply alone; T (ceiling 2) disagrees with them, so all three
    are referred for disagreement. A and A2 hold back nothing alone: their only debit on L
    comes from P1's and Q1's holds. Settled without P1, Q1 and T, both fit."""
    return s2({}, {'P1': F(1), 'A': F(1), 'Q1': F(1), 'A2': F(1), 'T': F(2)},
              {'x': order('P1', 'L', P_HOLD), 'c': order('A', 'L', REALLOC),
               'y': order('Q1', 'L', {e1: H, e2: F(1)}), 'c2': order('A2', 'L', {e1: H, e2: F(3, 2)}),
               'w': order('T', 'L', {ww: F(7, 8)})})


def c10b():
    """C10 with T added: S and T disagree; the remaining zero-debit orders A (3/2) and A2 (2)
    then disagree with each other on re-settlement."""
    return s2({}, {'P1': F(2), 'Q1': F(2), 'A': F(3, 2), 'A2': F(2), 'S': F(1), 'T': F(2)},
              {'x': order('P1', 'L1', P_HOLD), 'c': order('A', 'L', REALLOC),
               'y': order('Q1', 'L1', {e1: H, e2: F(1)}), 'c2': order('A2', 'L', {e1: H, e2: F(3, 2)}),
               'z': order('S', 'L', {dd: F(7, 8)}), 'w': order('T', 'L', {ww: F(7, 8)})})


def c12():
    """C4b plus S, which holds supply alone on L2 (ceiling 2). A and A2 neither start nor join a
    disagreement while S is present (ruling 2); every ceiling still binds: 9/8 < 3/2."""
    return s2({}, {'P1': F(2), 'Q1': F(2), 'A': F(3, 2), 'A2': F(2), 'S': F(2)},
              {'x': order('P1', 'L1', P_HOLD), 'c': order('A', 'L2', REALLOC),
               'y': order('Q1', 'L1', {e1: H, e2: F(1)}), 'c2': order('A2', 'L2', {e1: H, e2: F(3, 2)}),
               'z': order('S', 'L2', {dd: F(7, 8)})})


def joint_decisions(make):
    seen = []
    original = cases.Orders._over_budget
    def observe(solver, uses, used):
        result = original(solver, uses, used)
        if not solver._solo and result:
            seen.append(set(result))
        return result
    with patch.object(cases.Orders, '_over_budget', observe), redirect_stdout(StringIO()):
        s, r = make()
    return s, r, seen


class RemainderWaits(TestCase):
    def test_C11_remainder_waits_for_resettlement(self):
        s, r, _ = joint_decisions(c11)
        self.assertEqual(dict(r.applied), {'c': 'A', 'c2': 'A2'})
        for n in ('w', 'x', 'y'):
            self.assertIn('disagree', r.aside[n])
        self.assertEqual(set(r.aside), {'w', 'x', 'y'})
        # The result is what A and A2 get when settled on their own.
        self.assertEqual(r.paid, s.replay({'c', 'c2'}).paid)

    def test_C11_first_decision_refers_only_the_disagreement(self):
        _, _, seen = joint_decisions(c11)
        self.assertEqual(seen[0], {'w', 'x', 'y'})

    def test_C10b_zero_debit_disagreement_found_on_resettlement(self):
        _, r, _ = joint_decisions(c10b)
        self.assertEqual(dict(r.applied), {'x': 'P1', 'y': 'Q1'})
        for n in ('c', 'c2', 'w', 'z'):
            self.assertIn('disagree', r.aside[n])

    def test_C12_positive_order_present_no_zero_debit_disagreement(self):
        s, r, _ = joint_decisions(c12)
        self.assertEqual(dict(r.applied), {'c': 'A', 'c2': 'A2', 'x': 'P1', 'y': 'Q1', 'z': 'S'})
        l2 = sum((u.counted for u in r.uses.values() if u.loss == 'L2'), F(0))
        self.assertEqual(l2, F(9, 8))
        self.assertLess(l2, min(s._limit(n, u) for n, u in r.uses.items() if u.loss == 'L2'))

    def test_C13_second_settle_on_one_solver_matches_C1(self):
        solver = cases.build(cases.P1, cases.IN1, cases.AUTO1, cases.NEED1, F(3), {},
                             {'A': F(1), 'P1': F(1), 'S': F(1)})
        with redirect_stdout(StringIO()):
            solver.settle({'c': order('A', 'L', cases.HOLD_A), 'x': order('P1', 'L', P_HOLD),
                           'y': order('S', 'L', cases.S_HOLD)}, {})
            r = solver.settle({'c': order('A', 'L', REALLOC), 'x': order('P1', 'L', P_HOLD),
                               'y': order('S', 'L', cases.S_HOLD)}, {})
        self.assertEqual(dict(r.applied), {'c': 'A'})
        self.assertEqual(set(r.aside), {'x', 'y'})
