"""Decisions that are lawful one at a time must also work together, stay in scope and leave a record.

Covers every confirmed finding of the independent review of v0.2, the two bugs its mutations slipped
past the older suites, and related failures found while fixing them. No fault switches are used.
"""
from __future__ import annotations

from dataclasses import replace
from fractions import Fraction as F
import random
import unittest

from tests.mutation_boundaries import MutationBoundaries as AdditionalBoundaries

from stage_b.models import AssignmentClaim, EntityRoundInput, NeedClass
from stage_b.verification import PanelVote, VerifierProfile
from stage_d.appeals import EvidenceBundle
from stage_d.sanctions import SanctionTier
from stage_f.coupling import Continuity, ContinuityException, HolonTree, equal_fill
from stage_f.holon import CaseKind, Holon, NodeRoundInput
from stage_f.recognition import RecognitionStatus, SharedAuthority, SharedClaim, Viability, default_claims
from tests.stage_f_fixtures import (
    PANEL, REVIEW_VOTES, REVIEWERS, VOTES, backed, commons, evidence, family, got, person, recognize, with_shock,
)

P, O = NeedClass.PRESERVATION, NeedClass.OPERATING
PAIR = {"A": (person("a", 2, 0, 0),), "B": (person("b", 2, 0, 0),)}
YES, NO = RecognitionStatus.RECOGNIZED, RecognitionStatus.REFUSED
OTHERS = (VerifierProfile("R3"), VerifierProfile("R4"))
OTHER_VOTES = (PanelVote("R3", True), PanelVote("R4", True))


def shortage(report, node):
    return next(c.case_id for c in report.nodes[node].open_cases if "shortage" in c.kind.value)


def order(tree, name, case_id, a, b, reason="continuity", votes=VOTES, panel=PANEL, last=9, first=None, **more):
    shares = {("A", "a"): F(a), ("B", "b"): F(b), **{(k, k.lower()): F(v) for k, v in more.items()}}
    return tree.issue_panel_order(name, case_id, shares, reason, votes, panel, first or tree.state.round_num + 1, last)


def short_at_two_levels(middle_order=None, root_order=None):
    """Root can supply 1 and the middle 59/19 for two needs of 2, again in round 2."""
    tree = HolonTree(Holon("root", (Holon("mid", (Holon("A"), Holon("B")), commons(25)),), commons(21)))
    x = {i: NodeRoundInput(e) for i, e in PAIR.items()}
    recognize(tree, x)
    first = tree.run_round(1, with_shock(with_shock(x, "root", F(-11, 4)), "mid", F(-7, 2)))
    for node, shares in (("mid", middle_order), ("root", root_order)):
        if shares:
            order(tree, node, shortage(first, node), *shares)
    return tree, x, tree.run_round(2, x)


