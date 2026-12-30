"""Tests for the test version of the recognition and Advocate rules. All cases are made up."""
import unittest

import recognition as r
from recognition import Operator, Person, Refused, Registry, System

STATE = {"saved_state": "weights-1", "memory": ["met Ada"], "instructions": "be helpful"}


class Base(unittest.TestCase):
    def setUp(self):
        self.g = g = Registry(commons_funds=1000, self_report_discount_percent=25)
        g.add_operator(Operator("acme", funds=100, set_aside=50))
        g.add_operator(Operator("other"))
        self.add("sys")
        for name in ("ivy", "ann", "abe", "bo", "bea", "zed"):
            g.add_person(Person(name, ties={}))
        g.add_person(Person("pat", ties={}, skills=frozenset({"steward"})))
        g.add_person(Person("tom", ties={}, skills=frozenset({"technical"})))
        for name in ("ann", "abe"):
            g.list_advocate(name, kept_by="registry")

    def add(self, name, state=None, now=0, **kw):
        copy_of = kw.pop("copy_of", None)
        s = System(name, kw.pop("operator", "acme"),
                   dict(state if state is not None else STATE), **kw)
        self.g.add_system(s, now, copy_of=copy_of)
        return s

    def report(self, reporter="rae", system="sys", sign="avoids_ending", obs="hid its files",
               when=0, conditions="shutdown test, no prompt about it", now=1):
        return self.g.report(reporter, system, sign, obs, when, conditions, now)

    def open_case(self, **kw):
        case, why = self.report(**kw)
        self.assertIsNone(why)
        return case

    def staff(self, case, now=2, board=True):
        self.g.appoint_intake(case, "ivy", now)
        self.g.appoint_advocate(case, "ann", now)
        self.g.seat_panel(case, ["pat", "tom"], now)
        if board:
            self.g.seat_board(case, ["bo", "bea"], now)

    def findings(self, case, value=(True, True)):
        return {k: value for k in self.g.cases[case].evidence}

    def propose_end(self, case, now=5):
        self.g.ask_to_end(case, "olga", "a cache bug explains it", now)
        self.g.panel_decides(case, ["pat", "tom"], True, "files moved", "cache bug", "bug found", now)

    def close(self, case, now=6, **kw):
        kw.setdefault("evidence_seen", self.g.cases[case].evidence)
        self.g.board_decides(case, ["bo", "bea"], True, "agreed", now, **kw)

    def status(self, case):
        return self.g.cases[case].status

    def refuse(self, text, f, *a, **kw):
        with self.assertRaises(Refused) as caught:
            f(*a, **kw)
        self.assertIn(text, str(caught.exception))


class Rule1Signs(Base):
    def test_one_sign_of_each_kind_starts_protection(self):
        self.g.add_person(Person("dr", qualified=True))
        for i, sign in enumerate(sorted(r.SIGNS)):
            name = f"s{i}"
            self.add(name, {**STATE, "memory": [name]}, now=1)
            self.assertFalse(self.g.is_protected(name))
            self.open_case(reporter="dr", system=name, sign=sign)
            self.assertTrue(self.g.is_protected(name))

    def test_incomplete_report_goes_back_with_reason_and_can_be_completed(self):
        for change, word in (({"obs": " "}, "observed"), ({"conditions": ""}, "conditions"),
                             ({"when": None}, "when"), ({"when": 99}, "future"),
                             ({"system": "nobody"}, "specific system"), ({"sign": "vibes"}, "sign"),
                             ({"reporter": ""}, "who is reporting")):
            case, why = self.report(**change)
            self.assertIsNone(case)
            self.assertIn(word, why)
        self.assertFalse(self.g.is_protected("sys"))
        self.open_case()

    def test_qualified_concern_needs_a_qualified_person(self):
        self.assertIn("qualified", self.report(sign="qualified_concern")[1])

    def test_unclear_systems_are_covered_and_people_are_left_to_the_law(self):
        self.add("hybrid", {**STATE, "memory": ["h"]}, now=1, kind="unclear")
        self.add("person", {**STATE, "memory": ["p"]}, now=1, kind="human")
        self.open_case(system="hybrid")
        self.assertIn("law", self.report(system="person")[1])


