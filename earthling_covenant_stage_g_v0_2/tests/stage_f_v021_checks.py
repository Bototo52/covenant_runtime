"""Causal independence of review (Gate v1.3, Amendment 5 section 5).

Run with python3 -B -m unittest tests.stage_f_v021_checks. The scenes are in tests/stage_f_v021_fixtures.py.
"""
from fractions import Fraction as F
from itertools import combinations
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from stage_f import causation
from stage_f.attribution import Transfer
from stage_f.causation import TRANSFERRED, WITHHELD, Inquiry
from stage_f.holon import CaseKind
from stage_f.ledger import MODEL_VERSION
from tests.stage_f_fixtures import PANEL, REVIEW_PANEL
from tests.stage_f_v021_fixtures import OUTSIDE, PANELS, ROSTER, scene, votes

HOLD, CUT = CaseKind.WITHHELD, CaseKind.REALLOCATION_CUT
SIXTH = F(1, 6)


def barred(s, node, kind):
    """The orders whose own panel is refused this review, and whether an outside panel is refused."""
    return {o for o, p in PANELS.items() if s.barred(node, kind, p)}, s.barred(node, kind, OUTSIDE)


class RulingTable(unittest.TestCase):
    """The six rows of the approved regression table."""

    def test_child_and_root_hold_charged_to_m(self):
        s = scene("hold-a", "root-holds-c")
        self.assertEqual(s.awards(), (F(1, 2), F(5, 6), F(1, 2)))
        self.assertEqual((s.tree.loss_usage("L"), s.tree.loss_usage("M")), (0, SIXTH))
        self.assertEqual(barred(s, "root", HOLD), ({"hold-a", "root-holds-c"}, False))
        self.assertFalse(s.barred("root", HOLD, PANELS["mid-moves"]))            # the intermediate panel filed nothing

    def test_all_three_orders(self):
        s = scene("hold-a", "mid-moves", "root-holds-c")
        self.assertEqual(s.awards(), (F(1, 2), F(5, 6), F(1, 2)))
        self.assertEqual((s.tree.loss_usage("L"), s.tree.loss_usage("M")), (0, SIXTH))
        # The hold on C: the intermediate order never produces it, so its panel stays eligible.
        self.assertEqual(barred(s, "root", HOLD), ({"hold-a", "root-holds-c"}, False))
        self.assertEqual(s.record("root", HOLD)["contributing_orders"], ["hold-a", "root-holds-c"])

    def test_zero_debit_gives_no_exemption(self):
        for orders in (("hold-a", "root-holds-c"), ("hold-a", "mid-moves", "root-holds-c")):
            with self.subTest(orders=orders):
                s = scene(*orders)
                a = s.report.nodes["A"]
                self.assertEqual((s.tree.loss_usage("L"), a.kept_back, a.exception_cost), (0, 0, 0))
                for node, kind in (("root", HOLD), ("A", CUT)):
                    self.assertTrue(s.barred(node, kind, PANELS["hold-a"]))
                    self.assertIn("hold-a", s.record(node, kind)["contributing_orders"])

    def test_unrelated_sibling_order_stays_eligible(self):
        s = scene("hold-a", "root-holds-c", "side-moves", shape="sibling")
        self.assertEqual(s.applied(), ("hold-a", "root-holds-c", "side-moves"))
        self.assertEqual(barred(s, "root", HOLD), ({"hold-a", "root-holds-c"}, False))
        self.assertEqual(barred(s, "A", CUT), ({"hold-a", "root-holds-c"}, False))
        # And the other way: the sibling's own cut is not the child's to answer for.
        self.assertEqual(barred(s, "D", CUT), ({"root-holds-c", "side-moves"}, False))
        t = scene("hold-a", "mid-moves", "side-moves", shape="sibling")
        self.assertEqual(barred(t, "A", CUT), ({"hold-a", "mid-moves"}, False))
        self.assertEqual(barred(t, "D", CUT), ({"side-moves"}, False))

    def test_independent_replacement_panel_may_review(self):
        for orders in (("hold-a", "root-holds-c"), ("hold-a", "mid-moves", "root-holds-c"), ("hold-a", "mid-holds-a")):
            s = scene(*orders)
            for case in s.cases():
                with self.subTest(orders=orders, case=case.case_id):
                    done = s.tree.complete_review(case.case_id, "independent", OUTSIDE, ROSTER)
                    self.assertEqual(set(done.voters), set(REVIEW_PANEL))
            self.assertEqual(s.cases(), [])

    def test_two_sufficient_orders_are_both_barred(self):
        # The same transfer. With the child's hold in place, the intermediate order and the root order each
        # move A's sixth to B without the other. Removing either one alone changes nothing.
        s = scene("hold-a", "mid-moves", "root-holds-c")
        for without in ("mid-moves", "root-holds-c"):
            other = scene(*(o for o in s.orders if o != without))
            self.assertEqual(other.report.nodes["A"].reallocation_cuts[0][:2], ("a", SIXTH))
        self.assertEqual(barred(s, "A", CUT), ({"hold-a", "mid-moves", "root-holds-c"}, False))
        found = s.record("A", CUT)["determination"][0]
        self.assertEqual(found["contributing"], ["hold-a", "mid-moves", "root-holds-c"])
        root = next(w for w in found["witnesses"] if w["order"] == "root-holds-c")
        self.assertEqual(root["others_present"], ["hold-a"])                     # shown with the other one absent
        # The same hold. Two exceptions at different tiers each keep A's sixth back for the same loss.
        h = scene("hold-a", "mid-holds-a")
        self.assertEqual((h.awards(), h.tree.loss_usage("L")), ((F(1, 2), F(2, 3), F(2, 3)), SIXTH))
        for node in ("A", "mid"):
            self.assertEqual(barred(h, node, HOLD), ({"hold-a", "mid-holds-a"}, False))


