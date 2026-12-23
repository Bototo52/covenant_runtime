"""Checks for Gate v1.3 Amendment 4 that the bundled v0.18 supplements do not reach. Used by test_stage_f_interactions.

- Rule B, checked on the function itself: it refills nothing while preservation is short or unpaid, and is never
  negative. The settlement check refuses an overdraft before Rule B runs, which hides the function from the
  end-to-end cases that used to reach it.
- The preservation check refuses an overdraft itself, naming the tier, before Rule B runs. The later checks would
  also refuse it, so the guard tests alone cannot tell which layer did.
- Each authorized source is checked again at settlement: a negative refill, a reserve draw beyond its
  authorization and a live harvest beyond its authorization are each injected into one physical step. Every one
  must be refused with nothing written, and the round must settle normally once the injection is removed.
- Within a branch that competes for free supply, only the orders that would draw more by themselves are referred.
- A randomized search for sibling orders competing for free supply, against a rule written without the engine's code.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import replace
from fractions import Fraction as F
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import stage_f.coupling as coupling
from stage_f.coupling import InvariantError, preservation_fill
from stage_f.orders import Orders, Standing
from stage_f.supply import Source, SupplyPlan, refill_amount
from tests.random_orders import compete
from tests.stage_f_fixtures import Holon, HolonTree, NodeRoundInput, commons, family, person, recognize

ZERO = F(0)


class RuleBRefill(unittest.TestCase):
    def test_no_refill_unless_the_ordinary_allowance_met_all_preservation(self):
        c = commons(80, reserve=0, cap=5)
        short = SupplyPlan(F(10), F(15, 2), ZERO, ZERO, Source.SHORT)
        self.assertEqual(refill_amount(c.opening, c.policy, short, F(5)), 0)       # short: nothing to refill from
        ordinary = SupplyPlan(F(5), F(15, 2), ZERO, ZERO, Source.ORDINARY)
        self.assertEqual(refill_amount(c.opening, c.policy, ordinary, F(4)), 0)    # some preservation unpaid

    def test_refill_is_never_negative(self):
        c = commons(80, reserve=0, cap=5)
        plan = SupplyPlan(F(5), F(15, 2), ZERO, ZERO, Source.ORDINARY)
        self.assertEqual(refill_amount(c.opening, c.policy, plan, F(5)), 1)        # ordinary refill still works
        self.assertEqual(refill_amount(c.opening, c.policy, plan, F(15, 2)), 0)
        self.assertEqual(refill_amount(c.opening, c.policy, plan, F(8)), 0)        # an overdraft refills nothing


class PreservationRefusal(unittest.TestCase):
    """A and B are each paid 1/4 more than the plan allows, 8 against 15/2, at the root or at an intermediate tier."""

    def refuse(self, tier):
        people = {n: (person(n, 4, 0, 0),) for n in "AB"}
        if tier == "root":
            tree, data = family(commons(), people)
        else:
            mid = Holon("mid", tuple(Holon(n, commons=commons()) for n in "AB"), commons())
            tree = HolonTree(Holon("root", (mid,), commons(flow=15)))
            data = {n: NodeRoundInput(p) for n, p in people.items()}
            recognize(tree, data)
        tree.run_round(1, data)
        before, real = tree.checkpoint(), tree._pay_preservation

        def overdraw(*args, **kwargs):
            division = real(*args, **kwargs)
            return replace(division, paid={k: v + F(1, 4) for k, v in division.paid.items()})

        with patch.object(tree, "_pay_preservation", side_effect=overdraw):
            with self.assertRaises(InvariantError) as caught:
                tree.run_round(2, data)
        self.assertEqual(str(caught.exception), f"{tier}: preservation 8 exceeds the 15/2 its plan authorized")
        self.assertEqual(tree.checkpoint(), before)

    def test_root(self):
        self.refuse("root")

    def test_intermediate_tier(self):
        self.refuse("mid")


class SettlementChecks(unittest.TestCase):
    """The root may supply 15/2 of ordinary harvest and draw 1/2 from its reserve. A and B need 4 each."""

    def setUp(self):
        self.tree, self.x = family(commons(80, reserve=2, cap=5), {n: (person(n.lower(), 4, 0, 0),) for n in "AB"})
        self.tree.run_round(1, self.x)

    def refused(self, target, replacement, message):
        t = self.tree
        before, state = t.checkpoint(), t.state
        with patch(target, replacement):
            with self.assertRaises(InvariantError) as caught:
                t.run_round(2, self.x)
        self.assertIn(message, str(caught.exception))
        self.assertEqual(t.checkpoint(), before)
        self.assertEqual(t.state, state)
        self.assertFalse(t.problems(before))
        clean = t.run_round(2, self.x)
        root = clean.nodes["root"].flow
        self.assertEqual((root.preservation_paid, root.step.reserve_draw, root.step.extraction),
                         (F(8), F(1, 2), F(15, 2)))
        self.assertEqual((root.plan.ordinary, root.plan.reserve_draw, root.plan.exception), (F(15, 2), F(1, 2), ZERO))

    def test_negative_refill_refused(self):
        self.refused("stage_f.coupling.refill_amount", lambda *_args, **_kw: F(-1, 2), "Rule B refill")

    def test_reserve_draw_beyond_authorization_refused(self):
        real = coupling.settle

        def draws_more(eco, plan, *rest):
            if plan.reserve_draw > 0:                          # the step believes it may draw a further 1/2
                plan = replace(plan, ordinary=plan.ordinary - F(1, 2), reserve_draw=plan.reserve_draw + F(1, 2))
            return real(eco, plan, *rest)

        self.refused("stage_f.coupling.settle", draws_more, "reserve draw")

    def test_live_harvest_beyond_authorization_refused(self):
        real = coupling.settle

        def harvests_more(eco, plan, paid, other, deposit, refill, shock, extra=ZERO, *rest):
            if plan.reserve_draw > 0:                          # one more unit taken from the live stock
                extra += 1
            return real(eco, plan, paid, other, deposit, refill, shock, extra, *rest)

        self.refused("stage_f.coupling.settle", harvests_more, "live harvest")


class BranchAttribution(unittest.TestCase):
    """Branches P (with an inner order at P2) and Q compete for the root's free 3/10.

    P's order moves P1's preservation to its large claim; the inner order at P2 asks only what P2 already gets.
    Q's order does the same as P's in Q. Together P and Q want 2/5 more. P's and Q's orders are referred; the
    order at P2, which draws nothing extra, stays applied.
    """

    def test_only_the_orders_drawing_more_are_referred(self):
        ancestors = {"root": ("root",), "P": ("P", "root"), "P1": ("P1", "P", "root"), "P2": ("P2", "P", "root"),
                     "Q": ("Q", "root"), "C": ("C", "root")}
        need = {("P1", "p1s"): F(3, 10), ("P1", "p1l"): F(1, 2), ("P2", "p2"): F(1, 5),
                ("Q", "qs"): F(3, 10), ("Q", "ql"): F(1, 2), ("C", "c"): F(1, 2)}
        whole = set(need)
        inside = {n: [k for k in need if n in ancestors[k[0]]] for n in ancestors}
        rooms = {"P1": F(3, 5), "P2": F(1), "P": F(2), "Q": F(3, 5), "C": F(1), "root": F(11, 10)}
        groups = [(inside[n], rooms[n]) for n in ("P1", "P2", "P", "Q", "C", "root")]
        auto = preservation_fill(need, whole, groups)
        self.assertEqual(sum(auto.values()), F(4, 5))          # 3/10 of the root's 11/10 left free

        def divide(asks, spent, kept):
            rest = [([k for k in keys if k in asks], max(ZERO, room - sum((spent.get(k, ZERO) for k in keys), ZERO)))
                    for keys, room in groups if any(k in asks for k in keys)]
            return preservation_fill(asks, whole, rest)

        def standing(n, allocations):
            asks = {k: min(need[k], allocations.get(k, ZERO)) for k in inside[n]}
            order = SimpleNamespace(order_id=f"o{n}", exception=None, loss_id=None)
            return Standing(order, asks, divide(asks, {k: v for k, v in auto.items() if k not in asks}, {}))

        orders = {"P2": standing("P2", {("P2", "p2"): F(1, 5)}),
                  "P": standing("P", {("P1", "p1l"): F(1, 2), ("P2", "p2"): F(1, 5)}),
                  "Q": standing("Q", {("Q", "ql"): F(1, 2)})}
        shared = [(n, inside[n], rooms[n]) for n in ("P1", "P2", "P", "Q", "C", "root")]
        result = Orders(ancestors, inside, need, (), auto, divide, {}, {}, lambda *_: ZERO,
                        shared=shared).settle(orders, {})
        self.assertEqual(result.applied, {"P2": "oP2"})
        self.assertEqual(sorted(result.aside), ["P", "Q"])
        self.assertTrue(all("want 2/5 more of root's supply, and only 3/10 is free" in why
                            for why in result.aside.values()))
        self.assertEqual(result.paid, auto)


class CompetitionSearch(unittest.TestCase):
    def test_sibling_competition_follows_the_written_rule(self):
        seen = Counter()
        for seed in range(150):
            broken, exercised = compete(seed)
            self.assertEqual(broken, [], f"seed {seed}")
            seen += exercised
        for what in ("competition: referred", "competition: all fit"):
            self.assertGreater(seen[what], 0, what)


if __name__ == "__main__":
    unittest.main(verbosity=2)