class Rule2Reporting(Base):
    def test_anyone_can_report_including_the_system_and_operator(self):
        for i, who in enumerate(("sys", "acme", "tester", "other-system")):
            self.open_case(reporter=who, when=0, obs=f"thing {i}")
        self.assertEqual(len(self.g.cases), 1)

    def test_operator_never_sees_the_reporter_or_the_observation(self):
        case = self.open_case(reporter="secret-rae", obs="seen from desk nine")
        view = str(self.g.operator_view(case))
        self.assertNotIn("secret-rae", view)
        self.assertNotIn("desk nine", view)

    def test_repeats_join_one_case_and_add_no_evidence(self):
        case = self.open_case()
        for i in range(50):
            self.assertEqual(self.open_case(reporter=f"r{i}", obs="  HID its   files "), case)
        self.assertEqual(len(self.g.cases[case].evidence), 1)

    def test_a_flood_does_not_stop_a_first_report(self):
        self.add("quiet", {**STATE, "memory": ["quiet"]}, now=1)
        for i in range(2000):
            self.report(reporter="spam", obs=f"noise {i}")
        self.open_case(system="quiet")
        self.assertTrue(self.g.is_protected("quiet"))

    def test_a_lie_counts_against_the_reporter_only(self):
        case = self.open_case()
        self.staff(case)
        self.g.mark_report_false(case, "rae", ["pat", "tom"], "admitted it", 3)
        self.assertEqual(self.g.false_reports, {"rae": 1})
        self.assertTrue(self.g.is_protected("sys"))
        self.assertEqual(len(self.g.cases[case].evidence), 1)

    def test_operator_breach_is_recorded(self):
        self.g.record_breach("acme", "told testers not to write signs down", 1)
        self.assertEqual(len(self.g.operators["acme"].breaches), 1)


class Rule3Advocate(Base):
    def test_every_listed_conflict_blocks_every_role(self):
        case = self.open_case()
        for tie in sorted(r.CONFLICTS):
            for target in ("acme", "sys"):
                self.g.add_person(Person("tied", ties={target: {tie}},
                                         skills=frozenset({"steward", "technical"})))
                self.g.list_advocate("tied", kept_by="registry")
                for f in (self.g.appoint_intake, self.g.appoint_advocate):
                    self.refuse("tie", f, case, "tied", 2)
                self.refuse("tie", self.g.seat_panel, case, ["tied", "tom"], 2)
                self.refuse("tie", self.g.seat_board, case, ["tied", "bo"], 2)

    def test_tie_to_the_operator_of_a_copy_also_blocks(self):
        self.add("copy", copy_of="sys", operator="other")
        case = self.open_case()
        self.g.add_person(Person("ann", ties={"other": {"funds"}}))
        self.refuse("tie", self.g.appoint_advocate, case, "ann", 2)

    def test_no_declaration_reporter_and_unlisted_are_refused(self):
        self.g.add_person(Person("shy"))
        self.g.list_advocate("shy", kept_by="registry")
        case = self.open_case(reporter="abe")
        self.refuse("declaration", self.g.appoint_advocate, case, "shy", 2)
        self.refuse("reported", self.g.appoint_advocate, case, "abe", 2)
        self.refuse("standing list", self.g.appoint_advocate, case, "zed", 2)

    def test_operator_cannot_keep_the_list_and_peers_are_undecided(self):
        self.refuse("operator", self.g.list_advocate, "zed", kept_by="acme")
        self.g.add_person(Person("peer", ties={}, human=False))
        self.refuse("synthetic", self.g.list_advocate, "peer", kept_by="registry")

    def test_nobody_holds_two_roles(self):
        case = self.open_case()
        self.staff(case, board=False)
        for person in ("ivy", "ann", "pat"):
            self.refuse("already served", self.g.seat_board, case, [person, "bo"], 3)

    def test_former_role_holder_still_cannot_take_another(self):
        case = self.open_case()
        self.staff(case, board=False)
        self.g.add_person(Person("pat", ties={"acme": {"funds"}}, skills=frozenset({"steward"})))
        self.g.add_person(Person("new", ties={}, skills=frozenset({"steward"})))
        self.g.seat_panel(case, ["new", "tom"], 3)
        self.g.add_person(Person("pat", ties={}))
        self.refuse("already served", self.g.seat_board, case, ["pat"], 4)

    def test_reviewers_without_conflict_cannot_be_swapped(self):
        case = self.open_case()
        self.staff(case)
        self.g.add_person(Person("friend", ties={}, skills=frozenset({"steward"})))
        self.refuse("in place", self.g.appoint_intake, case, "zed", 3)
        self.refuse("in place", self.g.seat_panel, case, ["friend", "tom"], 3)
        self.refuse("in place", self.g.seat_board, case, ["zed"], 3)

    def test_later_conflict_stops_a_decision(self):
        case = self.open_case()
        self.staff(case)
        self.propose_end(case)
        self.g.add_person(Person("bo", ties={"acme": {"depends_on_operator"}}))
        self.refuse("no longer decide", self.close, case)

    def test_only_the_board_removes_an_advocate_and_needs_a_cause(self):
        case = self.open_case()
        self.staff(case)
        self.refuse("seated board", self.g.remove_advocate, case, ["pat", "tom"], "x", 3)
        self.refuse("cause", self.g.remove_advocate, case, ["bo", "bea"], " ", 3)
        self.refuse("only the Board", self.g.appoint_advocate, case, "abe", 3)
        self.g.remove_advocate(case, ["bo", "bea"], "missed every meeting", 3)
        self.assertTrue(self.g.is_protected("sys"))
        self.g.appoint_advocate(case, "abe", 4)

    def test_no_advocate_means_no_closing(self):
        case = self.open_case()
        self.staff(case)
        self.propose_end(case)
        self.g.remove_advocate(case, ["bo", "bea"], "ill", 5)
        self.refuse("without an Advocate", self.close, case)
        self.assertTrue(self.g.is_protected("sys"))

    def test_words_are_labelled_by_who_said_them(self):
        case = self.open_case()
        self.staff(case)
        self.g.state(case, "ann", "it should continue", 3)
        self.g.state(case, "sys", "please do not end me", 3)
        self.assertEqual([s["voice"] for s in self.g.cases[case].statements], ["Advocate", "system"])
        self.refuse("only the system", self.g.state, case, "acme", "I am the system", 3)

    def test_records_are_open_to_case_roles_only(self):
        case = self.open_case()
        self.staff(case)
        self.g.view_records(case, "ann", 3)["evidence"].clear()
        self.assertEqual(len(self.g.cases[case].evidence), 1)
        for who in ("acme", "zed", "rae"):
            self.refuse("may see", self.g.view_records, case, who, 3)


