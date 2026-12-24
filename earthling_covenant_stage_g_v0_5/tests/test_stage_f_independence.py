"""Independence as a continuing condition (Gate v1.3, Amendment 3), and the findings of the v0.11 and v0.12 reviews.

A decision whose makers lose their independence may no longer permit a loss of preservation, but still limits one.
The end of the conflict changes nothing: only a fresh, independent decision permits a loss again, and only ahead.
    PYTHONPATH=. python3 -B -m unittest -v tests.test_stage_f_independence
"""
from collections import Counter
from dataclasses import replace
from fractions import Fraction as F
from pathlib import Path
import sys
import unittest

from stage_b.verification import PanelVote
from stage_f.holon import CaseKind
from tests import test_stage_f_authority as authority
from tests.random_roles import play
from tests.stage_f_fixtures import (
    PANEL as USUAL, Holon, HolonTree, NodeRoundInput, commons, family, got, person, recognize, review_cuts, with_shock,
)
from tests.test_gate_v13_loss_register import exc, place_order

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evidence" / "independent_review_v0_12"))
import test_amendment3_policy as policy                                                  # noqa: E402
import test_v012_retest as retest                                                        # noqa: E402

# The v0.12 retest, unchanged: 24 regressions from the v0.11 review and 11 checks of the rules decided since.
Attestor, Evidence, CurrentStake = retest.Attestor, retest.Evidence, retest.CurrentStake
import boundaries as kit                                                                  # noqa: E402
IndependentCeiling, Review, Restoration = policy.IndependentCeiling, policy.Review, policy.Restoration
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evidence" / "independent_review_v0_14"))
import test_gate_findings as v14_findings                                                # noqa: E402
import test_policy_options as v14_policy                                                 # noqa: E402
Supersession, Referral, Baseline = v14_findings.Supersession, v14_findings.Referral, v14_findings.Baseline
NoAutomaticRenewal, PermanentSeparation = v14_policy.NoAutomaticRenewal, v14_policy.PermanentSeparation
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evidence" / "independent_review_v0_15"))
import test_clock_edges as v15_clock                                                     # noqa: E402
import test_v015 as v15_review                                                           # noqa: E402
JointDeadline, ReferralStakes, ShortageContinuity = (
    v15_review.JointDeadline, v15_review.ReferralStakes, v15_review.ShortageContinuity,
)
ClockEdges = v15_clock.ClockEdges
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evidence" / "independent_review_v0_16"))
import test_v016 as v16_review                                                           # noqa: E402
SiblingScope, EffectiveCeiling, CrossTierProposal = (
    v16_review.SiblingScope, v16_review.EffectiveCeiling, v16_review.CrossTierProposal,
)

HALF, HOLD, CAP = F(1, 2), F(2, 5), F(6, 5)
ROSTER = USUAL | set("QRSTUVWXYZ")


def panel(names):
    return tuple(PanelVote(n, True) for n in names)


GONE = "lost its independence"
CUT = F(1, 10)                                                 # what B gets while the order applies


class Case(authority.Jurisdictions.__bases__[0]):
    """A registers a loss (panel U, V; source lab). B approves a cut of 0.4 (panel Y, Z; source clinic)."""

    def register(self, cap=F(5), scope="A", **kw):
        return self.tree.register_loss("winter", cap, "units", "one winter loss", ("d1",), 2, scope, "lab", True,
                                       panel("UV"), ROSTER, **{"last_round": 9, **kw})

    def approve(self, most=HOLD, names="YZ", first=2, last=9, by="clinic"):
        return self.tree.approve_effect("winter", "B", {("B", "b"): F(most)}, "it can wait", by, True, panel(names),
                                        ROSTER, first, last)

    def amend(self, cap, names="WX", start=2, **kw):
        return self.tree.amend_loss_ceiling("winter", F(cap), "a new forecast", panel(names), ROSTER, start, **kw)

    def attach(self, doc="d2", by="T", names="RS"):
        return self.tree.attach_loss_evidence("winter", doc, by, True, panel(names), ROSTER)

    def order(self, cap=F(5), last=9, name="o", plain=False, by="P1 P2", terms=None, **change):
        terms = terms or ({"A": F(9, 10), "B": F(1, 10)} if plain else authority.CUT_B)
        case = next(c.case_id for c in self.first.nodes["root"].open_cases)
        return self.tree.issue_panel_order(
            name, case, {(n, n.lower()): F(v) for n, v in terms.items()}, "continuity", panel(by.split()), ROSTER,
            (self.tree.state.round_num or 0) + 1, last, None if plain else replace(exc(cap, "d1"), **change))

    def close(self, case, names):
        votes = names if isinstance(names, tuple) else panel(names)
        seated = {n for v in votes for n in (v.member_id, v.alternate_id) if n}      # so only a conflict can bar them
        return self.tree.complete_review(case.case_id, "looked into", votes, ROSTER | seated)

    def waiting(self, kind):
        return next(c for c, _ in self.tree.review_queue() if c.kind is kind)

    def sponsor(self, **who):
        """From the next round on, these people sponsor a claimant: sponsor(A="P1")."""
        self.x = {h: NodeRoundInput(x.entities, sponsors={h.lower(): who[h]} if h in who else {})
                  for h, x in self.x.items() if h in "AB"}

    def b(self, r):
        return got(self.run_round(r), "B")[0]

    def refuses(self, act, *args, **kw):
        before = dict(self.tree.losses), list(self.tree.approvals), list(self.tree.orders)
        with self.assertRaises(PermissionError):
            act(*args, **kw)
        self.assertEqual((self.tree.losses, self.tree.approvals, self.tree.orders), before)


class OneJudgmentEach(Case):
    """Finding 1. How much a loss may cost in all, and what it may cost B, are for different people to decide."""

    def test_the_panel_that_accepted_the_cut_cannot_raise_the_ceiling_that_blocks_it(self):
        for who, then in (("WX", F(1, 10)), ("YZ", HALF), ("WY", HALF), (None, HALF)):
            with self.subTest(raised_by=who):
                self.setUp()
                self.register(HOLD)
                self.approve()
                self.order(HOLD)
                if who == "WX":
                    self.amend(CAP, who, 3)
                elif who:
                    self.refuses(self.amend, CAP, who, 3)
                self.assertEqual((self.b(2), self.b(3)), (HALF, then))

    def test_nor_can_the_panel_that_raised_it_accept_the_cut(self):
        self.register(HOLD)
        self.amend(CAP, "YZ")
        for names in ("YZ", "QY"):
            self.refuses(self.approve, names=names)
        self.refuses(self.approve, names="QR", by="Y")

    def test_a_dissenter_or_a_source_for_the_approval_counts_too(self):
        self.register(HOLD)
        votes = (*panel("YZ"), PanelVote("Q", False))
        self.tree.approve_effect("winter", "B", {("B", "b"): HOLD}, "it can wait", "T", True, votes, ROSTER, 2, 9)
        for name in "QT":
            self.refuses(self.amend, CAP, "WX" + name)


