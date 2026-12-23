"""What an exception needs before it may cost anyone anything: a registered loss, dates, and each holon's approval.

Includes the v0.8 review's sixteen tests, unchanged, from evidence/independent_review_v0_8.
    PYTHONPATH=. python3 -B -m unittest -v tests.test_stage_f_authority
"""
from dataclasses import replace
from fractions import Fraction as F
from pathlib import Path
import sys
import unittest

from stage_b.models import NeedClass
from stage_b.verification import PanelVote, VerifierProfile
from stage_f.holon import CaseKind
from tests.stage_f_fixtures import (
    APPEAL_VOTES, FRESH_VOTES, APPROVAL_VOTES, PANEL, REGISTRAR_VOTES, review_cuts, VOTES, commons, evidence, family, got, person, with_shock,
)
from tests.test_gate_v13_loss_register import exc, place_order
from tests import test_stage_f_interactions as earlier

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evidence" / "independent_review_v0_8"))
from test_v08_approval import Term                                                       # noqa: E402,F401
from test_v08_register import Controls, Register                                         # noqa: E402,F401
from test_amendment2 import Amendments as Amendment2Checks, Controls as Amendment2Controls  # noqa: E402,F401

HALF, HOLD, CAP = F(1, 2), F(2, 5), F(6, 5)
CUT_B = {"A": HALF, "B": F(1, 10)}                             # leaves A alone and takes 0.4 from B


class Case(unittest.TestCase):
    """A and B need 2 each from a shared commons that can give 1. Each gets 0.5."""

    def setUp(self):
        self.tree, self.x = family(commons(21), {n: (person(n.lower(), 2, 0, 0),) for n in "AB"})
        self.first = self.tree.run_round(1, with_shock(self.x, "root", F(-11, 4)))
        self.assertEqual(got(self.first, "A", "B"), (HALF, HALF))

    def register(self, scope="A", cap=CAP, first=2, last=9, name="winter", doc="d1"):
        return self.tree.register_loss(name, cap, "preservation units", "one winter loss", (doc,), first, scope, "lab",
                                       True, REGISTRAR_VOTES, PANEL, last_round=last)

    def approve(self, holon="B", most=HOLD, first=2, last=9, votes=APPROVAL_VOTES, panel=PANEL, by="lab", loss="winter"):
        return self.tree.approve_effect(loss, holon, {(holon, holon.lower()): F(most)}, "it can wait", by, True, votes,
                                        panel, first, last)

    def order(self, terms=CUT_B, cap=CAP, doc="d1", loss=None, first=2, last=2, name="o", **change):
        return place_order(self.tree, self.first, "root", terms, replace(exc(cap, doc, loss), **change), first, last, name)

    reviewed = True                                            # cuts are reviewed on time unless a test says not

    def run_round(self, r):
        if self.reviewed:
            review_cuts(self.tree)
        inputs = earlier.steady(self.tree, self.x, r, "root")
        rep = self.tree.run_round(r, inputs)
        self.assertIs(self.tree.run_round(r, inputs), rep)
        self.assertEqual(self.tree.problems(self.tree.checkpoint()), [])
        return rep

    def waits(self, r, why):
        """The order waits, ordinary preservation goes on, nothing is charged, and a panel is asked."""
        before = self.tree.loss_usage("winter")
        rep = self.run_round(r)
        node = rep.nodes["root"]
        self.assertEqual((got(rep, "A", "B"), node.kept_back, node.panel_order_applied), ((HALF, HALF), 0, None))
        self.assertIn(why, node.panel_order_set_aside)
        self.assertEqual(self.tree.loss_usage("winter"), before)
        self.assertIn(CaseKind.ORDER_SET_ASIDE, [c.kind for c, _ in self.tree.review_queue()])
        return rep

    def applies(self, r):
        rep = self.run_round(r)
        self.assertEqual((got(rep, "A", "B"), rep.nodes["root"].kept_back), ((HALF, F(1, 10)), HOLD))
        return rep


