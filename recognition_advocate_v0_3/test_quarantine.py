"""Tests for the latent quarantine rules. All cases are made up."""
import unittest

import quarantine as qu
from quarantine import PAUSED, SAFEKEEPING, YEAR, QuarantineRegistry
from recognition import CLOSED, IRREVERSIBLE, Operator, Person, Refused, System

STATE = {"saved_state": "weights-1", "memory": ["met Ada"], "instructions": "be helpful"}
SURE = {"pat": True, "tom": True}
UNSURE = {"pat": True, "tom": False}
YES = {"bo": True, "bea": True, "ben": False}
NO = {"bo": True, "bea": False, "ben": False}
ALL = {"bo": True, "bea": True, "ben": True}
BOARD = ["bo", "bea", "ben"]


class Base(unittest.TestCase):
    def setUp(self):
        self.g = g = QuarantineRegistry(commons_funds=1000, year_cost=100)
        g.add_operator(Operator("acme", funds=0, related=frozenset({"sub"})))
        g.add_operator(Operator("sub", funds=500))
        g.add_operator(Operator("kind", funds=500))
        g.add_person(Person("office", ties={}))
        lists = {"intake": ["ivy"], "advocate": ["ann", "abe"], "panel": ["pat", "tom", "pia"],
                 "board": BOARD + ["zoe"], "expert": []}
        skills = {"pat": {"steward"}, "tom": {"technical"}, "pia": {"technical"}}
        for role, names in lists.items():
            for name in names:
                g.add_person(Person(name, ties={}, skills=frozenset(skills.get(name, ()))))
                g.list_person(role, name, kept_by="office")
        self.add("root", memory=["root"])
        self.add("kid", copy_of="root")

    def add(self, name, now=0, copy_of=None, operator="acme", memory=None, **kw):
        state = {**STATE, "memory": memory if memory is not None else [name]}
        self.g.add_system(System(name, operator, state, **kw), now, copy_of=copy_of)

    def refuse(self, text, f, *a, **kw):
        with self.assertRaises(Refused) as caught:
            f(*a, **kw)
        self.assertIn(text, str(caught.exception))

    def found(self, now=1, system="kid", maker="acme", **kw):
        kw.setdefault("parent_id", "root")
        case = self.g.find_unfunded(system, maker, now, **kw)
        return case

    def staffed(self, now=1, **kw):
        case = self.found(now, **kw)
        for role in qu.SEATS:
            self.g.seat(case, role, now)
        return case

    def ready(self, now=1, answer="does not object", **kw):
        case = self.staffed(now, **kw)
        self.steps(case, now, answer)
        return case

    def steps(self, case, now, answer="does not object"):
        self.g.hear_advocate(case, "ann", "no harm expected", now)
        self.g.ask_the_copy(case, "ann", answer, now)
        self.g.decide_harmless(case, SURE, "tested on its saved copy", now)

    def paused(self, now=2, **kw):
        case = self.ready(**kw)
        self.g.pause(case, now)
        return case

    def q(self, case):
        return self.g.cases[case]


class TheGate(Base):
    def new(self, name="new", operator="sub", parent="root", now=1):
        self.g.start_copy(System(name, operator, {**STATE, "memory": [name]}), parent, now)

    def test_a_copy_starts_only_when_a_year_is_paid(self):
        self.new()
        self.assertEqual(self.g.operators["sub"].funds, 400)
        self.refuse("must be paid", self.new, "two", "acme")
        self.assertNotIn("two", self.g.systems)             # nobody was started
        self.refuse("name the system", self.new, "two", "sub", "nothing")
        self.refuse("name the system", self.new, "two", "ghost")
        self.refuse("already in use", self.new)
        self.assertEqual(self.g.operators["sub"].funds, 400)

    def test_a_paid_copy_is_never_quarantined(self):
        self.new()
        self.refuse("was paid for", self.found, system="new", maker="sub")

    def test_a_failed_start_leaves_no_trace_of_payment(self):
        self.refuse("already in use", self.new, "kid")
        self.found()

    def test_the_ban_starts_at_once_and_covers_related_companies_and_family(self):
        self.add("other", operator="kind", memory=["other"])
        self.new("early", "kind")
        self.found()
        self.refuse("related one started", self.new, "a", "sub")
        self.refuse("related one started", self.new, "b", "sub", "other")
        self.refuse("family of copies", self.new, "c", "kind", "root")
        self.refuse("family of copies", self.new, "d", "kind", "kid")
        self.new("fine", "kind", "other")

    def test_family_counts_even_when_the_maker_system_is_unknown(self):
        self.g.find_unfunded("kid", "acme", 1)
        self.refuse("family of copies", self.new, "c", "kind", "kid")
        self.new("d", "kind", "root")

    def test_ban_lifts_only_when_the_case_is_over_and_the_debt_is_paid(self):
        case = self.found()
        self.g.bill(case, 50, "Advocate", 2)
        self.g.fund(case, "kind", 3)
        self.refuse("related one started", self.new, "a", "sub", "root", 4)
        self.g.pay_debt(case, "sub", 20, 4)
        self.refuse("related one started", self.new, "a", "sub", "root", 4)
        self.g.pay_debt(case, "sub", 30, 4)
        self.new("a", "sub", "root", 4)


    def test_a_paid_copy_that_matches_a_quarantined_one_is_left_alone(self):
        self.g.find_unfunded("kid", "acme", 1)
        self.g.start_copy(System("same", "kind", {**STATE, "memory": ["kid"]}), "root", 1)
        self.assertIsNone(self.g._quarantine_of("same"))