class OrdersTogether(unittest.TestCase):
    def test_opposing_orders_cannot_cancel_all_preservation(self):
        tree, x, rep = short_at_two_levels((1, 0), (0, 1))
        self.assertEqual(got(rep, "A", "B"), (F(1, 2), F(1, 2)))
        self.assertEqual(rep.nodes["root"].flow.step.extraction, 1)
        for node in ("mid", "root"):
            self.assertIsNone(rep.nodes[node].panel_order_applied)
            self.assertIn("together deliver less", rep.nodes[node].panel_order_set_aside)
            self.assertIn(CaseKind.ORDER_SET_ASIDE, [c.kind for c in rep.nodes[node].open_cases])
        before = tree.state.digest()
        self.assertIs(tree.run_round(2, x), rep)
        self.assertEqual(tree.state.digest(), before)

    def test_partly_overlapping_orders_cannot_strand_half_the_supply(self):
        _, _, rep = short_at_two_levels((F(3, 4), F(1, 4)), (F(1, 4), F(3, 4)))
        self.assertEqual(got(rep, "A", "B"), (F(1, 2), F(1, 2)))        # v0.2 paid 1/4 each of the 1 available

    def test_one_lawful_order_cannot_strand_supply_against_a_physical_limit(self):
        """The root panel gives everything to A, whose own commons is at its floor. v0.2 paid nobody."""
        tree, x = family(commons(21), PAIR, {"A": commons(20)})
        first = tree.run_round(1, with_shock(with_shock(x, "root", F(-11, 4)), "A", F(-15, 4)))
        order(tree, "o", shortage(first, "root"), 1, 0)
        rep = tree.run_round(2, x)
        self.assertEqual(got(rep, "A", "B"), (0, 1))
        self.assertIn("strand supply", rep.nodes["root"].panel_order_set_aside)

    def test_compatible_orders_at_two_levels_both_apply(self):
        _, _, rep = short_at_two_levels((1, 0), (1, 0))
        self.assertEqual(got(rep, "A", "B"), (1, 0))
        self.assertEqual([rep.nodes[n].panel_order_applied for n in ("mid", "root")], ["mid", "root"])

    def test_supply_an_order_leaves_is_handed_on(self):
        """The root assigns 0.6 of the 1 available. Written reasons alone no longer keep the rest back."""
        _, _, rep = short_at_two_levels((1, 0), (F(3, 5), 0))
        self.assertEqual(got(rep, "A", "B"), (F(3, 5) + F(2, 5) * F(7, 17), F(2, 5) * F(10, 17)))
        self.assertEqual([rep.nodes[n].panel_order_applied for n in ("mid", "root")], ["mid", "root"])
        self.assertEqual(rep.nodes["root"].kept_back, 0)

    def test_an_order_cannot_crowd_out_more_preservation_than_it_gives(self):
        """Supply 72/17. Automatic triage meets two whole needs of 2. Giving C its 3 would waste the rest."""
        people = {i: (person(i.lower(), p, 0, 0, True),) for i, p in (("A", 2), ("B", 2), ("C", 3))}
        tree, x = family(commons(40), people)
        first = tree.run_round(1, with_shock(x, "root", -2))
        tree.issue_panel_order("o", shortage(first, "root"), {("C", "c"): F(3)}, "r", VOTES, PANEL, 2, 2)
        rep = tree.run_round(2, x)
        self.assertEqual(got(rep, "A", "B", "C"), (2, 2, 0))
        self.assertIn("less than the automatic division", rep.nodes["root"].panel_order_set_aside)

    def test_an_inner_order_neither_costs_its_holon_supply_nor_takes_a_siblings(self):
        results = []
        for ordered in (False, True):
            tree = HolonTree(Holon("root", (Holon("mid", (Holon("A"), Holon("B")), commons(25)), Holon("C")),
                                   commons(20, 3, 16)))
            x = {**{i: NodeRoundInput(e) for i, e in PAIR.items()}, "C": NodeRoundInput((person("c", 2, 0, 0),))}
            recognize(tree, x)
            tree.run_round(1, with_shock(x, "mid", -8))
            rep = tree.run_round(2, x)
            if ordered:
                order(tree, "m", shortage(rep, "mid"), 2, 0)
            results.append(tree.run_round(3, x))
        plain, directed = results
        self.assertEqual(directed.nodes["mid"].panel_order_applied, "m")
        self.assertEqual(got(directed, "C"), got(plain, "C"))           # v0.2 moved part of B's share to C
        self.assertEqual(got(directed, "A", "B"), (2, F(52, 1083)))      # B keeps what A could not use
        self.assertEqual(sum(got(directed, "A", "B")), sum(got(plain, "A", "B")))

    def test_an_exception_holds_back_only_inside_its_own_holon(self):
        results = []
        for excused in (False, True):
            tree = HolonTree(Holon("root", (Holon("mid", (Holon("A"), Holon("B")), commons(25)), Holon("C")),
                                   commons(20, 3, 16)))
            x = {**{i: NodeRoundInput(e) for i, e in PAIR.items()}, "C": NodeRoundInput((person("c", 2, 0, 0),))}
            recognize(tree, x)
            tree.run_round(1, with_shock(x, "mid", -8))
            rep = tree.run_round(2, x)
            why = ContinuityException(F(2), "held for the thaw", "x", "lab", True, True,
                                      (PanelVote("P3", True), PanelVote("P4", True)), PANEL)
            tree.issue_panel_order("m", shortage(rep, "mid"), {("A", "a"): F(1), ("B", "b"): F(0)}, "r", VOTES, PANEL,
                                   3, 9, backed(tree, why, "mid") if excused else None)
            results.append(tree.run_round(3, x))
        plain, held = results
        self.assertEqual(got(held, "A", "B"), (1, 0))
        self.assertEqual(got(held, "C"), got(plain, "C"))
        self.assertEqual(held.nodes["mid"].kept_back, sum(got(plain, "A", "B")) - 1)
        self.assertEqual(held.nodes["root"].kept_back, 0)

    def test_supply_held_by_an_exception_is_not_passed_on_by_an_order_above_it(self):
        """Root supplies 1 to A, B and C. The middle panel holds back B's third. The root order leaves the rest."""
        def build(shocks=None):
            tree = HolonTree(Holon("root", (Holon("mid", (Holon("A"), Holon("B")), commons(25)), Holon("C")), commons(21)))
            x = {i: NodeRoundInput((person(i.lower(), 2, 0, 0),)) for i in "ABC"}
            recognize(tree, x)
            y = x
            for node, loss in (shocks or {}).items():
                y = with_shock(y, node, loss)
            return tree, x, tree.run_round(1, y)
        tree, _, _ = build()
        back = {n: s - tree.state.nodes[n].commons.stock for n, s in (("mid", 25), ("root", 21))}
        tree, x, first = build(back)
        third = F(1, 3)
        why = ContinuityException(F(2), "held for the thaw", "x", "lab", True, True,
                                  (PanelVote("P3", True), PanelVote("P4", True)), PANEL)
        for node, exception in (("mid", why), ("root", None)):
            tree.issue_panel_order(node, shortage(first, node), {("A", "a"): third}, "r", VOTES, PANEL, 2, 2,
                                   exception and backed(tree, exception, node))
        rep = tree.run_round(2, x)
        self.assertEqual([rep.nodes[n].panel_order_applied for n in ("mid", "root")], ["mid", "root"])
        self.assertEqual(got(rep, "A", "B", "C"), (third, 0, third))     # C keeps its own share and gains nothing
        self.assertEqual((rep.nodes["mid"].kept_back, rep.nodes["root"].kept_back), (third, 0))
        self.assertEqual(rep.nodes["root"].flow.step.extraction, 2 * third)

    def test_random_orders_never_deliver_less_than_the_automatic_division(self):
        """Black box: rerun the same round with no order, with each order alone, and with all of them."""
        seen = {"applied": 0, "set aside": 0, "several": 0, "kept back": 0}
        for seed in range(250):
            rng = random.Random(seed)
            stocks = {n: rng.choice([20, 21, 22, 24, 25, 100]) for n in ("root", "m1", "m2", "A", "B", "C", "D")}
            needs = {n: (F(rng.randint(1, 6), 2), rng.random() < .3) for n in "ABCD"}

            def build():
                leaf = lambda n: Holon(n, commons=commons(stocks[n]))
                tree = HolonTree(Holon("root", (Holon("m1", (leaf("A"), leaf("B")), commons(stocks["m1"])),
                                                Holon("m2", (leaf("C"), leaf("D")), commons(stocks["m2"]))),
                                       commons(stocks["root"])))
                x = {n: NodeRoundInput((person(n.lower(), p, 0, 0, whole),)) for n, (p, whole) in needs.items()}
                recognize(tree, x)
                # Bring every commons back to its opening stock, so round 2 repeats round 1's shortage.
                probe = tree.run_round(1, x)
                tree = HolonTree(Holon("root", tree.topology.nodes["root"].children, tree.topology.nodes["root"].commons,
                                       authority=tree.topology.nodes["root"].authority))
                for h in tree.topology.nodes.values():
                    if h.authority is not None:
                        h.authority._sealed_through = None
                y = dict(x)
                for n, s in stocks.items():
                    y = with_shock(y, n, s - probe.nodes[n].flow.step.closing_stock)
                first = tree.run_round(1, y)
                assert all(tree.state.nodes[n].commons.stock == s for n, s in stocks.items())
                return tree, x, first

            tree, x, first = build()
            short = [n for n in ("m1", "m2", "root") if first.nodes[n].flow.plan.shortfall > 0
                     and first.nodes[n].flow.plan.preservation_capacity > 0]
            orders = {}
            for n in short:
                room, shares = first.nodes[n].flow.plan.preservation_capacity, {}
                people = [c for c in "ABCD" if c in tree.topology.subtree[n]]
                rng.shuffle(people)
                for c in people:
                    p, whole = needs[c]
                    give = p if p <= room else (F(0) if whole else room)
                    give = give if whole else give * rng.choice([F(0), F(1, 2), F(1)])
                    shares[(c, c.lower())] = give
                    room -= give
                orders[n] = shares

            def run(names, excused=()):
                tree, x, first = build()
                for n in names:
                    tree.issue_panel_order(n, shortage(first, n), orders[n], "r", VOTES, PANEL, 2, 2, backed(tree, ContinuityException(
                        F(99), "f", "x", "lab", True, True, (PanelVote("P3", True), PanelVote("P4", True)), PANEL), n)
                        if n in excused else None)
                rep = tree.run_round(2, x)
                self.assertEqual(tree.problems(tree.checkpoint()), [])
                return rep

            names = [n for n in orders if sum(orders[n].values()) > 0]
            if not names:
                continue
            none, every = run([]), run(names)
            single = [run([n]) for n in names]
            total = lambda rep: sum(got(rep, *"ABCD"))
            self.assertGreaterEqual(total(every), total(none), seed)
            for n, rep in zip(names, single):
                inside = [c for c in "ABCD" if c in tree.topology.subtree[n]]
                outside = [c for c in "ABCD" if c not in inside]
                self.assertEqual(got(rep, *outside), got(none, *outside), (seed, n))
                if rep.nodes[n].panel_order_applied:
                    seen["applied"] += 1
                    self.assertGreaterEqual(sum(got(rep, *inside)), sum(got(none, *inside)), (seed, n))
                    for c in inside:                                    # and what it assigned was paid
                        if total(rep) >= sum(orders[n].values()) + sum(got(none, *outside)):
                            self.assertGreaterEqual(got(rep, c)[0], orders[n][(c, c.lower())], (seed, n, c))
                else:
                    seen["set aside"] += 1
                    self.assertEqual(got(rep, *"ABCD"), got(none, *"ABCD"), (seed, n))
            seen["several"] += len(names) > 1
            # With an exception on one of them, all that goes missing is what that holon is shown to keep back.
            chosen = rng.choice(names)
            held = run(names, {chosen})
            kept = held.nodes[chosen].kept_back
            seen["kept back"] += kept > 0
            self.assertGreaterEqual(total(held) + kept, total(none), seed)
            self.assertEqual([held.nodes[n].kept_back for n in held.nodes if n != chosen], [0] * (len(held.nodes) - 1))
            outside = [c for c in "ABCD" if c not in tree.topology.subtree[chosen]]
            if names == [chosen]:
                self.assertEqual(got(held, *outside), got(none, *outside), seed)
        self.assertTrue(all(v > 20 for v in seen.values()), seen)