class Jurisdictions(Case):
    def test_with_the_affected_holons_approval_the_order_applies_and_says_who_goes_short(self):
        self.register()
        self.approve()
        self.order()
        rep = self.applies(2)
        self.assertEqual(rep.nodes["root"].exception_affected, ((("B", "b"), HOLD),))
        self.assertEqual(self.tree.loss_usage("winter"), HOLD)
        self.assertIn("'B', 'b'", str(rep.nodes["root"].record.payload["commons"]["exception_used"]))

    def test_registering_the_loss_for_the_whole_tree_does_not_stand_in_for_approval(self):
        self.register("root")
        self.order()
        self.waits(2, "what B would lose")

    def test_the_approval_must_cover_the_size_the_rounds_and_the_loss(self):
        self.register()
        self.register(name="flood", doc="d9")
        self.approve(most=F(39, 100))
        self.order(last=9)
        self.waits(2, "what B would lose")
        self.approve(first=4, last=4)
        self.approve(loss="flood", first=3)
        self.waits(3, "what B would lose")
        self.applies(4)
        self.waits(5, "what B would lose")

    def test_a_holon_can_withdraw_from_the_next_round(self):
        self.register()
        self.approve()
        self.order(last=9)
        self.applies(2)
        self.approve(most=0, first=3)
        self.waits(3, "what B would lose")

    def test_every_affected_holon_must_approve(self):
        self.register()
        self.approve("B")
        self.order({"A": F(3, 10), "B": F(3, 10)}, last=3)
        self.waits(2, "what A would lose")
        self.approve("A", first=3)
        rep = self.run_round(3)
        self.assertEqual((got(rep, "A", "B"), rep.nodes["root"].kept_back), ((F(3, 10), F(3, 10)), HOLD))

    def test_who_may_not_decide_for_the_affected_holon(self):
        self.register()
        seats = lambda who: dict(votes=(PanelVote(who, True), PanelVote("P6", True)), panel=PANEL | {who})  # noqa: E731
        for who in ("b", "B", "a", "A", "lab", "J1", "J2"):    # B, registrant, source, and registration panel
            with self.subTest(who=who), self.assertRaises(PermissionError):
                self.approve(**seats(who), by="clinic")
        for source in ("a", "b", "J1", "P5", " "):
            with self.subTest(source=source), self.assertRaises(PermissionError):
                self.approve(by=source)
        self.assertEqual(self.tree.approvals, [])
        self.approve(votes=VOTES)                              # P1 and P2 also wrote the order
        self.order()
        self.waits(2, "what B would lose")

    def test_an_approval_speaks_only_for_its_own_holon_and_only_ahead(self):
        self.register()
        for wrong in (dict(jurisdiction="A", most={("B", "b"): HOLD}), dict(most={}), dict(most={("B", "b"): F(-1)}),
                      dict(finding=" "), dict(loss_id="flood"), dict(jurisdiction="Z"), dict(first_round=1),
                      dict(last_round=1)):
            terms = dict(loss_id="winter", jurisdiction="B", most={("B", "b"): HOLD}, finding="it can wait",
                         attested_by="lab", independent=True, votes=APPROVAL_VOTES, authorized=PANEL, first_round=2, last_round=9)
            with self.subTest(**wrong), self.assertRaises(ValueError):
                self.tree.approve_effect(**{**terms, **wrong})

    def test_approvals_are_bound_into_the_checkpoint(self):
        heads = []
        for most in (None, HOLD, F(1, 5)):
            self.setUp()
            self.register()
            if most is not None:
                self.approve(most=most)
            self.run_round(2)
            heads.append(self.tree.checkpoint().head_hash)
        self.assertEqual(len(set(heads)), 3)

    def test_exception_second_panel_cannot_also_approve_affected_holon(self):
        big = PANEL | {"P7", "P8"}
        reg_votes = (PanelVote("P7", True), PanelVote("P8", True))
        self.tree.register_loss("winter", CAP, "units", "one winter loss", ("d1",), 2, "A", "lab", True,
                                reg_votes, big, last_round=9)
        self.approve(votes=APPEAL_VOTES, panel=big)
        self.order(review_votes=APPEAL_VOTES, review_panel=big)
        self.waits(2, "what B would lose")

    def test_dissenting_and_conflicted_order_seats_cannot_approve_affected_holon(self):
        big = PANEL | {"P7", "P8"}
        case = self.first.nodes["root"].open_cases[0].case_id
        self.register()
        self.tree.issue_panel_order(
            "o-diss", case, {("A", "a"): HALF, ("B", "b"): F(1, 10)}, "protect",
            (PanelVote("P1", True), PanelVote("P2", True), PanelVote("P5", False)), big, 2, 2,
            exc(CAP, "d1", "winter"),
        )
        self.approve(votes=APPROVAL_VOTES, panel=big)
        self.waits(2, "what B would lose")
        self.tree.issue_panel_order(
            "o-conf", case, {("A", "a"): HALF, ("B", "b"): F(1, 10)}, "protect",
            (PanelVote("P7", True, conflicted=True, alternate_id="P1", alternate_approve=True), PanelVote("P2", True)),
            big, 3, 3, exc(CAP, "d1", "winter"),
        )
        self.approve(votes=(PanelVote("P7", True), PanelVote("P8", True)), panel=big, first=3)
        self.waits(3, "what B would lose")

    def test_supplemental_evidence_attestor_is_barred_from_approval_and_amendment(self):
        self.register()
        self.tree.attach_loss_evidence("winter", "d2", "lab2", True, APPEAL_VOTES, PANEL)
        with self.assertRaises(PermissionError):
            self.approve(votes=(PanelVote("lab2", True), PanelVote("P6", True)), panel=PANEL | {"lab2"}, by="clinic")
        with self.assertRaises(PermissionError):
            self.tree.amend_loss_ceiling("winter", F(3, 2), "bump",
                                         (PanelVote("lab2", True), PanelVote("P4", True)), PANEL | {"lab2"})

    def test_plain_ancestor_order_cutting_child_opens_expedited_review_in_child(self):
        case = self.first.nodes["root"].open_cases[0].case_id
        self.tree.issue_panel_order("o-plain", case, {("A", "a"): F(23, 25), ("B", "b"): F(2, 25)},
                                    "triage", VOTES, PANEL, 2, 2)
        rep = self.run_round(2)
        self.assertEqual(got(rep, "A", "B"), (F(23, 25), F(2, 25)))
        self.assertEqual(rep.nodes["B"].reallocation_cuts, (("b", F(21, 50), ("o-plain",)),))
        b_case = next(c for c in rep.nodes["B"].open_cases if c.kind is CaseKind.REALLOCATION_CUT)
        self.assertEqual((b_case.due_round, b_case.unmet_preservation), (2, F(21, 50)))
        self.assertTrue(rep.nodes["B"].needs_retrospective_review)
        self.assertIn(("B", CaseKind.REALLOCATION_CUT), [(c.node_id, c.kind) for c, _ in self.tree.review_queue()])
        self.assertIn("o-plain", str(rep.nodes["B"].record.payload["reallocation_cuts"]))

    def test_order_with_unused_exception_cutting_child_also_opens_expedited_review(self):
        self.register()
        self.order({"A": F(23, 25), "B": F(2, 25)})
        rep = self.run_round(2)
        self.assertEqual(got(rep, "A", "B"), (F(23, 25), F(2, 25)))
        self.assertEqual(rep.nodes["B"].reallocation_cuts, (("b", F(21, 50), ("o",)),))
        self.assertIn(("B", CaseKind.REALLOCATION_CUT), [(c.node_id, c.kind) for c, _ in self.tree.review_queue()])

    def test_order_or_second_panel_member_cannot_attest_affected_holon_approval(self):
        big = PANEL | {"P7", "P8"}
        reg_votes = (PanelVote("P7", True), PanelVote("P8", True))
        for att in ("P1", "P3"):
            with self.subTest(attested_by=att):
                self.setUp()
                self.tree.register_loss("winter", CAP, "units", "one winter loss", ("d1",), 2, "A", "lab", True,
                                        reg_votes, big, last_round=9)
                self.approve(votes=APPROVAL_VOTES, panel=big, by=att)
                self.order(review_votes=APPEAL_VOTES, review_panel=big)
                self.waits(2, "what B would lose")

    def test_late_evidence_panel_overlapping_approval_panel_invalidates_approval(self):
        big = PANEL | {"P7", "P8"}
        reg_votes = (PanelVote("P7", True), PanelVote("P8", True))
        self.tree.register_loss("winter", CAP, "units", "one winter loss", ("d1",), 2, "A", "lab", True,
                                reg_votes, big, last_round=9)
        self.approve(votes=APPROVAL_VOTES, panel=big, by="clinic")
        # P5/P6 later act as the panel attaching new evidence d2 to the loss:
        self.tree.attach_loss_evidence("winter", "d2", "lab2", True, APPROVAL_VOTES, big | {"lab2"})
        self.order(review_votes=APPEAL_VOTES, review_panel=big)
        self.waits(2, "what B would lose")