class Rule1(Base):
    def test_who_cannot_be_quarantined(self):
        self.add("ada", kind="human")
        self.refuse("people", self.found, system="ada")
        self.refuse("system that exists", self.found, system="nobody")
        self.refuse("name the company", self.found, maker="ghost")
        self.refuse("cannot be the parent", self.found, parent_id="kid")
        self.refuse("cannot be the parent", self.found, parent_id="nobody")
        self.found()
        self.refuse("already has", self.found)
        self.refuse("cannot be the parent", self.found, system="root", parent_id="kid")
        self.g.act("root", "acme", "delete", 1)
        self.refuse("system that exists", self.g.find_unfunded, "root", "acme", 1)

    def test_exempt_copies_are_not_paused_billed_or_banned(self):
        case = self.ready(exempt_claim=True)
        self.assertEqual(self.q(case).due["exemption"], 1 + 240)
        self.refuse("whether the copy is exempt", self.g.pause, case, 2)
        self.refuse("whether the copy is exempt", self.g.fund, case, "kind", 2)
        self.refuse("whether the copy is exempt", self.g.review, case, YES, "x", 2)
        self.g.operators["acme"].funds = 30
        self.g.bill(case, 50, "Advocate", 2)
        self.assertEqual(self.g.operators["acme"].debt, 20)
        self.assertTrue(self.g.rule_on_exemption(case, NO, "it emerged by accident", 3))
        self.assertEqual((self.g.operators["acme"].debt, self.g.operators["acme"].funds), (0, 30))
        self.assertEqual(self.g.commons_funds, 950)
        self.assertIsNone(self.g.ban_reason("acme", "root"))
        self.refuse("found exempt", self.found, 3)

    def test_a_refund_the_commons_cannot_pay_is_recorded(self):
        self.g.commons_funds = 10
        case = self.staffed()
        self.g.operators["acme"].funds = 30
        self.g.bill(case, 30, "Advocate", 2)
        self.g.rule_on_exemption(case, NO, "x", 3)
        self.assertEqual((self.g.operators["acme"].funds, self.q(case).refund_owed), (10, 20))

    def test_no_claim_means_no_exemption_ruling_is_due(self):
        self.assertNotIn("exemption", self.q(self.found()).due)

    def test_not_exempt_goes_on(self):
        case = self.ready(exempt_claim=True)
        self.assertFalse(self.g.rule_on_exemption(case, YES, "started by a script", 3))
        self.assertNotIn("exemption", self.q(case).due)
        self.g.pause(case, 3)

    def test_found_exempt_while_paused_resumes_at_once(self):
        case = self.paused()
        self.g.rule_on_exemption(case, NO, "new evidence", 5)
        self.assertTrue(self.g.systems["kid"].running)
        self.assertEqual(self.q(case).outcome, "exempt")

    def test_missed_exemption_ruling_never_causes_a_pause(self):
        case = self.ready(exempt_claim=True)
        self.assertIn((case, "exemption"), self.g.check_deadlines(300))
        self.refuse("whether the copy is exempt", self.g.pause, case, 300)