class OrderScope(unittest.TestCase):
    def test_an_order_ends_with_its_case(self):
        tree, x = family(commons(25), PAIR)
        first = tree.run_round(1, x)
        order(tree, "old", shortage(first, "root"), 2, 0)
        tree.run_round(2, with_shock(x, "root", F(-9, 8)))               # full round, so the case closes
        self.assertEqual(tree.state.nodes["root"].open_cases, ())
        rep = tree.run_round(3, x)                                        # a new shortage, inside the old dates
        self.assertNotEqual(shortage(rep, "root"), shortage(first, "root"))
        self.assertEqual(got(rep, "A", "B"), (F(59, 38), F(59, 38)))
        self.assertIsNone(tree.run_round(4, x).nodes["root"].panel_order_applied)

    def test_nobody_with_a_stake_sits_in_any_seat(self):
        sponsored = {"A": (person("a", 2, 0, 0),), "B": (person("b", 2, 0, 0),)}
        tree, x = family(commons(25), sponsored)
        x["B"] = replace(x["B"], sponsors={"b": "patron"})
        case = shortage(tree.run_round(1, with_shock(x, "root", -1)), "root")
        good = PanelVote("P2", True)
        for insider in ("a", "b", "A", "B", "root", "A/a", "patron"):     # b is affected but gets no allocation
            for bad in (PanelVote(insider, True), PanelVote("P3", False, True, insider, True)):
                with self.assertRaises(PermissionError, msg=insider):
                    tree.issue_panel_order("o", case, {("A", "a"): F(2)}, "r", (bad, good), PANEL | {insider}, 2, 4)
        independent = PanelVote("P3", False, True, "P4", True)           # a clean alternate still counts
        self.assertEqual(order(tree, "o", case, 2, 0, votes=(independent, good)).voters, ("P2", "P4"))