class SourcesAndJudges(Case):
    """Finding 2. Vouching for a loss and judging it are separate roles, whichever comes first."""

    def test_judging_first_bars_vouching_later(self):
        self.register()
        self.amend(6, "WX")
        self.attach("d2", "T", "RS")
        for name, role in (("U", "registered"), ("W", "amended"), ("R", "accepted evidence")):
            with self.subTest(role=role):
                self.refuses(self.attach, "d3", name, "QP1"[:1] + "Z")
                self.refuses(self.attach, "d1", name, "QZ")
                self.refuses(self.order, F(6), attested_by=name)

    def test_vouching_first_bars_judging_later(self):
        self.register()
        self.attach("d2", "T")
        self.refuses(self.amend, 6, "TW")
        self.refuses(self.attach, "d3", "Q", "TW")
        self.refuses(self.approve, names="TY")
        self.refuses(self.order, review_votes=panel("TW"), review_panel=ROSTER)
        case = self.first.nodes["root"].open_cases[0].case_id
        with self.assertRaises(PermissionError):
            self.tree.issue_panel_order("o", case, {("A", "a"): HALF}, "r", panel("TW"), ROSTER, 2, 2, exc(F(5), "d1"))

    def test_vouching_after_the_order_is_filed_stops_the_order(self):
        for name, why in (("P1", GONE), ("P3", GONE), ("Y", "what B would lose")):
            with self.subTest(name=name):
                self.setUp()
                self.register()
                self.approve()
                self.order()
                self.assertEqual(self.b(2), F(1, 10))
                self.attach("d2", name)
                self.waits(3, why)


class Pairings(Case):
    """Finding 3. Each pairing of a document with a source is on the record."""

    def test_a_known_source_for_a_known_document_is_still_a_new_pairing(self):
        def head(*filings):
            self.setUp()
            self.register()
            for f in filings:
                self.attach(*f)
            self.run_round(2)
            return self.tree.checkpoint().head_hash, len(self.tree.losses["winter"].evidence)

        both = head(("d2", "T"))
        crossed = head(("d2", "T"), ("d1", "T"))
        all_four = head(("d2", "T"), ("d1", "T"), ("d2", "lab"))
        self.assertEqual([n for _, n in (both, crossed, all_four)], [2, 3, 4])
        self.assertEqual(len({h for h, _ in (both, crossed, all_four)}), 3)
        self.assertEqual(head(("d2", "T"), ("d2", "T", "QW")), both)               # the same word twice adds nothing

    def test_a_pairing_filed_with_an_order_is_recorded_too(self):
        self.register()
        self.attach("d2", "T")
        self.order(attested_by="T")
        self.assertEqual([(e.document, e.source) for e in self.tree.losses["winter"].evidence],
                         [("d1", "lab"), ("d2", "T"), ("d1", "T")])


class Continuing(Case):
    """Finding 4. Taking a stake after deciding ends what the decision permits, from that round on."""

    def start(self, **kw):
        self.setUp()
        self.register()
        self.approve()
        self.order(**kw)
        self.assertEqual(self.b(2), F(1, 10))

    ROLES = (("approver", "Y", "AB", "what B would lose"), ("approval's source", "clinic", "AB", "what B would lose"),
             ("registrar", "U", "A", "not in force"), ("loss source", "lab", "AB", GONE),
             ("order panel", "P1", "AB", GONE), ("second panel", "P3", "AB", GONE))

    def test_a_stake_held_for_one_round_ends_what_the_decision_permits_for_good(self):
        for role, name, holons, why in self.ROLES:
            for holon in holons:
                with self.subTest(role=role, holon=holon):
                    self.start()
                    self.sponsor(**{holon: name})
                    self.waits(3, why)
                    self.sponsor()                             # the conflict is over
                    self.waits(4, why)
                    self.waits(5, why)

    def test_only_a_fresh_decision_of_the_kind_that_lapsed_restores_authority(self):
        renew = {"approver": lambda r: self.approve(names="QR", first=r),
                 "approval's source": lambda r: self.approve(names="QR", first=r),
                 "registrar": lambda r: (self.amend(5, "QR", r), self.attach("d1", "lab", "QR")),
                 "loss source": lambda r: (self.attach("d1", "T", "QR"), self.order(name="again", attested_by="T")),
                 "order panel": lambda r: self.order(name="again", by="S T"),
                 "second panel": lambda r: self.order(name="again", review_votes=panel("ST"), review_panel=ROSTER)}
        for role, name, holons, why in self.ROLES:
            for other in renew:
                with self.subTest(lapsed=role, renewed=other):
                    self.start()
                    self.sponsor(A=name)
                    self.waits(3, why)
                    self.sponsor()
                    self.waits(4, why)                         # nobody is conflicted any more
                    # An approval is renewed whole, and so is an order: whoever lapsed, any fresh one will do.
                    kinds = ({"approver", "approval's source"}, {"registrar"},
                             {"order panel", "second panel", "loss source"})
                    cures = next(k for k in kinds if role in k) if role != "loss source" else {"loss source"}
                    try:
                        renew[other](5)
                    except (PermissionError, ValueError):
                        self.assertNotIn(other, cures)
                    self.assertEqual(self.b(5), CUT if other in cures else HALF)

    def test_a_decision_lapses_even_before_it_takes_effect(self):
        self.register()
        self.approve(first=5)
        self.order()
        self.sponsor(B="Y")
        self.waits(2, "what B would lose")
        self.sponsor()
        for r in (3, 4, 5, 6):
            self.waits(r, "what B would lose")

    def test_a_bystander_taking_a_stake_changes_nothing(self):
        self.start()
        self.sponsor(A="Q", B="R")
        self.assertEqual(self.b(3), F(1, 10))

    def test_an_order_without_an_exception_is_held_to_the_same_rule(self):
        self.order(plain=True)
        self.assertEqual(self.b(2), F(1, 10))
        self.sponsor(A="P1")
        self.waits(3, GONE)
        self.sponsor()
        self.waits(4, GONE)

    def test_confirming_the_loss_and_its_evidence_are_separate_decisions(self):
        self.start()
        self.sponsor(A="U")                                    # U registered the loss and accepted lab's evidence
        self.waits(3, "not in force")
        self.amend(5, "QR", 4)
        self.waits(4, "not in force")
        self.attach("d1", "lab", "QR")
        self.assertEqual(self.b(5), CUT)

    def test_the_loss_stands_while_anyone_independent_vouches_for_it(self):
        self.register()
        self.approve()
        self.attach("d1", "T")
        self.order(attested_by="T")
        self.sponsor(A="lab")
        self.assertEqual(self.b(2), F(1, 10))
        self.sponsor(A="lab", B="T")                           # lab never left; T now has a stake in the order
        self.waits(3, GONE)

    def test_the_loss_falls_when_the_last_accepted_evidence_lapses(self):
        self.register()
        self.approve()
        self.attach("d1", "T", "RS")
        self.order(attested_by="T")
        self.sponsor(A="lab")
        self.assertEqual(self.b(2), CUT)
        self.sponsor(A="R")                                    # R accepted T's word. Nobody on the order is conflicted.
        self.waits(3, "not in force")

    def test_a_source_must_stay_clear_of_the_holon_whose_loss_it_is(self):
        # B's own order relies on A's loss. The source takes a stake in A, where B's panel would not look.
        tree, x = family(commons(100), {n: (person(n.lower(), 2, 0, 0),) for n in "AB"}, {n: commons(21) for n in "AB"})
        steady = lambda r: authority.earlier.steady(tree, x, r, "A", "B")  # noqa: E731
        first = tree.run_round(1, steady(1))
        tree.register_loss("winter", F(5), "units", "f", ("d1",), 2, "A", "lab", True, panel("UV"), ROSTER)
        place_order(tree, first, "B", {"B": F(3, 5)}, exc(F(5), "d1"), 2, 9)
        self.assertEqual(got(tree.run_round(2, steady(2)), "A", "B"), (1, F(3, 5)))
        x["A"] = NodeRoundInput(x["A"].entities, sponsors={"a": "lab"})
        rep = tree.run_round(3, steady(3))
        self.assertEqual(got(rep, "A", "B"), (1, 1))
        self.assertIn(GONE, rep.nodes["B"].panel_order_set_aside)

    def test_nobody_with_a_stake_in_the_loss_decides_who_pays_for_it(self):
        # The order is made for B alone, on the strength of A's loss. A's sponsor stands to gain.
        for who in ("P1", "P3"):
            for already in (True, False):
                with self.subTest(who=who, already=already):
                    tree, x = family(commons(100), {n: (person(n.lower(), 2, 0, 0),) for n in "AB"},
                                     {n: commons(21) for n in "AB"})
                    steady = lambda r: authority.earlier.steady(tree, x, r, "A", "B")  # noqa: E731
                    gains = NodeRoundInput(x["A"].entities, sponsors={"a": who})
                    plain, x["A"] = x["A"], gains if already else x["A"]
                    first = tree.run_round(1, steady(1))
                    tree.register_loss("winter", F(5), "units", "f", ("d1",), 2, "A", "lab", True, panel("UV"), ROSTER)
                    if already:
                        with self.assertRaises(PermissionError):
                            place_order(tree, first, "B", {"B": F(3, 5)}, exc(F(5), "d1"), 2, 9)
                        continue
                    place_order(tree, first, "B", {"B": F(3, 5)}, exc(F(5), "d1"), 2, 9)
                    self.assertEqual(got(tree.run_round(2, steady(2)), "B")[0], F(3, 5))
                    x["A"] = gains
                    self.assertEqual(got(tree.run_round(3, steady(3)), "B")[0], 1)
                    x["A"] = plain
                    self.assertEqual(got(tree.run_round(4, steady(4)), "B")[0], 1)

    def test_new_filings_cannot_lean_on_a_lapsed_loss(self):
        self.start()
        self.sponsor(A="U")
        self.run_round(3)
        with self.assertRaisesRegex(ValueError, "outside registered loss"):
            self.order(name="again")

    def test_settled_rounds_stand(self):
        self.start()
        before = self.tree.loss_usage("winter"), self.tree.state.records["root"][-1].entry_hash
        self.sponsor(A="Y")
        self.run_round(3)
        self.assertEqual((self.tree.loss_usage("winter"), self.tree.state.records["root"][-2].entry_hash), before)


