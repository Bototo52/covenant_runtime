"""Orders, exceptions, losses, shared requests, refusals and reviews in combination.

Each rule here held on its own before v0.7. These tests put two or more of them in the same round.
    PYTHONPATH=. python3 -B -m unittest -v tests.test_stage_f_interactions
"""
from collections import Counter
from fractions import Fraction as F
from itertools import combinations
from pathlib import Path
import random
import sys
import unittest

from stage_b.models import NeedClass
from stage_b.verification import PanelVote, VerifierProfile
from stage_f.coupling import ContinuityException
from stage_f.holon import CaseKind
from stage_f.recognition import SharedClaim
from stage_f.routes import equal_obligation_fill, equal_shares
from tests.random_orders import play
from tests.stage_f_fixtures import (
    APPEAL_VOTES, FRESH_VOTES, PANEL, REVIEWERS, REVIEW_VOTES, VOTES, Holon, HolonTree, NodeRoundInput,
    backed, commons, evidence, family, got, person, recognize, review_cuts, with_shock,
)
from test_v05_followup import Followup                                        # noqa: F401  (earlier review, 8 checks)
from test_v06_interactions import Interactions, routed                        # noqa: F401  (v0.6 review, 11 checks)
from tests.test_gate_v13_loss_register import Clock, GateV13LossRegister      # noqa: F401  (Gate v1.3, 13 checks)

# Gate v1.3 Amendment 4 (v0.18): the review evidence behind it, run unchanged from evidence/, and the checks no
# supplement reaches (tests/stage_f_v018_checks.py).
from tests.stage_f_v018_checks import (                                       # noqa: F401  (9 checks)
    BranchAttribution, CompetitionSearch, PreservationRefusal, RuleBRefill, SettlementChecks,
)
_EVIDENCE = Path(__file__).resolve().parents[1] / "evidence"
for _kit in ("v018_supplement_guard", "second_opinion_v0_17", "independent_review_v0_17"):
    sys.path.insert(0, str(_EVIDENCE / _kit))
import test_v018_boundaries as v18_boundaries                                 # noqa: E402  (10 checks)
import test_v018_guard as v18_guard                                           # noqa: E402  (3 checks)
import test_shared_supply as second_opinion                                   # noqa: E402  (8 checks)
import test_v017 as v17_review                                                # noqa: E402  (9 checks)
BoundaryScope, BoundaryFunding = v18_boundaries.Scope, v18_boundaries.Funding
FinalGuard, ExactLimit = v18_guard.FinalGuard, v18_guard.ExactLimit
SharedSupply = second_opinion.SharedSupply
SharedSlack, NestedCeilingScope = v17_review.SharedSlack, v17_review.NestedCeilingScope

# Gate v1.3 Amendment 5 (v0.19): v0.18 independent review checks run unchanged from evidence/, plus
# Amendment 5 parent-reassignment, partial cross-review, disjoint-loss, and operating-eligibility checks.
from tests.stage_f_v020_checks import PhysicalAttribution
from tests.stage_f_v022_checks import Admission, Referral
from tests.stage_f_v023_checks import RetainedCeiling
from tests.stage_f_v024_checks import PhysicalLimits
# Gate v1.3 Amendment 5 section 5 (v0.21): causal independence of review (25 checks).
from tests.stage_f_v021_checks import (                                       # noqa: E402,F401
    Consequences, Overflow, PanelExhaustion, RulingTable, SubsetTest,
)
from tests.stage_f_v019_checks import (                                       # noqa: E402,F401  (6 checks)
    Amendment5CrossReview, ParentReassignment, SourceEligibilityOperating,
)
sys.path.insert(0, str(_EVIDENCE / "independent_review_v0_18"))
import test_v018_independent as v18_review                                    # noqa: E402  (8 checks)
import test_review_overlap as v18_overlap                                     # noqa: E402  (4 checks)
import review_scope as v18_scope                                              # noqa: E402  (3 checks)
SharedLoss, SourceEligibility = v18_review.SharedLoss, v18_review.SourceEligibility
ReviewOverlap = v18_overlap.ReviewOverlap
ReassignmentReviewScope = v18_scope.Scope