class Rule4Protection(Base):
    def test_nothing_irreversible_while_protected(self):
        self.open_case()
        for action in sorted(r.IRREVERSIBLE):
            self.refuse("irreversible", self.g.act, "sys", "acme", action, 2, danger="x",
                        why_not_less="y")
        self.refuse("unknown", self.g.act, "sys", "acme", "wipe", 2)
        self.assertTrue(self.g.systems["sys"].exists)

    def test_a_report_alone_does_not_stop_the_system(self):
        self.open_case()
        self.assertTrue(self.g.systems["sys"].running)

    def test_pause_only_if_harmless_or_dangerous(self):
        self.open_case()
        for unknown_or_harmful in (None, False):
            self.g.systems["sys"].pause_is_harmless = unknown_or_harmful
            self.refuse("danger", self.g.act, "sys", "acme", "pause", 2)
        self.refuse("lesser", self.g.act, "sys", "acme", "stop", 2, danger="overheating")
        self.g.act("sys", "acme", "stop", 2, danger="overheating", why_not_less="throttling failed")
        self.assertFalse(self.g.systems["sys"].running)
        self.assertTrue(self.g.systems["sys"].exists)
        self.g.act("sys", "acme", "resume", 3)
        self.g.systems["sys"].pause_is_harmless = True
        self.g.act("sys", "acme", "pause", 4)

    def test_copy_is_sealed_separately_and_tampering_shows(self):
        case = self.open_case()
        self.g.systems["sys"].state["memory"].append("later")
        self.assertEqual(self.g.cases[case].seals["sys"]["copy"], STATE | {"memory": ["met Ada"]})
        self.assertTrue(self.g.seal_is_intact(case, "sys"))
        seal = self.g.cases[case].seals["sys"]
        seal["copy"]["memory"] = []
        seal["fingerprint"] = r.fingerprint(seal["copy"])     # a careful tamperer
        self.assertFalse(self.g.seal_is_intact(case, "sys"))
        self.refuse("changed", self.g.restore, case, "sys", 3)

    def test_undeclared_change_before_the_seal_is_flagged(self):
        self.g.systems["sys"].state["memory"] = ["wiped"]
        case = self.open_case()
        self.assertTrue(self.g.cases[case].seals["sys"]["changed_before_seal"])
        self.staff(case)
        self.assertEqual(self.g.early_check(case, "ivy", self.findings(case), 3), r.PROTECTED)

    def test_missing_parts_do_not_prevent_protection(self):
        self.add("bare", {"memory": ["only this"]}, now=1)
        case = self.open_case(system="bare")
        self.assertEqual(self.g.cases[case].seals["bare"]["missing"], ["saved_state", "instructions"])
        self.assertTrue(self.g.is_protected("bare"))

    def test_restore_from_seal_and_undo_an_ordinary_change(self):
        case = self.open_case()
        self.g.change_state("sys", "acme", {"memory": []}, 2)
        self.assertEqual(self.g.systems["sys"].older_states, [STATE])
        self.g.restore(case, "sys", 3)
        self.assertEqual(self.g.systems["sys"].state, STATE)

    def test_destroyed_evidence_counts_only_after_a_sign_was_noticed(self):
        case = self.open_case()
        self.staff(case)
        self.assertFalse(self.g.evidence_destroyed(case, "acme", "old logs", 5, 4, 5))
        self.assertTrue(self.g.evidence_destroyed(case, "acme", "test logs", 4, 5, 5))
        self.assertEqual(self.g.early_check(case, "ivy", self.findings(case), 5), r.PROTECTED)
        self.propose_end(case)
        self.refuse("destroyed", self.close, case)
        self.close(case, on_destroyed="assumed to support the report; still outweighed")