class StillLimits(Case):
    """Losing independence never brings back something harsher."""

    def test_a_lapsed_withdrawal_does_not_revive_the_approval_it_replaced(self):
        for lapse in ("stake", "evidence"):
            with self.subTest(lapse=lapse):
                self.setUp()
                self.register()
                self.approve(names="YZ")
                self.order()
                self.assertEqual(self.b(2), F(1, 10))
                self.approve(0, "WX", 3)
                self.waits(3, "what B would lose")
                self.sponsor(A="W") if lapse == "stake" else self.attach("d2", "W")
                self.waits(4, "what B would lose")

    def test_a_lapsed_cut_to_the_ceiling_still_holds(self):
        self.register(CAP)
        self.approve()
        self.order(CAP)
        self.amend(HOLD, "WX", 2)
        self.waits(2, "ceiling")
        self.sponsor(A="W")
        self.waits(3, "ceiling")

    def test_a_lapsed_rise_falls_back_to_the_ceiling_before_it(self):
        self.register(HOLD)
        self.approve()
        self.order(HOLD)
        self.amend(5, "WX", 2)
        self.assertEqual(self.b(2), F(1, 10))
        self.sponsor(A="W")
        self.waits(3, "ceiling")

    def test_a_lapsed_decision_to_end_the_loss_still_ends_it(self):
        self.register()
        self.approve()
        self.order()
        self.amend(9, "WX", 3, last_round=2)                   # raises the ceiling and ends the loss
        self.assertEqual(self.b(2), F(1, 10))
        self.sponsor(A="W")
        self.waits(3, "not in force")

    def test_terms_by_round(self):
        self.register(F(1))
        self.amend(3, "WX", 3)
        self.amend(2, "QR", 4, last_round=6)
        rec = self.tree.losses["winter"]
        ceilings = lambda *lapsed: [t and t[0] for t in (rec.at(r, lapsed) for r in range(2, 8))]  # noqa: E731
        self.assertEqual(ceilings(), [1, 3, 2, 2, 2, None])
        self.assertEqual(ceilings(1), [1, 1, 2, 2, 2, None])
        self.assertEqual(ceilings(2), [1, 3, 2, 2, 2, None])   # lowers 3 to 2 and still ends at 6
        self.assertEqual(ceilings(1, 2), [1, 1, 1, 1, 1, None])
        self.assertEqual(ceilings(0), [None, 3, 2, 2, 2, None])
        self.assertEqual(ceilings(0, 1, 2), [None] * 6)

    def test_the_ledger_shows_what_had_lapsed(self):
        self.register()
        self.approve()
        self.order()
        self.sponsor(A="Y")
        self.amend(6, "WX")
        decided = self.waits(2, "what B would lose").nodes["root"].record.payload["decisions"]
        self.assertEqual([tuple(d) for d in decided["lapsed"]], [("approval", "B:approval1", 0)])
        self.assertEqual([(name, t[0]) for name, t in decided["loss_terms"]], [("winter", 6)])
        self.sponsor(A="W")
        decided = self.waits(3, "what B would lose").nodes["root"].record.payload["decisions"]
        self.assertEqual([(name, t[0]) for name, t in decided["loss_terms"]], [("winter", 5)])
        self.assertEqual([tuple(d) for d in decided["lapsed"]], [("approval", "B:approval1", 0), ("terms", "winter", 1)])
        self.sponsor()
        decided = self.waits(4, "what B would lose").nodes["root"].record.payload["decisions"]
        self.assertEqual(len(decided["lapsed"]), 2)            # both stay on record after the conflicts end
        state = self.tree.state
        self.assertNotEqual(state.digest(), replace(state, lapsed=frozenset()).digest())


