"""Regression tests for the Stage F v0.24.1 ruling (19 December 2026).

    An order whose own proposal holds back no supply for that loss is not referred with an over-ceiling group.
    The remaining orders are settled again.

Adopted definition (solo-zero exemption with non-empty fallback):
  An order holds back no supply for a loss when, settled alone, it carries no debit on that loss
  (no physical withholding and no displacement of a verified claim). In _over_budget, solo-zero
  orders are excluded from the referred set whenever at least one non-exempt order is present on
  the loss; if every order in the group has zero solo debit, the non-empty fallback refers the
  group rather than bypassing the ceiling.

Run from an extracted Stage F root:  PYTHONPATH=. python3 -B -m unittest -v test_v0241_ruling
On v0.24 the three tests in ZeroDebitSpared fail on over-ceiling referral and the four tests in
StillReferredTogether pass. On v0.24.1 all seven tests pass.
"""
from fractions import Fraction as F
from types import SimpleNamespace
import unittest

from stage_f.coupling import preservation_fill
from stage_f.orders import Orders, Standing


def settle(anc, auto, proposals, ceilings, unconfirmed=(), used=F(0)):
    """Settle exception orders that all cite loss L. Returns (solver, division)."""
    inside = {h: [k for k in auto if h in anc[k[0]]] for h in anc}
    supply = sum(auto.values())

    def divide(asks, spent, kept):
        return preservation_fill(asks, (), [(list(asks), supply - sum(spent.values()) - sum(kept.values()))], {})

    solver = Orders(anc, inside, dict.fromkeys(auto, F(2)), set(unconfirmed), auto, divide, {"L": used},
                    ceilings, lambda *_: F(2))
    division = solver.settle({h: Standing(SimpleNamespace(order_id=h, exception=True, loss_id="L"), a, a)
                              for h, a in proposals.items()}, {})
    return solver, division


def paid(division):
    return {k[1]: v for k, v in division.paid.items()}


# Random case 221 of solver_properties.py (seed 2412): two holds reach the ceiling, a pure transfer sits above one.
E = {n: (h, n) for n, h in [("e0", "h0"), ("e1", "h1"), ("e2", "h1"), ("e3", "h2"), ("e4", "h2"), ("e5", "h2/h3")]}
ANC_221 = {"root": ("root",), "h0": ("h0", "root"), "h1": ("h1", "root"), "h2": ("h2", "root"),
           "h2/h3": ("h2/h3", "h2", "root")}
AUTO_221 = {E["e0"]: F(3, 2), E["e1"]: F(1), E["e2"]: F(1, 4), E["e3"]: F(3, 4), E["e4"]: F(1, 2), E["e5"]: F(1)}

# Random case 1502 of solver_properties.py (seed 2412): pure transfer above a hold gets nonzero joint counted debit
# via proportional matching, yet carries zero solo debit.
E1502 = {
    "e0": ("root", "e0"),
    "e1": ("root/h0", "e1"),
    "e2": ("root/h0", "e2"),
    "e3": ("root/h0/h1", "e3"),
    "e4": ("root/h0/h2", "e4"),
    "e5": ("root/h3", "e5"),
}
ANC_1502 = {
    "root": ("root",),
    "root/h0": ("root/h0", "root"),
    "root/h0/h1": ("root/h0/h1", "root/h0", "root"),
    "root/h0/h2": ("root/h0/h2", "root/h0", "root"),
    "root/h3": ("root/h3", "root"),
}
AUTO_1502 = {
    E1502["e0"]: F(1, 4),
    E1502["e1"]: F(1),
    E1502["e2"]: F(5, 4),
    E1502["e3"]: F(3, 4),
    E1502["e4"]: F(1),
    E1502["e5"]: F(1, 2),
}