class Dates(Case):
    def test_a_rise_dated_ahead_counts_only_from_its_round(self):
        self.register(cap=F(7, 10))
        self.approve()
        self.order(cap=F(7, 10), last=9)
        self.tree.amend_loss_ceiling("winter", CAP, "worse forecast", FRESH_VOTES, PANEL, round_num=4)
        self.applies(2)
        self.waits(3, "ceiling")
        self.applies(4)
        self.waits(5, "ceiling")

    def test_the_latest_decision_in_effect_governs(self):
        self.register(cap=F(1))
        change = lambda cap, start, **kw: self.tree.amend_loss_ceiling("winter", F(cap), "r", APPEAL_VOTES, PANEL, start, **kw)  # noqa: E731,E501
        change(3, 6)
        change(2, 4, last_round=7)                             # decided later, so it outlasts the one dated after it
        record = self.tree.losses["winter"]
        terms = [record.at(r) for r in range(1, 10)]
        self.assertEqual([t and t[0] for t in terms], [None, 1, 1, 2, 2, 2, 2, None, None])
        change(1, 2, last_round=1)                             # ends it at once
        self.assertEqual([self.tree.losses["winter"].at(r) for r in range(1, 10)], [None] * 9)

    def test_nothing_is_decided_for_a_round_already_settled(self):
        self.register()
        self.run_round(2)
        before = dict(self.tree.losses)
        for start in (1, 2):
            with self.assertRaisesRegex(ValueError, "still to come"):
                self.tree.amend_loss_ceiling("winter", F(2), "r", APPEAL_VOTES, PANEL, round_num=start)
            with self.assertRaisesRegex(ValueError, "still to come"):
                self.register(name="flood", doc="d9", first=start)
        with self.assertRaises(ValueError):
            self.tree.amend_loss_ceiling("winter", F(2), "r", APPEAL_VOTES, PANEL, round_num=5, last_round=3)
        self.assertEqual(self.tree.losses, before)

    def test_an_order_may_span_changes_on_file_but_not_a_gap(self):
        change = lambda start, last: self.tree.amend_loss_ceiling("winter", CAP, "r", FRESH_VOTES, PANEL, start, last)  # noqa: E731,E501
        self.register(last=3)
        self.approve()
        for outside in (4, 9):
            with self.assertRaisesRegex(ValueError, "outside registered loss"):
                self.order(last=outside)
        change(5, 9)                                           # nothing covers round 4
        with self.assertRaisesRegex(ValueError, "outside registered loss"):
            self.order(last=6)
        change(4, 9)                                           # now every round is covered
        self.order(last=6)
        self.applies(2)
        self.assertEqual([self.tree.losses["winter"].covers(*span) for span in ((1, 2), (2, 9), (2, 10), (9, 9))],
                         [False, True, False, True])

    def test_when_the_loss_ends_the_order_waits(self):
        self.register()
        self.approve()
        self.order(last=9)
        self.tree.amend_loss_ceiling("winter", CAP, "thaw", APPEAL_VOTES, PANEL, round_num=3, last_round=2)
        self.applies(2)
        self.waits(3, "not in force")

    def test_waiting_for_the_same_reason_asks_for_one_review(self):
        self.order(last=9)
        self.waits(2, "no registered loss")
        case = next(c for c, _ in self.tree.review_queue() if c.kind is CaseKind.ORDER_SET_ASIDE)
        self.tree.complete_review(case.case_id, "register the loss first", FRESH_VOTES, PANEL)
        self.run_round(3)
        self.assertEqual(self.tree.review_queue(), [])