class OwnCeiling(Case):
    """The panels of an order may ask for more room. Someone else must decide."""

    def blocked(self):
        """The ceiling is 0.4, so the order's 0.4 cannot apply."""
        self.setUp()
        self.register(HOLD)
        self.approve()
        self.order(HOLD)
        self.waits(2, "ceiling")

    def test_no_seat_on_either_panel_may_raise_it(self):
        sits = {"order panel": panel(["P1", "P2"]), "second panel": panel(["P3", "P4"]),
                "dissenter": (*panel("WX"), PanelVote("P1", False)),
                "alternate": (*panel("WX"), PanelVote("Q", False, True, "P3", False))}
        for who, votes in sits.items():
            with self.subTest(who=who):
                self.blocked()
                self.refuses(self.tree.amend_loss_ceiling, "winter", CAP, "r", votes, ROSTER, 3)
                self.waits(3, "ceiling")
        self.blocked()
        self.amend(CAP, "WX", 3)
        self.assertEqual(self.b(3), CUT)

    def test_nor_extend_or_restore_the_loss(self):
        self.register(last_round=3)
        self.approve()
        self.order(last=3)
        self.amend(5, ["P1", "P2"], 2, last_round=9)           # the order ends at 3, so this gives it nothing
        self.setUp()
        self.register()
        self.approve()
        self.order()
        self.sponsor(A="U")
        self.waits(2, "not in force")
        self.refuses(self.amend, 5, ["P3", "P4"], 3)           # would bring the loss back for their own order
        self.amend(5, "WX", 3)

    def test_they_may_lower_it(self):
        self.register(CAP)
        self.approve()
        self.order(CAP)
        self.assertEqual(self.b(2), CUT)
        self.amend(F(7, 10), ["P1", "P2"], 3)
        self.waits(3, "ceiling")

    def test_a_cut_now_that_undoes_a_deeper_one_later_is_a_raise(self):
        self.register(CAP)
        self.approve()
        self.order(CAP)
        self.amend(F(1, 2), "WX", 4)                           # 1.2 until round 4, then 0.5
        self.refuses(self.amend, 1, ["P1", "P2"], 3)           # 1.0 from round 3 would replace the 0.5
        self.amend(1, "QR", 3)

    def test_raising_it_first_does_not_help(self):
        self.register(HOLD)
        self.approve()
        self.amend(5, ["P1", "P2"])
        self.refuses(self.order)
        self.refuses(self.order, by="S T", review_votes=panel(["P1", "P4"]), review_panel=ROSTER)
        self.order(by="S T")                                   # others may use it
        self.assertEqual(self.b(2), CUT)

    def test_a_rise_they_scheduled_before_the_order_never_counts_for_it(self):
        self.register(F(1, 2))
        self.approve()
        self.amend(5, ["P1", "P2"], 3)
        self.order(F(1, 2))
        self.assertEqual(self.b(2), CUT)
        self.waits(3, "ceiling")
        self.waits(4, "ceiling")

    def test_evidence_they_accepted_does_not_prop_up_their_own_order(self):
        self.register()
        self.approve()
        self.order(attested_by="T")                            # P3 and P4 accept T's word along with the order
        self.sponsor(A="lab")                                  # and the evidence the loss was registered on lapses
        self.waits(2, "not in force")
        self.refuses(self.order, name="again", attested_by="T")
        self.attach("d2", "T", "QR")
        self.assertEqual(self.b(3), CUT)

    def test_once_the_order_is_over_or_withdrawn_its_panel_is_free(self):
        self.blocked()
        self.tree.withdraw_order("o", "not worth it", panel(["P1", "P2"]), ROSTER)
        self.amend(CAP, ["P1", "P2"], 3)
        self.assertEqual(self.b(3), HALF)