class RecognitionScope(unittest.TestCase):
    def moved(self, floor=0, **change):
        """A holds recognition for 4 on 'archive', by default with no floor. B holds a floor of 4. Supply is 4."""
        before = EntityRoundInput("a", "a", F(0), F(0), (AssignmentClaim("aa", "archive", F(floor), F(4), F(4)),
                                                         AssignmentClaim("ab", "translate", F(4), F(4), F(4))))
        tree = HolonTree(Holon("root", (Holon("A"), Holon("B")), commons(64)))
        doc = default_claims("A", (before,))[0]
        x = {"A": NodeRoundInput((before,), (doc,)), "B": NodeRoundInput((person("b", 0, 4, 0),))}
        recognize(tree, x)
        if "approve" in change:
            authority = tree.topology.nodes["root"].authority
            d = authority.appeal(("A", "a"), O, doc.obligation_id, F(4), evidence(4, floor=4), OTHERS, OTHER_VOTES, 1,
                                 "ab", "translate", F(4))
            self.assertIs(d.status, YES)
        entity = change.get("entity", before)
        x["A"] = NodeRoundInput((entity,), (replace(doc, **change.get("doc", {})),))
        return got(tree.run_round(1, x), "A", "B")

    def test_recognition_stays_with_its_assignment_commitment_and_floor(self):
        self.assertEqual(self.moved(), (0, 4))
        self.assertEqual(self.moved(doc=dict(assignment_id="ab")), (0, 4))
        self.assertEqual(self.moved(doc=dict(assignment_id="ab", commitment_id="translate", floor=F(4))), (0, 4))
        job = lambda *a: EntityRoundInput("a", "a", F(0), F(0), (AssignmentClaim("aa", *a),))
        # Quietly repurposing the recognized assignment, or raising its priority, changes nothing either.
        self.assertEqual(self.moved(entity=job("translate", F(4), F(4), F(4)), doc=dict(floor=F(4))), (0, 4))
        self.assertEqual(self.moved(entity=job("archive", F(4), F(4), F(4)), doc=dict(floor=F(4))), (0, 4))

    def test_recognized_priority_does_not_travel_to_another_assignment(self):
        """Here the floor itself is recognized, so only the link to the assignment stands in the way."""
        self.assertEqual(self.moved(floor=4), (2, 2))
        self.assertEqual(self.moved(floor=4, doc=dict(assignment_id="ab", commitment_id="translate")), (0, 4))
        # Same document and assignment name, but the assignment now serves a different commitment.
        swapped = EntityRoundInput("a", "a", F(0), F(0), (AssignmentClaim("aa", "translate", F(4), F(4), F(4)),))
        self.assertEqual(self.moved(floor=4, entity=swapped), (0, 4))

    def test_an_approved_transfer_does_move_it(self):
        self.assertEqual(self.moved(approve=True, doc=dict(assignment_id="ab", commitment_id="translate", floor=F(4))),
                         (2, 2))

    def test_a_refused_filing_does_not_occupy_the_duty(self):
        authority = SharedAuthority("root")
        self.assertIs(authority.review(("A", "a"), P, "duty", F(2), evidence(2, False), REVIEWERS, REVIEW_VOTES, 1).status, NO)
        self.assertIs(authority.review(("B", "b"), P, "duty", F(2), evidence(2), REVIEWERS, REVIEW_VOTES, 2).status, YES)

    def test_a_contested_duty_can_change_hands_once_and_is_never_paid_twice(self):
        authority = SharedAuthority("root")
        authority.review(("A", "a"), P, "duty", F(2), evidence(2), REVIEWERS, REVIEW_VOTES, 1)
        second = authority.review(("B", "b"), P, "duty", F(2), evidence(2), OTHERS, OTHER_VOTES, 1)
        self.assertIs(second.status, NO)
        self.assertIn("may appeal", second.reason)
        appeal = lambda who, r, v, n: authority.appeal(who, P, "duty", F(2), evidence(2), r, v, n)
        self.assertIs(appeal(("B", "b"), REVIEWERS, REVIEW_VOTES, 3).status, NO)   # they already judged A's side
        self.assertIs(appeal(("B", "b"), (VerifierProfile("R3", lineage_ids=frozenset({"A"})), OTHERS[1]),
                             OTHER_VOTES, 3).status, NO)                            # tied to the other party
        fresh = tuple(VerifierProfile(n) for n in ("R5", "R6"))
        won = appeal(("B", "b"), fresh, (PanelVote("R5", True), PanelVote("R6", True)), 4)
        self.assertIs(won.status, YES)
        self.assertEqual(won.replaces, "root:rec1")
        claim = lambda who: [SharedClaim("d", who, who, P, "duty", F(2))]
        paid = lambda n: [sum(authority.recognized_amounts(i, claim(e), n).values()) for i, e in (("A", "a"), ("B", "b"))]
        self.assertEqual([paid(n) for n in (1, 3, 4, 9)], [[2, 0], [2, 0], [0, 2], [0, 2]])

    def test_history_and_future_dates_are_kept_apart(self):
        authority = SharedAuthority("root")
        authority.review(("A", "a"), P, "duty", F(2), evidence(2), REVIEWERS, REVIEW_VOTES, 1)
        authority.appeal(("A", "a"), P, "duty", F(3), evidence(3), OTHERS, OTHER_VOTES, 5)
        claim = [SharedClaim("d", "a", "a", P, "duty", F(3))]
        self.assertEqual([authority.recognized_amounts("A", claim, n).get(("a", None), 0) for n in (0, 2, 4, 5)],
                         [0, 2, 2, 3])

    def test_no_decision_reaches_back_into_a_committed_round(self):
        tree, x = family(commons(), PAIR)
        tree.run_round(1, x)
        authority = tree.topology.nodes["root"].authority
        late = lambda n: authority.review(("A", "a"), P, "new-duty", F(1), evidence(1), REVIEWERS, REVIEW_VOTES, n)
        with self.assertRaises(ValueError):
            late(1)
        self.assertIs(late(2).status, YES)

    def test_two_authorities_must_recognize_the_same_duty(self):
        """The middle recognizes one duty and the root another, each for 2. v0.2 still paid 2."""
        tree = HolonTree(Holon("root", (Holon("mid", (Holon("leaf"),), commons()),), commons()))
        claims = tuple(SharedClaim(d, "e", "e", P, d, F(2)) for d in ("one", "two"))
        for node, duties in (("mid", ("one", "both")), ("root", ("two", "both"))):
            for d in duties:
                tree.topology.nodes[node].authority.review(("leaf", "e"), P, d, F(2), evidence(2), REVIEWERS, REVIEW_VOTES, 0)
        x = lambda *c: {"leaf": NodeRoundInput((person("e", 4, 0, 0),), c)}
        self.assertEqual(tree.run_round(1, x(*claims)).award("leaf", "e").preservation, 0)
        both = SharedClaim("both", "e", "e", P, "both", F(2))
        self.assertEqual(tree.run_round(2, x(*claims, both)).award("leaf", "e").preservation, 2)


