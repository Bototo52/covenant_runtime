"""Independent regression targets for Stage F v0.6. No fault switches or mocks.
Run from the extracted package with PYTHONPATH=. python3 -B /path/to/test_v06_interactions.py
"""
from dataclasses import replace
from fractions import Fraction as F
import unittest

from stage_b.models import NeedClass
from stage_b.verification import PanelVote, VerifierProfile
from stage_f.coupling import ContinuityException
from stage_f.holon import CaseKind
from tests.stage_f_fixtures import (
    APPEAL_VOTES, FRESH_VOTES, PANEL, REVIEWERS, REVIEW_VOTES, VOTES, Holon, HolonTree, NodeRoundInput,
    backed, commons, default_claims, evidence, family, got, person, recognize, with_shock,
)


def exception(digest="winter", loss=F(6, 5)):
    return ContinuityException(
        loss_prevented=loss, finding="Prevent loss of continuity within this holon",
        evidence_digest=digest, attested_by="lab", independent=True, necessary=True,
        review_votes=APPEAL_VOTES, review_panel=PANEL,
    )


def order(tree, first, node, allocation, exc=None, end=2):
    case = first.nodes[node].open_cases[0].case_id
    tree.issue_panel_order("order-" + node, case, {(k, k.lower()): F(v) for k, v in allocation.items()},
                           "continuity in " + node, VOTES, PANEL, 2, end, exc and backed(tree, exc, node))


def scoped_priority(child_exception):
    # A previously qualified for two, now reports that four are required.
    # B has a viable whole need of two. C is limited to one on its own branch.
    people = {"A": (person("a", 2, 0, 0, True),), "B": (person("b", 2, 0, 0, True),),
              "C": (person("c", 2, 0, 0),)}
    tree, x = family(commons(F(77, 3)), people, {"C": commons(21)})
    x["A"] = NodeRoundInput((person("a", 4, 0, 0, True),))
    first = tree.run_round(1, with_shock(with_shock(x, "root", F(-5, 4)), "C", F(-11, 4)))
    assert got(first, *"ABC") == (0, 2, 1)
    order(tree, first, "root", {"A": 2, "C": 1})
    # C's order makes no change to C's delivery. It cannot authorize a change to B.
    order(tree, first, "C", {"C": 1}, exception() if child_exception else None)
    r = tree.run_round(2, x)
    assert tree.run_round(2, x) is r
    assert not tree.problems(tree.checkpoint())
    return got(r, *"ABC"), r.nodes["C"].kept_back, r.award("B", "b").continuity.value


def overlapping_orders(orders):
    # Both levels govern exactly the same missed 2/5 of A and B's deliveries.
    # C's indivisible 2 cannot fit into the one unit available at the root.
    mid = Holon("mid", (Holon("A"), Holon("B")), commons(21))
    tree = HolonTree(Holon("root", (mid, Holon("C")), commons(21)))
    x = {n: NodeRoundInput((person(n.lower(), 2, 0, 0, n == "C"),)) for n in "ABC"}
    recognize(tree, x)

    def shocks(q):
        return with_shock(with_shock(x, "root", q), "mid", q)

    first = tree.run_round(1, shocks(F(-11, 4)))
    assert got(first, *"ABC") == (F(1, 2), F(1, 2), 0)
    for n in orders:
        order(tree, first, n, {"A": F(3, 5)}, exception(), end=4)
    deliveries, budgets = [], []
    for rnd in (2, 3):
        inp = shocks(F(-129, 40))
        r = tree.run_round(rnd, inp)
        assert tree.run_round(rnd, inp) is r
        assert not tree.problems(tree.checkpoint())
        assert all(r.nodes[n].flow.step.opening_stock == 21 for n in ("mid", "root"))
        deliveries.append(sum(got(r, *"ABC")))
        budgets.append(tuple(dict(tree.state.nodes[n].withheld_for_loss).get("winter", F(0))
                             for n in ("mid", "root")))
    return tuple(deliveries), tuple(budgets)


