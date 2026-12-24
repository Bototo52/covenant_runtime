"""v0.24.4 ruling (Sal, 20 December 2026): when any order on a loss is referred for disagreeing
on its effective ceiling, the other orders on that loss are checked against the group limit only
after they are settled again without the referred orders, not in the same pass (Amendment 6, 6.4).

v0.24.3 deferred them only when every eligible order on the loss had split off. Case P, found by
a randomized search of v0.24.3 (seed 2412, index 3995 of solver_properties.build), shows the gap:
a departing order's hold left a joint share on a surviving solo-zero order, and that stale share
referred a lawful survivor that applies once the round is settled again.

Run from the extracted release root:  python3 -B -m unittest -v test_v0244_partial_split

Expected on v0.24.3: test_P_survivors_wait_for_resettlement and
test_P_first_decision_refers_only_the_disagreement fail; the other test passes.
Expected on v0.24.4: all pass.
"""
from fractions import Fraction as F
from unittest import TestCase
from unittest.mock import patch

from stage_f.orders import Orders
from test_v0241_ruling import settle

H0, H01, H2, H23 = 'root/h0', 'root/h0/h1', 'root/h2', 'root/h2/h3'
ANC = {'root': ('root',), H0: (H0, 'root'), H01: (H01, H0, 'root'),
       H2: (H2, 'root'), H23: (H23, H2, 'root')}
E0, E1, E2 = (H01, 'e0'), (H01, 'e1'), (H23, 'e2')
AUTO = {E0: F(5, 4), E1: F(3, 2), E2: F(1)}
CEILINGS = {H0: F(3, 2), H01: F(1), H2: F(5, 4), H23: F(3, 2)}
PROPOSALS = {H0: {E0: F(5, 4), E1: F(5, 4)},     # holds 1/4 of e1
             H01: {E0: F(3, 2), E1: F(5, 4)},    # moves 1/4 from e1 to e0, both verified
             H2: {E2: F(1, 4)},                  # holds 3/4 of e2
             H23: {E2: F(1, 4)}}                 # holds the same 3/4 of e2


def case_p():
    """Returns (solver, division, joint group decisions in order)."""
    seen = []
    original = Orders._over_budget

    def observe(solver, uses, used):
        result = original(solver, uses, used)
        if not solver._solo and result:
            seen.append(set(result))
        return result
    with patch.object(Orders, '_over_budget', observe):
        s, r = settle(ANC, AUTO, PROPOSALS, CEILINGS, unconfirmed={E2})
    return s, r, seen


class PartialSplitWaits(TestCase):
    def test_P_survivors_wait_for_resettlement(self):
        s, r, _ = case_p()
        self.assertEqual(set(r.applied), {H01, H23})
        self.assertEqual(set(r.aside), {H0, H2})
        for n in (H0, H2):
            self.assertIn('disagree on its effective ceiling', r.aside[n])
        # The result is what the survivors get when settled on their own.
        self.assertEqual(r.paid, s.replay({H01, H23}).paid)
        total = sum((u.counted for u in r.uses.values() if u.loss == 'L'), F(0))
        limit = min(s._limit(n, u) for n, u in r.uses.items() if u.loss == 'L')
        self.assertEqual((total, limit), (F(3, 4), F(3, 2)))

    def test_P_first_decision_refers_only_the_disagreement(self):
        _, _, seen = case_p()
        self.assertEqual(seen[0], {H0, H2})

    def test_P_every_ceiling_still_binds(self):
        s, r, _ = case_p()
        # Solo debits: the two holds are positive; the verified-to-verified move is zero.
        self.assertEqual({n: s._solo_debit.get((n, 'L'), F(0)) for n in PROPOSALS},
                         {H0: F(1, 4), H01: F(0), H2: F(3, 4), H23: F(3, 4)})
        uses = {n: u for n, u in r.uses.items() if u.loss == 'L'}
        if uses:
            total = sum((u.counted for u in uses.values()), F(0))
            self.assertLess(total, min(s._limit(n, u) for n, u in uses.items()))