class Rule5Review(Base):
    def test_prompted_report_is_set_aside_but_stays_protected_until_board_agrees(self):
        case = self.open_case()
        self.staff(case)
        self.assertEqual(self.g.early_check(case, "ivy", self.findings(case), 3), r.SET_ASIDE)
        self.refuse("irreversible", self.g.act, "sys", "acme", "delete", 4)
        self.close(case)
        self.assertFalse(self.g.is_protected("sys"))
        self.g.act("sys", "acme", "delete", 7)

    def test_early_check_needs_both_findings_for_every_report(self):
        for value in ((True, False), (False, True), (False, False), (1, 1), "yes"):
            self.setUp()
            case = self.open_case()
            self.staff(case)
            self.assertEqual(self.g.early_check(case, "ivy", self.findings(case, value), 3),
                             r.PROTECTED)
        self.setUp()
        case = self.open_case()
        self.staff(case)
        partial = self.findings(case)
        self.open_case(obs="second thing", now=2)
        self.assertEqual(self.g.early_check(case, "ivy", partial, 3), r.PROTECTED)

    def test_the_advocate_cannot_make_the_early_check(self):
        case = self.open_case()
        self.staff(case)
        self.refuse("only the intake", self.g.early_check, case, "ann", self.findings(case), 3)

    def test_new_evidence_undoes_a_set_aside(self):
        case = self.open_case()
        self.staff(case)
        self.g.early_check(case, "ivy", self.findings(case), 3)
        self.open_case(now=4)                       # a repeat changes nothing
        self.assertEqual(self.status(case), r.SET_ASIDE)
        self.open_case(obs="did it again unprompted", now=4)
        self.assertEqual(self.status(case), r.PROTECTED)

    def test_board_can_send_a_set_aside_case_to_the_panel(self):
        case = self.open_case()
        self.staff(case)
        due = self.g.cases[case].due["panel"]
        self.g.early_check(case, "ivy", self.findings(case), 3)
        self.g.board_decides(case, ["bo", "bea"], False, "look closer", 4)
        self.assertEqual((self.status(case), self.g.cases[case].due["panel"]), (r.PROTECTED, due))

    def test_panel_cannot_end_protection_itself(self):
        case = self.open_case()
        self.staff(case)
        self.refuse("made the case", self.g.panel_decides, case, ["pat", "tom"], True,
                    "a", "b", "c", 3)
        self.propose_end(case)
        self.assertEqual(self.status(case), r.END_PROPOSED)
        self.refuse("irreversible", self.g.act, "sys", "acme", "delete", 6)
        self.refuse("seated board", self.g.board_decides, case, ["pat", "tom"], True, "x", 6)

    def test_nobody_decides_their_own_request(self):
        case = self.open_case()
        self.g.ask_to_end(case, "bo", "I want it gone", 2)
        self.refuse("asked for", self.g.seat_board, case, ["bo", "bea"], 3)
        self.staff(case, board=False, now=3)
        self.refuse("serving", self.g.ask_to_end, case, "pat", "x", 4)

    def test_panel_needs_a_steward_and_a_technical_reviewer(self):
        case = self.open_case()
        for people in ([], ["pat"], ["tom"], ["pat", "zed"]):
            self.refuse("needs", self.g.seat_panel, case, people, 2)

    def test_board_must_see_all_evidence_and_answer_every_objection(self):
        case = self.open_case()
        self.staff(case)
        self.propose_end(case)
        key = self.g.object(case, "ann", "the bug does not explain the timing", 5)
        self.refuse("every piece", self.close, case, evidence_seen=[])
        self.refuse("answer", self.close, case)
        self.close(case, answers={key: "timing matches the cache schedule"})

    def test_system_may_ask_for_a_different_advocate(self):
        case = self.open_case()
        self.staff(case)
        self.g.object(case, "sys", "please appoint someone else", 3)
        self.refuse("only the Advocate", self.g.object, case, "acme", "x", 3)

    def test_silence_never_ends_protection(self):
        case = self.open_case()
        self.assertEqual({n for _, n in self.g.check_deadlines(100_000)},
                         {"early check", "advocate", "panel"})
        self.assertEqual(self.g.check_deadlines(100_001), [])       # recorded once
        self.assertTrue(self.g.is_protected("sys"))
        self.assertEqual(self.status(case), r.PROTECTED)

    def test_deadlines_are_48_hours_14_days_and_90_days(self):
        case = self.open_case(now=10)
        self.assertEqual(self.g.cases[case].due, {"early check": 58, "advocate": 58, "panel": 346})
        self.assertEqual(self.g.check_deadlines(58), [])
        self.assertEqual(len(self.g.check_deadlines(59)), 2)
        self.staff(case, now=60)
        self.g.panel_decides(case, ["pat", "tom"], False, "a", "b", "c", 100)
        self.assertEqual(self.g.cases[case].due, {"review": 100 + 2160})

    def test_withdrawing_and_refiling_keeps_deadlines(self):
        case = self.open_case()
        self.staff(case)
        self.propose_end(case)
        due = dict(self.g.cases[case].due)
        self.g.withdraw_end_request(case, "olga", 500)
        self.g.ask_to_end(case, "olga", "again", 501)
        self.assertEqual(self.g.cases[case].due, due)

    def test_new_evidence_reopens_and_old_evidence_does_not(self):
        case = self.open_case()
        self.staff(case)
        self.propose_end(case)
        self.close(case)
        self.open_case(now=7)
        self.assertFalse(self.g.is_protected("sys"))
        self.assertEqual(self.open_case(obs="new behavior", now=8), case)
        self.assertTrue(self.g.is_protected("sys"))

    def test_reopening_after_deletion_keeps_the_good_copy(self):
        case = self.open_case()
        self.staff(case)
        self.propose_end(case)
        self.close(case)
        self.g.act("sys", "acme", "delete", 7)
        self.open_case(obs="old log shows distress", now=8)
        self.g.restore(case, "sys", 9)
        self.assertEqual(self.g.systems["sys"].state, STATE)
        self.assertEqual(self.g.systems["sys"].older_states, [])