class OwnReview(Case):
    """Whoever had a hand in a cut, or gained by it, may explain it. Someone else closes the review."""
    reviewed = False

    def test_everyone_behind_an_exception_is_barred_from_its_review(self):
        self.register()
        self.amend(6, "WX")
        self.approve()
        self.order(F(6))
        self.sponsor(A="S")
        self.assertEqual(self.b(2), CUT)
        case = self.waiting(CaseKind.WITHHELD)
        for role, who in (("order panel", "P1"), ("second panel", "P3"), ("source", "lab"), ("approver", "Y"),
                          ("approval's source", "clinic"), ("registrar", "U"), ("ceiling", "W"), ("A's sponsor", "S")):
            for votes in (panel((who, "Q")), (*panel("QR"), PanelVote(who, False)),
                          (*panel("QR"), PanelVote("T", False, True, who, False))):
                with self.subTest(role=role, seats=len(votes)), self.assertRaises(PermissionError):
                    self.close(case, votes)
        self.close(case, "QR")
        self.assertEqual(self.tree.review_queue(), [])

    def test_everyone_behind_an_ordinary_cut_is_barred_too(self):
        self.order(plain=True)
        self.sponsor(A="S")
        self.assertEqual(self.b(2), CUT)
        case = self.waiting(CaseKind.REALLOCATION_CUT)
        self.assertEqual(case.node_id, "B")
        for who in ("P1", "P2", "S"):                          # S sponsors A, which got what B lost
            with self.subTest(who=who), self.assertRaises(PermissionError):
                self.close(case, panel((who, "Q")))
        self.close(case, "QR")

    def test_whoever_gained_at_the_time_is_barred_after_selling_up(self):
        self.order(plain=True, last=2)
        self.sponsor(A="S")
        self.run_round(2)
        self.sponsor()
        self.run_round(3)
        case = self.waiting(CaseKind.REALLOCATION_CUT)
        with self.assertRaises(PermissionError):
            self.close(case, "QS")
        self.close(case, "QR")

    def test_whoever_has_bought_in_since_is_barred_too(self):
        self.order(plain=True, last=2)
        self.run_round(2)
        self.sponsor(A="S")
        self.run_round(3)
        case = self.waiting(CaseKind.REALLOCATION_CUT)
        with self.assertRaises(PermissionError):
            self.close(case, "QS")                             # the cut was in B's holon, and S sponsors A
        self.close(case, "QR")

    def test_so_is_anyone_with_a_stake_in_the_loss_at_the_time(self):
        # The order is made for B alone, on the strength of A's loss. S sponsors A for that round only.
        tree, x = family(commons(100), {n: (person(n.lower(), 2, 0, 0),) for n in "AB"}, {n: commons(21) for n in "AB"})
        steady = lambda r: authority.earlier.steady(tree, x, r, "A", "B")  # noqa: E731
        first = tree.run_round(1, steady(1))
        tree.register_loss("winter", F(5), "units", "f", ("d1",), 2, "A", "lab", True, panel("UV"), ROSTER)
        place_order(tree, first, "B", {"B": F(3, 5)}, exc(F(5), "d1"), 2, 2)
        plain, x["A"] = x["A"], NodeRoundInput(x["A"].entities, sponsors={"a": "S"})
        self.assertEqual(got(tree.run_round(2, steady(2)), "B")[0], F(3, 5))
        x["A"] = plain
        tree.run_round(3, steady(3))
        case = next(c for c, _ in tree.review_queue() if c.kind is CaseKind.WITHHELD)
        with self.assertRaises(PermissionError):
            tree.complete_review(case.case_id, "fine", panel("QS"), ROSTER)
        tree.complete_review(case.case_id, "looked into", panel("QR"), ROSTER)

    def test_every_order_behind_a_cut_counts(self):
        mid = Holon("mid", (Holon("A"), Holon("B")), commons(F(43, 2)))
        tree = HolonTree(Holon("root", (mid, Holon("C")), commons(F(43, 2))))
        x = {n: NodeRoundInput((person(n.lower(), 2, 0, 0, n == "C"),)) for n in "ABC"}
        recognize(tree, x)
        steady = lambda r: authority.earlier.steady(tree, x, r, "mid", "root")  # noqa: E731
        first = tree.run_round(1, steady(1))
        for node, names in (("root", "MN"), ("mid", "OP")):
            case = next(c.case_id for c in first.nodes[node].open_cases)
            tree.issue_panel_order(node, case, {("A", "a"): F(5, 4), ("B", "b"): F(1, 4)}, "r", panel(names),
                                   frozenset("MNOPQR"), 2, 2)
        rep = tree.run_round(2, steady(2))
        self.assertEqual(got(rep, "A", "B"), (F(5, 4), F(1, 4)))
        case = next(c for c, _ in tree.review_queue() if c.kind is CaseKind.REALLOCATION_CUT)
        self.assertEqual({name for _, kind, name in case.acts if kind == "order"}, {"root", "mid"})
        for who in "MNOP":
            with self.subTest(who=who), self.assertRaises(PermissionError):
                tree.complete_review(case.case_id, "fine", panel((who, "Q")), frozenset("MNOPQR"))
        tree.complete_review(case.case_id, "looked into", panel("QR"), frozenset("MNOPQR"))

    def test_nobody_closes_the_referral_of_their_own_order(self):
        self.order()                                           # no loss is registered, so it waits
        self.waits(2, "no registered loss")
        case = self.waiting(CaseKind.ORDER_SET_ASIDE)
        for who in ("P1", "P3", "lab"):
            with self.subTest(who=who), self.assertRaises(PermissionError):
                self.close(case, panel((who, "Q")))
        self.assertEqual(self.close(case, "QR").voters, ("Q", "R"))

    def test_another_order_waiting_for_the_same_reason_is_a_new_referral(self):
        self.order()
        self.waits(2, "no registered loss")
        self.close(self.waiting(CaseKind.ORDER_SET_ASIDE), "QR")
        self.assertIn("no registered loss", self.run_round(3).nodes["root"].panel_order_set_aside)
        self.assertEqual(self.tree.review_queue(), [])         # nothing new
        self.order(name="again", by="Q S")
        self.waits(4, "no registered loss")
        case = self.waiting(CaseKind.ORDER_SET_ASIDE)
        with self.assertRaises(PermissionError):
            self.close(case, "QR")
        self.close(case, "RT")

    def test_only_decisions_not_yet_reviewed_count(self):
        self.order(plain=True, last=2)
        self.run_round(2)
        self.close(self.waiting(CaseKind.REALLOCATION_CUT), "QR")
        self.order(plain=True, name="next", by="Q S")
        self.run_round(3)
        case = self.waiting(CaseKind.REALLOCATION_CUT)
        with self.assertRaises(PermissionError):
            self.close(case, "QR")                             # Q wrote the new order
        self.close(case, panel(["P1", "P2"]))                  # P1 and P2 had no part in it

    def test_a_review_with_nobody_eligible_stays_open_and_the_order_waits(self):
        self.order(plain=True)
        self.assertEqual(self.b(2), CUT)
        case = self.waiting(CaseKind.REALLOCATION_CUT)
        with self.assertRaises(PermissionError):
            self.close(case, panel(["P1", "P2"]))
        for r in (3, 4):
            self.waits(r, "overdue")
            self.assertIn((case.case_id, True), [(c.case_id, late) for c, late in self.tree.review_queue()])


class Withdrawing(Case):
    """A panel may always take its order back. That brings back ordinary preservation and answers for nothing."""
    reviewed = False

    def withdraw(self, name="o", by="P1 P2", reason="on reflection"):
        return self.tree.withdraw_order(name, reason, panel(by.split()), ROSTER)

    def test_its_own_panel_may_withdraw_it_from_the_next_round(self):
        self.order(plain=True)
        self.assertEqual(self.b(2), CUT)
        self.withdraw()
        rep = self.run_round(3)
        self.assertEqual((got(rep, "A", "B"), rep.nodes["root"].panel_order_set_aside), ((HALF, HALF), None))
        decided = rep.nodes["root"].record.payload["decisions"]
        self.assertEqual([w[0] for w in decided["withdrawals"]], ["o"])

    def test_the_cut_it_made_is_still_reviewed_by_others(self):
        self.order(plain=True)
        self.run_round(2)
        self.withdraw()
        self.run_round(3)
        case = self.waiting(CaseKind.REALLOCATION_CUT)
        with self.assertRaises(PermissionError):
            self.close(case, panel(["P1", "P2"]))
        self.close(case, "QR")

    def test_it_brings_no_older_order_back(self):
        self.order(plain=True, name="older")
        self.order(plain=True, terms={"A": F(4, 5), "B": F(1, 5)}, name="newer", last=3)
        self.assertEqual(self.b(2), F(1, 5))
        self.close(self.waiting(CaseKind.REALLOCATION_CUT), "QR")
        self.withdraw("newer")
        self.assertEqual(self.b(3), HALF)
        self.assertEqual(self.b(4), HALF)

    def test_it_may_be_narrowed_instead(self):
        self.order(plain=True)
        self.run_round(2)
        self.order(plain=True, terms={"A": F(3, 5), "B": F(2, 5)}, name="narrower")
        self.waits(3, "overdue")
        self.close(self.waiting(CaseKind.REALLOCATION_CUT), "QR")
        self.assertEqual(self.b(4), F(2, 5))

    def test_what_cannot_be_withdrawn_and_by_whom(self):
        self.order(plain=True, last=3)
        self.sponsor(A="S")
        self.run_round(2)
        for bad in (dict(name="other"), dict(reason=" ")):
            with self.subTest(**bad), self.assertRaises(ValueError):
                self.withdraw(**bad)
        with self.assertRaises(PermissionError):
            self.withdraw(by="S T")
        self.run_round(3)
        with self.assertRaises(ValueError):
            self.withdraw()                                    # it ended with round 3
        self.order(plain=True, name="again")
        self.withdraw("again")
        with self.assertRaises(ValueError):
            self.withdraw("again")


