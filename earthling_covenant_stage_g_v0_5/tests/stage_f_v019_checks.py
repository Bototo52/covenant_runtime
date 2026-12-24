"""Stage F v0.19 (Amendment 5) checks: parent reassignment Option A + qualification, partial cross-review
overlaps, disjoint-loss sibling review eligibility, and operating-claim source eligibility guard.
    PYTHONPATH=. python3 -B -m unittest -v tests.stage_f_v019_checks
"""
from fractions import Fraction as F
import unittest
from unittest.mock import patch

from stage_b.verification import PanelVote
from stage_f.coupling import ContinuityException, HolonTree, InvariantError
from stage_f.holon import CaseKind, SHORTAGES
from tests.stage_f_fixtures import (
    APPEAL_VOTES, FRESH_VOTES, PANEL, REGISTRAR_VOTES, REVIEW_PANEL, REVIEW_VOTES, VOTES,
    Holon, NodeRoundInput, backed, commons, family, got, person, recognize, with_shock,
)

PARENT_VOTES = tuple(PanelVote(n, True) for n in ("X1", "X2"))
EXTRA_ROSTER = PANEL | REVIEW_PANEL | {"X1", "X2", "Y1", "Y2", "Z1", "Z2"}


class ParentReassignment(unittest.TestCase):
    """Amendment 5 §2: Option A with qualification for additional exception deprivation."""

    def _setup(self):
        people = {"A": (person("holder", 2, 0, 0),), "B": (person("receiver", 2, 0, 0),)}
        t, x = family(commons(20 + F(3, 2)), people, {n: commons(21) for n in people})
        data = with_shock(x, "root", F(3, 2) - F(15, 4))
        for n in people:
            data = with_shock(data, n, F(3, 4) - (21 - F(3, 4)) * F(3, 16))
        opening = t.run_round(1, data)
        self.assertEqual(got(opening, "A", "B"), (F(3, 4), F(3, 4)))
        cases = {n: next(c.case_id for c in opening.nodes[n].open_cases if c.kind in SHORTAGES) for n in ("A", "B", "root")}
        return t, x, cases

    def test_parent_reassignment_option_a_exact_accounting(self):
        t, x, cases = self._setup()
        e = ContinuityException(F(5), "prevent greater loss", "winter", "lab", True, True,
                                APPEAL_VOTES, PANEL, loss_id="L")
        t.issue_panel_order("hold", cases["A"], {("A", "holder"): F(1, 2)}, "preservation",
                            VOTES, PANEL, 2, 2, backed(t, e, "A"))
        t.issue_panel_order("parent", cases["root"], {("A", "holder"): F(1, 2), ("B", "receiver"): F(1)},
                            "priority", PARENT_VOTES, EXTRA_ROSTER, 2, 2)
        r = t.run_round(2, x)
        self.assertEqual(t.problems(t.checkpoint()), [])
        self.assertEqual(got(r, "A", "B"), (F(1, 2), F(1)))
        self.assertEqual(r.nodes["root"].flow.step.extraction, F(3, 2))
        self.assertEqual(r.nodes["A"].kept_back, 0)
        self.assertEqual(r.nodes["A"].exception_cost, 0)
        self.assertEqual(t.loss_usage("L"), 0)
        self.assertEqual(r.nodes["A"].reallocation_cuts, (("holder", F(1, 4), ("parent",)),))
        cuts = [c for c, _ in t.review_queue() if c.kind in (CaseKind.WITHHELD, CaseKind.REALLOCATION_CUT)]
        self.assertEqual([(c.node_id, c.kind, c.due_after(2)) for c in cuts],
                         [("A", CaseKind.REALLOCATION_CUT, 2)])
        for barred_panel in (PARENT_VOTES, VOTES):
            with self.assertRaises(PermissionError):
                t.complete_review(cuts[0].case_id, "attempted self-review", barred_panel, EXTRA_ROSTER)
        t.complete_review(cuts[0].case_id, "independent review", FRESH_VOTES, EXTRA_ROSTER)
        self.assertEqual([c for c, _ in t.review_queue() if c.kind is CaseKind.REALLOCATION_CUT], [])

    def test_parent_reassignment_qualification_partial_additional_deprivation(self):
        t, x, cases = self._setup()
        e = ContinuityException(F(5), "prevent greater loss", "winter", "lab", True, True,
                                APPEAL_VOTES, PANEL, loss_id="L")
        t.issue_panel_order("hold", cases["A"], {("A", "holder"): F(1, 2)}, "preservation",
                            VOTES, PANEL, 2, 2, backed(t, e, "A"))
        t.issue_panel_order("parent", cases["root"], {("A", "holder"): F(5, 8), ("B", "receiver"): F(7, 8)},
                            "partial priority", PARENT_VOTES, EXTRA_ROSTER, 2, 2)
        r = t.run_round(2, x)
        self.assertEqual(t.problems(t.checkpoint()), [])
        self.assertEqual(got(r, "A", "B"), (F(1, 2), F(7, 8)))
        self.assertEqual(r.nodes["root"].flow.step.extraction, F(11, 8))
        self.assertEqual(r.nodes["A"].kept_back, F(1, 8))
        self.assertEqual(r.nodes["A"].exception_cost, F(1, 8))
        self.assertEqual(t.loss_usage("L"), F(1, 8))
        self.assertEqual(r.nodes["A"].reallocation_cuts, (("holder", F(1, 8), ("parent",)),))
        cuts = {c.kind: c for c, _ in t.review_queue() if c.kind in (CaseKind.WITHHELD, CaseKind.REALLOCATION_CUT)}
        self.assertEqual(set(cuts), {CaseKind.WITHHELD, CaseKind.REALLOCATION_CUT})
        for case in cuts.values():
            for barred_panel in (PARENT_VOTES, VOTES):
                with self.assertRaises(PermissionError):
                    t.complete_review(case.case_id, "barred", barred_panel, EXTRA_ROSTER)
            t.complete_review(case.case_id, "independent", FRESH_VOTES, EXTRA_ROSTER)
        self.assertEqual([c for c, _ in t.review_queue() if c.kind in (CaseKind.WITHHELD, CaseKind.REALLOCATION_CUT)], [])

    def test_neutral_parent_leaves_full_child_exception_accounted(self):
        t, x, cases = self._setup()
        e = ContinuityException(F(5), "prevent greater loss", "winter", "lab", True, True,
                                APPEAL_VOTES, PANEL, loss_id="L")
        t.issue_panel_order("hold", cases["A"], {("A", "holder"): F(1, 2)}, "preservation",
                            VOTES, PANEL, 2, 2, backed(t, e, "A"))
        t.issue_panel_order("parent", cases["root"], {("A", "holder"): F(3, 4), ("B", "receiver"): F(3, 4)},
                            "neutral parent", PARENT_VOTES, EXTRA_ROSTER, 2, 2)
        r = t.run_round(2, x)
        self.assertEqual(got(r, "A", "B"), (F(1, 2), F(3, 4)))
        self.assertEqual(r.nodes["root"].flow.step.extraction, F(5, 4))
        self.assertEqual(r.nodes["A"].kept_back, F(1, 4))
        self.assertEqual(t.loss_usage("L"), F(1, 4))
        self.assertEqual(r.nodes["A"].reallocation_cuts, ())