# Probe K as first intended, with parent and sib as true sibling branches under root (so they do not cancel in _together).
A, B, C, D = ("sub1", "a"), ("sub1", "b"), ("parent", "c"), ("sib", "d")
ANC_K = {
    "root": ("root",),
    "parent": ("parent", "root"),
    "child": ("child", "parent", "root"),
    "sub1": ("sub1", "child", "parent", "root"),
    "sib": ("sib", "root"),
}
AUTO_K = {A: F(1), B: F(1), C: F(1), D: F(1)}
CHILD = {A: F(1, 2), B: F(1)}                # holds A by 1/2, caps B at 1
PARENT = {A: F(1, 2), B: F(3, 2), C: F(1)}   # moves 1/2 from A to B inside parent, holds nothing alone
SIB = {D: F(1, 2)}                           # sibling branch holds D by 1/2


class ZeroDebitSpared(unittest.TestCase):
    """Fail on v0.24 (over-ceiling referral), pass on v0.24.1."""

    def test_case_221_pure_transfer_above_a_referred_hold(self):
        proposals = {"h0": {E["e0"]: F(3, 4)}, "h1": {E["e1"]: F(3, 4), E["e2"]: F(1, 2)},
                     "h2": {E["e3"]: F(1), E["e4"]: F(1, 2), E["e5"]: F(3, 4)}, "h2/h3": {E["e5"]: F(1, 4)}}
        s, r = settle(ANC_221, AUTO_221, proposals, dict.fromkeys(proposals, F(3, 2)))
        self.assertEqual(set(s.admissible), set(proposals))
        self.assertEqual(set(r.applied), {"h1", "h2"})
        self.assertEqual(set(r.aside), {"h0", "h2/h3"})
        self.assertEqual(paid(r), {"e0": F(3, 2), "e1": F(3, 4), "e2": F(1, 2), "e3": F(1), "e4": F(1, 2),
                                   "e5": F(3, 4)})
        self.assertEqual(s.replay({"h1", "h2"}).paid, r.paid)

    def test_case_1502_proportional_split_solo_zero_spared(self):
        # root/h0 moves 1/4 from e2 and 1/4 from e4 to e1 and e3 (zero solo debit).
        # Together with root/h0/h2 (holds e4 by 1/2) and root/h3 (holds e5 by 1/2) against ceiling 3/4,
        # proportional matching assigns root/h0 a joint counted debit of 1/6. Under the solo-zero ruling,
        # root/h0 is spared while root/h0/h2 and root/h3 are referred, and root/h0 re-settles with zero debit.
        proposals = {
            "root/h0": {E1502["e1"]: F(5, 4), E1502["e2"]: F(1), E1502["e3"]: F(1), E1502["e4"]: F(3, 4)},
            "root/h0/h2": {E1502["e4"]: F(1, 2)},
            "root/h3": {E1502["e5"]: F(0)},
        }
        s, r = settle(ANC_1502, AUTO_1502, proposals, dict.fromkeys(proposals, F(3, 4)))
        self.assertEqual(set(s.admissible), set(proposals))
        self.assertEqual(set(r.applied), {"root/h0"})
        self.assertEqual(set(r.aside), {"root/h0/h2", "root/h3"})
        self.assertFalse(r.uses)
        self.assertEqual(paid(r), {"e0": F(1, 4), "e1": F(5, 4), "e2": F(1), "e3": F(1), "e4": F(3, 4), "e5": F(1, 2)})
        self.assertEqual(s.replay({"root/h0"}).paid, r.paid)

    def test_recipient_cap_parent_spared_when_the_group_is_over(self):
        # Child 1/2 + sibling 1/2 reach the ceiling of 1. The parent only moves supply: spared, settled again.
        proposals = {"child": CHILD, "parent": PARENT, "sib": SIB}
        s, r = settle(ANC_K, AUTO_K, proposals, dict.fromkeys(proposals, F(1)))
        self.assertEqual(set(s.admissible), {"child", "parent", "sib"})
        self.assertEqual(set(r.applied), {"parent"})
        self.assertEqual(set(r.aside), {"child", "sib"})
        self.assertTrue(all("ceiling" in why for why in r.aside.values()), r.aside)
        self.assertEqual(paid(r), {"a": F(1, 2), "b": F(3, 2), "c": F(1), "d": F(1)})
        self.assertFalse(r.uses)                                    # the parent alone adds no debit