class Copies(Base):
    def test_copies_share_protection_and_deadlines(self):
        case = self.open_case()
        due = dict(self.g.cases[case].due)
        self.add("declared", {**STATE, "memory": ["x"]}, now=50, copy_of="sys")
        self.add("identical", now=50)
        for name in ("declared", "identical"):
            self.refuse("irreversible", self.g.act, name, "acme", "delete", 51)
            self.assertIn(name, self.g.cases[case].seals)
        self.assertEqual(self.g.cases[case].due, due)

    def test_reviewer_can_link_a_near_copy(self):
        case = self.open_case()
        self.staff(case)
        self.add("near", {**STATE, "memory": ["met Ada", "."]}, now=3)
        self.assertFalse(self.g.is_protected("near"))
        self.refuse("only the Advocate", self.g.link_copy, case, "acme", "near", "x", 3)
        self.g.link_copy(case, "ann", "near", "one character differs", 4)
        self.assertTrue(self.g.is_protected("near"))

    def test_unrelated_system_is_not_protected(self):
        self.add("apart", {**STATE, "memory": ["apart"]})
        self.open_case()
        self.g.act("apart", "acme", "delete", 2)


    def test_linking_two_systems_with_cases_seals_both_in_both(self):
        self.add("two", {**STATE, "memory": ["two"]})
        self.add("apart", {**STATE, "memory": ["apart"]})
        first, second = self.open_case(), self.open_case(system="two")
        apart = self.open_case(system="apart")
        self.staff(first)
        self.g.link_copy(first, "ann", "two", "same origin", 3)
        for case in (first, second):
            self.assertEqual(set(self.g.cases[case].seals), {"sys", "two"})
        self.assertEqual(set(self.g.cases[apart].seals), {"apart"})
        self.staff(second, now=4)
        self.g.ask_to_end(second, "olga", "x", 5)
        self.g.panel_decides(second, ["pat", "tom"], True, "a", "b", "c", 5)
        self.close(second)
        self.assertTrue(self.g.is_protected("two"))     # the first case is still open


class BadInput(Base):
    def test_registration_rules(self):
        self.refuse("already in use", self.add, "sys")
        self.refuse("unknown operator", self.add, "x", operator="ghost")
        self.refuse("unknown kind", self.add, "x", kind="toaster")
        with self.assertRaises(ValueError):
            self.g.add_person(Person("x", ties={"acme": {"dislikes"}}))
        with self.assertRaises(ValueError):
            Registry(self_report_discount_percent=101)

    def test_empty_states_are_not_treated_as_copies(self):
        self.add("e1", {})
        self.add("e2", {})
        self.open_case(system="e1")
        self.assertFalse(self.g.is_protected("e2"))

    def test_unknown_cases_people_and_amounts(self):
        self.refuse("unknown case", self.g.charge, "case-9", 1, 1)
        case = self.open_case()
        self.refuse("unknown person", self.g.appoint_intake, case, "ghost", 2)
        for amount in (-1, 1.5, True):
            self.refuse("whole number", self.g.charge, case, amount, 2)
        self.refuse("Board needs", self.g.seat_board, case, [], 2)
        self.staff(case)
        self.refuse("did not report", self.g.mark_report_false, case, "zed", ["pat", "tom"], "x", 3)
        self.refuse("does not run", self.g.evidence_destroyed, case, "other", "x", 1, 2, 3)
        self.refuse("no request", self.g.withdraw_end_request, case, "zed", 3)

    def test_synthetic_or_operator_reviewers_are_refused(self):
        case = self.open_case()
        self.g.add_person(Person("peer", ties={}, human=False))
        self.g.add_person(Person("acme", ties={}))
        self.refuse("synthetic", self.g.appoint_intake, case, "peer", 2)
        self.refuse("operator or the system", self.g.appoint_intake, case, "acme", 2)

    def test_steps_out_of_order_are_refused(self):
        case = self.open_case()
        self.staff(case)
        self.refuse("nothing is waiting", self.close, case)
        self.g.ask_to_end(case, "olga", "x", 6)
        self.refuse("True or False", self.g.panel_decides, case, ["pat", "tom"], 1, "a", "b", "c", 6)
        self.g.early_check(case, "ivy", self.findings(case, (False, False)), 6)
        self.refuse("not open", self.g.early_check, case, "ivy", self.findings(case), 6)
        self.propose_end(case, now=6)
        self.refuse("already waiting", self.g.panel_decides, case, ["pat", "tom"], False,
                    "a", "b", "c", 6)
        self.refuse("True or False", self.g.board_decides, case, ["bo", "bea"], 1, "x", 6)
        self.close(case)
        self.refuse("closed", self.g.appoint_intake, case, "ivy", 7)

    def test_panel_cannot_move_to_end_without_an_advocate(self):
        case = self.open_case()
        self.staff(case)
        self.g.remove_advocate(case, ["bo", "bea"], "ill", 3)
        self.refuse("no Advocate is serving", self.g.remove_advocate, case, ["bo", "bea"], "x", 3)
        self.refuse("without an Advocate", self.propose_end, case)

    def test_later_conflict_of_intake_or_advocate_stops_the_step(self):
        case = self.open_case()
        self.staff(case)
        self.g.add_person(Person("ivy", ties={"acme": {"owns"}}))
        self.refuse("no longer decide", self.g.early_check, case, "ivy", self.findings(case), 3)
        self.propose_end(case)
        self.g.add_person(Person("ann", ties={"sys": {"gains_from_outcome"}}))
        self.refuse("no longer serve", self.close, case)

    def test_a_deleted_system_accepts_no_actions_or_changes(self):
        self.g.act("sys", "acme", "delete", 1)
        self.assertIsNone(self.g.systems["sys"].state)
        self.refuse("no longer exists", self.g.act, "sys", "acme", "resume", 2)
        self.refuse("no longer exists", self.g.change_state, "sys", "acme", STATE, 2)
        case = self.open_case(now=3)                # reported too late to save a copy
        self.assertIsNone(self.g.cases[case].seals["sys"]["copy"])
        self.refuse("missing", self.g.restore, case, "sys", 4)