class Ceiling(retest.Ceiling):
    def test_overlap_only_when_effective(self):
        """The retest's check, with the cuts reviewed on time. Unreviewed, the order now waits in round 4."""
        for reviewed in (True, False):
            with self.subTest(reviewed=reviewed):
                t, x, first = kit.base()
                kit.approve(t)
                kit.place_order(t, first, "root", kit.CUT, kit.exc(kit.CAP, "d1", "winter"), last=4)
                retest.refuse(self, t, t.amend_loss_ceiling, "winter", F(2), "revised loss", kit.APPROVAL_VOTES, kit.ALL, 3)
                self.assertEqual(kit.outcome(t, kit.run(t, x, 2, True)), retest.HOLD)
                self.assertEqual(t.losses["winter"].at(3)[0], kit.CAP)
                self.assertEqual(kit.outcome(t, kit.run(t, x, 3, True)), retest.TWICE)
                t.amend_loss_ceiling("winter", F(2), "independent reassessment", kit.EXTRA, kit.ALL, 4)
                if reviewed:
                    review_cuts(t)
                self.assertEqual(kit.outcome(t, kit.run(t, x, 4)), ("1/2", "1/10", "6/5") if reviewed else ("1/2", "1/2", "4/5"))


class Registrars(Case):
    """Whoever registered a loss may not decide an order under it, on either panel, as anything."""

    SEATS = {"order panel": lambda who: dict(by=f"{who} P2"),
             "second panel": lambda who: dict(review_votes=panel([who, "P4"])),
             "dissenter": lambda who: dict(review_votes=(*panel(["P3", "P4"]), PanelVote(who, False))),
             "alternate": lambda who: dict(review_votes=(*panel(["P3", "P4"]), PanelVote("T", False, True, who, False)))}

    def test_no_seat_on_either_panel(self):
        for seat, change in self.SEATS.items():
            with self.subTest(seat=seat):
                self.setUp()
                self.register()
                self.approve()
                before = self.tree.checkpoint(), dict(self.tree.losses), list(self.tree.orders)
                with self.assertRaisesRegex(PermissionError, "registered a loss"):
                    self.order(review_panel=ROSTER, **change("U"))
                self.assertEqual((self.tree.checkpoint(), self.tree.losses, self.tree.orders), before)
                self.assertEqual(self.b(2), HALF)
        self.setUp()
        self.register()
        self.approve()
        self.order()
        self.assertEqual(self.b(2), CUT)

    def test_a_second_loss_does_not_get_round_the_first_ceiling(self):
        self.register(HOLD)
        self.approve()
        self.order(HOLD)
        self.waits(2, "ceiling")
        self.tree.register_loss("flood", F(5), "units", "another loss", ("d9",), 3, "A", "lab", True, panel(["P1", "P2"]),
                                ROSTER, last_round=9)
        self.tree.approve_effect("flood", "B", {("B", "b"): HOLD}, "it can wait", "clinic", True, panel("YZ"), ROSTER, 3, 9)
        self.refuses(self.order, F(5), name="again", evidence_digest="d9")
        self.order(F(5), name="again", by="S T", evidence_digest="d9")     # others may use the second loss
        self.assertEqual(self.b(3), CUT)

    def test_independent_confirmation_never_frees_original_registrars(self):
        self.register()
        self.approve()
        self.refuses(self.order, by="U V")
        self.amend(5, "QR", 2)
        self.refuses(self.order, by="U V")
        self.attach("d2", "T", "QR")
        self.refuses(self.order, by="U V")
        self.order(by="P1 P2")
        self.assertEqual(self.b(2), CUT)


class Overdue(Case):
    """An order waits while the review of a cut it made is overdue. A review by others lets it act again."""
    reviewed = False

    def review(self, names="QR"):
        for case, _ in self.tree.review_queue():
            if case.kind in (CaseKind.WITHHELD, CaseKind.REALLOCATION_CUT):
                self.close(case, names)

    def test_an_ordinary_cut_is_due_before_the_next_round(self):
        self.order(plain=True)
        self.assertEqual(self.b(2), CUT)
        rep = self.waits(3, "overdue")
        self.assertEqual(rep.nodes["B"].reallocation_cuts, ())
        self.waits(4, "overdue")
        self.review()
        self.assertEqual(self.b(5), CUT)
        self.waits(6, "overdue")

    def test_an_exceptions_cut_has_one_round_longer(self):
        self.register()
        self.approve()
        self.order()
        self.assertEqual(self.b(2), CUT)
        self.assertEqual(self.b(3), CUT)
        before = self.tree.loss_usage("winter")
        self.waits(4, "overdue")
        self.assertEqual(self.tree.loss_usage("winter"), before)
        self.review()
        self.assertEqual(self.b(5), CUT)

    def test_the_deadline_runs_from_the_first_cut_not_yet_reviewed(self):
        self.register()
        self.approve()
        self.order()
        self.assertEqual(self.b(2), CUT)
        self.review()
        self.assertEqual(self.b(3), CUT)                       # the same case goes on, and only this cut waits
        self.assertEqual(self.b(4), CUT)
        self.waits(5, "overdue")

    def test_only_an_independent_review_lets_it_act_again(self):
        self.order(plain=True)
        self.run_round(2)
        for names in (["P1", "Q"], ["P2", "Q"]):
            with self.assertRaises(PermissionError):
                self.review(panel(names))
        self.waits(3, "overdue")
        self.review()
        self.assertEqual(self.b(4), CUT)

    def test_reviewed_on_time_it_never_waits(self):
        self.order(plain=True)
        for r in (2, 3, 4):
            self.assertEqual(self.b(r), CUT)
            self.review()

    def test_refiling_the_same_cut_inherits_the_overdue_deadline_while_unrelated_cuts_proceed(self):
        self.order(plain=True, last=2)
        self.run_round(2)
        self.order(plain=True, name="next", by="S T")
        self.waits(3, "overdue")
        self.order(plain=True, terms={"A": F(1, 10), "B": F(9, 10)}, name="other-side", by="S T", first=4)
        self.assertEqual(self.b(4), F(9, 10))

    def test_every_order_behind_the_cut_waits(self):
        mid = Holon("mid", (Holon("A"), Holon("B")), commons(F(43, 2)))
        tree = HolonTree(Holon("root", (mid, Holon("C")), commons(F(43, 2))))
        x = {n: NodeRoundInput((person(n.lower(), 2, 0, 0, n == "C"),)) for n in "ABC"}
        recognize(tree, x)
        steady = lambda r: authority.earlier.steady(tree, x, r, "mid", "root")  # noqa: E731
        first = tree.run_round(1, steady(1))
        for node, names in (("root", "MN"), ("mid", "OP")):
            case = next(c.case_id for c in first.nodes[node].open_cases)
            tree.issue_panel_order(node, case, {("A", "a"): F(5, 4), ("B", "b"): F(1, 4)}, "r", panel(names),
                                   frozenset("MNOPQR"), 2, 9)
        self.assertEqual(got(tree.run_round(2, steady(2)), "A", "B"), (F(5, 4), F(1, 4)))
        rep = tree.run_round(3, steady(3))
        self.assertEqual(got(rep, "A", "B"), (F(3, 4), F(3, 4)))
        self.assertTrue(all("overdue" in rep.nodes[n].panel_order_set_aside for n in ("root", "mid")))
        review_cuts(tree)
        self.assertEqual(got(tree.run_round(4, steady(4)), "A", "B"), (F(5, 4), F(1, 4)))

    def test_settled_rounds_and_debits_stand(self):
        self.register()
        self.approve()
        self.order()
        self.run_round(2)
        self.run_round(3)
        usage, head = self.tree.loss_usage("winter"), self.tree.state.records["root"][-1].entry_hash
        self.run_round(4)
        self.assertEqual((self.tree.loss_usage("winter"), self.tree.state.records["root"][-2].entry_hash), (usage, head))

    def test_genuine_recovery_starts_a_new_shortage_episode_while_keeping_prior_review_open(self):
        self.order(plain=True, last=2)
        rep2 = self.tree.run_round(2, with_shock(self.x, "root", F(50)))
        self.assertEqual(got(rep2, "B"), (CUT,))
        self.assertEqual(self.tree.state.nodes["root"].shortage_episode, 1)
        pre3 = self.tree._prepare(3, {n: self.x.get(n, NodeRoundInput()) for n in self.tree.topology.order}, "t", "t").report
        step3 = pre3.nodes["root"].flow.step
        rec_rep = self.tree.run_round(3, with_shock(self.x, "root", F(21) - step3.post_extraction_stock - step3.growth))
        self.assertEqual(got(rec_rep, "A", "B"), (2, 2))
        self.assertFalse(any(c.kind in (CaseKind.TEMPORARY_SHORTAGE, CaseKind.STANDING_SHORTAGE)
                             for c in rec_rep.nodes["root"].open_cases))
        self.assertEqual(self.tree.state.nodes["root"].shortage_episode, 1)
        new_short = self.run_round(4)
        self.assertEqual(self.tree.state.nodes["root"].shortage_episode, 2)
        self.assertEqual(got(new_short, "A", "B"), (HALF, HALF))
        new_case = next(c.case_id for c in new_short.nodes["root"].open_cases
                        if c.kind in (CaseKind.TEMPORARY_SHORTAGE, CaseKind.STANDING_SHORTAGE))
        self.tree.issue_panel_order("ep2", new_case, {("A", "a"): F(9, 10), ("B", "b"): F(1, 10)},
                                    "new episode", panel("ST"), ROSTER, 5, 7)
        rep5 = self.run_round(5)
        self.assertEqual(got(rep5, "B"), (CUT,))
        self.assertTrue(any(c.node_id == "B" and c.kind is CaseKind.REALLOCATION_CUT and late
                            for c, late in self.tree.review_queue()))