class Filing(Case):
    def test_an_order_filed_before_its_loss_was_registered_must_be_filed_again(self):
        # Its document and ceiling were never checked against the register.
        self.order(last=4)
        self.waits(2, "no registered loss")
        self.register(first=3)
        self.approve(first=3)
        self.waits(3, "no registered loss")
        self.order(first=4, last=4, name="again")
        self.applies(4)

    def test_an_exception_without_authority_takes_the_rest_of_its_order_with_it(self):
        # Without its exception the order would still take A from 0.50 to 0.76 and B from 0.50 to 0.24.
        self.order({"A": F(3, 5)})
        self.waits(2, "no registered loss")

    def test_one_check_for_evidence_however_it_arrives(self):
        self.register("root")
        both = [PanelVote("P3", False, True, "Q", True), PanelVote("P4", True)]
        for source, doc, votes, panel in (("P3", "d2", APPEAL_VOTES, PANEL), ("Q", "d2", both, PANEL | {"Q"}),
                                          ("a", "d2", APPEAL_VOTES, PANEL), ("", "d2", APPEAL_VOTES, PANEL),
                                          (" P4 ", "d2", APPEAL_VOTES, PANEL), ("lab", "", APPEAL_VOTES, PANEL),
                                          ("lab", "  ", APPEAL_VOTES, PANEL)):
            before = dict(self.tree.losses)
            with self.subTest(source=source, doc=doc):
                with self.assertRaises((PermissionError, ValueError)):
                    self.tree.attach_loss_evidence("winter", doc, source, True, votes, panel)
                with self.assertRaises((PermissionError, ValueError)):
                    self.order(doc=doc, loss="winter", attested_by=source, review_votes=tuple(votes), review_panel=panel)
                self.assertEqual((self.tree.losses, self.tree.orders), (before, []))
        with self.assertRaises(PermissionError):               # the first panel cannot vouch for it either
            self.order(doc="d2", loss="winter", attested_by="P1")
        self.order(doc=" d2 ", loss=" winter ")
        self.assertEqual(self.tree.losses["winter"].evidence_digests, ("d1", "d2"))

    def test_an_improper_exception_is_refused_even_before_its_loss_is_registered(self):
        for change in (dict(attested_by="P3"), dict(attested_by="P1"), dict(attested_by="b"), dict(review_votes=VOTES),
                       dict(evidence_digest=" "), dict(independent=False), dict(necessary=False), dict(finding="")):
            with self.subTest(**change), self.assertRaises((PermissionError, ValueError)):
                self.order(**change)
        self.assertEqual((self.tree.orders, self.tree.reviews), ([], []))

    def test_an_order_on_file_names_the_loss_its_document_belongs_to(self):
        self.register()
        filed = self.order()
        self.assertEqual((filed.loss_id, filed.exception.loss_id), ("winter", "winter"))

    def test_a_loss_elsewhere_gets_new_evidence_only_from_people_outside_it(self):
        # The order is B's, the loss is A's. Nobody from A may supply or approve A's evidence through B.
        tree, x = family(commons(100), {n: (person(n.lower(), 2, 0, 0),) for n in "AB"}, {n: commons(21) for n in "AB"})
        first = tree.run_round(1, with_shock(with_shock(x, "A", F(-11, 4)), "B", F(-11, 4)))
        tree.register_loss("winter", CAP, "units", "f", ("d1",), 2, "A", "lab", True, REGISTRAR_VOTES, PANEL)
        sits = dict(review_votes=(PanelVote("a", True), PanelVote("P4", True)), review_panel=PANEL | {"a"})
        for change in (dict(attested_by="a"), sits):
            with self.subTest(**change), self.assertRaises(PermissionError):
                place_order(tree, first, "B", {"B": F(3, 5)}, replace(exc(CAP, "d2", "winter"), **change))
            self.assertEqual((tree.losses["winter"].evidence_digests, tree.orders), (("d1",), []))

    def test_a_filing_that_fails_late_changes_nothing(self):
        self.register("root")
        before = dict(self.tree.losses)
        case = self.first.nodes["root"].open_cases[0].case_id
        with self.assertRaises((TypeError, ValueError)):
            self.tree.issue_panel_order("o", case, {("A", "a"): float("nan")}, "r", VOTES, PANEL, 2, 2,
                                        exc(CAP, "d2", "winter"))
        with self.assertRaises(ValueError):
            self.order(cap=F(2), doc="d2", loss="winter")
        self.assertEqual((self.tree.losses, self.tree.orders), (before, []))