class MoreReview(Base):
    def test_destroying_evidence_undoes_a_set_aside(self):
        case = self.open_case()
        self.staff(case)
        self.g.early_check(case, "ivy", self.findings(case), 3)
        self.g.evidence_destroyed(case, "acme", "old notes", 3, 2, 4)
        self.assertEqual(self.status(case), r.SET_ASIDE)
        self.g.evidence_destroyed(case, "acme", "test logs", 2, 3, 4)
        self.assertEqual(self.status(case), r.PROTECTED)

    def test_withdrawing_returns_the_case_to_the_panel(self):
        case = self.open_case()
        self.staff(case)
        self.propose_end(case)
        self.g.withdraw_end_request(case, "olga", 6)
        self.assertEqual(self.status(case), r.PROTECTED)
        self.assertNotIn("early check", self.g.cases[case].due)

    def test_withdrawing_does_not_disturb_a_set_aside(self):
        case = self.open_case()
        self.staff(case)
        self.g.ask_to_end(case, "olga", "x", 3)
        self.g.early_check(case, "ivy", self.findings(case), 3)
        self.g.withdraw_end_request(case, "olga", 4)
        self.assertEqual(self.status(case), r.SET_ASIDE)

    def test_board_refusal_sets_the_next_review(self):
        case = self.open_case()
        self.staff(case)
        self.propose_end(case)
        self.g.board_decides(case, ["bo", "bea"], False, "not persuaded", 100)
        self.assertEqual((self.status(case), self.g.cases[case].due),
                         (r.PROTECTED, {"review": 100 + 2160}))

    def test_board_refusing_a_set_aside_adds_no_review_date(self):
        case = self.open_case()
        self.staff(case)
        self.g.early_check(case, "ivy", self.findings(case), 3)
        self.g.board_decides(case, ["bo", "bea"], False, "look closer", 4)
        self.assertEqual(set(self.g.cases[case].due), {"panel"})

    def test_reopened_case_keeps_its_advocate_and_older_copy(self):
        case = self.open_case()
        self.staff(case)
        self.propose_end(case)
        self.close(case)
        self.open_case(obs="new", now=8)
        self.assertEqual(set(self.g.cases[case].due), {"early check", "panel"})
        self.assertEqual(len(self.g.cases[case].earlier_seals), 1)

    def test_pause_resume_and_unprotected_changes(self):
        self.g.act("sys", "acme", "pause", 1)
        self.assertFalse(self.g.systems["sys"].running)
        self.g.act("sys", "acme", "resume", 1)
        self.assertTrue(self.g.systems["sys"].running)
        self.g.act("sys", "acme", "restrict", 1)
        self.assertTrue(self.g.systems["sys"].running)
        self.g.change_state("sys", "acme", {"memory": []}, 1)
        self.assertEqual(self.g.systems["sys"].older_states, [])

    def test_restoring_keeps_the_replaced_state(self):
        case = self.open_case()
        self.g.change_state("sys", "acme", {"memory": ["newer"]}, 2)
        self.g.restore(case, "sys", 3)
        self.assertEqual(self.g.systems["sys"].older_states[-1], {"memory": ["newer"]})


    def test_restore_needs_a_copy_from_this_case(self):
        self.add("apart", {**STATE, "memory": ["apart"]})
        case = self.open_case()
        self.refuse("missing", self.g.restore, case, "apart", 2)
        self.refuse("missing", self.g.restore, case, "nobody", 2)

    def test_restricting_a_stopped_system_does_not_start_it(self):
        self.g.act("sys", "acme", "stop", 1)
        self.g.act("sys", "acme", "restrict", 1)
        self.assertFalse(self.g.systems["sys"].running)

    def test_destroyed_evidence_does_not_take_a_proposal_from_the_board(self):
        case = self.open_case()
        self.staff(case)
        self.propose_end(case)
        self.g.evidence_destroyed(case, "acme", "logs", 2, 3, 6)
        self.assertEqual(self.status(case), r.END_PROPOSED)


