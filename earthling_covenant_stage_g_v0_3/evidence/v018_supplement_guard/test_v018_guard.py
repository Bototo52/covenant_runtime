"""Run from release root with PYTHONPATH=. and this script's original companion file."""
from dataclasses import replace
from fractions import Fraction as F
from unittest.mock import patch
import unittest

from stage_f.coupling import InvariantError, HolonTree
from tests.stage_f_fixtures import (Holon, NodeRoundInput, commons, family, got,
                                    person, recognize)
from test_v018_boundaries import nested

CAP = F(15, 2)


def fixture(tier):
    people = {n: (person(n, 4, 0, 0),) for n in 'AB'}
    if tier == 'root':
        return family(commons(), people)
    mid = Holon('mid', tuple(Holon(n, commons=commons()) for n in 'AB'), commons())
    tree = HolonTree(Holon('root', (mid,), commons(flow=15)))
    data = {n: NodeRoundInput(p) for n,p in people.items()}
    recognize(tree, data)
    return tree, data


class FinalGuard(unittest.TestCase):
    def verify_tier(self, tier):
        tree, data = fixture(tier)
        r1 = tree.run_round(1, data)
        self.assertEqual(got(r1,'A','B'), (CAP/2, CAP/2))
        before, old_state = tree.checkpoint(), tree.state
        solve = tree._pay_preservation
        seen = []

        def inject(*args, **kwargs):
            result = solve(*args, **kwargs)
            self.assertEqual(result.paid, {(n,n): CAP/2 for n in 'AB'})
            seen.append(True)
            # Both awards remain individually recognized and locally affordable.
            # Only the joint 8-unit amount exceeds the shared 7.5-unit budget.
            return replace(result, paid={k: F(4) for k in result.paid})

        with patch.object(tree, '_pay_preservation', side_effect=inject):
            with self.assertRaises(InvariantError, msg=f'{tier} accepted over-budget preservation'):
                tree.run_round(2, data)
        self.assertEqual(seen, [True])
        self.assertEqual(tree.checkpoint(), before)
        self.assertEqual(tree.state, old_state)
        self.assertFalse(tree.problems(before))

        clean = tree.run_round(2, data)
        self.assertEqual(got(clean,'A','B'), (CAP/2, CAP/2))
        flow = clean.nodes[tier].flow
        self.assertEqual((flow.plan.preservation_capacity, flow.step.extraction), (CAP,CAP))
        self.assertEqual(flow.step.reserve_draw, 0)
        cp = tree.checkpoint()
        self.assertEqual(tree.run_round(2, data), clean)
        self.assertEqual(tree.checkpoint(), cp)
        self.assertFalse(tree.problems(cp))

    def test_guard_root(self):
        self.verify_tier('root')

    def test_guard_intermediate_with_ample_root(self):
        self.verify_tier('mid')


class ExactLimit(unittest.TestCase):
    def test_same_cut_cannot_survive_as_an_ancestor_order(self):
        for reverse in (False, True):
            with self.subTest(reverse=reverse):
                first, prior, awards, final, flags = nested(reverse=reverse)
                self.assertEqual((first,prior), ((F(2,5),0),F(3,5)))
                # In this fixture the entire effect of both orders is the same cut.
                self.assertEqual((awards,final,flags), ((F(1,2),F(1,2)),prior,(False,False)))


if __name__ == '__main__':
    unittest.main(verbosity=2)