class Consequences(unittest.TestCase):
    def test_mitigating_order_stays_eligible(self):
        # Added to the root order alone, the intermediate order removes C's cut. It never produces the hold.
        s = scene("hold-a", "mid-moves", "root-holds-c")
        found = s.record("root", HOLD)["determination"][0]
        self.assertEqual(found["examined"], ["hold-a", "mid-moves", "root-holds-c"])
        self.assertNotIn("mid-moves", found["contributing"])
        self.assertEqual(scene("root-holds-c").awards()[2], F(1, 2))
        self.assertEqual(scene("mid-moves", "root-holds-c").awards()[2], F(2, 3))
        self.assertFalse(s.barred("root", HOLD, PANELS["mid-moves"]))

    def test_section_1_overlap_still_bars_without_a_causal_finding(self):
        # Section 5 adds to the exclusions of sections 1 and 2. It never removes one.
        # The child keeps a third back, and the root's order moves half of that to B. The root's order only
        # reduces what is withheld from A, yet it overlaps A's reduction, so its panel may not review the hold.
        s = scene("hold-a", "root-holds-c", hold=F(1, 3))
        self.assertEqual((s.awards(), s.tree.loss_usage("L"), s.tree.loss_usage("M")),
                         ((F(1, 3), F(5, 6), F(1, 2)), SIXTH, SIXTH))
        rec = s.record("A", HOLD)
        self.assertEqual(rec["determination"][0]["contributing"], ["hold-a"])
        self.assertEqual(rec["contributing_orders"], ["hold-a"])
        self.assertEqual(rec["overlap_excluded_orders"], ["root-holds-c"])
        self.assertEqual(barred(s, "A", HOLD), ({"hold-a", "root-holds-c"}, False))
        # An ordinary order at A asks for the cut the intermediate order makes. Alone it changes nothing, so
        # the subset test does not name it. It directed the same reduction, so its panel is barred all the same.
        self.assertEqual(scene("low-a").awards(), (F(2, 3),) * 3)
        s = scene("low-a", "mid-moves")
        self.assertEqual((s.awards(), s.applied()), ((F(1, 2), F(5, 6), F(2, 3)), ("low-a", "mid-moves")))
        rec = s.record("A", CUT)
        self.assertEqual(rec["determination"][0]["contributing"], ["mid-moves"])
        self.assertEqual(rec["contributing_orders"], ["mid-moves"])
        self.assertEqual(rec["overlap_excluded_orders"], ["low-a"])
        self.assertEqual(rec["precautionary_orders"], [])
        self.assertEqual(barred(s, "A", CUT), ({"low-a", "mid-moves"}, False))

    def test_physical_accounting_is_unchanged(self):
        expect = {
            (): ((F(2, 3),) * 3, 0, 0, ()),
            ("root-holds-c",): ((F(2, 3), F(5, 6), F(1, 2)), 0, 0, (("root", "root-holds-c", "c", "b"),)),
            ("mid-moves",): ((F(1, 2), F(5, 6), F(2, 3)), 0, 0, (("mid", "mid-moves", "a", "b"),)),
            ("mid-moves", "root-holds-c"): ((F(2, 3),) * 3, 0, 0, ()),
            ("hold-a",): ((F(1, 2), F(2, 3), F(2, 3)), SIXTH, 0, ()),
            ("hold-a", "root-holds-c"): ((F(1, 2), F(5, 6), F(1, 2)), 0, SIXTH, (("mid", "root-holds-c", "a", "b"),)),
            ("hold-a", "mid-moves"): ((F(1, 2), F(5, 6), F(2, 3)), 0, 0, (("mid", "mid-moves", "a", "b"),)),
            ("hold-a", "mid-moves", "root-holds-c"): ((F(1, 2), F(5, 6), F(1, 2)), 0, SIXTH,
                                                      (("mid", "mid-moves", "a", "b"),)),
        }
        for orders, (awards, lost_l, lost_m, journal) in expect.items():
            with self.subTest(orders=orders):
                s = scene(*orders)
                t = s.tree
                moved = tuple((n, oid, d[1], r[1]) for n, node in s.report.nodes.items()
                              for oid, d, r, amount in node.record.payload["preservation_transfers"] if amount == SIXTH)
                self.assertEqual((s.awards(), moved), (awards, journal))
                self.assertEqual(t.loss_usage("L") if "L" in t.losses else 0, lost_l)
                self.assertEqual(t.loss_usage("M") if "M" in t.losses else 0, lost_m)
                self.assertEqual(t.problems(t.checkpoint()), [])

    def test_ledger_keeps_three_separate_records(self):
        s = scene("hold-a", "root-holds-c")
        hold, cut = s.record("root", HOLD), s.record("A", CUT)
        # Where it was accounted for: the root's exception and loss M, and the transfer at the intermediate tier.
        self.assertEqual(hold["accounting_jurisdiction"],
                         {"holon": "root", "order": "root-holds-c", "loss": "M", "kept_back": SIXTH, "debit": SIXTH})
        self.assertEqual(cut["accounting_jurisdiction"],
                         {"transfers": [["mid", "root-holds-c", ["A", "a"], ["B", "b"], SIXTH]]})
        # Which decisions produced it: the child's order too, although nothing is charged to it.
        self.assertEqual(hold["contributing_orders"], ["hold-a", "root-holds-c"])
        self.assertEqual(cut["contributing_orders"], ["hold-a", "root-holds-c"])
        # Who may therefore not review it: both panels, and nobody from the intermediate or outside panels.
        for rec in (hold, cut):
            out = set(rec["review_exclusions"])
            self.assertTrue({"P1", "P2", "P9", "P10"} <= out)
            self.assertFalse(out & {"X1", "X2", "R1", "R2"})
            self.assertFalse(rec["escalated"])
        # The exclusions on record are the ones enforced.
        for node, kind, rec in (("root", HOLD, hold), ("A", CUT, cut)):
            live = s.tree.review_eligibility(s.case(node, kind).case_id, ROSTER)
            self.assertEqual(set(live["barred"]), set(rec["review_exclusions"]))
        self.assertEqual(MODEL_VERSION, "stage_f_v0.25")
        self.assertEqual(s.tree.problems(s.tree.checkpoint()), [])

    def test_each_finding_can_be_reproduced_from_its_record(self):
        s = scene("hold-a", "mid-moves", "root-holds-c")
        names = {"A": "a", "B": "b", "C": "c"}

        def measured(orders, claimant):
            """Read the cut, the part withheld and the part transferred from a fresh settlement's public report."""
            other = scene(*orders)
            node = other.report.nodes
            cut = F(2, 3) - node[claimant].delivered_total
            moved = sum((amount for n in node.values() for _, d, _, amount in n.record.payload["preservation_transfers"]
                         if d == (claimant, names[claimant])), F(0))
            return [cut, cut - moved, moved]

        checked = 0
        for node, kind in (("root", HOLD), ("A", CUT)):
            for found in s.record(node, kind)["determination"]:
                claimant, index = found["claimant"][0], 1 if kind is HOLD else 2
                self.assertEqual([w["order"] for w in found["witnesses"]], found["contributing"])
                for w in found["witnesses"]:
                    self.assertEqual(measured(w["others_present"], claimant), w["without"])
                    self.assertEqual(measured([*w["others_present"], w["order"]], claimant), w["with"])
                    self.assertTrue(w["with"][0] > w["without"][0] or w["with"][index] > w["without"][index])
                    checked += 1
                # And the orders found not to contribute fail the test in every subset of the others.
                for order in set(found["examined"]) - set(found["contributing"]):
                    rest = [o for o in found["examined"] if o != order]
                    for size in range(len(rest) + 1):
                        for others in combinations(rest, size):
                            a, b = measured(others, claimant), measured([*others, order], claimant)
                            self.assertFalse(b[0] > a[0] or b[index] > a[index])
                            checked += 1
        self.assertEqual(checked, 9)

    def test_findings_in_random_trees_reproduce_by_a_separate_route(self):
        from tests.random_causal import check
        seen = 0
        for seed in range(60):
            broken, counts = check(seed)
            self.assertEqual(broken, [])
            seen += counts["witnesses"]
        self.assertGreater(seen, 50)

    def test_referral_interactions_count(self):
        # With the intermediate order also on file, the root order takes effect only because the child's does.
        # The child's panel is therefore barred from the review of D's cut in another branch.
        s = scene("hold-a", "mid-moves", "root-holds-c", "side-moves", shape="sibling")
        self.assertEqual(len(s.applied()), 4)
        found = s.record("D", CUT)["determination"][0]
        child = next(w for w in found["witnesses"] if w["order"] == "hold-a")
        self.assertEqual(child["others_present"], ["mid-moves", "root-holds-c"])
        self.assertEqual(barred(s, "D", CUT), ({"hold-a", "root-holds-c", "side-moves"}, False))