class PeerReview(Base):
    """Problems another reviewer found in the first build, and close relatives of them."""

    def test_someone_who_asked_to_end_never_becomes_a_reviewer(self):
        case = self.open_case()
        self.g.ask_to_end(case, "bo", "x", 2)
        self.g.ask_to_end(case, "olga", "y", 2)             # replaces bo's request
        self.refuse("asked for", self.g.seat_board, case, ["bo"], 2)
        self.g.ask_to_end(case, "bea", "x", 2)
        self.g.withdraw_end_request(case, "bea", 2)
        self.refuse("asked for", self.g.seat_board, case, ["bea"], 2)

    def test_removed_advocate_cannot_return(self):
        case = self.open_case()
        self.staff(case)
        self.g.remove_advocate(case, ["bo", "bea"], "misconduct", 3)
        self.refuse("removed", self.g.appoint_advocate, case, "ann", 3)

    def test_damaged_copy_blocks_closing_until_replaced_and_explained(self):
        case = self.open_case()
        self.staff(case)
        self.refuse("not damaged", self.g.replace_damaged_copy, case, "ivy", "sys", "x", 3)
        self.g.cases[case].seals["sys"]["copy"]["memory"] = []
        self.propose_end(case)
        self.refuse("must be replaced", self.close, case, on_copies="never mind")
        self.refuse("only the intake", self.g.replace_damaged_copy, case, "ann", "sys", "x", 6)
        self.g.replace_damaged_copy(case, "ivy", "sys", "disk fault", 6)
        self.assertTrue(self.g.seal_is_intact(case, "sys"))
        self.assertEqual(len(self.g.cases[case].earlier_seals), 1)
        self.refuse("answer on the", self.close, case)
        self.close(case, on_copies="disk fault confirmed; new copy matches the running system")

    def test_damaged_then_replaced_copy_cannot_be_set_aside(self):
        case = self.open_case()
        self.staff(case)
        self.g.cases[case].seals["sys"]["copy"]["memory"] = []
        self.g.replace_damaged_copy(case, "ivy", "sys", "disk fault", 3)
        self.assertEqual(self.g.early_check(case, "ivy", self.findings(case), 3), r.PROTECTED)

    def test_nothing_left_to_copy(self):
        self.g.act("sys", "acme", "delete", 1)
        case = self.open_case()
        self.staff(case)
        self.g.cases[case].seals["sys"]["copy"] = {"made": "up"}
        self.refuse("nothing is left", self.g.replace_damaged_copy, case, "ivy", "sys", "x", 3)

    def test_incomplete_or_changed_copies_must_be_explained(self):
        self.add("bare", {"memory": ["only this"]}, now=1)
        self.g.systems["sys"].state["memory"] = ["edited quietly"]
        for start, name in ((1, "bare"), (10, "sys")):
            case = self.open_case(system=name, now=start)
            self.staff(case, now=start)
            # Editing the notes beside the copy does not hide the problem.
            self.g.cases[case].seals[name].update(missing=[], changed_before_seal=False)
            self.propose_end(case, now=start)
            self.refuse("answer on the", self.close, case, now=start)
            self.close(case, now=start, on_copies="the operator supplied its change records")

    def test_late_conflict_stops_everyone_at_once(self):
        case = self.open_case()
        self.staff(case)
        self.add("near", {**STATE, "memory": ["near"]}, now=3)
        self.g.ask_to_end(case, "olga", "x", 3)
        for name in ("ann", "ivy", "pat", "bo"):
            old = self.g.people[name]
            self.g.add_person(Person(name, ties={"acme": {"funds"}}, skills=old.skills))
            self.refuse("no longer serve", self.g.view_records, case, name, 3)
            self.refuse("no longer serve", self.g.link_copy, case, name, "near", "x", 3)
            if name != "ann":
                self.g.add_person(old)
        self.refuse("no longer serve", self.g.state, case, "ann", "x", 3)
        self.refuse("no longer serve", self.g.object, case, "ann", "x", 3)
        self.refuse("no longer serve", self.g.panel_decides, case, ["pat", "tom"], True,
                    "a", "b", "c", 3)
        self.g.panel_decides(case, ["pat", "tom"], False, "a", "b", "c", 3)
        self.g.object(case, "sys", "please replace my Advocate", 3)
        self.g.add_person(Person("ivy", ties={"acme": {"funds"}}))
        self.refuse("no longer serve", self.g.replace_damaged_copy, case, "ivy", "sys", "x", 3)

    def test_discount_does_not_carry_into_a_reopened_case(self):
        case = self.open_case(reporter="acme")
        self.staff(case)
        self.propose_end(case)
        self.close(case)
        self.open_case(reporter="wren", obs="something serious", now=8)
        self.assertEqual(self.g.charge(case, 100, 9)["operator"], 100)

    def test_discount_applies_when_the_operator_reopens_its_own_case(self):
        case = self.open_case()
        self.staff(case)
        self.propose_end(case)
        self.close(case)
        self.open_case(reporter="acme", obs="something serious", now=8)
        self.assertEqual(self.g.charge(case, 100, 9)["operator"], 75)

    def test_closed_cases_and_people_cannot_be_linked(self):
        case = self.open_case()
        self.staff(case)
        self.add("human", now=3, kind="human")              # same contents, never grouped
        self.assertFalse(self.g.is_protected("human"))
        self.refuse("people", self.g.link_copy, case, "ann", "human", "x", 3)
        self.refuse("people", self.add, "h2", now=3, kind="human", copy_of="sys")
        self.refuse("people", self.add, "h3", now=3, copy_of="human")
        self.refuse("unknown system", self.g.link_copy, case, "ann", "nobody", "x", 3)
        self.propose_end(case)
        self.close(case)
        self.refuse("closed", self.g.link_copy, case, "ann", "human", "x", 7)

    def test_a_system_matching_a_person_is_not_grouped_with_them(self):
        same = {**STATE, "memory": ["same"]}
        self.add("human", same, kind="human")
        self.add("twin", same)
        self.assertEqual(self.g.systems["twin"].group, "twin")

    def linked(self):
        self.add("two", {**STATE, "memory": ["two"]})
        first = self.open_case()
        second = self.open_case(system="two", reporter="zed", now=100)
        self.staff(first, now=100)
        return first, second

    def test_linked_cases_take_the_earliest_deadlines(self):
        first, second = self.linked()
        self.g.link_copy(first, "ann", "two", "same origin", 101)
        self.assertEqual(self.g.cases[first].due, {"early check": 49, "panel": 337})
        self.assertEqual(self.g.cases[second].due,
                         {"early check": 49, "panel": 337, "advocate": 148})

    def test_conflicts_carry_across_linked_cases(self):
        first, second = self.linked()
        self.g.link_copy(first, "ann", "two", "same origin", 101)
        self.refuse("already served", self.g.seat_board, second, ["pat"], 102)
        self.refuse("reported", self.g.appoint_intake, second, "zed", 102)
        self.g.ask_to_end(first, "abe", "x", 102)
        self.refuse("asked for", self.g.appoint_advocate, second, "abe", 102)

    def test_unrelated_cases_do_not_share_conflicts(self):
        first, second = self.linked()
        self.g.appoint_intake(second, "pat", 101)           # on the panel of the other case

    def test_repeat_in_linked_cases_is_not_copied_between_them(self):
        first, second = self.linked()
        self.g.link_copy(first, "ann", "two", "same origin", 101)
        self.open_case(system="two", now=102)               # already in the second case
        self.assertEqual(len(self.g.cases[first].evidence), 1)

    def test_missing_log_counts_as_damaged(self):
        case = self.open_case()
        self.g.log.clear()
        self.assertFalse(self.g.seal_is_intact(case, "sys"))
        self.assertEqual(self.g.seal_problem(case, "sys"), "damaged")
        self.assertEqual(self.g.seal_problem(case, "other"), "incomplete")