def routed(duplicate=True, room=F(1), size=F(2)):
    # A alone needs the middle branch. B can serve the second duty entirely
    # outside it. C is an optional second route for B's existing duty.
    mid = Holon("mid", (Holon("A"), Holon("C")), commons(60 + room))
    tree = HolonTree(Holon("root", (mid, Holon("B")), commons(62)))
    x = {}
    for n in ("ABC" if duplicate else "AB"):
        people = (person(n.lower(), 0, 0, 2 if n == "A" else size),)
        docs = tuple(replace(c, obligation_id="unique" if n == "A" else "shared")
                     for c in default_claims(n, people))
        x[n] = NodeRoundInput(people, claims=docs)
    r = tree.run_round(1, x)
    assert not tree.problems(tree.checkpoint())
    return got(r, *"ABC")


def increase(appeal):
    tree = HolonTree(Holon("root", (Holon("A"), Holon("B")), commons(62)))
    authority = tree.topology.nodes["root"].authority
    x = {n: NodeRoundInput((person(n.lower(), 0, 0, w),)) for n, w in (("A", 4), ("B", 2))}
    key = (("A", "a"), NeedClass.DISCRETIONARY, "A/a:request")
    authority.review(*key, F(2), evidence(2), REVIEWERS, REVIEW_VOTES, 0, valid_through=8)
    if appeal:
        decision = authority.appeal(*key, F(4), evidence(4, False), [VerifierProfile(i) for i in "ST"],
                                    [PanelVote(i, True) for i in "ST"], 1, valid_through=5)
        assert decision.status.value == "refused"
    r = tree.run_round(1, x)
    return authority.effective(*key[1:], 1).amount, got(r, "A", "B")


def renewed_hold(reissue):
    tree, x = family(commons(21), {n: (person(n.lower(), 2, 0, 0),) for n in "AB"})
    first = tree.run_round(1, with_shock(x, "root", F(-11, 4)))
    order(tree, first, "root", {"A": F(3, 5)}, exception(), end=2)
    x2 = with_shock(x, "root", F(-129, 40))
    rep = tree.run_round(2, x2)
    assert rep.nodes["root"].kept_back == F(2, 5)
    case, = [c for c, _ in tree.review_queue() if c.kind is CaseKind.WITHHELD]
    tree.complete_review(case.case_id, "reviewed round two", FRESH_VOTES, PANEL)
    assert not tree.review_queue()
    if reissue:
        tree.issue_panel_order("renewal", first.nodes["root"].open_cases[0].case_id,
                               {("A", "a"): F(3, 5)}, "renew for one more round",
                               VOTES, PANEL, 3, 3, backed(tree, exception(), "root"))
    r = tree.run_round(3, x2)
    assert tree.run_round(3, x2) is r
    return r.nodes["root"].kept_back, sum(c.kind is CaseKind.WITHHELD for c, _ in tree.review_queue())


class Interactions(unittest.TestCase):
    def test_01_plain_order_control(self):
        self.assertEqual(scoped_priority(False), ((0, 2, 1), 0, "met"))

    def test_02_unrelated_exception_cannot_reverse_priority(self):
        self.assertEqual(scoped_priority(True), ((0, 2, 1), 0, "met"))

    def test_03_single_order_controls(self):
        for node in ("root", "mid"):
            self.assertEqual(overlapping_orders([node])[0], (F(3, 5), F(3, 5)))

    def test_04_same_delivery_same_loss_count_once(self):
        self.assertEqual(overlapping_orders(["root", "mid"])[0], (F(3, 5), F(3, 5)))

    def test_05_no_duplicate_control(self):
        self.assertEqual(routed(False), (1, 1, 0))

    def test_06_two_equal_pending_obligations(self):
        a, b, c = routed()
        self.assertEqual((a, b+c), (1, 1))

    def test_07_no_stranded_surplus_with_alternative_route(self):
        self.assertEqual(sum(routed(size=1)), 2)

    def test_08_existing_approval_control(self):
        self.assertEqual(increase(False), (2, (2, 0)))

    def test_09_refusal_of_increment_respects_active_base(self):
        # Interpretation to confirm. A refused increase does not cancel a live approval.
        self.assertEqual(increase(True), (2, (2, 0)))


    def test_10_no_new_hold_no_review_control(self):
        self.assertEqual(renewed_hold(False), (0, 0))

    def test_11_new_use_after_review_requires_review(self):
        self.assertEqual(renewed_hold(True), (F(2, 5), 1))


if __name__ == "__main__":
    unittest.main(verbosity=2)