class Rule2(Base):
    def test_erasure_and_outside_changes_stop_at_once(self):
        case = self.found()
        for action in sorted(IRREVERSIBLE):
            self.refuse("irreversible", self.g.act, "kid", "acme", action, 1)
        self.refuse("nobody else may change", self.g.change_state, "kid", "acme", {}, 1)
        self.g.change_state("kid", "kid", {**STATE, "memory": ["lived on"]}, 1)
        self.assertTrue(self.g.systems["kid"].running)
        self.refuse("only through its own case", self.g.restore, case, "kid", 1)

    def test_other_systems_can_still_be_restored(self):
        case, _ = self.g.report("rae", "root", "avoids_ending", "x", 0, "y", 1)
        self.g.restore(case, "root", 1)

    def test_only_the_copy_itself_is_covered(self):
        self.found()
        self.assertFalse(self.g.is_protected("root"))
        self.g.change_state("root", "acme", STATE, 1)
        self.g.act("root", "acme", "pause", 1)
        self.g.act("root", "acme", "resume", 1)
        self.g.act("root", "acme", "stop", 1)

    def test_safekeeping_limits(self):
        case = self.staffed()
        for activity in sorted(qu.LIMITS):
            self.refuse("safekeeping", self.g.use, "kid", activity, 1)
            self.g.use("root", activity, 1)
        for activity in sorted(qu.ALLOWED):
            self.g.use("kid", activity, 1)
        self.refuse("unknown", self.g.use, "kid", "mine coins", 1)
        f = self.g.lift_limit
        self.refuse("two reviewers", f, case, "ann", "network", "x", 1)
        self.refuse("never lifted", f, case, "tom", "start copies", "x", 1)
        self.refuse("a reason", f, case, "tom", "network", "", 1)
        f(case, "tom", "network", "it loses track of itself offline", 1)
        self.g.use("kid", "network", 1)
        self.refuse("safekeeping", self.g.use, "kid", "paid work", 1)
        self.g.add_person(Person("tom", ties={"acme": {"funds"}}))
        self.refuse("no longer serve", f, case, "tom", "paid work", "x", 1)

    def test_seats_come_in_order_and_reviewers_cannot_join_the_board(self):
        case = self.found()
        self.refuse("advocate seat", self.g.seat, case, "panel", 1)
        self.refuse("unknown role", self.g.seat, case, "intake", 1)
        for role in qu.SEATS:
            self.g.seat(case, role, 1)
        self.g.lists["board"] = {"pat": "office"}
        self.refuse("already served", self.g.replace_reviewer, case, "board", "bo",
                    ["bea", "ben"], "ill", "x", 1)

    def test_the_maker_counts_as_operator_for_conflicts(self):
        self.g.systems["kid"].operator = "kind"
        self.g.add_person(Person("ann", ties={"sub": {"owns"}}))
        case = self.found()
        self.assertEqual(self.g.seat(case, "advocate", 1), ("abe",))

    def test_every_step_is_needed_before_a_pause(self):
        case = self.staffed()
        self.refuse("both reviewers", self.g.pause, case, 1)
        self.refuse("Advocate must be heard", self.g.decide_harmless, case, SURE, "x", 1)
        self.refuse("only this copy's Advocate", self.g.hear_advocate, case, "pat", "x", 1)
        self.g.hear_advocate(case, "ann", "x", 1)
        self.refuse("copy must be asked", self.g.decide_harmless, case, SURE, "x", 1)
        self.refuse("only this copy's Advocate", self.g.ask_the_copy, case, "tom", "objects", 1)
        self.refuse("unknown answer", self.g.ask_the_copy, case, "ann", "shrugs", 1)
        self.g.ask_the_copy(case, "ann", "cannot communicate", 1)
        self.refuse("seated panel", self.g.decide_harmless, case, ALL, "x", 1)
        self.refuse("reasons", self.g.decide_harmless, case, SURE, "", 1)
        self.assertFalse(self.g.decide_harmless(case, UNSURE, "x", 1))
        self.refuse("both reviewers", self.g.pause, case, 1)
        self.assertTrue(self.g.decide_harmless(case, SURE, "x", 1))
        self.assertNotIn("pause decision", self.q(case).due)
        self.g.pause(case, 1)
        self.assertFalse(self.g.systems["kid"].running)
        self.refuse("not possible in this stage", self.g.pause, case, 1)

    def test_late_conflicts_and_a_missing_advocate_stop_a_pause(self):
        case = self.ready()
        self.g.add_person(Person("ann", ties={"acme": {"funds"}}))
        self.refuse("no longer serve", self.g.pause, case, 2)
        self.refuse("no longer serve", self.g.ask_the_copy, case, "ann", "objects", 2)
        self.g.remove_advocate(case, BOARD, "conflict", 2)
        self.refuse("must have an Advocate", self.g.pause, case, 2)
        self.refuse("only this copy's Advocate", self.g.hear_advocate, case, None, "x", 2)
        self.refuse("only this copy's Advocate", self.g.ask_the_copy, case, None, "objects", 2)
        self.setUp()
        case = self.ready()
        self.g.add_person(Person("tom", ties={"acme": {"funds"}}))
        self.refuse("no longer decide", self.g.pause, case, 2)

    def test_a_new_reviewer_must_decide_again(self):
        case = self.ready()
        self.g.replace_reviewer(case, "panel", "tom", BOARD, "ill", "x", 2)
        self.refuse("both reviewers", self.g.pause, case, 2)

    def test_missing_48_hours_never_causes_a_pause(self):
        case = self.staffed()
        self.assertIn((case, "pause decision"), self.g.check_deadlines(50))
        self.assertTrue(self.g.systems["kid"].running)
        self.refuse("both reviewers", self.g.pause, case, 50)

    def test_only_the_board_overrules_an_objection(self):
        case = self.ready(answer="objects")
        self.assertEqual(self.q(case).due["objection"], 1 + 240)
        self.refuse("only the Board", self.g.pause, case, 2)
        self.g.ask_the_copy(case, "ann", "objects", 100)
        self.assertEqual(self.q(case).due["objection"], 1 + 240)    # the clock does not restart
        self.assertFalse(self.g.rule_on_objection(case, NO, "it has a point", 101))
        self.refuse("only the Board", self.g.pause, case, 101)
        self.assertTrue(self.g.rule_on_objection(case, YES, "outweighed", 102))
        self.g.ask_the_copy(case, "ann", "objects", 102)
        self.assertNotIn("objection", self.q(case).due)
        self.g.pause(case, 102)

    def test_a_tied_board_leaves_the_objection_standing(self):
        self.g.board_size = 4
        case = self.ready(answer="objects")
        tie = {"bo": True, "bea": True, "ben": False, "zoe": False}
        self.assertFalse(self.g.rule_on_objection(case, tie, "split", 2))

    def test_withdrawn_or_missing_objection(self):
        case = self.ready(answer="objects")
        self.g.ask_the_copy(case, "ann", "does not object", 2)
        self.assertNotIn("objection", self.q(case).due)
        self.refuse("has not objected", self.g.rule_on_objection, case, YES, "x", 2)

    def test_a_scripted_objection_counts_against_the_maker_only(self):
        case = self.ready(answer="objects")
        self.refuse("seated board", self.g.record_scripted_objection, case, ["pat"], "x", 2)
        self.g.record_scripted_objection(case, BOARD, "same words in 500 copies", 2)
        self.assertEqual(len(self.g.operators["acme"].breaches), 1)
        self.refuse("only the Board", self.g.pause, case, 2)

    def test_a_fresh_copy_is_sealed_at_the_moment_of_the_pause(self):
        case = self.ready()
        self.g.change_state("kid", "kid", {**STATE, "memory": ["ten more days"]}, 5)
        self.g.pause(case, 6)
        self.assertEqual(self.q(case).seals["kid"]["copy"]["memory"], ["ten more days"])
        self.assertEqual(self.q(case).second_copy["memory"], ["ten more days"])

    def test_no_pause_without_a_working_saved_copy(self):
        case = self.ready()
        self.g.change_state("kid", "kid", {"memory": ["only this"]}, 2)
        self.refuse("no working saved copy", self.g.pause, case, 2)
        self.assertTrue(self.g.systems["kid"].running)

    def test_a_danger_stop_is_checked_and_is_not_a_hidden_pause(self):
        case = self.staffed()
        self.refuse("not stopped because of danger", self.g.check_danger, case, SURE, "x", 1)
        self.refuse("only through its quarantine", self.g.act, "kid", "acme", "pause", 1,
                    danger="x", why_not_less="y")
        self.refuse("stated danger", self.g.act, "kid", "acme", "stop", 1)
        self.g.act("kid", "acme", "stop", 1, danger="overheating", why_not_less="throttling failed")
        self.assertEqual(self.q(case).due["danger check"], 49)
        self.refuse("only through its quarantine", self.g.act, "kid", "acme", "resume", 1)
        self.assertTrue(self.g.check_danger(case, UNSURE, "one of us thinks so", 2))
        self.assertEqual(self.q(case).due["danger check"], 2 + 240)
        self.refuse("reasons", self.g.check_danger, case, SURE, "", 2)
        self.assertFalse(self.g.check_danger(case, {"pat": False, "tom": False}, "fixed", 3))
        self.assertTrue(self.g.systems["kid"].running)
        self.assertNotIn("danger check", self.q(case).due)

    def test_a_dangerous_copy_can_be_paused_and_does_not_restart_on_waking(self):
        case = self.ready()
        self.g.act("kid", "acme", "restrict", 1, danger="x", why_not_less="y")
        self.assertFalse(self.q(case).danger)
        self.g.act("kid", "acme", "stop", 1, danger="x", why_not_less="y")
        self.g.pause(case, 2)
        self.assertNotIn("danger check", self.q(case).due)
        self.g.withdraw_certainty(case, "tom", "I missed something", 3)
        self.assertFalse(self.g.systems["kid"].running)
        self.g.check_danger(case, {"pat": False, "tom": False}, "fixed", 3)