W = NeedClass.DISCRETIONARY
LATER, LATER_VOTES = [VerifierProfile(i) for i in "ST"], [PanelVote(i, True) for i in "ST"]


def exception(loss_prevented=F(6, 5), loss="winter"):
    return ContinuityException(F(loss_prevented), "a greater loss of continuity", loss, "lab", True, True,
                               APPEAL_VOTES, PANEL)


def order(tree, report, node, terms, exc=None, first=2, last=2, name=None):
    case = next(c.case_id for c in report.nodes[node].open_cases
                if c.kind in (CaseKind.TEMPORARY_SHORTAGE, CaseKind.STANDING_SHORTAGE))
    return tree.issue_panel_order(name or f"order-{node}", case, {(n, n.lower()): F(v) for n, v in terms.items()},
                                  f"continuity in {node}", VOTES, PANEL, first, last, exc and backed(tree, exc, node))


def kinds(tree):
    return [(c.node_id, c.kind) for c, _ in tree.review_queue()]


def counted(tree, loss="winter"):
    return sum((dict(s.withheld_for_loss).get(loss, F(0)) for s in tree.state.nodes.values()), F(0))


# -- whose continuity an exception may touch ---------------------------------------------------------


def triage(last_b=2):
    """A qualified for 2 and now says it needs 4. B needs 2, all or nothing, and is verified. Only 2 are left."""
    tree, x = family(commons(22), {n: (person(n.lower(), 2, 0, 0, True),) for n in "AB"})
    x["A"] = NodeRoundInput((person("a", 4, 0, 0, True),))
    first = tree.run_round(1, with_shock(x, "root", F(-7, 4)))
    assert got(first, "A", "B") == (0, 2)
    return tree, x, first


class Jurisdiction(unittest.TestCase):
    def test_displacing_verified_need_counts_against_the_loss(self):
        tree, x, first = triage()
        order(tree, first, "root", {"A": 2}, exception(3))
        r = tree.run_round(2, x)
        self.assertEqual(got(r, "A", "B"), (2, 0))
        self.assertEqual((r.nodes["root"].kept_back, r.nodes["root"].exception_cost, counted(tree)), (0, 2, 2))
        self.assertIn(("root", CaseKind.WITHHELD), kinds(tree))
        self.assertIn('order-root', str(r.nodes["root"].record.payload["commons"]["exception_used"]))

    def test_an_exception_cannot_displace_more_than_it_saves(self):
        for worth in (F(6, 5), 2):
            tree, x, first = triage()
            order(tree, first, "root", {"A": 2}, exception(worth))
            r = tree.run_round(2, x)
            self.assertEqual(got(r, "A", "B"), (0, 2))
            self.assertIn("does not cover", r.nodes["root"].panel_order_set_aside)
            self.assertEqual(counted(tree), 0)

    def unlawful_above_lawful(self, root_terms, child_terms, worth=F(6, 5)):
        people = {"A": (person("a", 2, 0, 0, True),), "B": (person("b", 2, 0, 0, True),), "C": (person("c", 2, 0, 0),)}
        tree, x = family(commons(F(77, 3)), people, {"C": commons(21)})
        x["A"] = NodeRoundInput((person("a", 4, 0, 0, True),))
        first = tree.run_round(1, with_shock(with_shock(x, "root", F(-5, 4)), "C", F(-11, 4)))
        self.assertEqual(got(first, *"ABC"), (0, 2, 1))
        order(tree, first, "root", root_terms)
        order(tree, first, "C", child_terms, exception(worth))
        return tree, tree.run_round(2, x)

    def test_an_exception_in_use_below_does_not_license_the_order_above(self):
        # C's exception is really in use here. It still says nothing about B.
        tree, r = self.unlawful_above_lawful({"A": 2, "C": F(3, 5)}, {"C": F(3, 5)}, 5)
        self.assertEqual(got(r, *"ABC"), (0, 2, F(3, 5)))
        self.assertIn("displace demonstrated continuity", r.nodes["root"].panel_order_set_aside)

    def test_an_unlawful_order_does_not_take_a_lawful_one_with_it(self):
        tree, r = self.unlawful_above_lawful({"A": 2, "C": F(3, 5)}, {"C": F(3, 5)})
        self.assertEqual((r.nodes["C"].panel_order_applied, r.nodes["C"].kept_back), ("order-C", F(2, 5)))

    def test_supply_kept_back_below_but_reassigned_above_never_pays_anyone_less_than_nothing(self):
        # The root's order uses what C's exception frees, while B still wants more. v0.6 could not settle this round.
        tree, x = family(commons(F(47, 2)), {n: (person(n.lower(), 2, 0, 0),) for n in "ABC"}, {"C": commons(21)})
        first = tree.run_round(1, with_shock(x, "C", F(-11, 4)))
        order(tree, first, "root", {"A": 2, "B": F(1, 2), "C": F(1, 4)})
        order(tree, first, "C", {"C": F(1, 4)}, exception(5))
        self.assertEqual(got(tree.run_round(2, x), *"ABC"), (2, F(1, 2), F(1, 4)))