class StillReferredTogether(unittest.TestCase):
    """Pass on v0.24 and must still pass on v0.24.1."""

    def test_spared_order_is_settled_again_not_frozen(self):
        # Whatever survives, the outcome is exactly what the surviving orders do with only themselves in force.
        proposals = {"child": CHILD, "parent": PARENT, "sib": SIB}
        s, r = settle(ANC_K, AUTO_K, proposals, dict.fromkeys(proposals, F(1)))
        self.assertEqual(s.replay(set(r.applied)).paid, r.paid)
        self.assertEqual(set(s.replay(set(r.applied)).applied), set(r.applied))

    def test_duplicate_hold_at_two_tiers_is_referred_with_the_group(self):
        # The upper order asks for the same 3/4 hold on e5 as the lower one. Settled alone it holds supply back,
        # so it is not spared, although its counted debit in the joint settlement is zero.
        anc = {"root": ("root",), "h0": ("h0", "root"), "h2": ("h2", "root"), "h2/h3": ("h2/h3", "h2", "root")}
        e0, e3, e5 = ("h0", "e0"), ("h2", "e3"), ("h2/h3", "e5")
        auto = {e0: F(3, 2), e3: F(3, 4), e5: F(1)}
        proposals = {"h0": {e0: F(3, 4)}, "h2": {e3: F(3, 4), e5: F(1, 4)}, "h2/h3": {e5: F(1, 4)}}
        s, r = settle(anc, auto, proposals, dict.fromkeys(proposals, F(3, 2)))
        self.assertEqual(set(s.admissible), set(proposals))
        self.assertFalse(r.applied)
        self.assertEqual(set(r.aside), set(proposals))
        self.assertEqual(r.paid, auto)

    def test_displacement_is_not_holding_back_nothing(self):
        # The parent moves 1/2 from verified A to unconfirmed B: no supply withheld, but a verified claim is
        # displaced, so it carries a debit alone and is referred with the sibling's hold.
        anc = {"parent": ("parent",), "sub1": ("sub1", "parent"), "sib": ("sib", "parent")}
        auto = {A: F(1), B: F(1, 2), D: F(1)}
        proposals = {"parent": {A: F(1, 2), B: F(1), D: F(1)}, "sib": {D: F(1, 2)}}
        s, r = settle(anc, auto, proposals, dict.fromkeys(proposals, F(1)), unconfirmed={B})
        alone = s.replay({"parent"})
        self.assertTrue(alone.uses and alone.uses["parent"].cost > 0, "parent must carry a debit alone")
        self.assertFalse(r.applied)
        self.assertEqual(set(r.aside), {"parent", "sib"})

    def test_recipient_cap_without_a_group_breach(self):
        # Probe K as first intended: both apply; the converted hold is the child's own and is charged to it.
        anc = {"parent": ("parent",), "child": ("child", "parent"), "sub1": ("sub1", "child", "parent")}
        auto = {A: F(1), B: F(1), C: F(1)}
        s, r = settle(anc, auto, {"child": CHILD, "parent": PARENT}, {"child": F(1), "parent": F(2)})
        self.assertEqual(set(r.applied), {"child", "parent"})
        self.assertEqual(paid(r), {"a": F(1, 2), "b": F(1), "c": F(1)})
        self.assertEqual((r.uses["child"].counted, r.uses["parent"].counted), (F(1, 2), F(0)))
        self.assertFalse(r.transfers)


if __name__ == "__main__":
    unittest.main(verbosity=2)