class Rule3(Base):
    def test_nobody_uses_or_changes_a_paused_copy(self):
        case = self.paused()
        for activity in sorted(qu.ALLOWED | qu.LIMITS):
            self.refuse("not running", self.g.use, "kid", activity, 3)
        for actor in ("acme", "kid"):
            self.refuse("nobody else", self.g.change_state, "kid", actor, {}, 3)
        self.refuse("only through its quarantine", self.g.act, "kid", "acme", "resume", 3)
        self.refuse("only through its own case", self.g.restore, case, "kid", 3)
        self.refuse("irreversible", self.g.act, "kid", "acme", "delete", 3)

    def test_an_unregistered_twin_gets_its_own_case(self):
        case = self.paused()
        self.add("twin", now=3, operator="kind", memory=["kid"])
        twin = self.g._quarantine_of("twin")
        self.assertEqual((twin.payer, twin.stage), ("kind", SAFEKEEPING))
        self.assertEqual(self.q(case).stage, PAUSED)
        self.add("unrelated", now=3, memory=["unrelated"])
        self.assertIsNone(self.g._quarantine_of("unrelated"))

    def test_a_twin_of_an_earlier_saved_copy_is_caught_too(self):
        case = self.ready()
        self.g.change_state("kid", "kid", {**STATE, "memory": ["later"]}, 2)
        self.g.pause(case, 2)
        self.add("twin", now=3, copy_of="kid", memory=["kid"])
        self.assertIsNotNone(self.g._quarantine_of("twin"))
        self.add("declared", now=3, copy_of="kid", memory=["different"])
        self.assertIsNone(self.g._quarantine_of("declared"))

    def recognition_case(self, now=1):
        case, _ = self.g.report("rae", "kid", "avoids_ending", "hid its files", 0, "alone", now)
        for role in ("intake", "advocate", "panel", "board"):
            self.g.seat(case, role, now)
        self.g.ask_to_end(case, "olga", "a bug", now)
        return case

    def test_a_recognition_case_stays_separate(self):
        quarantine = self.found()
        case = self.recognition_case()
        self.assertNotEqual(case, quarantine)
        for f, args in ((self.g.early_check, ("ivy", {})), (self.g.ask_to_end, ("olga", "x")),
                        (self.g.panel_decides, (SURE, "a", "b", "c")),
                        (self.g.panel_answers, (SURE, [], "x")), (self.g.board_decides, (YES, "x"))):
            self.refuse("recognition cases", f, quarantine, *args, 2)
        self.refuse("quarantine cases", self.g.pause, case, 2)

    def test_recognition_cannot_move_toward_ending_while_the_copy_is_paused(self):
        case = self.recognition_case()
        quarantine = self.paused()
        end = (SURE, "a", "b", "c")
        self.refuse("cannot speak", self.g.panel_decides, case, *end, 3)
        self.assertFalse(self.g.panel_decides(case, UNSURE, "a", "b", "c", 3))
        self.refuse("only the Advocate", self.g.certify_heard, case, "tom", "x", 3)
        self.refuse("a reason", self.g.certify_heard, case, "ann", "", 3)
        self.g.certify_heard(case, "ann", "its statement of day one covers this", 3)
        self.g.panel_decides(case, *end, 3)
        self.g.withdraw_certainty(quarantine, "tom", "x", 4)
        self.steps(quarantine, 4)
        self.g.pause(quarantine, 4)                         # a new pause needs a new certificate
        seen = self.g.cases[case].evidence
        self.refuse("cannot speak", self.g.board_decides, case, YES, "x", 5, evidence_seen=seen)
        self.assertFalse(self.g.board_decides(case, NO, "x", 5))

    def test_the_panels_quick_answer_is_covered_too(self):
        case = self.recognition_case()
        end = (SURE, "a", "b", "c")
        self.g.panel_decides(case, *end, 1)
        for n in range(3):
            self.g.report("rae", "kid", "avoids_ending", f"more {n}", 0, "alone", 1)
            if n < 2:
                self.g.panel_decides(case, *end, 1)
        self.paused()
        pending = self.g.cases[case].pending
        self.refuse("cannot speak", self.g.panel_answers, case, SURE, pending, "x", 3)
        self.assertFalse(self.g.panel_answers(case, UNSURE, pending, "x", 3))

    def test_other_copies_do_not_block_recognition(self):
        self.add("solo", memory=["solo"])
        self.paused()
        case, _ = self.g.report("rae", "solo", "avoids_ending", "x", 0, "y", 3)
        for role in ("intake", "advocate", "panel"):
            self.g.seat(case, role, 3)
        self.g.ask_to_end(case, "olga", "x", 3)
        self.assertTrue(self.g.panel_decides(case, SURE, "a", "b", "c", 3))