# -- one loss, counted once -------------------------------------------------------------------------


def steady(tree, inputs, rnd, *short):
    """Add shocks that bring the named stocks back to where this round opened, so the shortage stays the same."""
    rep = tree._prepare(rnd, {n: inputs.get(n, NodeRoundInput()) for n in tree.topology.order}, "t", "t").report
    for n in short:
        step = rep.nodes[n].flow.step
        inputs = with_shock(inputs, n, step.opening_stock - step.post_extraction_stock - step.growth)
    return inputs


def two_levels(terms, stock=F(43, 2), worth=5, loss=("winter", "winter"), rounds=(2,)):
    """A and B share `mid`. Each needs 2 and gets half of what is left. C needs 2 or nothing, which never fits."""
    mid = Holon("mid", (Holon("A"), Holon("B")), commons(stock))
    tree = HolonTree(Holon("root", (mid, Holon("C")), commons(stock)))
    x = {n: NodeRoundInput((person(n.lower(), 2, 0, 0, n == "C"),)) for n in "ABC"}
    recognize(tree, x)

    first = tree.run_round(1, steady(tree, x, 1, "mid", "root"))
    for node, exc_loss in zip(("root", "mid"), loss):
        if terms.get(node):
            order(tree, first, node, terms[node], exception(worth, exc_loss), last=max(rounds))
    reports = []
    for r in rounds:
        review_cuts(tree)                                      # on time, by a panel with no part in them
        reports.append(tree.run_round(r, steady(tree, x, r, "mid", "root")))
    return tree, got(first, "A", "B"), reports


# Preserve the external test files and import their 17 methods unchanged.
sys.path.insert(0, str(_EVIDENCE / "independent_review_v0_21"))
try:
    from test_independent import RealTrees, FullComparisons
    from test_controls import Followup as ReviewFollowup
finally:
    sys.path.pop(0)