class DiscretionaryRequests(unittest.TestCase):
    def test_asking_for_more_takes_nothing_from_verified_or_smaller_requests(self):
        """Random sizes, verification and supply. One entity then inflates its request a hundredfold."""
        scarce = 0
        for seed in range(150):
            rng = random.Random(seed)
            asks = {c: F(rng.randint(1, 8), 2) for c in "ABC"}
            sizes = {c: rng.choice([None, F(1, 2), asks[c]]) for c in "ABC"}
            level = F(rng.randint(61, 68))

            def run(asks):
                tree = HolonTree(Holon("root", tuple(Holon(c) for c in "ABC"), commons(level)))
                authority = tree.topology.nodes["root"].authority
                for c, size in sizes.items():
                    if size is not None:
                        authority.review((c, c.lower()), NeedClass.DISCRETIONARY, f"{c}/{c.lower()}:request", asks[c],
                                         evidence(size), REVIEWERS, REVIEW_VOTES, 0, valid_through=9)
                rep = tree.run_round(1, {c: NodeRoundInput((person(c.lower(), 0, 0, w),)) for c, w in asks.items()})
                return {c: rep.award(c, c.lower()).surplus for c in "ABC"}, rep.nodes["root"].surplus_is_scarce
            before, tight = run(asks)
            after, _ = run({**asks, "A": asks["A"] * 100})
            if tight:
                scarce += 1
                if sizes["A"] is not None:
                    self.assertEqual(after["A"], before["A"], seed)      # its size was already settled
                for c in "BC":
                    if sizes[c] is not None:
                        self.assertGreaterEqual(after[c], min(before[c], sizes[c]), seed)
                    elif after[c] < asks[c]:                             # an unsettled peer still short
                        self.assertGreaterEqual(after[c], 0 if sizes["A"] is not None else after["A"], seed)
        self.assertGreater(scarce, 60)

    def test_leftovers_are_shared_by_claimant_not_by_size(self):
        keys = [("n", i) for i in "abc"]
        self.assertEqual(equal_fill(dict(zip(keys, (F(1), F(50), F(200)))), [(keys, F(7))]),
                         dict(zip(keys, (F(1), F(3), F(3)))))
        self.assertEqual(equal_fill(dict(zip(keys, (F(5), F(50), F(200)))), [(keys, F(9)), (keys[:2], F(2))]),
                         dict(zip(keys, (F(1), F(1), F(7)))))

    def test_no_route_exists_to_cut_recognized_preservation_by_reassessment(self):
        tree, _ = family(commons(), PAIR)
        with self.assertRaises(ValueError):
            tree.topology.nodes["root"].authority.reassess("A/a:preservation", evidence(0), OTHERS, OTHER_VOTES, 1)