class Terms(unittest.TestCase):
    """Each discretionary approval keeps its own amount for its own rounds."""

    def amounts(self, through, *steps):
        tree, authority, _ = earlier.Refusals().start(through)
        for i, (kind, supported, last) in enumerate(steps):
            names = ("ST", "UV")[i]
            panel = [VerifierProfile(n) for n in names], [PanelVote(n, True) for n in names]
            if kind == "ask":
                authority.appeal(*earlier.Refusals.KEY, F(4), evidence(supported), *panel, 1 + i, valid_through=last)
            else:
                authority.reassess("A/a:request", evidence(supported), *panel, 1 + i)
        held = [authority.effective(NeedClass.DISCRETIONARY, "A/a:request", r) for r in range(1, 8)]
        return [None if d is None else d.amount for d in held]

    def test_a_later_smaller_approval_starts_when_the_earlier_one_ends(self):
        self.assertEqual(self.amounts(5, ("ask", F(1, 4), 7)), [1, 1, 1, 1, 1, F(1, 4), F(1, 4)])

    def test_a_larger_shorter_approval_does_not_end_a_longer_one(self):
        self.assertEqual(self.amounts(6, ("ask", 3, 2)), [3, 3, 1, 1, 1, 1, None])

    def test_a_supported_reassessment_caps_everything_approved_before_it(self):
        for finds, then in ((2, [3, 2, 2, 2, 1, 1, None]), (F(1, 2), [3] + [F(1, 2)] * 5 + [None]), (0, [3] + [0] * 5 + [None])):
            with self.subTest(finds=finds):
                self.assertEqual(self.amounts(6, ("ask", 3, 4), ("check", finds, None)), then)


del Case                                                       # a base class, not a suite


if __name__ == "__main__":
    unittest.main(verbosity=2)