class Counting(unittest.TestCase):
    HALF = F(3, 4)                                             # what A and B each get automatically

    def costs(self, terms, **kw):
        tree, auto, (r,) = two_levels(terms, **kw)
        self.assertEqual(auto, (self.HALF, self.HALF))
        return tree, got(r, "A", "B"), {n: r.nodes[n].exception_cost for n in ("root", "mid")}

    def test_same_units_missed_in_both_holons_count_once(self):
        same = {"A": F(1, 2), "B": F(3, 4)}
        tree, paid, cost = self.costs({"root": same, "mid": same})
        self.assertEqual((paid, cost), ((F(1, 2), F(3, 4)), {"root": F(1, 4), "mid": F(1, 4)}))
        self.assertEqual(counted(tree), F(1, 4))

    def test_partly_shared_units_count_once_where_shared(self):
        # 1/4 of A is missed under both orders and 1/8 of B under the root's alone.
        tree, paid, cost = self.costs({"root": {"A": F(1, 2), "B": F(5, 8)}, "mid": {"A": F(1, 2), "B": F(3, 4)}})
        self.assertEqual((paid, cost), ((F(1, 2), F(5, 8)), {"root": F(3, 8), "mid": F(1, 4)}))
        self.assertEqual(counted(tree), F(3, 8))

    def test_orders_that_would_add_their_costs_together_are_both_set_aside(self):
        # SF12a: neither order alone would leave both short. Nothing is missed, so nothing is counted.
        tree, paid, cost = self.costs({"root": {"A": F(1, 2), "B": F(3, 4)}, "mid": {"A": F(3, 4), "B": F(1, 2)}})
        self.assertEqual((paid, cost, counted(tree)), ((self.HALF, self.HALF), {"root": 0, "mid": 0}, 0))

    def test_units_missed_in_separate_holons_add_up_under_an_order_above_both(self):
        # M loses 1/4 and N loses 1/4. The root's order repeats both. That is 1/2, not 1/4 and not 1.
        kids = tuple(Holon(n, (Holon(n + "1"), Holon(n + "2")), commons(21)) for n in "MN")
        tree = HolonTree(Holon("root", (*kids, Holon("C")), commons(F(43, 2))))
        x = {n: NodeRoundInput((person(n.lower(), 2, 0, 0, n == "C"),)) for n in ("M1", "M2", "N1", "N2", "C")}
        recognize(tree, x)
        first = tree.run_round(1, steady(tree, x, 1, "M", "N", "root"))
        fair = {n: got(first, n)[0] for n in ("M1", "M2", "N1", "N2")}
        self.assertEqual(set(fair.values()), {F(3, 8)})
        cut = {"M1": F(1, 8), "N1": F(1, 8), "M2": F(3, 8), "N2": F(3, 8)}
        for n in ("M", "N", "root"):
            order(tree, first, n, {k: v for k, v in cut.items() if n == "root" or k[0] == n}, exception(5))
        r = tree.run_round(2, x)
        self.assertEqual({n: got(r, n)[0] for n in fair}, cut)
        self.assertEqual([r.nodes[n].exception_cost for n in ("M", "N", "root")], [F(1, 4), F(1, 4), F(1, 2)])
        self.assertEqual(counted(tree), F(1, 2))

    def test_two_losses_each_carry_their_own_order(self):
        same = {"A": F(1, 2), "B": F(3, 4)}
        tree, paid, _ = self.costs({"root": same, "mid": same}, loss=("winter", "flood"))
        self.assertEqual((counted(tree), counted(tree, "flood")), (F(1, 4), F(1, 4)))

    def test_the_count_carries_across_rounds_without_doubling(self):
        same = {"A": F(1, 2), "B": F(3, 4)}
        tree, _, reports = two_levels({"root": same, "mid": same}, worth=1, rounds=(2, 3, 4, 5))
        self.assertEqual([r.nodes["mid"].kept_back for r in reports], [F(1, 4)] * 3 + [0])
        self.assertEqual(counted(tree), F(3, 4))               # a fourth quarter would reach the loss itself
        self.assertEqual(got(reports[-1], "A", "B"), (self.HALF, self.HALF))


# -- one request, several routes --------------------------------------------------------------------


def most(used, rooms, at=None):
    """What a tree of limits can carry to the entities in `used`. `rooms` is [(entities, room)], nested."""
    inner = [g for g in rooms if at is None or (g is not at and g[0] < at[0])]
    outermost = [g for g in inner if not any(g[0] < h[0] for h in inner)]
    through = sum((most(used, rooms, g) for g in outermost), F(0))
    if at is None:
        return through
    return min(at[1], through) if len(at[0]) > 1 else at[1] if at[0] <= used else F(0)