class PanelExhaustion(unittest.TestCase):
    def test_exhaustion_authorizes_nobody_and_the_automatic_division_returns(self):
        s = scene("hold-a", "root-holds-c", last=6)
        t = s.tree
        involved = {m.member_id for o in ("hold-a", "root-holds-c") for m in PANELS[o]}
        settled = {n: tuple(r.entry_hash for r in chain) for n, chain in t.state.records.items()}
        recognized = {n: s.report.nodes[n].awards[n.lower()].recognized for n in "ABC"}
        for case in s.cases():
            status = t.review_eligibility(case.case_id, involved)
            self.assertEqual((status["eligible"], status["exhausted"]), ((), True))
            for pair in combinations(sorted(involved), 2):
                with self.assertRaises(PermissionError):                         # exhaustion never permits self-review
                    t.complete_review(case.case_id, "nobody else is left", votes(*pair), involved)
        self.assertEqual(len(s.cases()), 2)
        # Nobody reviews. Every contributing order waits, including the one charged nothing.
        for r in (3, 4):
            rep = s.run(r)
            self.assertEqual(s.awards(), (F(2, 3),) * 3)
            for n in ("A", "root"):
                self.assertIsNone(rep.nodes[n].panel_order_applied)
                self.assertIn("overdue", rep.nodes[n].panel_order_set_aside)
            self.assertEqual({n: rep.nodes[n].awards[n.lower()].recognized for n in "ABC"}, recognized)
            self.assertFalse(any(n.breach is not None and n.breach.caused_by_harvest for n in rep.nodes.values()))
        self.assertEqual({n: tuple(r.entry_hash for r in chain[:2]) for n, chain in t.state.records.items()}, settled)
        self.assertEqual(t.problems(t.checkpoint()), [])
        self.assertEqual((t.loss_usage("L"), t.loss_usage("M")), (0, SIXTH))    # nothing further is charged
        # An independent panel completes the reviews, and the orders act again.
        for case in s.cases():
            self.assertTrue(t.review_eligibility(case.case_id, involved)["exhausted"])
            self.assertFalse(t.review_eligibility(case.case_id, ROSTER)["exhausted"])
        again = scene("hold-a", "root-holds-c", last=6, rounds=5,
                      reviews=[(4, "A", CUT, OUTSIDE), (4, "root", HOLD, OUTSIDE)])
        self.assertEqual(again.reports[4].nodes["root"].panel_order_applied, None)
        self.assertEqual(again.awards(), (F(1, 2), F(5, 6), F(1, 2)))
        self.assertEqual(again.applied(), ("hold-a", "root-holds-c"))

    def test_unknown_case_and_roster_of_outsiders(self):
        s = scene("hold-a", "root-holds-c")
        with self.assertRaises(ValueError):
            s.tree.review_eligibility("no-such-case", ROSTER)
        status = s.tree.review_eligibility(s.case("root", HOLD).case_id, REVIEW_PANEL)
        self.assertEqual((set(status["eligible"]), status["exhausted"]), (set(REVIEW_PANEL), False))