class EntitlementAndViability(unittest.TestCase):
    def test_a_weak_application_lowers_neither_amount_nor_floor(self):
        authority = SharedAuthority("root")
        terms = dict(assignment_id="j", commitment_id="c")
        authority.review(("A", "a"), O, "d", F(4), evidence(4, floor=3), REVIEWERS, REVIEW_VOTES, 1, floor=F(3), **terms)
        d = authority.appeal(("A", "a"), O, "d", F(6), evidence(1, floor=1), OTHERS, OTHER_VOTES, 2, floor=F(5), **terms)
        self.assertEqual((d.status, d.amount, d.floor), (YES, 4, 3))
        fresh = tuple(VerifierProfile(n) for n in ("R5", "R6"))
        votes = (PanelVote("R5", True), PanelVote("R6", True))
        less = authority.appeal(("A", "a"), O, "d", F(2), evidence(2, floor=1), fresh, votes, 3, floor=F(1), **terms)
        self.assertEqual((less.amount, less.floor), (2, 1))            # asking for less is the claimant's choice

    def all_or_nothing(self, stated=4):
        """Two shared levels. The leaf is recognized for 2 at both and says it needs more, all or nothing."""
        tree = HolonTree(Holon("root", (Holon("mid", (Holon("leaf"),), commons()),), commons()))
        x = {"leaf": NodeRoundInput((person("e", 2, 0, 0, True),))}
        recognize(tree, x)
        return tree, {"leaf": NodeRoundInput((person("e", stated, 0, 0, True),))}

    def find(self, tree, node, finding, n, stated=4, complement=0, supported=2):
        return tree.topology.nodes[node].authority.find_viability(
            ("leaf", "e"), F(stated), finding, "r", evidence(supported), REVIEWERS, REVIEW_VOTES, n, F(complement))

    def test_every_shared_level_must_settle_viability_and_the_least_favorable_counts(self):
        tree, x = self.all_or_nothing()
        self.assertIsNotNone(self.find(tree, "mid", Viability.ALONE, 1))
        award = tree.run_round(1, x).award("leaf", "e")
        self.assertEqual((award.viability, award.continuity), (Viability.UNCERTAIN, Continuity.UNCONFIRMED))
        self.assertIsNotNone(self.find(tree, "root", Viability.NOT_ALONE, 2))
        award = tree.run_round(2, x).award("leaf", "e")
        self.assertEqual((award.viability, award.preservation, award.redirected), (Viability.NOT_ALONE, 0, 2))
        self.assertEqual((award.recognized, award.entitlement, award.preservation_gap), (2, 2, 2))

    def test_a_finding_answers_only_the_question_it_was_asked(self):
        tree, _ = self.all_or_nothing()
        for node in ("mid", "root"):
            self.assertIsNotNone(self.find(tree, node, Viability.NOT_ALONE, 1))
        for n, (stated, paid) in enumerate(((4, 0), (3, 2), (2, 2)), 1):   # a new statement is a new question
            x = {"leaf": NodeRoundInput((person("e", stated, 0, 0, True),))}
            self.assertEqual(tree.run_round(n, x).award("leaf", "e").preservation, paid, stated)

    def test_a_complement_must_cover_the_whole_rest_on_evidence(self):
        tree, x = self.all_or_nothing()
        self.assertIsNone(self.find(tree, "root", Viability.COVERED, 1, complement=1, supported=9))
        self.assertIsNone(self.find(tree, "root", Viability.COVERED, 1, complement=2, supported=1))
        self.assertIsNotNone(self.find(tree, "root", Viability.COVERED, 1, complement=2, supported=2))
        with self.assertRaises(ValueError):
            self.find(tree, "root", Viability.UNCERTAIN, 1)

    def test_a_struck_criterion_decides_nothing_more(self):
        authority = SharedAuthority("root")
        self.assertTrue(authority.challenge_criterion("size-of-request", "A", "r", OTHERS, OTHER_VOTES, 3).upheld)
        ask = lambda n: authority.review(("A", "a"), NeedClass.DISCRETIONARY, f"q{n}", F(1), evidence(1), REVIEWERS,
                                         REVIEW_VOTES, n, valid_through=9)
        self.assertIs(ask(2).status, YES)
        with self.assertRaises(ValueError):
            ask(3)

    def test_what_was_checked_and_not_supported_does_not_wait_for_leftovers(self):
        """A asks 200 and is verified for 1. B is unsettled at 2. The 3 units go 1 to A and 2 to B."""
        tree = HolonTree(Holon("root", (Holon("A"), Holon("B")), commons(63)))
        tree.topology.nodes["root"].authority.review(("A", "a"), NeedClass.DISCRETIONARY, "A/a:request", F(200), evidence(1),
                                                     REVIEWERS, REVIEW_VOTES, 0, valid_through=9)
        x = {c: NodeRoundInput((person(c.lower(), 0, 0, w),)) for c, w in (("A", 200), ("B", 2))}
        self.assertEqual(got(tree.run_round(1, x), "A", "B"), (1, 2))