def bottlenecks(paid, routes, rooms, entities):
    """Yield (entities used, who needs them) for every set of entities that is full. Fail if one is overfull."""
    for size in range(1, len(entities) + 1):
        for used in map(frozenset, combinations(entities, size)):
            forced = {r: paid[r] - sum((c for k, c in m.items() if k not in used), F(0)) for r, m in routes.items()}
            load, room = sum((max(F(0), v) for v in forced.values()), F(0)), most(used, rooms)
            if load > room:
                raise AssertionError(f"{load} forced through {sorted(used)}, which carry {room}")
            if load == room:
                yield forced


class Routes(unittest.TestCase):
    def test_the_reviews_81_paired_scenarios(self):
        for room in range(8, 17):
            for size in range(8, 17):
                a, b, c = routed(True, F(room, 8), F(size, 8))
                self.assertEqual((a, b + c), (1, 1), (room, size))

    def test_shares_are_equal_wherever_any_routing_allows_it(self):
        # Checked by enumerating every set of entities, not by another flow calculation.
        rng, moved = random.Random(7), 0
        for _ in range(400):
            names = "pqrst"[:rng.randint(2, 5)]
            cut = rng.randint(1, len(names))
            entity_room = {k: F(rng.randint(0, 8), 4) for k in names}
            groups = [(list(names[:cut]), F(rng.randint(0, 12), 4)), (list(names), F(rng.randint(1, 16), 4))]
            tightest = {}                                      # two limits on the same entities: the smaller binds
            for g, v in [*(((k,), v) for k, v in entity_room.items()), *groups]:
                tightest[frozenset(g)] = min(v, tightest.get(frozenset(g), v))
            rooms = list(tightest.items())
            routes = {f"r{i}": {k: F(rng.randint(1, 8), 4) for k in rng.sample(names, rng.randint(1, len(names)))}
                      for i in range(rng.randint(2, 4))}
            size = {r: max(m.values()) for r, m in routes.items()}
            paid = equal_shares(size, routes, entity_room, groups)
            full = list(bottlenecks(paid, routes, rooms, names))
            for r in routes:
                self.assertLessEqual(paid[r], size[r])
                if paid[r] < size[r]:                          # stopped only where nobody behind the limit has more
                    self.assertTrue(any(forced[r] >= 0 and all(paid[s] <= paid[r] for s, v in forced.items() if v > 0)
                                        for forced in full), (paid, routes, entity_room, groups))
            out = equal_obligation_fill(routes, entity_room, groups)
            self.assertEqual(sum(out.values()), sum(paid.values()))
            self.assertTrue(all(0 <= v <= entity_room[k] for k, v in out.items()))
            for keys, room in groups:
                self.assertLessEqual(sum((out.get(k, F(0)) for k in keys), F(0)), room)
            moved += any(len(m) > 1 for m in routes.values())
        self.assertGreater(moved, 200)

    def test_two_requests_filed_by_one_holon_are_both_heard(self):
        # A may draw 2 and files two requests of 2. B has one request of 2. Three are left.
        tree = HolonTree(Holon("root", (Holon("A"), Holon("B")), commons(63)))
        x = {"A": NodeRoundInput((person("a", 0, 0, 2),), claims=tuple(
                 SharedClaim(f"a{i}", "a", "a", W, f"duty{i}", F(2)) for i in (1, 2))),
             "B": NodeRoundInput((person("b", 0, 0, 2),), claims=(SharedClaim("b1", "b", "b", W, "duty3", F(2)),))}
        self.assertEqual(got(tree.run_round(1, x), "A", "B"), (2, 1))


    def test_an_approved_request_leaves_no_room_for_a_second_one_beyond_the_need(self):
        # A can use 2 and has 2 approved. Its other request waits, but A has no use for more. Three are left.
        tree = HolonTree(Holon("root", (Holon("A"), Holon("B")), commons(63)))
        tree.topology.nodes["root"].authority.review(("A", "a"), W, "duty1", F(2), evidence(2), REVIEWERS,
                                                     REVIEW_VOTES, 0, valid_through=9)
        x = {n: NodeRoundInput((person(n.lower(), 0, 0, 2),), claims=tuple(
                 SharedClaim(d, n.lower(), n.lower(), W, d, F(2)) for d in duties))
             for n, duties in (("A", ("duty1", "duty2")), ("B", ("duty3",)))}
        self.assertEqual(got(tree.run_round(1, x), "A", "B"), (2, 1))

    def test_random_mixtures_of_approved_refused_and_waiting_requests(self):
        rng, seen = random.Random(11), Counter()
        for trial in range(300):
            mid = Holon("mid", (Holon("A"), Holon("B")), commons(60 + F(rng.randint(1, 12), 4)))
            tree = HolonTree(Holon("root", (mid, Holon("C"), Holon("D")), commons(60 + F(rng.randint(2, 20), 4))))
            path = {n: [tree.topology.nodes[a].authority for a in ("mid", "root") if n in "AB" or a == "root"]
                    for n in "ABCD"}
            duty = {n: rng.choice(("p", "q", "r")) for n in "ABCD"}
            need = {n: F(rng.randint(1, 12), 4) for n in "ABCD"}
            x = {n: NodeRoundInput((person(n.lower(), 0, 0, need[n]),), claims=(
                SharedClaim(n, n.lower(), n.lower(), W, duty[n], need[n]),)) for n in "ABCD"}
            approved, out = {}, set()                          # who has a size on record, who may draw nothing
            for d in sorted(set(duty.values())):
                who = rng.choice([n for n in "ABCD" if duty[n] == d])
                key, state = ((who, who.lower()), W, d), rng.choice(("waiting", "approved", "refused", "increase refused"))
                if state in ("approved", "increase refused"):
                    approved[who] = min(need[who], F(rng.randint(1, 6), 4))
                    out |= {n for n in "ABCD" if duty[n] == d and n != who}
                    for authority in path[who]:
                        authority.review(*key, need[who], evidence(approved[who]), REVIEWERS, REVIEW_VOTES, 0,
                                         valid_through=5)
                if state == "increase refused":
                    path[who][-1].appeal(*key, need[who] + 1, evidence(9, False), LATER, LATER_VOTES, 1, valid_through=5)
                if state == "refused":
                    out.add(who)
                    path[who][-1].review(*key, need[who], evidence(9, False), REVIEWERS, REVIEW_VOTES, 0, valid_through=5)
                seen[state] += 1
            r = tree.run_round(1, x)
            award = {n: r.award(n, n.lower()) for n in "ABCD"}
            if not r.nodes["root"].surplus_is_scarce:          # the shared commons can pay all it is asked for
                continue
            verified = {n: a.surplus - a.unverified_surplus for n, a in award.items()}
            for n in "ABCD":
                self.assertLessEqual(verified[n], approved.get(n, F(0)), trial)
                if n in out or n in approved:
                    self.assertEqual(award[n].unverified_surplus, 0, trial)
            waiting = [n for n in "ABCD" if n not in out and n not in approved]
            if not waiting:
                continue
            routes = {d: {n: need[n] for n in waiting if duty[n] == d} for d in {duty[n] for n in waiting}}
            paid = {d: sum((award[n].unverified_surplus for n in m), F(0)) for d, m in routes.items()}
            rooms = [(frozenset(n), need[n]) for n in waiting]
            for n, inside in (("mid", "AB"), ("root", "ABCD")):
                room = r.nodes[n].flow.plan.ordinary - r.nodes[n].flow.refill - sum(verified[k] for k in inside)
                rooms.append((frozenset(inside) & frozenset(waiting), room))
            tightest = {}
            for g, v in rooms:
                if g:
                    tightest[g] = min(v, tightest.get(g, v))
            full = list(bottlenecks(paid, routes, list(tightest.items()), waiting))
            for d, m in routes.items():
                self.assertLessEqual(paid[d], max(m.values()), trial)
                if paid[d] < max(m.values()):
                    self.assertTrue(any(forced[d] >= 0 and all(paid[s] <= paid[d] for s, v in forced.items() if v > 0)
                                        for forced in full), (trial, paid, routes, tightest))
            seen["compared"] += 1
            seen["several routes"] += any(len(m) > 1 for m in routes.values())
        self.assertGreater(min(seen.values()), 30, seen)


