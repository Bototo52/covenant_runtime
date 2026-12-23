"""Six v0.24 peer cases with imports bound to the local candidate."""
from fractions import Fraction as F
from types import SimpleNamespace
import unittest

from stage_f.orders import Orders, Standing
from stage_f.coupling import preservation_fill


def settle(paths, inside, auto, limits, proposals, unconfirmed=(), need=None, minima=None):
    supply = sum(auto.values())

    def divide(asks, spent, kept):
        room = supply - sum(spent.values()) - sum(kept.values())
        return preservation_fill(asks, (), [(list(asks), room)], minima or {})

    solver = Orders(paths, inside, need or dict.fromkeys(auto, F(2)), unconfirmed,
                    auto, divide, {}, limits, lambda *_: F(2))
    orders = {
        key: Standing(SimpleNamespace(order_id=key, exception=True, loss_id="L"), asks, asks)
        for key, asks in proposals.items()
    }
    return solver, solver.settle(orders, {})


class PeerCases(unittest.TestCase):
    def partial(self, amount, sibling=False):
        branch = "sib" if sibling else "root"
        a, b, c, d = ("sub1", "a"), ("sub1", "b"), ("mid", "c"), (branch, "d")
        paths = {"sub1": ("sub1", "child", "mid", "root"), "child": ("child", "mid", "root"),
                 "mid": ("mid", "root"), "root": ("root",)}
        inside = {"child": [a, b], "mid": [a, b, c], "root": [a, b, c, d]}
        if sibling:
            paths["sib"] = ("sib", "root")
            inside["sib"] = [d]
        mid = {a: F(1, 2), b: F(5, 4), c: F(1)}
        solver, result = settle(
            paths, inside, dict.fromkeys([a, b, c, d], F(1)),
            {"child": F(1, 2), "mid": F(1), branch: F(1 if sibling else 2)},
            {"child": {a: F(1, 2), b: F(1)}, "mid": mid,
             branch: ({} if sibling else mid) | {d: F(1) - amount}})
        self.assertEqual(solver.protections["L", a], F(1, 2))
        self.assertEqual(solver.replay(set(solver.admissible)).paid, result.paid)
        return solver, result

    def test_G1_overlap_charged_once(self):
        s, r = self.partial(F(1, 8))
        self.assertEqual(set(s.admissible), {"mid", "root"})
        self.assertEqual(set(r.applied), {"mid", "root"})
        self.assertEqual(r.uses["mid"].counted, F(1, 4))
        self.assertEqual(r.uses["root"].cost, F(3, 8))
        self.assertEqual(r.uses["root"].counted, F(1, 8))
        self.assertEqual(sum(u.counted for u in r.uses.values()), F(3, 8))
        self.assertEqual([(t.donor, t.recipient, t.amount) for t in r.transfers],
                         [(("sub1", "a"), ("sub1", "b"), F(1, 4))])

    def test_G2_outer_order_reaches_protected_limit(self):
        s, r = self.partial(F(1, 4))
        self.assertEqual(set(s.admissible), {"mid"})
        self.assertEqual(set(r.applied), {"mid"})

    def test_G3_siblings_referred_together(self):
        s, r = self.partial(F(1, 4), sibling=True)
        self.assertEqual(set(s.admissible), {"mid", "sib"})
        self.assertFalse(r.applied)
        self.assertEqual(set(r.aside), {"child", "mid", "sib"})
        for name in ("mid", "sib"):
            self.assertEqual(set(s.replay({name}).applied), {name})

    def test_H_joint_limit_and_all_pairs(self):
        a, c, d = ("leaf_a", "a"), ("parent", "c"), ("sib", "d")
        paths = {"leaf_a": ("leaf_a", "child", "parent", "root"),
                 "child": ("child", "parent", "root"), "parent": ("parent", "root"),
                 "sib": ("sib", "root"), "root": ("root",)}
        inside = {"child": [a], "parent": [a, c], "sib": [d], "root": [a, c, d]}
        auto = dict.fromkeys([a, c, d], F(1))
        names = {"child", "parent", "sib"}
        s, r = settle(paths, inside, auto, dict.fromkeys(names, F(1, 2)),
                      {"child": {a: F(3, 4)}, "parent": {a: F(3, 4), c: F(7, 8)},
                       "sib": {d: F(7, 8)}}, need=auto)
        self.assertEqual(set(s.admissible), names)
        self.assertFalse(r.applied)
        self.assertEqual(set(r.aside), names)
        for pair in ({"child", "parent"}, {"child", "sib"}):
            self.assertEqual(set(s.replay(pair).applied), pair)
        self.assertFalse(s.replay({"parent", "sib"}).applied)

    def two_tiers(self, displaced):
        a, b, c = ("sub1", "a"), ("sub1", "b"), ("parent", "c")
        paths = {"sub1": ("sub1", "child", "parent"), "child": ("child", "parent"),
                 "parent": ("parent",)}
        inside = {"child": [a, b], "parent": [a, b, c]}
        limits = {"child": F(1, 2), "parent": F(2)}
        if displaced:
            return settle(paths, inside, {a: F(1), b: F(0), c: F(1)}, limits,
                          {"child": {a: F(1, 2), b: F(0)},
                           "parent": {a: F(1, 2), b: F(1, 2), c: F(1)}},
                          {b}, dict.fromkeys([a, b, c], F(1)), {b: F(1)})
        return settle(paths, inside, dict.fromkeys([a, b, c], F(1)), limits,
                      {"child": {a: F(3, 4), b: F(1)},
                       "parent": {a: F(1, 2), b: F(1), c: F(1)}})

    def test_K2_inner_limit_governs_outer_full_cost(self):
        s, r = self.two_tiers(False)
        self.assertEqual(set(s.admissible), {"child", "parent"})
        self.assertEqual(r.applied, {"child": "child"})
        self.assertEqual(s.replay({"parent"}).applied, {"parent": "parent"})
        self.assertEqual(s.replay({"child", "parent"}).paid, r.paid)

    def test_L_verified_displacement_with_zero_idle_supply(self):
        s, r = self.two_tiers(True)
        self.assertEqual(s.protections, {("L", ("sub1", "a")): F(1, 2)})
        self.assertFalse(s.admissible)
        self.assertFalse(r.applied)
        self.assertEqual(r.paid, {("sub1", "a"): F(1), ("sub1", "b"): F(0), ("parent", "c"): F(1)})