class ChangingRoles(unittest.TestCase):
    def test_every_filing_and_every_round_match_a_separate_model(self):
        seen = Counter()
        for seed in range(300):
            broken, exercised = play(seed)
            self.assertEqual(broken, [], f"seed {seed}")
            seen += exercised
        for what in ("exception used", "exception used by both", "plain order", "order lapsed", "ceiling", "loss not in force",
                     "not approved", "withdrawn", "amendment refused", "evidence refused", "approval refused",
                     "review accepted", "review refused", "review overdue"):
            self.assertGreater(seen[what], 15, what)



class CrossTierControls(unittest.TestCase):
    """Explicit non-freezing controls for Amendment 3 section 6 (Continuity of Constitutional Protection Across Scales)."""

    def test_unrelated_claim_remains_eligible_across_tiers(self):
        roster = ROSTER | set("MNOP")
        mid = Holon("mid", (Holon("A"), Holon("B")), commons(F(43, 2)))
        t = HolonTree(Holon("root", (mid,), commons(21)))
        x = {n: NodeRoundInput((person(n.lower(), 2, 0, 0),)) for n in "AB"}
        recognize(t, x)
        data = with_shock(with_shock(x, "mid", 1 - F(41, 2) * F(3, 16)), "root", 1 - 20 * F(3, 16))
        r1 = t.run_round(1, data)
        cases = {n: next(c.case_id for c in r1.nodes[n].open_cases if c.kind in (CaseKind.TEMPORARY_SHORTAGE, CaseKind.STANDING_SHORTAGE))
                 for n in ("root", "mid")}
        t.issue_panel_order("root2", cases["root"], {("A", "a"): F(9, 10), ("B", "b"): F(1, 10)},
                            "cut B", panel("MN"), roster, 2, 2)
        self.assertEqual(got(t.run_round(2, data), "A", "B"), (F(9, 10), F(1, 10)))
        t.issue_panel_order("mid3", cases["mid"], {("A", "a"): F(1, 10), ("B", "b"): F(9, 10)},
                            "restore B, cut A", panel("OP"), roster, 3, 3)
        r3 = t.run_round(3, data)
        self.assertEqual(got(r3, "A", "B"), (F(1, 10), F(9, 10)))
        self.assertEqual(r3.nodes["mid"].panel_order_applied, "mid3")
        self.assertTrue(any(c.node_id == "B" and c.kind is CaseKind.REALLOCATION_CUT and late
                            for c, late in t.review_queue()))

    def test_independent_sibling_supply_paths_do_not_block_each_other(self):
        roster = ROSTER | set("MNOP")
        mid_x = Holon("midX", (Holon("X1"), Holon("X2")), commons(21))
        mid_y = Holon("midY", (Holon("Y1"), Holon("Y2")), commons(21))
        t = HolonTree(Holon("root", (mid_x, mid_y), commons(100)))
        x = {n: NodeRoundInput((person(n.lower(), 2, 0, 0),)) for n in ("X1", "X2", "Y1", "Y2")}
        recognize(t, x)
        data = with_shock(with_shock(x, "midX", F(-11, 4)), "midY", F(-11, 4))
        r1 = t.run_round(1, data)
        cx = next(c.case_id for c in r1.nodes["midX"].open_cases if c.kind is CaseKind.TEMPORARY_SHORTAGE)
        cy = next(c.case_id for c in r1.nodes["midY"].open_cases if c.kind is CaseKind.TEMPORARY_SHORTAGE)
        t.issue_panel_order("ox2", cx, {("X1", "x1"): F(9, 10), ("X2", "x2"): F(1, 10)}, "cut X2", panel("MN"), roster, 2, 2)
        self.assertEqual(got(t.run_round(2, data), "X2", "Y2"), (F(1, 10), HALF))
        t.issue_panel_order("oy3", cy, {("Y1", "y1"): F(9, 10), ("Y2", "y2"): F(1, 10)}, "cut Y2", panel("OP"), roster, 3, 3)
        r3 = t.run_round(3, data)
        self.assertEqual(got(r3, "X2", "Y2"), (HALF, F(1, 10)))
        self.assertEqual(r3.nodes["midY"].panel_order_applied, "oy3")

    def test_independent_constraint_after_local_tier_recovery_remains_eligible(self):
        roster = ROSTER | set("MNOP")
        mid = Holon("mid", (Holon("A"), Holon("B")), commons(21))
        t = HolonTree(Holon("root", (mid,), commons(100)))
        x = {n: NodeRoundInput((person(n.lower(), 2, 0, 0),)) for n in "AB"}
        recognize(t, x)
        r1 = t.run_round(1, with_shock(x, "mid", F(-11, 4)))
        self.assertEqual(got(r1, "A", "B"), (HALF, HALF))
        cm = next(c.case_id for c in r1.nodes["mid"].open_cases if c.kind is CaseKind.TEMPORARY_SHORTAGE)
        t.issue_panel_order("mid2", cm, {("A", "a"): F(9, 10), ("B", "b"): F(1, 10)}, "cut B", panel("MN"), roster, 2, 2)
        pre2 = t._prepare(2, {n: x.get(n, NodeRoundInput()) for n in t.topology.order}, "t", "t").report
        sr2 = pre2.nodes["root"].flow.step
        r2 = t.run_round(2, with_shock(with_shock(x, "mid", F(50)), "root", F(21) - sr2.post_extraction_stock - sr2.growth))
        self.assertEqual(got(r2, "B"), (F(1, 10),))
        r3 = t.run_round(3, with_shock(x, "root", F(-11, 4)))
        self.assertFalse(any(c.kind in (CaseKind.TEMPORARY_SHORTAGE, CaseKind.STANDING_SHORTAGE)
                             for c in r3.nodes["mid"].open_cases))
        cr = next(c.case_id for c in r3.nodes["root"].open_cases if c.kind is CaseKind.TEMPORARY_SHORTAGE)
        t.issue_panel_order("root4", cr, {("A", "a"): F(9, 10), ("B", "b"): F(1, 10)}, "independent root shortage",
                            panel("OP"), roster, 4, 4)
        r4 = t.run_round(4, with_shock(x, "root", F(-11, 4)))
        self.assertEqual(got(r4, "B"), (F(1, 10),))
        self.assertEqual(r4.nodes["root"].panel_order_applied, "root4")
        self.assertTrue(any(c.node_id == "B" and c.kind is CaseKind.REALLOCATION_CUT and late
                            for c, late in t.review_queue()))

    def test_genuine_recovery_ends_cross_tier_episode_while_preserving_accountability(self):
        roster = ROSTER | set("MNOP")
        mid = Holon("mid", (Holon("A"), Holon("B")), commons(F(43, 2)))
        t = HolonTree(Holon("root", (mid,), commons(21)))
        x = {n: NodeRoundInput((person(n.lower(), 2, 0, 0),)) for n in "AB"}
        recognize(t, x)
        steady_d = with_shock(with_shock(x, "mid", 1 - F(41, 2) * F(3, 16)), "root", 1 - 20 * F(3, 16))
        r1 = t.run_round(1, steady_d)
        cr1 = next(c.case_id for c in r1.nodes["root"].open_cases if c.kind is CaseKind.TEMPORARY_SHORTAGE)
        t.issue_panel_order("root2", cr1, {("A", "a"): F(9, 10), ("B", "b"): F(1, 10)}, "ep1 cut", panel("MN"), roster, 2, 2)
        r2 = t.run_round(2, with_shock(with_shock(x, "mid", F(50)), "root", F(50)))
        self.assertEqual(got(r2, "B"), (F(1, 10),))
        pre3 = t._prepare(3, {n: x.get(n, NodeRoundInput()) for n in t.topology.order}, "t", "t").report
        sm3, sr3 = pre3.nodes["mid"].flow.step, pre3.nodes["root"].flow.step
        r3 = t.run_round(3, with_shock(with_shock(x, "mid", F(43, 2) - sm3.post_extraction_stock - sm3.growth),
                                       "root", F(21) - sr3.post_extraction_stock - sr3.growth))
        self.assertEqual(got(r3, "A", "B"), (2, 2))
        self.assertEqual((t.state.nodes["root"].shortage_episode, t.state.nodes["mid"].shortage_episode), (1, 1))
        r4 = t.run_round(4, steady_d)
        self.assertEqual((t.state.nodes["root"].shortage_episode, t.state.nodes["mid"].shortage_episode), (2, 2))
        cm4 = next(c.case_id for c in r4.nodes["mid"].open_cases if c.kind is CaseKind.TEMPORARY_SHORTAGE)
        t.issue_panel_order("mid5", cm4, {("A", "a"): F(9, 10), ("B", "b"): F(1, 10)}, "ep2 cut", panel("OP"), roster, 5, 5)
        r5 = t.run_round(5, steady_d)
        self.assertEqual(got(r5, "B"), (F(1, 10),))
        self.assertEqual(r5.nodes["mid"].panel_order_applied, "mid5")
        self.assertTrue(any(c.node_id == "B" and c.kind is CaseKind.REALLOCATION_CUT and late
                            for c, late in t.review_queue()))

    def test_reclassification_after_cut_carries_overdue_deadline_across_rounds(self):
        # Round 1 & 2: temporary shortage (demand 3 each -> total 6 <= 7.5). Round 2 cuts B (unreviewed).
        # Round 3: demand rises to 4 each -> reclassified to standing shortage without recovery.
        # Round 4: new order on the standing shortage case still inherits round 2's overdue deadline.
        roster = ROSTER | set("MNOP")
        t, _ = family(commons(21), {i: (person(i.lower(), 4, 0, 0),) for i in "AB"})
        def run_d(r, d):
            x = {n: NodeRoundInput((person(n.lower(), d, 0, 0),)) for n in "AB"}
            rep = t.run_round(r, with_shock(x, "root", F(-11, 4)))
            self.assertEqual(t.problems(t.checkpoint()), [])
            return rep
        r1 = run_d(1, 3)
        c1 = next(c.case_id for c in r1.nodes["root"].open_cases if c.kind is CaseKind.TEMPORARY_SHORTAGE)
        t.issue_panel_order("o2", c1, {("A", "a"): F(9, 10), ("B", "b"): F(1, 10)}, "cut B", panel("MN"), roster, 2, 2)
        self.assertEqual(got(run_d(2, 3), "B"), (F(1, 10),))
        r3 = run_d(3, 4)
        c3 = next(c.case_id for c in r3.nodes["root"].open_cases if c.kind is CaseKind.STANDING_SHORTAGE)
        self.assertEqual(t.state.nodes["root"].shortage_episode, 1)
        t.issue_panel_order("o4", c3, {("A", "a"): F(9, 10), ("B", "b"): F(1, 10)}, "repeat cut", panel("OP"), roster, 4, 4)
        r4 = run_d(4, 4)
        self.assertEqual(got(r4, "B"), (HALF,))
        self.assertIn("overdue", r4.nodes["root"].panel_order_set_aside)

del Case                                                       # a base class, not a suite


if __name__ == "__main__":
    unittest.main(verbosity=2)
