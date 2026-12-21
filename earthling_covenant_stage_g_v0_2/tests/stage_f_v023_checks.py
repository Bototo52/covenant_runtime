"""Regression cases for the v0.22 peer review and the limits on carrying ceilings upward."""
from contextlib import redirect_stdout
from fractions import Fraction as F
from io import StringIO
from pathlib import Path
import runpy
from types import SimpleNamespace
from unittest import TestCase

from stage_f.orders import Orders, Standing
from tests.stage_f_v022_checks import nested

KIT = Path(__file__).resolve().parents[1] / 'evidence' / 'peer_review_v0_22'


class RetainedCeiling(TestCase):
    def test_transferred_donor_has_no_retained_ceiling(self):
        build = runpy.run_path(str(KIT/'repro_transfer_protection.py'))['build']
        tree, report = build(root_holds_c=False)
        self.assertEqual(report.nodes['root'].panel_order_applied, 'ord_root')
        self.assertEqual(report.award('sub1', 'a').preservation, F(1, 2))
        self.assertEqual(tree.loss_usage('L'), F(1, 2))
        self.assertFalse(tree.problems(tree.checkpoint()))

    def test_physically_withheld_claimant_still_protected(self):
        build = runpy.run_path(str(KIT/'repro_transfer_protection.py'))['build']
        tree, report = build(root_holds_c=True)
        self.assertIsNone(report.nodes['root'].panel_order_applied)
        self.assertEqual(report.award('child', 'c').preservation, F(1))
        self.assertEqual(tree.loss_usage('L'), F(0))
        self.assertFalse(tree.problems(tree.checkpoint()))

    def test_overdue_child_cannot_block_unrelated_root_cut(self):
        with redirect_stdout(StringIO()):
            runpy.run_path(str(KIT/'repro_overdue_protection.py'), run_name='__main__')

    def test_retry_drops_inner_ceiling_after_joint_referral(self):
        solver, _ = nested(F(3, 4), (F(3, 4), 1))
        original = dict(solver.admissible)
        self.assertEqual(set(original), {'parent', 'child'})
        # Both orders qualify alone. Force a review referral on their joint
        # award, then inspect the effective limit on the surviving order.
        solver.overdue_cuts = lambda orders, paid: (
            {'child': 'joint review overdue'} if len(orders) == 2 else {})
        result = solver.settle(original, {})
        self.assertEqual(result.applied, {'parent': 'p'})
        self.assertEqual(solver._limit('parent', result.uses['parent']), F(3))
        self.assertEqual(solver.protections, {})
        self.assertEqual(solver.replay(original).paid, result.paid)
        self.assertEqual(solver._limit('parent', result.uses['parent']), F(3))

    def test_verified_displacement_without_idle_still_protected(self):
        a, b = ('unit','a'), ('unit','b')
        auto, moved = {a:F(1), b:F(0)}, {a:F(0), b:F(1)}
        paths = {'unit':('unit','root'), 'root':('root',)}
        solver = Orders(paths, {'unit':[a,b], 'root':[a,b]}, {a:F(1), b:F(1)}, {b}, auto,
                        lambda asks, spent, kept: dict(asks), {}, {'move':F(1)}, lambda *_: F(1))
        order = SimpleNamespace(order_id='move', exception=True, loss_id='L')
        result = solver.settle({'unit': Standing(order, moved, moved)}, {})
        self.assertEqual(result.paid, auto)
        self.assertFalse(solver.admissible)
        self.assertEqual(solver.protections, {('L',a):F(1)})
        self.assertEqual(solver.replay([]).paid, auto)

    def test_lower_ceiling_does_not_spread_through_a_mixed_order(self):
        a,b = ('A','a'), ('B','b')
        paths = {'A':('A','child','mid','root'), 'B':('B','mid','root'),
                 'child':('child','mid','root'), 'mid':('mid','root'), 'root':('root',)}
        inside = {'child':[a], 'mid':[a,b], 'root':[a,b]}
        auto = {a:F(1), b:F(1)}
        def divide(asks,spent,kept):
            room = F(2)-sum(spent.values())-sum(kept.values())
            from stage_f.coupling import preservation_fill
            return preservation_fill(asks,(),[(list(asks),room)])
        def claim(n,amounts):
            order = SimpleNamespace(order_id=n,exception=True,loss_id='L')
            return Standing(order,amounts,amounts)
        for mid_limit, expected_b in ((F(2),None),(F(1,2),F(1,2)),(F(3,4),None)):
            with self.subTest(mid_limit=mid_limit):
                limits = {'child':F(1,2), 'mid':mid_limit, 'root':F(2)}
                solver = Orders(paths,inside,auto,(),auto,divide,{},limits,lambda *_:F(1))
                result = solver.settle({
                    'root':claim('root',{a:F(1),b:F(1,2)}),
                    'mid':claim('mid',{a:F(3,4),b:F(3,4)}),
                    'child':claim('child',{a:F(1,2)}),
                },{})
                self.assertEqual(solver.protections['L',a],F(1,2))
                self.assertEqual(solver.protections.get(('L',b)),expected_b)
                self.assertEqual(result.applied, {} if expected_b else {'root':'root'})
                self.assertEqual(result.paid, auto if expected_b else {a:F(1), b:F(1,2)})
                self.assertEqual(solver.replay({'root'}).paid, result.paid)