class Amendment5CrossReview(unittest.TestCase):
    """Amendment 5 §1: partial overlaps bar cross-review; sharing a loss ID alone does not."""

    def test_partial_overlap_nested_exceptions_bar_cross_review(self):
        mid = Holon("mid", (Holon("A"), Holon("B")), commons(F(43, 2)))
        t = HolonTree(Holon("root", (mid, Holon("C")), commons(F(43, 2))))
        x = {n: NodeRoundInput((person(n.lower(), 2, 0, 0, n == "C"),)) for n in "ABC"}
        recognize(t, x)
        q = F(3, 2) - 20 * F(3, 16)
        first = t.run_round(1, with_shock(with_shock(x, "root", q), "mid", q))
        self.assertEqual(got(first, "A", "B"), (F(3, 4), F(3, 4)))
        t.register_loss("winter", F(5), "units", "greater loss", ("winter",), 2, "root", "lab", True,
                        REGISTRAR_VOTES, EXTRA_ROSTER)
        cid_mid = next(c.case_id for c in first.nodes["mid"].open_cases if c.kind in SHORTAGES)
        cid_root = next(c.case_id for c in first.nodes["root"].open_cases if c.kind in SHORTAGES)
        ex_m = ContinuityException(F(5), "protect", "winter", "lab", True, True, APPEAL_VOTES, PANEL, loss_id="winter")
        ex_r = ContinuityException(F(5), "protect", "winter", "lab", True, True, APPEAL_VOTES, PANEL, loss_id="winter")
        t.issue_panel_order("order-mid", cid_mid, {("A", "a"): F(3, 4), ("B", "b"): F(1, 2)},
                            "cut B only", VOTES, EXTRA_ROSTER, 2, 4, backed(t, ex_m, "mid"))
        t.issue_panel_order("order-root", cid_root, {("A", "a"): F(5, 8), ("B", "b"): F(1, 2)},
                            "cut A and B", FRESH_VOTES, EXTRA_ROSTER, 2, 4, backed(t, ex_r, "root"))
        r2 = t.run_round(2, x)
        self.assertEqual(got(r2, "A", "B"), (F(5, 8), F(1, 2)))
        self.assertEqual(t.loss_usage("winter"), F(3, 8))
        cases = {c.node_id: c for c, _ in t.review_queue() if c.kind is CaseKind.WITHHELD}
        self.assertEqual(set(cases), {"mid", "root"})
        for c in cases.values():
            for p in (VOTES, FRESH_VOTES):
                with self.assertRaises(PermissionError):
                    t.complete_review(c.case_id, "cross-review blocked", p, EXTRA_ROSTER)
            t.complete_review(c.case_id, "independent review", REVIEW_VOTES, EXTRA_ROSTER)

    def test_disjoint_siblings_sharing_loss_id_can_review_each_other(self):
        t, x = family(commons(100), {"A": (person("a", 2, 0, 0),), "B": (person("b", 2, 0, 0),)},
                      {"A": commons(21), "B": commons(21)})
        first = t.run_round(1, with_shock(with_shock(x, "A", F(-11, 4)), "B", F(-11, 4)))
        self.assertEqual(got(first, "A", "B"), (1, 1))
        t.register_loss("L", F(5), "units", "shared winter", ("doc",), 2, "root", "lab", True,
                        REGISTRAR_VOTES, EXTRA_ROSTER)
        panel_a = tuple(PanelVote(n, True) for n in ("Y1", "Y2"))
        panel_b = tuple(PanelVote(n, True) for n in ("Z1", "Z2"))
        for node, p in (("A", panel_a), ("B", panel_b)):
            cid = next(c.case_id for c in first.nodes[node].open_cases if c.kind in SHORTAGES)
            ex = ContinuityException(F(5), "protect", "doc", "lab", True, True, APPEAL_VOTES, PANEL, loss_id="L")
            t.issue_panel_order(f"ord-{node}", cid, {(node, node.lower()): F(4, 5)},
                                "sibling cut", p, EXTRA_ROSTER, 2, 2, ex)
        r2 = t.run_round(2, x)
        self.assertEqual(got(r2, "A", "B"), (F(4, 5), F(4, 5)))
        self.assertEqual(t.loss_usage("L"), F(2, 5))
        cases = {c.node_id: c for c, _ in t.review_queue() if c.kind is CaseKind.WITHHELD}
        self.assertEqual(set(cases), {"A", "B"})
        with self.assertRaises(PermissionError):
            t.complete_review(cases["A"].case_id, "self", panel_a, EXTRA_ROSTER)
        with self.assertRaises(PermissionError):
            t.complete_review(cases["B"].case_id, "self", panel_b, EXTRA_ROSTER)
        t.complete_review(cases["A"].case_id, "disjoint sibling reviews A", panel_b, EXTRA_ROSTER)
        t.complete_review(cases["B"].case_id, "disjoint sibling reviews B", panel_a, EXTRA_ROSTER)
        self.assertEqual([c for c, _ in t.review_queue() if c.kind is CaseKind.WITHHELD], [])


class SourceEligibilityOperating(unittest.TestCase):
    """Amendment 4 §2.4: exception supply cannot fund operating claims at root or intermediate tier."""

    def _fixture(self, tier):
        people = {"A": (person("a", 2, 0, 0, True),), "B": (person("b", 0, 1, 0),)}
        if tier == "root":
            return family(commons(21), people)
        mid = Holon("mid", tuple(Holon(n, commons=commons()) for n in "AB"), commons(21))
        t = HolonTree(Holon("root", (mid,), commons(100)))
        x = {n: NodeRoundInput(p) for n, p in people.items()}
        recognize(t, x)
        return t, x

    def test_exception_cannot_pay_operating_at_root_or_mid(self):
        for tier in ("root", "mid"):
            with self.subTest(tier=tier):
                t, x = self._fixture(tier)
                cp, state = t.checkpoint(), t.state
                with patch("stage_f.coupling.proportional_fill", return_value={("A", "a"): F(0), ("B", "b"): F(1)}):
                    with self.assertRaises(InvariantError):
                        t.run_round(1, x)
                self.assertEqual((t.checkpoint(), t.state), (cp, state))
                clean = t.run_round(1, x)
                self.assertEqual(got(clean, "A", "B"), (0, 0))
