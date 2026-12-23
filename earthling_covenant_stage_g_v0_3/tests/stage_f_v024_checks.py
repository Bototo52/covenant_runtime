"""Probe F and controls for physical limits in live and replayed settlements."""
from fractions import Fraction as F
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
import runpy

from stage_f.orders import Orders, Standing
from tests.stage_f_v022_checks import nested

KIT = Path(__file__).resolve().parents[1] / "evidence" / "peer_review_v0_23"
build = runpy.run_path(str(KIT / "probe_f.py"))["build"]


class PhysicalLimits(TestCase):
    def test_transfer_and_withholding_are_separate(self):
        tree, report, det = build()
        node = report.nodes['mid_parent']
        self.assertEqual(node.panel_order_applied, 'ord_mid')
        self.assertEqual([report.award(*k).preservation for k in
                          [('sub1','a'), ('sub1','b'), ('mid_parent','c')]], [F(1,2), F(3,2), F(1,2)])
        self.assertEqual(report.nodes['sub1'].record.payload['preservation_transfers'],
                         (('ord_mid', ('sub1','a'), ('sub1','b'), F(1,2)),))
        self.assertEqual((node.kept_back, node.exception_cost, tree.loss_usage('L')), (F(1,2),)*3)
        self.assertEqual(det['examined'], ['ord_mid','ord_sib'])
        self.assertEqual(det['contributing'], ['ord_sib'])
        self.assertEqual(det['configurations'], 4)
        self.assertFalse(tree.problems(tree.checkpoint()))

    def test_true_hold_stays_outside_the_inquiry(self):
        tree, report, det = build(mid_holds_a=True)
        self.assertIsNone(report.nodes['mid_parent'].panel_order_applied)
        self.assertIn('ceiling', report.nodes['mid_parent'].panel_order_set_aside)
        self.assertEqual((report.award('sub1','a').preservation, tree.loss_usage('L')), (F(1), F(0)))
        self.assertEqual(det['examined'], ['ord_sib'])
        self.assertEqual(det['configurations'], 2)
        self.assertFalse(tree.problems(tree.checkpoint()))

    def test_overlapping_cost_is_checked_before_group_debit(self):
        # Child and parent both cover A. The child's 1/4 charge makes
        # the parent's net debit 1/4 but its own cost is the full 1/2.
        solver, result = nested(F(3,4), (F(1,2),1))
        self.assertEqual(set(solver.admissible), {'parent','child'})
        self.assertEqual(result.applied, {'child':'c'})
        self.assertEqual(result.uses['child'].counted, F(1,4))
        self.assertEqual(solver.replay({'parent'}).applied, {'parent':'p'})
        self.assertEqual(solver.replay({'child','parent'}).paid, result.paid)

    def test_two_physical_holds_add_within_one_order(self):
        a,b = ('A','a'), ('B','b')
        paths = {'root':('root',), 'A':('A','root'), 'B':('B','root')}
        auto = {a:F(1),b:F(1)}
        solver = Orders(paths, {'root':[a,b]}, auto, (), auto,
                        lambda asks,spent,kept:dict(asks), {}, {'p':F(2)},lambda *_:F(1))
        order = SimpleNamespace(order_id='p',exception=True,loss_id='L')
        amounts = {a:F(3,4),b:F(1,2)}
        result = solver.settle({'root':Standing(order,amounts,amounts)}, {})
        u = result.uses['root']
        self.assertEqual((u.kept_back,u.cost,u.counted), (F(3,4),)*3)
        self.assertEqual(dict(u.affected), {a:F(1,4),b:F(1,2)})