class Overflow(unittest.TestCase):
    def test_limit_never_presumes_independence(self):
        with patch.object(causation, "LIMIT", 2):
            s = scene("hold-a", "mid-moves", "root-holds-c")
            rec = s.record("root", HOLD)
            self.assertTrue(rec["escalated"])
            self.assertEqual(rec["contributing_orders"], [])
            self.assertEqual(rec["overlap_excluded_orders"], [])
            self.assertEqual(rec["precautionary_orders"], ["hold-a", "mid-moves", "root-holds-c"])
            self.assertEqual(rec["determination"][0]["witnesses"], [])           # no subset test was run
            self.assertEqual(barred(s, "root", HOLD), ({"hold-a", "mid-moves", "root-holds-c"}, False))
            self.assertEqual(s.awards(), (F(1, 2), F(5, 6), F(1, 2)))
        with patch.object(causation, "LIMIT", 3):
            s = scene("hold-a", "mid-moves", "root-holds-c")
            self.assertFalse(s.record("root", HOLD)["escalated"])
            self.assertFalse(s.barred("root", HOLD, PANELS["mid-moves"]))

    def test_pilot_limit_is_twelve(self):
        self.assertEqual(causation.LIMIT, 12)
        k = ("x", "x")
        orders = {f"h{i:02d}": SimpleNamespace(order_id=f"o{i:02d}", loss_id=None) for i in range(13)}
        actual = SimpleNamespace(auto={k: F(1)}, paid={k: F(0)}, transfers=())

        def refuse(_):
            raise AssertionError("no settlement may be attempted above the limit")

        found = Inquiry(orders, refuse, actual).find(k, WITHHELD)
        self.assertTrue(found.escalated)
        self.assertEqual(len(found.contributing), 13)
        twelve = dict(list(orders.items())[:12])
        calls = []

        def settle(holons):
            calls.append(holons)
            return SimpleNamespace(auto={k: F(1)}, paid={k: F(0) if "h00" in holons else F(1)}, transfers=())

        found = Inquiry(twelve, settle, actual).find(k, WITHHELD)
        self.assertEqual((found.escalated, found.contributing, found.configurations), (False, ("o00",), 4096))
        self.assertEqual(len(calls), 4095)                                       # the round itself is not settled twice