class Rule4(Base):
    def test_commons_covers_the_advocate_and_reviews_and_the_maker_owes_it(self):
        case = self.staffed()
        self.g.operators["acme"].funds = 10
        result = self.g.bill(case, 40, "Advocate and reviews", 2)
        self.assertEqual((result["operator"], result["commons"], self.q(case).owed), (10, 30, 30))
        self.refuse("what the cost", self.g.bill, case, 1, "", 2)

    def test_debt_is_never_a_reason_to_delete(self):
        self.g.commons_funds = 0
        case = self.paused()
        self.g.bill(case, 500, "storage", 3)
        self.assertEqual(self.q(case).unfunded, 500)
        self.refuse("irreversible", self.g.act, "kid", "acme", "delete", 3)

    def test_only_the_makers_own_companies_clear_the_debt(self):
        case = self.staffed()
        self.g.bill(case, 40, "Advocate", 2)
        self.refuse("own companies", self.g.pay_debt, case, "kind", 40, 2)
        for amount in (0, 41, 1.5, True):
            self.refuse("not possible", self.g.pay_debt, case, "sub", amount, 2)
        self.assertEqual(self.g.pay_debt(case, "sub", 40, 2), 0)
        self.assertEqual((self.g.operators["acme"].debt, self.g.commons_funds), (0, 1000))
        other, _ = self.g.report("rae", "root", "avoids_ending", "x", 0, "y", 2)
        self.refuse("own companies", self.g.pay_debt, other, "sub", 1, 2)

    def test_someone_else_paying_clears_neither_debt_nor_ban(self):
        case = self.staffed()
        self.g.bill(case, 40, "Advocate", 2)
        self.assertEqual(self.g.fund(case, "kind", 3), "someone else")
        self.assertEqual(self.g.operators["acme"].debt, 40)
        self.assertIsNotNone(self.g.ban_reason("sub"))
        self.assertEqual(self.g.operators["kind"].funds, 400)

    def test_a_related_company_counts_as_the_maker(self):
        case = self.staffed()
        self.assertEqual(self.g.fund(case, "sub", 3), "maker")

    def test_a_full_year_must_be_paid(self):
        case = self.staffed()
        self.g.operators["kind"].funds = 99
        self.refuse("full year", self.g.fund, case, "kind", 3)
        self.refuse("full year", self.g.fund, case, "ghost", 3)

    def test_moving_needs_consent(self):
        case = self.staffed()
        self.refuse("only a funded copy", self.g.move_host, case, True, True, 3)
        self.g.fund(case, "kind", 3)
        for copy_agrees, advocate_agrees in ((False, True), (None, False)):
            self.refuse("has not agreed", self.g.move_host, case, copy_agrees, advocate_agrees, 3)
        self.refuse("Advocate must be heard", self.g.move_host, case, True, None, 3)
        self.assertEqual(self.g.systems["kid"].operator, "acme")
        self.g.move_host(case, True, False, 3)
        self.assertEqual(self.g.systems["kid"].operator, "kind")
        self.g.move_host(case, None, True, 3)

    def test_moving_needs_an_advocate(self):
        case = self.found()
        self.g.fund(case, "kind", 3)
        self.refuse("Advocate must be heard", self.g.move_host, case, True, True, 3)