class DecisionsAreOnRecord(unittest.TestCase):
    def test_every_term_of_a_panel_order_changes_the_checkpoint(self):
        def checkpoint(**change):
            tree, x = family(commons(25), PAIR)
            case = shortage(tree.run_round(1, with_shock(x, "root", -1)), "root")
            order(tree, change.pop("name", "o"), case, 2, 0, **change)
            self.assertIsNotNone(tree.run_round(2, x).nodes["root"].panel_order_applied)
            return tree.checkpoint()
        third = (*VOTES, PanelVote("P3", False))
        results = [checkpoint(), checkpoint(reason="another finding"), checkpoint(name="p"), checkpoint(last=5),
                   checkpoint(votes=third), checkpoint(panel=PANEL | {"P11"})]
        self.assertEqual(len(set(results)), len(results))
        self.assertEqual(checkpoint(), results[0])

    def test_recognition_evidence_and_votes_change_the_checkpoint(self):
        def checkpoint(ev=evidence(2), votes=REVIEW_VOTES, reviewers=REVIEWERS):
            tree = HolonTree(Holon("root", (Holon("A"),), commons()))
            tree.topology.nodes["root"].authority.review(("A", "a"), P, "A/a:preservation", F(2), ev, reviewers, votes, 0)
            tree.run_round(1, {"A": NodeRoundInput(PAIR["A"])})
            return tree.checkpoint()
        third = (*REVIEWERS, VerifierProfile("R3"))
        results = [checkpoint(), checkpoint(evidence(2, digest="other")), checkpoint(evidence(2, by="other lab")),
                   checkpoint(evidence(3)), checkpoint(reviewers=third),
                   checkpoint(votes=(*REVIEW_VOTES, PanelVote("R3", False)))]
        self.assertEqual(len(set(results)), len(results))

    def test_sanction_and_hold_evidence_change_the_checkpoint(self):
        def checkpoint(digest=None, probe=None):
            tree, x = family(commons(), PAIR)
            gate = tree.topology.nodes["A"].governance
            if digest:
                gate.sanctions.issue_sanction("s", SanctionTier.TIER_2_PRIVILEGE_SUSPENSION, "a", "sp",
                                              EvidenceBundle("e", digest * 64, 1, True), VOTES, PANEL, 1, 2)
            if probe:
                gate.bc_bridge.vault.commit_probe("p", "a-job", probe * 64, 1)
            tree.run_round(1, x)
            return tree.checkpoint()
        results = [checkpoint(), checkpoint("b"), checkpoint("c"), checkpoint(probe="d"), checkpoint(probe="e")]
        self.assertEqual(len(set(results)), len(results))

    def test_a_retry_with_any_changed_claim_field_is_refused(self):
        tree, x = family(commons(), {"A": (person("a"),), "B": (person("b"),)})
        docs = default_claims("A", x["A"].entities)
        x["A"] = replace(x["A"], claims=docs)
        tree.run_round(1, x)
        before = tree.state.digest()
        job = next(d for d in docs if d.need_class is O)
        for change in (dict(amount=F(1)), dict(floor=F(1)), dict(account_id="z"), dict(obligation_id="z"),
                       dict(assignment_id="z"), dict(commitment_id="z"), dict(document_id="z")):
            y = {**x, "A": replace(x["A"], claims=tuple(replace(d, **change) if d is job else d for d in docs))}
            with self.assertRaises(ValueError, msg=change):
                tree.run_round(1, y)
        self.assertEqual(tree.state.digest(), before)