# -- a refused increase, a failed reassessment ------------------------------------------------------


class Refusals(unittest.TestCase):
    KEY = (("A", "a"), W, "A/a:request")

    def start(self, through=2):
        tree = HolonTree(Holon("root", (Holon("A"), Holon("B")), commons(62)))
        authority = tree.topology.nodes["root"].authority
        authority.review(*self.KEY, F(1), evidence(1), REVIEWERS, REVIEW_VOTES, 0, valid_through=through)
        x = {"A": NodeRoundInput((person("a", 0, 0, 4),)), "B": NodeRoundInput((person("b", 0, 0, 4),))}
        return tree, authority, x

    def rounds(self, tree, x, n):
        return [got(tree.run_round(r, steady(tree, x, r, "root")), "A", "B") for r in range(1, n + 1)]

    def test_the_unsupported_increase_does_not_wait_either(self):
        # A keeps 1 verified. Its other 3 were refused, so all the rest is B's.
        tree, authority, x = self.start()
        authority.appeal(*self.KEY, F(4), evidence(4, False), LATER, LATER_VOTES, 1, valid_through=9)
        self.assertEqual(self.rounds(tree, x, 2), [(1, 1), (1, 1)])

    def test_when_the_approval_lapses_the_refusal_stands(self):
        tree, authority, x = self.start(through=1)
        authority.appeal(*self.KEY, F(4), evidence(4, False), LATER, LATER_VOTES, 1, valid_through=9)
        self.assertEqual(self.rounds(tree, x, 2), [(1, 1), (0, 2)])

    def test_a_supported_appeal_lifts_the_refusal(self):
        tree, authority, x = self.start(through=1)
        authority.appeal(*self.KEY, F(4), evidence(4, False), LATER, LATER_VOTES, 1, valid_through=1)
        later = [VerifierProfile(i) for i in "UV"]
        authority.appeal(*self.KEY, F(4), evidence(2), later, [PanelVote(i, True) for i in "UV"], 2, valid_through=9)
        self.assertEqual(self.rounds(tree, x, 2), [(1, 1), (2, 0)])

    def test_a_failed_reassessment_changes_nothing(self):
        # Otherwise anyone could end an approval, or block the next request, by asking for a review nobody supports.
        for through, then in ((2, (1, 1)), (1, (1, 1))):
            tree, authority, x = self.start(through)
            d = authority.reassess("A/a:request", evidence(0, False), LATER, LATER_VOTES, 1)
            self.assertEqual((d.status.value, d.reassessment), ("refused", True))
            self.assertEqual(self.rounds(tree, x, 2), [(1, 1), then])