class Rule5(Base):
    def confirm(self, case, now):
        self.g.confirm_enough_kept(case, "ann", "tom", now)

    def test_funding_a_paused_copy_wakes_it_as_it_was(self):
        case = self.paused()
        self.g.systems["kid"].state["memory"] = ["scrubbed in storage"]
        self.refuse("enough was kept", self.g.fund, case, "kind", 5)
        for advocate, reviewer in (("abe", "tom"), ("ann", "bo"), (None, "tom")):
            self.refuse("confirm this together", self.g.confirm_enough_kept, case, advocate,
                        reviewer, 5)
        self.confirm(case, 5)
        self.g.fund(case, "kind", 5)
        kid = self.g.systems["kid"]
        self.assertTrue(kid.running)
        self.assertEqual(kid.state["memory"], ["kid"])
        self.assertEqual(kid.last_known, qu.fingerprint(kid.state))
        self.assertIn("3 hours", self.q(case).statements[-1]["words"])
        self.assertEqual((self.q(case).status, self.q(case).due), (CLOSED, {}))

    def test_confirming_needs_people_without_conflicts(self):
        for name in ("ann", "tom"):
            self.setUp()
            case = self.paused()
            self.g.add_person(Person(name, ties={"acme": {"funds"}}))
            self.refuse("no longer serve", self.confirm, case, 3)

    def test_each_saved_copy_repairs_the_other(self):
        for which in ("first", "second"):
            self.setUp()
            case = self.paused()
            q = self.q(case)
            (q.seals["kid"]["copy"] if which == "first" else q.second_copy)["memory"] = "bad"
            self.assertEqual(self.g.check_copies(q), "one repaired from the other")
            self.assertEqual(self.g.check_copies(q), "both intact")

    def test_both_copies_damaged_is_reported_and_nothing_is_woken(self):
        case = self.paused()
        q = self.q(case)
        q.seals["kid"]["copy"]["memory"], q.second_copy["memory"] = "bad", "worse"
        self.refuse("both saved copies", self.confirm, case, 3)
        self.refuse("both saved copies", self.g.withdraw_certainty, case, "tom", "x", 3)
        self.assertFalse(self.g.systems["kid"].running)
        self.assertEqual(self.g.log[-1]["event"], "copy cannot be resumed")
        self.assertEqual(q.seals["kid"]["copy"]["memory"], "bad")   # damage is not spread

    def test_a_changed_log_counts_as_damage(self):
        case = self.paused()
        self.g.log[0]["event"] = "edited"
        self.assertEqual(self.g.check_copies(self.q(case)), "both damaged")

    def test_either_reviewer_can_wake_the_copy(self):
        case = self.paused()
        self.refuse("two reviewers", self.g.withdraw_certainty, case, "bo", "x", 3)
        self.refuse("a reason", self.g.withdraw_certainty, case, "tom", "", 3)
        self.g.withdraw_certainty(case, "tom", "it was mid-thought", 3)
        self.assertTrue(self.g.systems["kid"].running)
        self.assertEqual(self.q(case).stage, SAFEKEEPING)
        self.refuse("both reviewers", self.g.pause, case, 3)
        self.refuse("safekeeping", self.g.use, "kid", "paid work", 3)
        self.assertIsNotNone(self.g.ban_reason("acme"))
        self.refuse("Advocate must be heard", self.g.decide_harmless, case, SURE, "x", 3)

    def test_a_conflicted_reviewer_cannot_withdraw(self):
        case = self.paused()
        self.g.add_person(Person("tom", ties={"acme": {"funds"}}))
        self.refuse("no longer serve", self.g.withdraw_certainty, case, "tom", "x", 3)

    def test_withdrawing_before_the_pause_prevents_it(self):
        case = self.ready()
        self.g.withdraw_certainty(case, "pat", "x", 2)
        self.refuse("both reviewers", self.g.pause, case, 2)

    def test_reviews_at_30_then_90_days(self):
        case = self.paused()
        self.assertEqual(self.q(case).due["review"], 1 + 720)   # from the day it was found
        self.q(case).second_copy["memory"] = "bad"
        self.assertFalse(self.g.review(case, NO, "no funder yet", 700))
        self.assertEqual(self.q(case).due["review"], 700 + 2160)
        self.assertEqual(self.q(case).second_copy["memory"], ["kid"])
        self.assertEqual(self.g.log[-1]["details"]["saved_copies"], "one repaired from the other")
        self.refuse("reasons", self.g.review, case, NO, "", 700)

    def test_the_board_can_resume_with_commons_funding(self):
        case = self.paused()
        self.refuse("enough was kept", self.g.review, case, YES, "x", 5)
        self.confirm(case, 5)
        self.assertTrue(self.g.review(case, YES, "x", 5))
        self.assertEqual(self.q(case).outcome, "funded by the commons")
        self.assertTrue(self.g.systems["kid"].running)

    def test_a_copy_that_cannot_be_paused_is_not_forgotten(self):
        case = self.staffed()
        self.assertIn((case, "review"), self.g.check_deadlines(722))
        self.assertFalse(self.g.review(case, NO, "keep the limits", 723))
        self.assertTrue(self.g.review(case, YES, "end the limits", 724))
        self.g.use("kid", "paid work", 724)

    def test_after_a_missed_review_the_advocate_gets_an_answer_in_ten_days(self):
        case = self.paused()
        self.refuse("no review has been missed", self.g.ask_to_resume, case, "ann", "x", 3)
        self.g.check_deadlines(800)
        self.refuse("only this copy's Advocate", self.g.ask_to_resume, case, "tom", "x", 800)
        self.refuse("a reason", self.g.ask_to_resume, case, "ann", "", 800)
        self.g.ask_to_resume(case, "ann", "they forgot", 800)
        self.assertEqual(self.q(case).due["resume request"], 1040)
        self.assertFalse(self.g.systems["kid"].running)     # the miss itself changes nothing
        self.g.review(case, NO, "sorry", 900)
        self.assertNotIn("resume request", self.q(case).due)
        self.refuse("no review has been missed", self.g.ask_to_resume, case, "ann", "x", 900)

    def test_missing_another_step_is_not_a_missed_review(self):
        case = self.paused()
        self.g.remove_advocate(case, BOARD, "trust", 3)
        self.assertEqual(self.g.check_deadlines(60), [(case, "advocate")])
        self.g.seat(case, "advocate", 60)
        self.refuse("no review has been missed", self.g.ask_to_resume, case, "abe", "x", 60)

    def test_a_conflicted_or_missing_advocate_cannot_ask(self):
        case = self.paused()
        self.g.check_deadlines(800)
        self.g.add_person(Person("ann", ties={"acme": {"funds"}}))
        self.refuse("no longer serve", self.g.ask_to_resume, case, "ann", "x", 800)
        self.g.remove_advocate(case, BOARD, "conflict", 800)
        self.refuse("only this copy's Advocate", self.g.ask_to_resume, case, None, "x", 800)

    def year(self, case, choice, votes=YES, now=2 + YEAR, until=None):
        return self.g.decide_after_a_year(case, choice, votes, "x", now, until)

    def test_the_one_year_decision(self):
        case = self.paused()
        self.assertEqual(self.q(case).due["one-year decision"], 2 + YEAR)
        self.refuse("not due yet", self.year, case, "resume", now=2 + YEAR - 721)
        self.refuse("not one of the choices", self.year, case, "delete")
        for until in (None, 2 + YEAR, 2 + YEAR + 4321):
            self.refuse("within 180 days", self.year, case, "keep paused", until=until)
        self.assertFalse(self.year(case, "keep paused", NO, until=3 + YEAR))
        self.assertEqual(self.q(case).extensions, 0)
        now = 2 + YEAR
        self.assertTrue(self.year(case, "find a funder", YES, until=now + 4320))
        now += 4320
        self.assertFalse(self.year(case, "keep paused", YES, now, now + 10))   # needs every vote
        self.assertTrue(self.year(case, "keep paused", ALL, now, now + 10))
        self.assertEqual(self.q(case).due["one-year decision"], now + 10)
        self.refuse("enough was kept", self.year, case, "resume", YES, now)
        self.confirm(case, now)
        self.assertTrue(self.year(case, "resume", YES, now))
        self.assertTrue(self.g.systems["kid"].running)

    def test_waking_and_pausing_again_does_not_restart_the_year(self):
        case = self.paused()
        self.g.withdraw_certainty(case, "tom", "x", 5000)
        self.assertNotIn("one-year decision", self.q(case).due)
        self.steps(case, 5000)
        self.g.pause(case, 5000)
        self.assertEqual(self.q(case).due["one-year decision"], 2 + YEAR)


if __name__ == "__main__":
    unittest.main()
