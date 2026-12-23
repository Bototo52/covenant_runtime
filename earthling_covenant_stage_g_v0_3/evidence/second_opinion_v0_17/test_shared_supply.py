"""Run from the candidate release root with PYTHONPATH=. and Python 3.12+.

No reserves, deposits, exceptions, operating demand, discretionary demand or shocks.
Only the competing siblings draw extra supply at the constrained node.
"""
from fractions import Fraction as F
import sys
import unittest
from tests.stage_f_fixtures import (APPEAL_VOTES, FRESH_VOTES, PANEL, VOTES,
    Holon, HolonTree, NodeRoundInput, commons, family, got, person, recognize)
from stage_f.holon import CaseKind, SHORTAGES

CAP = F(15, 2)
STEP = F(1, 10000)


def scenario(orders, large=F(4), nested=False):
    people = {n: tuple(person(n + str(i), p, 0, 0, True)
                       for i, p in enumerate((3, large, 5))) for n in 'AB'}
    if nested:
        people['C'] = (person('C0', 3, 0, 0, True), person('C1', 4, 0, 0, True))
        mid = Holon('mid', tuple(Holon(n, commons=commons()) for n in 'AB'), commons())
        outsider = Holon('C', commons=commons(flow=F(9, 2)))
        tree = HolonTree(Holon('root', (mid, outsider), commons(flow=15)))
        inputs = {n: NodeRoundInput(p) for n, p in people.items()}
        recognize(tree, inputs)
    else:
        people['C'] = (person('c', 4, 0, 0, True),)
        tree, inputs = family(commons(), people)
    start = tree.run_round(1, inputs)
    for n in orders:
        case = next(c for c in start.nodes[n].open_cases if c.kind in SHORTAGES)
        votes = {'A': VOTES, 'B': FRESH_VOTES, 'C': APPEAL_VOTES}[n]
        amount = F(4) if n == 'C' else large
        tree.issue_panel_order('o' + n, case.case_id, {(n, n + '1'): amount},
                               'reallocation', votes, PANEL, 2, 2)
    r = tree.run_round(2, inputs)
    cp = tree.checkpoint()
    step = r.nodes['mid' if nested else 'root'].flow
    return dict(delivered=got(r, *'ABC'), cap=step.plan.preservation_capacity,
                extraction=step.step.extraction, post=step.step.post_extraction_stock,
                applied=tuple(n for n in 'ABC' if r.nodes[n].panel_order_applied),
                referred=tuple(sorted(c.node_id for c, _ in tree.review_queue()
                                      if c.kind is CaseKind.ORDER_SET_ASIDE)),
                conserved=all(s.flow.step.conservation_holds() for s in r.nodes.values()),
                ledger=tree.problems(cp), retry=(tree.run_round(2, inputs) == r and tree.checkpoint() == cp))


class SharedSupply(unittest.TestCase):
    def check_case(self, orders, large=F(4), nested=False):
        row = scenario(orders, large, nested)
        self.assertTrue(row['conserved'])
        self.assertFalse(row['ledger'])
        self.assertTrue(row['retry'])
        self.assertEqual(row['cap'], CAP)
        self.assertLessEqual(row['extraction'], CAP, row)
        conflict = 'A' in orders and 'B' in orders and large * 2 > CAP
        referred = ('A', 'B') if conflict else ()
        applied = tuple(n for n in 'ABC' if n in orders and n not in referred)
        expected = tuple(large if n in applied else F(3) for n in 'AB')
        self.assertEqual(row['delivered'], expected + (F(4 if 'C' in orders else 3) if nested else F(0),))
        self.assertEqual(row['extraction'], sum(expected))
        self.assertEqual(row['applied'], applied)
        self.assertEqual(row['referred'], referred)

    def test_automatic(self):
        self.check_case('')

    def test_single_order_controls(self):
        for seq in ('A', 'B'):
            with self.subTest(seq=seq):
                self.check_case(seq)

    def test_fitting_pair(self):
        self.check_case('AB', CAP / 2 - STEP)

    def test_exact_fit_is_allowed(self):
        self.check_case('BA', CAP / 2)

    def test_small_excess(self):
        self.check_case('AB', CAP / 2 + STEP)

    def test_high_stock_does_not_waive_flow_cap(self):
        for seq in ('AB', 'BA'):
            with self.subTest(seq=seq):
                self.check_case(seq)

    def test_unrelated_order_alone(self):
        self.check_case('C', nested=True)

    def test_intermediate_limit_preserves_unrelated_order(self):
        for seq in ('ABC', 'CBA'):
            with self.subTest(seq=seq):
                self.check_case(seq, nested=True)


if __name__ == '__main__':
    if sys.argv[1:] == ['--trace']:
        for seq in ('', 'A', 'B', 'AB', 'BA', 'C', 'ABC', 'CBA'):
            print(seq or 'auto', scenario(seq, nested='C' in seq))
    else:
        unittest.main(verbosity=2)