class ReviewQueue(unittest.TestCase):
    def test_every_shortage_waits_for_a_panel_even_after_it_ends(self):
        tree, x = family(commons(25), PAIR)
        rep = tree.run_round(1, x)
        case = shortage(rep, "root")
        self.assertTrue(rep.nodes["root"].needs_retrospective_review)
        self.assertEqual([(c.case_id, late) for c, late in tree.review_queue()], [(case, False)])
        tree.run_round(2, x)
        tree.run_round(3, x)                                             # supply is back, the review is not done
        self.assertEqual([(c.case_id, late) for c, late in tree.review_queue()], [(case, True)])
        with self.assertRaises(PermissionError):
            tree.complete_review(case, "fine", (PanelVote("a", True), PanelVote("P1", True)), PANEL | {"a"})
        with self.assertRaises(ValueError):
            tree.complete_review(case, " ", VOTES, PANEL)
        mark = tree.state.records["root"][-1].payload["decisions"]["reviews"]
        tree.complete_review(case, "automatic division was right", VOTES, PANEL)
        self.assertEqual(tree.review_queue(), [])
        with self.assertRaises(ValueError):
            tree.complete_review(case, "again", VOTES, PANEL)
        tree.run_round(4, x)
        self.assertNotEqual(tree.state.records["root"][-1].payload["decisions"]["reviews"], mark)
        self.assertEqual(tree.problems(tree.checkpoint()), [])

    def test_an_order_counts_as_the_review(self):
        tree, x = family(commons(25), PAIR)
        case = shortage(tree.run_round(1, with_shock(x, "root", -1)), "root")
        order(tree, "o", case, 2, 0)
        self.assertEqual(tree.review_queue(), [])

    def test_a_partly_recognized_indivisible_need_is_never_called_fully_met(self):
        """Delivery is unchanged from v0.2 until the policy question is settled. Reporting is not."""
        tree, x = family(commons(), {"A": (person("a", 2, 0, 0, True),)})
        x["A"] = NodeRoundInput((person("a", 4, 0, 0, True),))
        rep = tree.run_round(1, x)
        award = rep.award("A", "a")
        self.assertEqual((award.preservation, award.unrecognized_preservation), (2, 2))
        self.assertTrue(award.minimum_unconfirmed)
        self.assertTrue(rep.nodes["A"].needs_retrospective_review)
        self.assertEqual([c.kind for c, _ in tree.review_queue()], [CaseKind.UNCONFIRMED_MINIMUM])


class ResidualNeed(unittest.TestCase):
    def test_rule_a_uses_what_is_left_after_the_reserve(self):
        tree, x = family(commons(25, 1, 16), {"A": (person("a", 5, 0, 0),)})
        st = tree.run_round(1, x).nodes["root"].flow.step
        self.assertEqual((st.reserve_draw, st.extraction, st.closing_stock), (1, F(59, 19), 26))


if __name__ == "__main__":
    unittest.main()