# -- a review covers what had happened by then ------------------------------------------------------


class Reviews(unittest.TestCase):
    def hold(self, last=4):
        tree, x = family(commons(21), {n: (person(n.lower(), 2, 0, 0),) for n in "AB"})
        first = tree.run_round(1, with_shock(x, "root", F(-11, 4)))
        order(tree, first, "root", {"A": F(3, 5)}, exception(5), last=last)
        return tree, with_shock(x, "root", F(-129, 40))

    def test_every_use_after_a_review_needs_another(self):
        tree, x = self.hold()
        for r in (2, 3, 4):
            rep = tree.run_round(r, x)
            (case, late), = tree.review_queue()
            self.assertEqual((case.case_id, late), ("root:withheld:r2", False))
            self.assertIs(tree.run_round(r, x), rep)           # a retry asks for nothing new
            self.assertTrue(rep.nodes["root"].needs_retrospective_review)
            tree.complete_review(case.case_id, f"seen through round {r}", FRESH_VOTES, PANEL)
            self.assertEqual(tree.review_queue(), [])
            with self.assertRaisesRegex(ValueError, "already been reviewed"):
                tree.complete_review(case.case_id, "again", FRESH_VOTES, PANEL)
        self.assertEqual(sum(v.case_id == "root:withheld:r2" for v in tree.reviews), 3)

    def test_lateness_runs_from_the_first_use_not_yet_reviewed(self):
        tree, x = self.hold(last=9)
        tree.run_round(2, x)
        tree.complete_review("root:withheld:r2", "seen", FRESH_VOTES, PANEL)
        late = [(tree.run_round(r, x), tree.review_queue()[0][1])[1] for r in range(3, 8)]
        wait = tree.review_queue()[0][0].due_after(3) - 3
        self.assertEqual(late, [r > 3 + wait for r in range(3, 8)])
        self.assertIn(True, late)

    def test_a_second_unconfirmed_claimant_is_not_covered_by_the_first_review(self):
        tree = HolonTree(Holon("root", (Holon("A"), Holon("B")), commons(100)))
        both = (person("a", 2, 0, 0, True), person("b", 2, 0, 0, True))
        x = {"A": NodeRoundInput(both)}
        recognize(tree, x)
        tree.run_round(1, {"A": NodeRoundInput((person("a", 4, 0, 0, True), both[1]))})
        (case, _), = tree.review_queue()
        tree.complete_review(case.case_id, "a can wait", VOTES, PANEL)
        self.assertEqual(tree.review_queue(), [])
        tree.run_round(2, {"A": NodeRoundInput((person("a", 4, 0, 0, True), person("b", 5, 0, 0, True)))})
        (again, late), = tree.review_queue()
        self.assertEqual((again.case_id, late), (case.case_id, False))
        tree.complete_review(case.case_id, "b can wait too", VOTES, PANEL)
        tree.run_round(3, {"A": NodeRoundInput((person("a", 4, 0, 0, True), both[1]))})
        self.assertEqual(tree.review_queue(), [])              # nothing new about a
        tree.run_round(4, {"A": NodeRoundInput((person("a", 6, 0, 0, True), both[1]))})
        self.assertEqual(len(tree.review_queue()), 1)          # a now says it needs more

    def test_a_second_order_set_aside_is_not_covered_by_the_first_review(self):
        people = {n: (person(n.lower(), 2, 0, 0),) for n in "AB"}
        tree, x = family(commons(21), people, {"A": commons(20)})
        first = tree.run_round(1, with_shock(with_shock(x, "root", F(-11, 4)), "A", F(-15, 4)))
        order(tree, first, "root", {"A": 1}, name="one")
        step = lambda r: with_shock(with_shock(x, "root", F(-11, 4)), "A", F(-15, 4))          # noqa: E731
        self.assertIn("one", tree.run_round(2, step(2)).nodes["root"].panel_order_set_aside)
        case = next(c for c, _ in tree.review_queue() if c.kind is CaseKind.ORDER_SET_ASIDE)
        tree.complete_review(case.case_id, "seen", FRESH_VOTES, PANEL)
        order(tree, first, "root", {"A": 1}, first=3, last=4, name="two")
        self.assertIn("two", tree.run_round(3, step(3)).nodes["root"].panel_order_set_aside)
        self.assertIn(("root", CaseKind.ORDER_SET_ASIDE), kinds(tree))
        tree.complete_review(case.case_id, "seen", FRESH_VOTES, PANEL)
        tree.run_round(4, step(4))
        self.assertNotIn(("root", CaseKind.ORDER_SET_ASIDE), kinds(tree))


# -- everything at once ------------------------------------------------------------------------------


class RandomCombinations(unittest.TestCase):
    def test_no_rule_breaks_when_orders_are_combined_at_random(self):
        seen = Counter()
        for seed in range(250):
            broken, exercised = play(seed)
            self.assertEqual(broken, [], f"seed {seed}")
            seen += exercised
        for what in ("exception used", "exception displaced a verified need", "orders nested", "order set aside",
                     "one loss, nested holons", "one loss, separate holons", "approved cut", "amendment",
                     "waits: no registered loss", "waits: no approval", "waits: ceiling", "waits: not in force"):
            self.assertGreater(seen[what], 0, what)


if __name__ == "__main__":
    unittest.main(verbosity=2)
