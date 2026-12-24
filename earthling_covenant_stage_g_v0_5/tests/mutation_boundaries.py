"""Run from the package root with PYTHONPATH=. python3 -B /path/to/test_mutation_boundaries.py"""
from fractions import Fraction as F
import unittest

from stage_b.models import NeedClass
from stage_f.coupling import ContinuityException
from stage_f.supply import plan_supply, refill_amount
from stage_f.recognition import SharedClaim, surplus_bounds
from tests.stage_f_fixtures import (
    APPEAL_VOTES, PANEL, VOTES, with_shock, Holon, HolonTree, NodeRoundInput, REVIEWERS, REVIEW_VOTES, commons,
    backed, evidence, family, got, person,
)

W = NeedClass.DISCRETIONARY


def request(node, duty, amount):
    e = node.lower()
    claim = SharedClaim(node + "-doc", e, e, W, duty, F(amount))
    return NodeRoundInput((person(e, 0, 0, amount),), claims=(claim,))


def recognize_a(tree, requested):
    authority = tree.topology.nodes["root"].authority
    authority.review(("A", "a"), W, "shared", F(requested), evidence(1),
                     REVIEWERS, REVIEW_VOTES, 0, valid_through=9)
    return authority


class MutationBoundaries(unittest.TestCase):
    def test_01_partial_plan_stops_at_floor(self):
        c = commons(21)
        plan = plan_supply(c.opening, c.policy, F(4))
        self.assertEqual(plan.preservation_capacity, 1)

    def test_02_no_refill_after_shortage(self):
        c = commons(21, cap=16)
        plan = plan_supply(c.opening, c.policy, F(4))
        self.assertEqual(refill_amount(c.opening, c.policy, plan, F(1)), 0)

    def test_03_no_lower_class_when_whole_claim_does_not_fit(self):
        tree, x = family(commons(100), {"A": (person("a", 10, 0, 0, True),),
                                        "B": (person("b", 0, 3, 0),)}, {"A": commons(100, flow=F(12))})
        self.assertEqual(got(tree.run_round(1, x), "A", "B"), (0, 0))

    def test_04_smallest_viable_whole_first(self):
        tree, x = family(commons(22), {"A": (person("a", 1, 0, 0, True),),
                                       "B": (person("b", 2, 0, 0, True),)})
        self.assertEqual(got(tree.run_round(1, x), "A", "B"), (1, 0))

    def test_24_infeasible_order_explicitly_set_aside(self):
        people = {n: (person(n.lower(), 2, 0, 0),) for n in "AB"}
        tree, x = family(commons(21), people, {"A": commons(20)})
        first = tree.run_round(1, with_shock(with_shock(x, "root", F(-11, 4)), "A", F(-15, 4)))
        case = first.nodes["root"].open_cases[0].case_id
        tree.issue_panel_order("order", case, {("A", "a"): F(1), ("B", "b"): F(0)},
                               "requested transfer", VOTES, PANEL, 2, 2)
        rep = tree.run_round(2, x)
        self.assertEqual(got(rep, "A", "B"), (0, 1))
        self.assertIsNotNone(rep.nodes["root"].panel_order_set_aside)

    def test_42_order_and_loss_totals_agree(self):
        people = {n: (person(n.lower(), 2, 0, 0),) for n in "AB"}
        tree, x = family(commons(21), people)
        first = tree.run_round(1, with_shock(x, "root", F(-11, 4)))
        case = first.nodes["root"].open_cases[0].case_id
        ex = ContinuityException(loss_prevented=F(6, 5), finding="Prevent loss of 1.2",
                                 evidence_digest="winter", attested_by="lab", independent=True,
                                 necessary=True, review_votes=APPEAL_VOTES, review_panel=PANEL)
        tree.issue_panel_order("order", case, {("A", "a"): F(3, 5)}, "protect winter supply",
                               VOTES, PANEL, 2, 4, backed(tree, ex, "root"))
        total = F(0)
        for r in (2, 3):
            rep = tree.run_round(r, with_shock(x, "root", F(-129, 40)))
            total += rep.nodes["root"].kept_back
            order_counters = dict(tree.state.nodes["root"].withheld_under)
            loss_counters = dict(tree.state.nodes["root"].withheld_for_loss)
            self.assertEqual(loss_counters["winter"], total)
            self.assertEqual(order_counters["order"], total)
        self.assertEqual(total, F(4, 5))

    def test_47_partial_path_cannot_reenter_queue_for_another_owner(self):
        # The root recognizes A. The intermediate authority has no decision.
        # B cannot enter the pending queue for the same obligation on that path.
        mid = Holon("mid", (Holon("B"),), commons(100))
        tree = HolonTree(Holon("root", (Holon("A"), mid, Holon("C")), commons(62)))
        recognize_a(tree, 1)
        x = {"A": request("A", "shared", 1), "B": request("B", "shared", 2),
             "C": request("C", "other", 2)}
        self.assertEqual(got(tree.run_round(1, x), "A", "B", "C"), (1, 0, 1))

    def test_48_bounds_report_no_pending_excess(self):
        # Helper contract only. The allocator ignores the second number in this tuple.
        tree = HolonTree(Holon("root", (Holon("A"), Holon("C")), commons(62)))
        root = recognize_a(tree, 3)
        self.assertEqual(surplus_bounds([root], "A", request("A", "shared", 3).claims, 1),
                         {"a": (1, 0)})

    def test_48_awards_do_not_requeue_excess(self):
        tree = HolonTree(Holon("root", (Holon("A"), Holon("C")), commons(62)))
        recognize_a(tree, 3)
        x = {"A": request("A", "shared", 3), "C": request("C", "other", 2)}
        self.assertEqual(got(tree.run_round(1, x), "A", "C"), (1, 1))

    def test_49_equal_pending_shares(self):
        tree = HolonTree(Holon("root", (Holon("A"), Holon("B")), commons(62)))
        x = {"A": request("A", "first", 2), "B": request("B", "second", 200)}
        self.assertEqual(got(tree.run_round(1, x), "A", "B"), (1, 1))


if __name__ == "__main__":
    unittest.main(verbosity=2)