class SubsetTest(unittest.TestCase):
    """The definition by itself, on settlements written out by hand."""
    K = ("x", "x")

    def inquiry(self, names, outcome, holon=lambda n: "h-" + n):
        """`outcome(orders in force)` gives (paid, transferred) for the claimant, whose automatic share is 1."""
        back = {holon(n): n for n in names}
        orders = {h: SimpleNamespace(order_id=n) for h, n in back.items()}

        def settle(holons):
            paid, moved = outcome(frozenset(back[h] for h in holons))
            moves = (Transfer("root", "o", self.K, ("y", "y"), F(moved)),) if moved else ()
            return SimpleNamespace(auto={self.K: F(1)}, paid={self.K: F(paid)}, transfers=moves)

        return Inquiry(orders, settle, settle(frozenset(orders)))

    def test_one_at_a_time_would_miss_two_sufficient_orders(self):
        q = self.inquiry("ab", lambda s: (0 if s else 1, 0))
        full = frozenset(q.orders)
        for n in full:                                                           # removing either changes nothing
            self.assertEqual(causation.measure(q.settled(full - {n}), self.K), causation.measure(q.settled(full), self.K))
        self.assertEqual(q.find(self.K, WITHHELD).contributing, ("a", "b"))

    def test_jointly_necessary_orders(self):
        q = self.inquiry("ab", lambda s: (0 if len(s) == 2 else 1, 0))
        self.assertEqual(q.find(self.K, WITHHELD).contributing, ("a", "b"))

    def test_order_that_only_reduces_the_cut_stays_eligible(self):
        q = self.inquiry("ab", lambda s: (F(1, 2) if s == {"a", "b"} else 0 if "a" in s else 1, 0))
        found = q.find(self.K, WITHHELD)
        self.assertEqual((found.contributing, found.amount), (("a",), F(1, 2)))

    def test_conversion_into_withholding_counts(self):
        # a alone transfers the cut. With b, the same cut is withheld.
        q = self.inquiry("ab", lambda s: (0, 0 if "b" in s else 1) if "a" in s else (1, 0))
        self.assertEqual(q.find(self.K, WITHHELD).contributing, ("a", "b"))
        # The reverse conversion is not a contribution to a withholding, only to a transfer.
        r = self.inquiry("ab", lambda s: (0, 1 if "b" in s else 0) if "a" in s else (1, 0))
        self.assertEqual(r.find(self.K, WITHHELD).contributing, ("a",))
        self.assertEqual(r.find(self.K, TRANSFERRED).contributing, ("a", "b"))

    def test_increase_counts(self):
        q = self.inquiry("ab", lambda s: (1 - F(len(s), 4), 0))
        self.assertEqual(q.find(self.K, WITHHELD).contributing, ("a", "b"))

    def test_order_with_no_effect_stays_eligible(self):
        q = self.inquiry("abc", lambda s: (0 if "a" in s else 1, 0))
        found = q.find(self.K, WITHHELD)
        self.assertEqual((found.contributing, found.examined, found.configurations), (("a",), ("a", "b", "c"), 8))

    def test_no_order_is_left_out_as_unrelated(self):
        # c alone is enough. If c were held in place as unrelated, a's part would be hidden.
        q = self.inquiry("abc", lambda s: (0 if s & {"a", "c"} else 1, 0))
        found = q.find(self.K, WITHHELD)
        self.assertEqual((found.examined, found.contributing), (("a", "b", "c"), ("a", "c")))

    def test_naming_and_filing_order_do_not_matter(self):
        rule = lambda s: (0 if ("a" in s and "b" in s) or "c" in s else 1, 0)
        first = self.inquiry("abcd", rule).find(self.K, WITHHELD)
        again = self.inquiry("dcba", rule, holon=lambda n: "zyxw"["abcd".index(n)]).find(self.K, WITHHELD)
        self.assertEqual((first.contributing, first.witnesses), (again.contributing, again.witnesses))
        self.assertEqual(first.contributing, ("a", "b", "c"))


if __name__ == "__main__":
    unittest.main()