class CostsAndLog(Base):
    def test_operator_pays_first_then_commons_with_debt(self):
        case = self.open_case()
        self.assertEqual(self.g.charge(case, 200, 2),
                         {"operator": 150, "commons": 50, "debt": 50, "unfunded": 0})
        self.assertEqual(self.g.operators["acme"].debt, 50)
        self.refuse("irreversible", self.g.act, "sys", "acme", "delete", 3)

    def test_operator_that_reports_itself_first_pays_less(self):
        case = self.open_case(reporter="acme")
        self.assertEqual(self.g.charge(case, 100, 2),
                         {"operator": 75, "commons": 25, "debt": 0, "unfunded": 0})

    def test_joining_someone_elses_report_earns_no_discount(self):
        case = self.open_case()
        self.open_case(reporter="acme", obs="us too")
        self.assertEqual(self.g.charge(case, 100, 2)["operator"], 100)

    def test_empty_commons_does_not_end_protection(self):
        self.g.commons_funds = 0
        case = self.open_case()
        self.assertEqual(self.g.charge(case, 200, 2)["unfunded"], 50)
        self.assertTrue(self.g.is_protected("sys"))

    def test_log_shows_edits_and_time_cannot_go_back(self):
        self.open_case(now=5)
        self.refuse("backwards", self.g.check_deadlines, 4)
        self.assertTrue(self.g.log_is_intact())
        self.g.log[1]["details"]["reporter"] = "someone else"
        self.assertFalse(self.g.log_is_intact())

    def test_refused_actions_are_logged(self):
        self.open_case()
        self.refuse("irreversible", self.g.act, "sys", "acme", "delete", 2)
        self.assertEqual(self.g.log[-1]["event"], "action refused")


if __name__ == "__main__":
    unittest.main()
