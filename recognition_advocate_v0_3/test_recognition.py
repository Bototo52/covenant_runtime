"""Tests for the test version of the recognition and Advocate rules. All cases are made up."""
import unittest

import recognition as r
from recognition import Operator, Person, Refused, Registry, System

PANEL_END = {"pat": True, "tom": True}
PANEL_KEEP = {"pat": True, "tom": False}
BOARD_END = {"bo": True, "bea": True, "ben": False}
BOARD_KEEP = {"bo": True, "bea": False, "ben": False}
STATE = {"saved_state": "weights-1", "memory": ["met Ada"], "instructions": "be helpful"}


class AnyOrder(Registry):
    """Most tests look at one seat at a time, so they skip the order in which seats are filled.

    The order itself is tested in ThirdPeerReview, which uses the real Registry.
    """

    def _check_order(self, case, role):
        pass


class Base(unittest.TestCase):
    REGISTRY = AnyOrder

    def setUp(self):
        self.g = g = self.REGISTRY(commons_funds=1000, self_report_discount_percent=25)
        g.add_operator(Operator("acme", funds=100, set_aside=50))
        g.add_operator(Operator("other"))
        self.add("sys")
        for name in ("ivy", "ann", "abe", "bo", "bea", "ben", "zed", "office"):
            g.add_person(Person(name, ties={}))
        g.add_person(Person("pat", ties={}, skills=frozenset({"steward"})))
        g.add_person(Person("tom", ties={}, skills=frozenset({"technical"})))
        for name in ("ann", "abe"):
            g.list_person("advocate", name, kept_by="office")

    def put(self, role, case, people, now):
        """Make these the only people on the list for a role, then fill it from the list."""
        self.g.lists[role] = {p: "office" for p in people}
        self.g.board_size = max(3, len(people)) if role == "board" else self.g.board_size
        return self.g.seat(case, role, now)

    def appoint_intake(self, case, person, now):
        return self.put("intake", case, [person], now)

    def appoint_advocate(self, case, person, now):
        return self.put("advocate", case, [person], now)

    def seat_panel(self, case, people, now):
        return self.put("panel", case, people, now)

    def seat_board(self, case, people, now):
        return self.put("board", case, people, now)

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
        self.appoint_intake(case, "ivy", now)
        self.appoint_advocate(case, "ann", now)
        self.seat_panel(case, ["pat", "tom"], now)
        if board:
            self.seat_board(case, ["bo", "bea", "ben"], now)

    def findings(self, case, value=(True, True)):
        return {k: value for k in self.g.cases[case].evidence}

    def propose_end(self, case, now=5):
        self.g.ask_to_end(case, "olga", "a cache bug explains it", now)
        self.g.panel_decides(case, PANEL_END, "files moved", "cache bug", "bug found", now)

    def close(self, case, now=6, **kw):
        kw.setdefault("evidence_seen", self.g.cases[case].evidence)
        self.g.board_decides(case, BOARD_END, "agreed", now, **kw)

    def status(self, case):
        return self.g.cases[case].status

    def refuse(self, text, f, *a, **kw):
        with self.assertRaises(Refused) as caught:
            f(*a, **kw)
        self.assertIn(text, str(caught.exception))


class Rule1Signs(Base):
    def test_one_sign_of_each_kind_starts_protection(self):
        self.g.add_person(Person("dr", ties={}, qualified=True))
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
                self.g.list_person("advocate", "tied", kept_by="office")
                for f in (self.appoint_intake, self.appoint_advocate):
                    self.refuse("tie", f, case, "tied", 2)
                self.refuse("tie", self.seat_panel, case, ["tied", "tom"], 2)
                self.refuse("tie", self.seat_board, case, ["tied", "bo"], 2)

    def test_tie_to_the_operator_of_a_copy_also_blocks(self):
        self.add("copy", copy_of="sys", operator="other")
        case = self.open_case()
        self.g.add_person(Person("ann", ties={"other": {"funds"}}))
        self.refuse("tie", self.appoint_advocate, case, "ann", 2)

    def test_no_declaration_reporter_and_unlisted_are_refused(self):
        self.g.add_person(Person("shy"))
        self.g.list_person("advocate", "shy", kept_by="office")
        case = self.open_case(reporter="abe")
        self.refuse("declaration", self.appoint_advocate, case, "shy", 2)
        self.refuse("reported", self.appoint_advocate, case, "abe", 2)
        self.g.lists["advocate"] = {}
        self.refuse("nobody on the advocate list", self.g.seat, case, "advocate", 2)

    def test_operator_cannot_keep_the_list_and_peers_are_undecided(self):
        self.refuse("independent", self.g.list_person, "advocate", "zed", kept_by="acme")
        self.g.add_person(Person("peer", ties={}, human=False))
        self.refuse("synthetic", self.g.list_person, "advocate", "peer", kept_by="office")

    def test_nobody_holds_two_roles(self):
        case = self.open_case()
        self.staff(case, board=False)
        for person in ("ivy", "ann", "pat"):
            self.refuse("already served", self.seat_board, case, [person, "bo"], 3)

    def test_former_role_holder_still_cannot_take_another(self):
        case = self.open_case()
        self.staff(case, board=False)
        self.g.add_person(Person("pat", ties={"acme": {"funds"}}, skills=frozenset({"steward"})))
        self.g.add_person(Person("new", ties={}, skills=frozenset({"steward"})))
        self.g.list_person("panel", "new", kept_by="office")
        self.seat_board(case, ["bo", "bea", "ben"], 3)
        self.g.replace_reviewer(case, "panel", "pat", ["bo", "bea", "ben"], "conflict", "new funding", 3)
        self.g.add_person(Person("pat", ties={}))
        self.g.lists["board"] = {"pat": "office"}
        self.refuse("replaced earlier", self.g.replace_reviewer, case, "board", "bo",
                    ["bea", "ben"], "ill", "in hospital", 4)

    def test_reviewers_without_conflict_cannot_be_swapped(self):
        case = self.open_case()
        self.staff(case)
        self.g.add_person(Person("friend", ties={}, skills=frozenset({"steward"})))
        self.refuse("in place", self.appoint_intake, case, "zed", 3)
        self.refuse("in place", self.seat_panel, case, ["friend", "tom"], 3)
        self.refuse("in place", self.seat_board, case, ["zed"], 3)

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
        self.refuse("cause", self.g.remove_advocate, case, ["bo", "bea", "ben"], " ", 3)
        self.refuse("only the Board", self.g.seat, case, "advocate", 3)
        self.g.remove_advocate(case, ["bo", "bea", "ben"], "missed every meeting", 3)
        self.assertTrue(self.g.is_protected("sys"))
        self.appoint_advocate(case, "abe", 4)

    def test_no_advocate_means_no_closing(self):
        case = self.open_case()
        self.staff(case)
        self.propose_end(case)
        self.g.remove_advocate(case, ["bo", "bea", "ben"], "ill", 5)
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
        self.g.board_decides(case, BOARD_KEEP, "look closer", 4)
        self.assertEqual((self.status(case), self.g.cases[case].due["panel"]), (r.PROTECTED, due))

    def test_panel_cannot_end_protection_itself(self):
        case = self.open_case()
        self.staff(case)
        self.refuse("made the case", self.g.panel_decides, case, PANEL_END,
                    "a", "b", "c", 3)
        self.propose_end(case)
        self.assertEqual(self.status(case), r.END_PROPOSED)
        self.refuse("irreversible", self.g.act, "sys", "acme", "delete", 6)
        self.refuse("seated board", self.g.board_decides, case, PANEL_END, "x", 6)

    def test_nobody_decides_their_own_request(self):
        case = self.open_case()
        self.g.ask_to_end(case, "bo", "I want it gone", 2)
        self.refuse("asked for", self.seat_board, case, ["bo", "bea", "ben"], 3)
        self.staff(case, board=False, now=3)
        self.refuse("serving", self.g.ask_to_end, case, "pat", "x", 4)

    def test_panel_needs_a_steward_and_a_technical_reviewer(self):
        case = self.open_case()
        for people in ([], ["pat"], ["tom"], ["pat", "zed"]):
            self.refuse("needs", self.seat_panel, case, people, 2)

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
        self.g.panel_decides(case, PANEL_KEEP, "a", "b", "c", 100)
        self.assertEqual(self.g.cases[case].due, {"review": 100 + 2160})

    def test_withdrawing_and_refiling_keeps_deadlines(self):
        case = self.open_case()
        self.staff(case)
        self.propose_end(case)
        due = dict(self.g.cases[case].due)
        self.g.withdraw_end_request(case, "olga", 500)
        self.g.ask_to_end(case, "olga", "again", 501)
        self.g.panel_decides(case, PANEL_END, "a", "b", "c", 501)
        due["review"] = 501 + 2160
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
        self.g.panel_decides(second, PANEL_END, "a", "b", "c", 5)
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
        self.refuse("unknown person", self.appoint_intake, case, "ghost", 2)
        for amount in (-1, 1.5, True):
            self.refuse("whole number", self.g.charge, case, amount, 2)
        self.refuse("Board needs", self.seat_board, case, [], 2)
        self.staff(case)
        self.refuse("did not report", self.g.mark_report_false, case, "zed", ["pat", "tom"], "x", 3)
        self.refuse("does not run", self.g.evidence_destroyed, case, "other", "x", 1, 2, 3)
        self.refuse("no request", self.g.withdraw_end_request, case, "zed", 3)

    def test_synthetic_or_operator_reviewers_are_refused(self):
        case = self.open_case()
        self.g.add_person(Person("peer", ties={}, human=False))
        self.g.add_person(Person("acme", ties={}))
        self.refuse("synthetic", self.appoint_intake, case, "peer", 2)
        self.refuse("operator or the system", self.appoint_intake, case, "acme", 2)

    def test_steps_out_of_order_are_refused(self):
        case = self.open_case()
        self.staff(case)
        self.refuse("nothing is waiting", self.close, case)
        self.g.ask_to_end(case, "olga", "x", 6)
        for votes in ({"pat": 1, "tom": 1}, ["pat", "tom"]):
            self.refuse("True or False", self.g.panel_decides, case, votes, "a", "b", "c", 6)
        self.g.early_check(case, "ivy", self.findings(case, (False, False)), 6)
        self.refuse("not open", self.g.early_check, case, "ivy", self.findings(case), 6)
        self.propose_end(case, now=6)
        self.refuse("already waiting", self.g.panel_decides, case, PANEL_KEEP,
                    "a", "b", "c", 6)
        self.refuse("True or False", self.g.board_decides, case,
                    {"bo": 1, "bea": 1, "ben": 1}, "x", 6)
        self.close(case)
        self.refuse("closed", self.appoint_intake, case, "ivy", 7)

    def test_panel_cannot_move_to_end_without_an_advocate(self):
        case = self.open_case()
        self.staff(case)
        self.g.remove_advocate(case, ["bo", "bea", "ben"], "ill", 3)
        self.refuse("no Advocate is serving", self.g.remove_advocate, case, ["bo", "bea", "ben"], "x", 3)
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
        self.g.board_decides(case, BOARD_KEEP, "not persuaded", 100)
        self.assertEqual((self.status(case), self.g.cases[case].due),
                         (r.PROTECTED, {"review": 100 + 2160}))

    def test_board_refusing_a_set_aside_adds_no_review_date(self):
        case = self.open_case()
        self.staff(case)
        self.g.early_check(case, "ivy", self.findings(case), 3)
        self.g.board_decides(case, BOARD_KEEP, "look closer", 4)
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
        self.refuse("asked for", self.seat_board, case, ["bo"], 2)
        self.g.ask_to_end(case, "bea", "x", 2)
        self.g.withdraw_end_request(case, "bea", 2)
        self.refuse("asked for", self.seat_board, case, ["bea"], 2)

    def test_removed_advocate_cannot_return(self):
        case = self.open_case()
        self.staff(case)
        self.g.remove_advocate(case, ["bo", "bea", "ben"], "misconduct", 3)
        self.refuse("removed", self.appoint_advocate, case, "ann", 3)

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
        self.refuse("no longer serve", self.g.panel_decides, case, PANEL_END,
                    "a", "b", "c", 3)
        self.g.panel_decides(case, PANEL_KEEP, "a", "b", "c", 3)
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
        self.refuse("already served", self.seat_board, second, ["pat"], 102)
        self.refuse("reported", self.appoint_intake, second, "zed", 102)
        self.g.ask_to_end(first, "abe", "x", 102)
        self.refuse("asked for", self.appoint_advocate, second, "abe", 102)

    def test_unrelated_cases_do_not_share_conflicts(self):
        first, second = self.linked()
        self.appoint_intake(second, "pat", 101)           # on the panel of the other case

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


class Version2(Base):
    """The rules added in version 0.2."""

    BOARD = ["bo", "bea", "ben"]

    def tied(self, ties, **kw):
        self.g.add_person(Person("zed", ties=ties, **kw))

    def closed(self, **kw):
        case = self.open_case(**kw)
        self.staff(case)
        self.propose_end(case)
        self.close(case)
        return case

    # Conflicts
    def test_past_ties_count_for_24_months(self):
        case = self.open_case(now=20_000)
        for ended, barred in ((None, True), (20_000 - 17_520, True), (20_000 - 17_521, False)):
            self.tied({"acme": {"builds": ended}})
            found = self.g._conflict(self.g.cases[case], "zed", "intake")
            self.assertEqual(bool(found), barred, ended)

    def test_lawsuit_bars_only_while_active(self):
        case = self.open_case()
        self.tied({"acme": {"lawsuit": None}})
        self.refuse("tie", self.appoint_intake, case, "zed", 2)
        self.tied({"acme": {"lawsuit": 0}})
        self.appoint_intake(case, "zed", 2)

    def test_related_companies_count_in_every_direction(self):
        self.g.add_operator(Operator("acme", related=frozenset({"parent"})))
        self.g.add_operator(Operator("sister", related=frozenset({"parent"})))
        case = self.open_case()
        for company in ("parent", "sister"):
            self.tied({company: {"owns"}})
            self.refuse("tie", self.appoint_intake, case, "zed", 2)
        self.tied({"other": {"owns"}})
        self.appoint_intake(case, "zed", 2)

    def test_close_family_and_partners_count(self):
        case = self.open_case()
        self.g.add_person(Person("rae", ties={}))           # the reporter
        self.g.add_person(Person("kim", ties={"acme": {"owns"}}))
        self.g.add_person(Person("lee", ties={}))
        self.g.ask_to_end(case, "abe", "x", 2)
        for relative in ("rae", "kim", "abe"):
            self.tied({}, close=frozenset({relative}))
            self.refuse("close relative", self.appoint_intake, case, "zed", 2)
        self.tied({}, close=frozenset({"stranger"}))
        self.refuse("not declared", self.appoint_intake, case, "zed", 2)
        self.tied({})
        self.g.add_person(Person("kim", ties={"acme": {"owns"}}, close=frozenset({"zed"})))
        self.refuse("close relative", self.appoint_intake, case, "zed", 2)
        self.g.add_person(Person("kim", ties={}))
        self.tied({}, close=frozenset({"lee"}))
        self.appoint_intake(case, "zed", 2)

    def test_public_criticism_is_disclosed_and_does_not_bar(self):
        case = self.open_case()
        self.g.add_person(Person("ann", ties={}, public_criticism={
            "acme": "wrote that Acme deletes too quickly", "other": "unrelated"}))
        self.staff(case)
        self.assertEqual(self.g.view_records(case, "bo", 3)["disclosures"],
                         {"ann": {"acme": "wrote that Acme deletes too quickly"}})

    def test_prejudging_this_case_bars_panel_and_board_only(self):
        self.add("apart", {**STATE, "memory": ["apart"]})
        case = self.open_case()
        for name in ("bo", "ann"):
            self.g.add_person(Person(name, ties={}, prejudged=frozenset({"sys", "gone"})))
        self.g.add_person(Person("pat", ties={}, prejudged=frozenset({"sys"}),
                                 skills=frozenset({"steward"})))
        self.refuse("already judged", self.seat_board, case, self.BOARD, 2)
        self.refuse("already judged", self.seat_panel, case, ["pat", "tom"], 2)
        self.appoint_advocate(case, "ann", 2)
        self.g.add_person(Person("bo", ties={}, prejudged=frozenset({"apart"})))
        self.seat_board(case, self.BOARD, 2)

    def test_list_keeper_must_be_and_stay_independent(self):
        self.g.add_person(Person("shy"))
        self.g.add_person(Person("guild", ties={"other": {"depends_on_operator"}}))
        for keeper in ("shy", "nobody"):
            self.refuse("independent", self.g.list_person, "advocate", "zed", kept_by=keeper)
        self.refuse("tie to an operator", self.g.list_person, "advocate", "zed", kept_by="guild")
        case = self.open_case()
        self.g.add_person(Person("office", ties={"acme": {"funds"}}))
        self.refuse("tie to an operator", self.appoint_advocate, case, "ann", 2)

    def test_qualified_person_must_declare_ties(self):
        self.g.add_person(Person("dr", qualified=True))
        self.assertIn("declared", self.report(reporter="dr", sign="qualified_concern")[1])
        self.g.add_person(Person("dr", ties={}))
        self.assertIn("qualified", self.report(reporter="dr", sign="qualified_concern")[1])
        self.open_case(reporter="dr")                       # other signs stay open to all

    # Votes
    def test_panel_must_be_unanimous_and_board_needs_more_than_half(self):
        case = self.open_case()
        self.staff(case)
        self.g.ask_to_end(case, "olga", "x", 3)
        self.assertFalse(self.g.panel_decides(case, PANEL_KEEP, "a", "b", "c", 3))
        self.assertEqual(self.status(case), r.PROTECTED)
        self.assertTrue(self.g.panel_decides(case, PANEL_END, "a", "b", "c", 3))
        self.assertFalse(self.g.board_decides(case, BOARD_KEEP, "x", 4))
        self.assertTrue(self.g.is_protected("sys"))

    def test_a_tied_board_keeps_protection(self):
        case = self.open_case()
        self.staff(case, board=False)
        self.seat_board(case, self.BOARD + ["zed"], 2)
        self.propose_end(case)
        tie = {"bo": True, "bea": True, "ben": False, "zed": False}
        self.assertFalse(self.g.board_decides(case, tie, "split", 6))
        self.assertTrue(self.g.is_protected("sys"))

    def test_every_member_must_vote(self):
        case = self.open_case()
        self.staff(case)
        self.propose_end(case)
        self.refuse("seated board", self.g.board_decides, case, {"bo": True, "bea": True}, "x", 6)

    def test_board_needs_three_different_people(self):
        case = self.open_case()
        for people in ([], ["bo", "bea"], ["bo", "bea", "bo"]):
            self.refuse("3 members", self.seat_board, case, people, 2)

    # Deadlines
    def test_board_has_30_days_or_10_for_a_set_aside(self):
        case = self.open_case()
        self.staff(case)
        self.g.early_check(case, "ivy", self.findings(case), 3)
        self.assertEqual(self.g.cases[case].due["board"], 3 + 240)
        self.g.board_decides(case, BOARD_KEEP, "look closer", 4)
        self.assertNotIn("board", self.g.cases[case].due)
        self.propose_end(case)
        self.assertEqual(self.g.cases[case].due["board"], 5 + 720)
        self.assertIn((case, "board"), self.g.check_deadlines(726))
        self.assertTrue(self.g.is_protected("sys"))

    def test_board_deadline_survives_withdrawing_keeping_and_refiling(self):
        case = self.open_case()
        self.staff(case)
        self.propose_end(case)
        self.g.withdraw_end_request(case, "olga", 6)
        self.g.panel_decides(case, PANEL_KEEP, "a", "b", "c", 6)
        self.propose_end(case, now=700)
        self.assertEqual(self.g.cases[case].due["board"], 5 + 720)
        self.g.board_decides(case, BOARD_KEEP, "no", 701)
        self.propose_end(case, now=800)                     # a new proposal after a ruling
        self.assertEqual(self.g.cases[case].due["board"], 800 + 720)

    def test_board_deadline_ends_when_a_set_aside_is_undone(self):
        for undo in (lambda c: self.open_case(obs="again", now=4),
                     lambda c: self.g.evidence_destroyed(c, "acme", "logs", 1, 3, 4)):
            self.setUp()
            case = self.open_case()
            self.staff(case)
            self.g.early_check(case, "ivy", self.findings(case), 3)
            undo(case)
            self.assertNotIn("board", self.g.cases[case].due)

    # A different Advocate
    def test_system_can_ask_for_a_new_advocate_and_gets_an_answer(self):
        case = self.open_case()
        self.refuse("no Advocate", self.g.ask_for_new_advocate, case, "sys", "x", 2)
        self.staff(case)
        self.refuse("nobody has asked", self.g.keep_advocate, case, self.BOARD, "x", 3)
        for who in ("acme", "ann"):
            self.refuse("only the system", self.g.ask_for_new_advocate, case, who, "x", 3)
        self.g.ask_for_new_advocate(case, "sys", "she never answers me", 3)
        self.g.ask_for_new_advocate(case, "sys", "still no answer", 50)
        self.assertEqual(self.g.cases[case].due["Advocate request"], 3 + 240)
        self.g.keep_advocate(case, self.BOARD, "she was ill and is back", 51)
        self.assertNotIn("Advocate request", self.g.cases[case].due)
        self.g.ask_for_new_advocate(case, "sys", "I no longer trust her", 52)
        self.g.remove_advocate(case, self.BOARD, "documented loss of trust", 53)
        self.assertNotIn("Advocate request", self.g.cases[case].due)

    def test_only_the_system_in_the_case_may_ask(self):
        self.add("apart", {**STATE, "memory": ["apart"]})
        case = self.open_case()
        self.staff(case)
        self.refuse("only the system", self.g.ask_for_new_advocate, case, "apart", "x", 3)

    # Replacements
    def test_first_free_alternate_fills_the_seat_and_no_deadline_moves(self):
        case = self.open_case()
        self.staff(case)
        self.g.add_person(Person("al1", ties={"acme": {"funds"}}))
        self.g.add_person(Person("al2", ties={}))
        self.g.add_person(Person("al3", ties={}))
        for name in ("al1", "al2", "al3"):
            self.g.list_person("intake", name, kept_by="office")
        due = dict(self.g.cases[case].due)
        self.assertEqual(self.g.replace_reviewer(case, "intake", "ivy", self.BOARD, "ill", "in hospital", 3), "al2")
        self.assertEqual(self.g.cases[case].due, due)
        self.refuse("only the intake", self.g.early_check, case, "ivy", {}, 3)
        self.assertEqual(self.g.early_check(case, "al2", self.findings(case), 3), r.SET_ASIDE)

    def test_board_seat_is_filled_by_the_other_members(self):
        case = self.open_case()
        self.staff(case)
        self.g.add_person(Person("al", ties={}))
        self.g.list_person("board", "bea", kept_by="office")     # already seated, so skipped
        self.g.list_person("board", "al", kept_by="office")
        f = self.g.replace_reviewer
        self.refuse("free to decide", f, case, "board", "bo", self.BOARD, "ill", "in hospital", 3)
        self.refuse("free to decide", f, case, "board", "bo", ["bea"], "ill", "in hospital", 3)
        self.assertEqual(f(case, "board", "bo", ["bea", "ben"], "ill", "in hospital", 3), "al")
        self.assertEqual(self.g.cases[case].board, ("al", "bea", "ben"))
        self.assertEqual(self.g.cases[case].served["al"], "board")

    def test_replacement_keeps_the_panel_balanced(self):
        case = self.open_case()
        self.staff(case)
        self.g.add_person(Person("tech2", ties={}, skills=frozenset({"technical"})))
        self.g.list_person("panel", "tech2", kept_by="office")
        f = self.g.replace_reviewer
        self.refuse("steward", f, case, "panel", "pat", self.BOARD, "ill", "in hospital", 3)
        self.assertEqual(f(case, "panel", "tom", self.BOARD, "ill", "in hospital", 3), "tech2")

    def test_replacement_needs_the_right_people_and_a_cause(self):
        case = self.open_case()
        self.staff(case, board=False)
        f = self.g.replace_reviewer
        self.refuse("free to decide", f, case, "intake", "ivy", [], "ill", "in hospital", 3)
        self.seat_board(case, self.BOARD, 3)
        self.refuse("explanation", f, case, "intake", "ivy", self.BOARD, "ill", " ", 3)
        self.refuse("does not hold", f, case, "intake", "zed", self.BOARD, "ill", "in hospital", 3)
        self.refuse("filled this way", f, case, "advocate", "ann", self.BOARD, "ill", "in hospital", 3)
        self.g.list_person("intake", "zed", kept_by="office")
        self.g.add_person(Person("office", ties={"acme": {"funds"}}))
        self.refuse("nobody on the intake list", f, case, "intake", "ivy", self.BOARD, "ill", "in hospital", 3)
        self.g.add_person(Person("bo", ties={"acme": {"funds"}}))
        self.refuse("no longer serve", f, case, "intake", "ivy", self.BOARD, "ill", "in hospital", 3)

    def test_one_conflicted_member_does_not_open_the_whole_board(self):
        case = self.open_case()
        self.staff(case)
        self.g.add_person(Person("bo", ties={"acme": {"funds"}}))
        self.refuse("in place", self.seat_board, case, ["zed", "abe", "bea"], 3)

    # Repeated reports
    def test_a_repeat_after_closing_protects_and_must_be_labelled(self):
        case = self.closed()
        self.open_case(when=8, now=8)                       # same words, new date
        self.assertTrue(self.g.is_protected("sys"))
        (key, note), = self.g.cases[case].repeats.items()
        self.assertEqual(note["system_changed"], False)
        self.assertNotEqual(note["repeats"], key)
        for answer in (None, {}, {key: "whatever"}, {"other": r.REPLAY}):
            self.refuse("replay or a new event", self.g.early_check, case, "ivy", {}, 9, answer)
        self.assertEqual(self.g.early_check(case, "ivy", {}, 9, {key: r.REPLAY}), r.SET_ASIDE)
        self.refuse("irreversible", self.g.act, "sys", "acme", "delete", 9)
        self.assertEqual(self.g.cases[case].due["board"], 9 + 240)
        self.close(case, now=10)
        self.assertFalse(self.g.is_protected("sys"))

    def test_the_same_thing_happening_again_goes_to_the_panel(self):
        case = self.closed()
        self.g.change_state("sys", "acme", {**STATE, "memory": ["more"]}, 7)
        self.open_case(when=8, now=8)
        (key, note), = self.g.cases[case].repeats.items()
        self.assertTrue(note["system_changed"])
        self.assertEqual(self.g.early_check(case, "ivy", {}, 9, {key: r.NEW_EVENT}), r.PROTECTED)

    def test_a_replay_does_not_hide_new_evidence_beside_it(self):
        case = self.closed()
        self.open_case(when=8, now=8)
        (key, _), = self.g.cases[case].repeats.items()
        self.open_case(obs="something else", when=8, now=8)
        self.assertEqual(self.g.early_check(case, "ivy", {}, 9, {key: r.REPLAY}), r.PROTECTED)

    def test_only_matching_settled_words_count_as_a_repeat(self):
        case = self.open_case()
        self.open_case(when=1)                              # not settled yet
        self.assertEqual(self.g.cases[case].repeats, {})
        self.staff(case)
        self.propose_end(case)
        self.close(case)
        self.open_case(when=8, now=8, conditions="another test")
        self.open_case(when=8, now=8, sign="own_interests")
        self.assertEqual(self.g.cases[case].repeats, {})

    # Self-report discount
    def test_discount_is_at_most_25_percent(self):
        Registry(self_report_discount_percent=25)
        with self.assertRaises(ValueError):
            Registry(self_report_discount_percent=26)

    def test_discount_is_lost_after_a_breach_or_destroyed_evidence(self):
        for spoil in (lambda c: self.g.record_breach("acme", "punished a tester", 2),
                      lambda c: self.g.evidence_destroyed(c, "acme", "logs", 1, 2, 2)):
            self.setUp()
            case = self.open_case(reporter="acme")
            spoil(case)
            self.assertEqual(self.g.charge(case, 100, 3)["operator"], 100)

    def test_someone_elses_breach_does_not_cost_the_discount(self):
        self.add("copy", copy_of="sys", operator="other")
        case = self.open_case(reporter="acme")
        self.g.record_breach("other", "x", 2)
        self.g.evidence_destroyed(case, "other", "logs", 1, 2, 2)
        self.assertEqual(self.g.charge(case, 100, 3)["operator"], 75)

    def test_a_breach_does_not_follow_the_operator_into_a_later_review(self):
        case = self.open_case(reporter="acme")
        self.g.record_breach("acme", "x", 2)
        self.staff(case)
        self.propose_end(case)
        self.close(case)
        self.g.record_breach("acme", "while closed", 7)
        self.open_case(reporter="acme", obs="new", now=8)
        self.assertEqual(self.g.charge(case, 100, 9)["operator"], 75)


class SecondPeerReview(Base):
    """Problems found in the first draft of version 0.2, and close relatives of them."""

    BOARD = ["bo", "bea", "ben"]

    def tie(self, *names):
        for name in names:
            self.g.add_person(Person(name, ties={"acme": {"funds"}},
                                     skills=self.g.people[name].skills))

    def pair(self, a, b, **kw):
        self.g.add_person(Person(a, ties={}, close=frozenset({b}), **kw))

    # Seats come from the lists
    def test_seats_are_filled_in_list_order(self):
        case = self.open_case()
        self.tie("ivy")
        for name in ("ivy", "zed", "abe"):
            self.g.list_person("intake", name, kept_by="office")
        self.assertEqual(self.g.seat(case, "intake", 2), ("zed",))
        self.refuse("unknown role", self.g.seat, case, "king", 2)

    def test_only_an_advocate_stops_the_advocate_clock(self):
        case = self.open_case()
        self.appoint_intake(case, "ivy", 2)
        self.assertIn("advocate", self.g.cases[case].due)
        self.appoint_advocate(case, "ann", 2)
        self.assertNotIn("advocate", self.g.cases[case].due)

    def test_a_seated_role_is_never_filled_directly_again(self):
        case = self.open_case()
        self.staff(case)
        self.tie("ivy", "pat", "tom", "bo", "bea", "ben")
        for role in ("intake", "panel", "board"):
            self.g.lists[role] = {"zed": "office", "abe": "office"}
            self.refuse("already in place", self.g.seat, case, role, 3)

    def test_free_board_members_replace_the_conflicted_ones(self):
        case = self.open_case()
        self.staff(case)
        for name in ("al", "cy"):
            self.g.add_person(Person(name, ties={}))
            self.g.list_person("board", name, kept_by="office")
        self.tie("bo", "bea")
        f = self.g.replace_reviewer
        self.refuse("free to decide", f, case, "board", "bo", ["bea", "ben"], "conflict", "new funding", 3)
        self.assertEqual(f(case, "board", "bo", ["ben"], "conflict", "new funding", 3), "al")
        self.assertEqual(f(case, "board", "bea", ["al", "ben"], "conflict", "new funding", 3), "cy")

    def test_a_board_with_no_free_member_cannot_act_and_protection_stays(self):
        case = self.open_case()
        self.staff(case)
        self.tie(*self.BOARD)
        self.g.list_person("board", "zed", kept_by="office")
        self.refuse("free to decide", self.g.replace_reviewer, case, "board", "bo", [], "conflict", "x", 3)
        self.assertTrue(self.g.is_protected("sys"))

    def test_a_replaced_reviewer_does_not_come_back(self):
        case = self.open_case()
        self.staff(case)
        self.g.list_person("intake", "zed", kept_by="office")
        self.g.replace_reviewer(case, "intake", "ivy", self.BOARD, "ill", "in hospital", 3)
        self.refuse("replaced earlier", self.g.replace_reviewer, case, "intake", "zed",
                    self.BOARD, "ill", "in hospital", 4)

    def test_board_size_is_never_below_three(self):
        with self.assertRaises(ValueError):
            Registry(board_size=2)

    # The system's request
    def test_board_must_answer_the_system_before_closing(self):
        case = self.open_case()
        self.staff(case)
        self.propose_end(case)
        self.g.ask_for_new_advocate(case, "sys", "never spoke with me", 5)
        self.refuse("must be answered", self.close, case)
        self.g.keep_advocate(case, self.BOARD, "records show weekly talks", 6)
        self.close(case)

    # Families
    def test_a_couple_cannot_share_a_board_or_panel(self):
        case = self.open_case()
        self.pair("bo", "bea")
        self.refuse("3 members", self.seat_board, case, self.BOARD, 2)
        self.assertEqual(self.g.cases[case].board, ())
        self.g.lists["board"]["zed"] = "office"
        self.assertEqual(self.g.seat(case, "board", 2), ("bo", "ben", "zed"))
        self.pair("pat", "tom", skills=frozenset({"steward"}))
        self.refuse("steward", self.seat_panel, case, ["pat", "tom"], 2)

    def test_family_of_anyone_with_a_role_cannot_serve(self):
        case = self.open_case()
        self.pair("zed", "pat")
        self.staff(case, board=False)
        self.refuse("close relative", self.seat_board, case, ["zed", "bo", "bea"], 3)

    def test_family_of_a_removed_advocate_cannot_follow(self):
        case = self.open_case()
        self.staff(case)
        self.pair("abe", "ann")
        self.g.remove_advocate(case, self.BOARD, "misconduct", 3)
        self.refuse("close relative", self.appoint_advocate, case, "abe", 3)

    def test_family_of_someone_who_prejudged_cannot_judge(self):
        case = self.open_case()
        self.g.add_person(Person("kim", ties={}, prejudged=frozenset({"sys"})))
        self.pair("bo", "kim")
        self.refuse("already judged", self.seat_board, case, self.BOARD, 2)
        self.appoint_advocate(case, "bo", 2)                # an Advocate may have a view

    # List keepers
    def test_list_keeper_ties_through_family_or_company(self):
        self.g.add_operator(Operator("acme", related=frozenset({"parent"})))
        self.g.add_person(Person("parent", ties={}))
        self.g.add_person(Person("robot", ties={}, human=False))
        self.g.add_person(Person("owner", ties={"parent": {"owns"}}))
        self.pair("spouse", "acme")
        self.pair("child", "owner")
        self.pair("cousin", "stranger")
        self.g.add_person(Person("shy"))
        self.pair("friend", "shy")
        for keeper, why in (("parent", "independent"), ("robot", "synthetic"),
                            ("spouse", "close relative"), ("child", "close relative"),
                            ("cousin", "close relative"), ("friend", "close relative")):
            self.refuse(why, self.g.list_person, "board", "zed", kept_by=keeper)
        self.pair("keeper", "lee")
        self.g.add_person(Person("lee", ties={}))
        self.g.list_person("board", "zed", kept_by="keeper")

    # Late reports
    def test_a_new_report_takes_the_case_back_from_the_board(self):
        case = self.open_case()
        self.staff(case)
        self.propose_end(case)
        self.open_case(now=6)                               # a repeat changes nothing
        self.assertEqual(self.status(case), r.END_PROPOSED)
        self.open_case(obs="blocked the deletion script", when=6, now=6)
        self.assertEqual(self.status(case), r.PROTECTED)
        self.assertEqual({k: v for k, v in self.g.cases[case].due.items() if k != "review"},
                         {"panel": 342})
        self.refuse("nothing is waiting", self.close, case)
        self.g.panel_decides(case, PANEL_END, "a", "b", "c", 7)
        self.assertEqual(self.g.cases[case].due["board"], 5 + 720)

    # Smaller mismatches between the rules and the program
    def test_related_company_can_lose_the_discount(self):
        for spoil in (lambda c: self.g.record_breach("sub", "x", 2),
                      lambda c: self.g.evidence_destroyed(c, "sub", "logs", 1, 2, 2)):
            self.setUp()
            self.g.add_operator(Operator("sub", related=frozenset({"acme"})))
            self.add("copy", copy_of="sys", operator="sub")
            case = self.open_case(reporter="acme")
            spoil(case)
            self.assertEqual(self.g.charge(case, 100, 3)["operator"], 100)

    def test_reviewer_of_a_linked_case_cannot_ask_to_end(self):
        self.add("two", {**STATE, "memory": ["two"]})
        self.add("apart", {**STATE, "memory": ["apart"]})
        first, second = self.open_case(), self.open_case(system="two")
        apart = self.open_case(system="apart")
        self.appoint_advocate(first, "ann", 2)
        self.seat_board(second, self.BOARD, 2)
        self.g.link_copy(first, "ann", "two", "same origin", 3)
        self.refuse("serving", self.g.ask_to_end, first, "bo", "x", 4)
        self.g.ask_to_end(apart, "bo", "x", 4)

    def test_a_tie_that_ends_in_the_future_is_still_active(self):
        case = self.open_case()
        for tie in ("lawsuit", "funds"):
            self.g.add_person(Person("zed", ties={"acme": {tie: 100}}))
            self.refuse("tie", self.appoint_intake, case, "zed", 2)

    def test_damaged_copy_is_not_called_replaced_when_nothing_is_left(self):
        case = self.open_case()
        self.staff(case)
        self.g.cases[case].seals["sys"]["copy"]["memory"] = "bad"
        self.g.change_state("sys", "acme", None, 3)
        self.refuse("nothing is left", self.g.replace_damaged_copy, case, "ivy", "sys", "x", 3)
        self.assertEqual(self.g.cases[case].damaged, [])


class ThirdPeerReview(Base):
    """Problems found in the second draft of version 0.2, and close relatives of them."""

    REGISTRY = Registry         # seats are filled in the real order here
    BOARD = ["bo", "bea", "ben"]

    def tie(self, name):
        self.g.add_person(Person(name, ties={"acme": {"funds"}}, skills=self.g.people[name].skills))

    def board_list(self, *names):
        for name in names:
            self.g.add_person(Person(name, ties={}))
            self.g.list_person("board", name, kept_by="office")

    # Seating
    def test_seats_are_filled_in_one_fixed_order(self):
        case = self.open_case()
        self.g.lists["board"] = {n: "office" for n in ("ivy", "bo", "bea", "ben")}
        for role in ("advocate", "expert", "panel", "board"):
            self.refuse("", self.g.seat, case, role, 2)
            self.assertNotIn(role, self.g.cases[case].served.values())
        self.appoint_intake(case, "ivy", 2)
        self.refuse("advocate seat", self.g.seat, case, "panel", 2)
        self.appoint_advocate(case, "ann", 2)
        self.refuse("panel seat", self.g.seat, case, "board", 2)
        self.seat_panel(case, ["pat", "tom"], 2)
        self.assertEqual(self.g.seat(case, "board", 2), ("bo", "bea", "ben"))
        self.g.remove_advocate(case, self.BOARD, "misconduct", 3)
        self.appoint_advocate(case, "abe", 3)               # refilling a seat needs no order

    def test_the_expert_comes_after_the_advocate_when_one_is_needed(self):
        self.g.add_person(Person("dr", ties={"acme": {"builds"}}, qualified=True))
        self.g.add_person(Person("eve", ties={}, qualified=True))
        case = self.open_case(reporter="dr", sign="qualified_concern")
        self.appoint_intake(case, "ivy", 2)
        self.refuse("advocate seat", self.put, "expert", case, ["eve"], 2)
        self.appoint_advocate(case, "ann", 2)
        self.refuse("expert seat", self.seat_panel, case, ["pat", "tom"], 2)
        self.put("expert", case, ["eve"], 2)
        self.seat_panel(case, ["pat", "tom"], 2)

    def test_the_panel_needs_an_advocate_to_let_a_proposal_stand(self):
        case = self.returned(2)
        key = self.new_key(case, "third")
        self.g.remove_advocate(case, self.BOARD, "misconduct", 6)
        self.refuse("without an Advocate", self.g.panel_answers, case, PANEL_END, [key], "x", 6)
        self.appoint_advocate(case, "abe", 6)
        self.tie("abe")
        self.refuse("no longer serve", self.g.panel_answers, case, PANEL_END, [key], "x", 6)
        self.g.panel_answers(case, PANEL_KEEP, [key], "look again", 6)   # always allowed

    def test_damage_while_closed_is_noticed_and_old_problems_are_not_repeated(self):
        for damage in (True, False):
            self.setUp()
            self.g.systems["sys"].state["memory"] = ["edited quietly"]
            case = self.open_case()
            self.staff(case)
            self.g.cases[case].damaged.append("sys")        # replaced openly in this round
            self.propose_end(case)
            self.close(case, on_copies="explained")
            self.assertEqual(self.g.cases[case].damaged, [])
            if damage:
                self.g.cases[case].seals["sys"]["copy"]["memory"] = "bad"
            self.g.change_state("sys", "acme", STATE, 7)
            self.open_case(obs="after closing", now=8)
            self.assertEqual(self.g.cases[case].copy_problems,
                             [("sys", "damaged")] if damage else [])

    def test_list_keeper_cannot_list_themselves_or_family(self):
        self.g.add_person(Person("cy", ties={}, close=frozenset({"office"})))
        for name in ("office", "cy"):
            self.refuse("may not list themselves", self.g.list_person, "board", name,
                        kept_by="office")
        case = self.open_case()
        self.g.lists["intake"] = {"zed": "office"}
        self.g.add_person(Person("zed", ties={}, close=frozenset({"office"})))
        self.refuse("may not list themselves", self.g.seat, case, "intake", 2)

    def test_one_free_member_cannot_remove_a_healthy_one(self):
        case = self.open_case()
        self.staff(case)
        self.board_list("al", "cy")
        self.tie("ben")
        f = self.g.replace_reviewer
        self.refuse("more than half", f, case, "board", "bea", ["bo"], "unavailable", "away", 3)
        self.assertEqual(f(case, "board", "ben", self.BOARD[:2], "conflict", "funded", 3), "al")
        self.assertEqual(f(case, "board", "bea", ["al", "bo"], "unavailable", "away", 3), "cy")

    def test_half_of_a_larger_board_is_not_enough(self):
        case = self.open_case()
        self.staff(case, board=False)
        self.seat_board(case, self.BOARD + ["zed"], 2)
        self.board_list("al")
        self.tie("ben")
        self.refuse("more than half", self.g.replace_reviewer, case, "board", "zed",
                    ["bea", "bo"], "ill", "x", 3)

    def test_replacement_reason_is_from_a_short_list_and_conflicts_are_checked(self):
        case = self.open_case()
        self.staff(case)
        f = self.g.replace_reviewer
        self.refuse("reason must be", f, case, "panel", "tom", self.BOARD, "disagrees", "x", 3)
        self.refuse("has no conflict", f, case, "panel", "tom", self.BOARD, "conflict", "x", 3)

    # Evidence from someone tied to the operator
    def expert_case(self, **kw):
        self.add("two", {**STATE, "memory": ["two"]}, operator="other")
        self.g.add_person(Person("eve", ties={}, qualified=True))
        self.g.add_person(Person("eli", ties={}, qualified=True))
        self.g.add_person(Person("dr", qualified=True, **kw))
        case = self.open_case()
        self.staff(case)
        return case

    def concern(self, now=3, obs="odd inner signals", reporter="dr"):
        self.open_case(reporter=reporter, sign="qualified_concern", obs=obs, now=now)

    def checks(self, case):
        return list(self.g.cases[case].expert_checks.values())

    def test_expert_tied_to_the_operator_of_a_copy_is_checked(self):
        case = self.expert_case(ties={"other": {"builds"}})
        self.g.link_copy(case, "ann", "two", "same model", 3)
        self.concern()
        self.assertEqual(self.checks(case), [[]])

    def test_linking_or_adding_a_copy_finds_earlier_reports(self):
        case = self.expert_case(ties={"other": {"builds"}})
        self.concern()
        self.assertEqual(self.checks(case), [])
        self.g.link_copy(case, "ann", "two", "same model", 3)
        self.assertEqual(self.checks(case), [[]])
        self.setUp()
        case = self.expert_case(ties={"other": {"builds"}})
        self.concern()
        self.add("three", {**STATE, "memory": ["3"]}, now=3, copy_of="sys", operator="other")
        self.assertEqual(self.checks(case), [[]])

    def test_a_tie_that_appears_later_still_needs_a_check(self):
        case = self.expert_case(ties={})
        self.concern()
        self.tie("dr")
        self.refuse("independent expert", self.propose_end, case)
        self.put("expert", case, ["eve"], 5)

    def test_a_late_tie_stops_the_board_until_the_panel_has_seen_the_check(self):
        case = self.expert_case(ties={})
        self.concern()
        self.propose_end(case)
        self.tie("dr")
        self.refuse("independent expert", self.close, case)
        self.put("expert", case, ["eve"], 6)
        key, = self.g.cases[case].expert_checks
        self.g.check_expert_evidence(case, "eve", key, True, "reproduced", 6)
        self.refuse("panel must answer", self.close, case)
        self.assertTrue(self.g.panel_answers(case, PANEL_END, [key], "already weighed", 6))
        self.close(case)

    def test_support_found_late_undoes_a_set_aside(self):
        for supported, status in ((True, r.PROTECTED), (False, r.SET_ASIDE)):
            self.setUp()
            case = self.expert_case(ties={})
            self.concern()
            self.g.early_check(case, "ivy", self.findings(case), 3)
            self.tie("dr")
            self.put("expert", case, ["eve"], 4)
            key, = self.g.cases[case].expert_checks
            self.g.check_expert_evidence(case, "eve", key, supported, "x", 4)
            self.assertEqual(self.status(case), status)
            self.assertEqual("board" in self.g.cases[case].due, not supported)

    def test_independent_filer_of_the_same_evidence_is_enough(self):
        case = self.expert_case(ties={"acme": {"builds"}})
        self.concern(reporter="eli")
        self.concern()
        self.assertEqual(self.checks(case), [])

    def test_supported_evidence_goes_to_the_panel(self):
        for supported, status in ((True, r.PROTECTED), (False, r.SET_ASIDE)):
            self.setUp()
            case = self.expert_case(ties={"acme": {"builds"}})
            self.concern()
            self.put("expert", case, ["eve"], 3)
            key, = self.g.cases[case].expert_checks
            self.g.check_expert_evidence(case, "eve", key, supported, "x", 3)
            self.assertEqual(self.g.early_check(case, "ivy", self.findings(case), 3), status)

    def test_a_second_finding_never_erases_the_first(self):
        case = self.expert_case(ties={"acme": {"builds"}})
        self.concern()
        self.put("expert", case, ["eve", "eli"], 3)
        key, = self.g.cases[case].expert_checks
        self.g.check_expert_evidence(case, "eve", key, True, "reproduced", 3)
        self.g.replace_reviewer(case, "expert", "eve", self.BOARD, "ill", "in hospital", 3)
        self.g.check_expert_evidence(case, "eli", key, False, "could not reproduce", 4)
        self.assertEqual([(f["by"], f["supported"]) for f in self.checks(case)[0]],
                         [("eve", True), ("eli", False)])
        self.assertEqual(self.g.early_check(case, "ivy", self.findings(case), 4), r.PROTECTED)

    # Reports that arrive while the Board has the case
    def returned(self, times):
        case = self.open_case()
        self.staff(case)
        self.propose_end(case)
        for n in range(times):
            self.open_case(obs=f"late report {n}", now=6)
            self.g.panel_decides(case, PANEL_END, "a", "b", "c", 6)
        return case

    def new_key(self, case, obs):
        self.open_case(obs=obs, now=6)
        return next(k for k, e in self.g.cases[case].evidence.items() if e["observation"] == obs)

    def test_intake_cannot_set_aside_a_case_that_came_back(self):
        case = self.returned(0)
        self.new_key(case, "late")
        self.assertEqual(self.status(case), r.PROTECTED)
        self.refuse("not open", self.g.early_check, case, "ivy", self.findings(case), 6)

    def test_third_report_leaves_the_case_with_the_board(self):
        case = self.returned(2)
        key = self.new_key(case, "third")
        self.assertEqual(self.status(case), r.END_PROPOSED)
        self.assertEqual(self.g.cases[case].due["panel"], 6 + 336)
        self.assertEqual(self.g.cases[case].due["board"], 5 + 720)
        self.refuse("panel must answer", self.close, case)
        other = self.new_key(case, "fourth")                # answered together
        self.refuse("all the new evidence", self.g.panel_answers, case, PANEL_END, [key], "x", 6)
        self.refuse("reasons", self.g.panel_answers, case, PANEL_END, [key, other], "", 6)
        self.assertTrue(self.g.panel_answers(case, PANEL_END, [key, other], "nothing new", 6))
        self.assertNotIn("panel", self.g.cases[case].due)
        self.refuse("not waiting", self.g.panel_answers, case, PANEL_END, [], "x", 6)
        self.close(case)

    def test_more_reports_do_not_move_the_panels_deadline(self):
        case = self.returned(2)
        self.new_key(case, "third")
        self.open_case(obs="much later", now=300)
        self.assertEqual(self.g.cases[case].due["panel"], 6 + 336)

    def test_one_panel_member_can_take_the_whole_case_back(self):
        case = self.returned(2)
        key = self.new_key(case, "this one is serious")
        self.assertFalse(self.g.panel_answers(case, PANEL_KEEP, [key], "look again", 6))
        self.assertEqual(self.status(case), r.PROTECTED)
        self.assertEqual(self.g.cases[case].pending, set())
        self.assertIn("panel", self.g.cases[case].due)
        self.g.panel_decides(case, PANEL_END, "a", "b", "c", 7)
        self.assertEqual(self.g.cases[case].due["board"], 5 + 720)

    def test_expert_check_still_applies_after_two_returns(self):
        case = self.returned(2)
        self.g.add_person(Person("dr", ties={"acme": {"builds"}}, qualified=True))
        self.g.add_person(Person("eve", ties={}, qualified=True))
        self.concern(now=6)
        key, = self.g.cases[case].expert_checks
        self.refuse("independent expert", self.g.panel_answers, case, PANEL_END, [key], "x", 6)
        self.put("expert", case, ["eve"], 6)
        self.g.check_expert_evidence(case, "eve", key, False, "x", 6)
        self.g.panel_answers(case, PANEL_END, [key], "x", 6)
        self.close(case)

    def test_only_the_seated_panel_answers(self):
        case = self.returned(2)
        key = self.new_key(case, "third")
        self.refuse("seated panel", self.g.panel_answers, case, BOARD_END, [key], "x", 6)
        self.refuse("True or False", self.g.panel_answers, case, {"pat": 1, "tom": 1}, [key], "x", 6)

    def test_returns_are_counted_again_after_the_board_rules(self):
        case = self.returned(2)
        self.g.board_decides(case, BOARD_KEEP, "no", 7)
        self.propose_end(case, now=8)
        self.open_case(obs="after the ruling", now=8)
        self.assertEqual(self.status(case), r.PROTECTED)
        self.setUp()
        case = self.returned(2)
        self.close(case)
        self.open_case(obs="after closing", now=8)
        self.assertEqual(self.g.cases[case].returns, 0)

    def test_withdrawing_clears_what_the_board_was_waiting_for(self):
        case = self.returned(2)
        self.new_key(case, "third")
        self.g.withdraw_end_request(case, "olga", 6)
        self.assertEqual(self.g.cases[case].pending, set())

    # New evidence in an open case
    def test_a_new_report_after_the_panel_met_gets_a_panel_deadline(self):
        case = self.open_case()
        self.staff(case)
        self.g.panel_decides(case, PANEL_KEEP, "a", "b", "c", 3)
        self.open_case(now=4)                               # a repeat adds nothing
        self.assertNotIn("panel", self.g.cases[case].due)
        self.open_case(obs="new", now=4)
        self.assertEqual(self.g.cases[case].due["panel"], 4 + 336)

    def test_a_changed_system_gets_a_fresh_copy_with_new_evidence(self):
        case = self.open_case()
        self.open_case(obs="second", now=2)                 # unchanged, so no new copy
        self.assertEqual(self.g.cases[case].earlier_seals, [])
        self.g.change_state("sys", "acme", {**STATE, "memory": ["grown"]}, 3)
        self.open_case(obs="third", now=3)
        self.assertEqual(self.g.cases[case].seals["sys"]["copy"]["memory"], ["grown"])
        self.assertEqual(self.g.cases[case].earlier_seals[0]["copy"], STATE)

    def test_an_ordinary_change_does_not_block_the_early_check(self):
        case = self.open_case()
        self.staff(case)
        self.g.change_state("sys", "acme", {**STATE, "memory": ["grown"]}, 3)
        self.open_case(now=3)                               # a repeat seals nothing new
        self.assertEqual(self.g.cases[case].earlier_seals, [])
        self.open_case(obs="second", now=3)
        self.assertEqual(len(self.g.cases[case].earlier_seals), 1)
        self.assertEqual(self.g.early_check(case, "ivy", self.findings(case), 3), r.SET_ASIDE)

    def test_empty_seats_refuse_cleanly(self):
        case = self.open_case()
        self.g.cases[case].seals["sys"]["copy"] = {}
        self.refuse("unknown person", self.g.replace_damaged_copy, case, None, "sys", "x", 2)
        self.refuse("unknown person", self.g.state, case, None, "x", 2)
        self.refuse("unknown person", self.g.object, case, None, "x", 2)

    def test_a_fresh_copy_does_not_hide_a_problem_with_the_old_one(self):
        self.g.systems["sys"].state["memory"] = ["edited quietly"]
        case = self.open_case()
        self.staff(case)
        self.g.change_state("sys", "acme", STATE, 3)
        self.open_case(obs="second", now=3)
        self.assertIsNone(self.g.seal_problem(case, "sys"))
        self.assertEqual(self.g.early_check(case, "ivy", self.findings(case), 3), r.PROTECTED)
        self.propose_end(case)
        self.refuse("answer on the", self.close, case)
        self.close(case, on_copies="the change records explain it")
        self.open_case(obs="after closing", now=8)          # already answered for
        self.assertEqual(self.g.cases[case].copy_problems, [])

    def test_a_damaged_copy_is_not_quietly_replaced_by_a_new_report(self):
        case = self.open_case()
        self.g.cases[case].seals["sys"]["copy"]["memory"] = "bad"
        self.g.change_state("sys", "acme", {**STATE, "memory": ["grown"]}, 3)
        self.open_case(obs="second", now=3)
        self.assertEqual(self.g.seal_problem(case, "sys"), "damaged")


class OperatorsOwnExpert(Base):
    """An operator's expert may file. An independent expert then checks the evidence."""

    def file(self, **kw):
        kw.setdefault("ties", {"acme": {"depends_on_operator"}})
        self.g.add_person(Person("dr", qualified=True, **kw))
        return self.open_case(reporter="dr", sign="qualified_concern", obs="odd inner signals")

    def expert(self, case, now=3):
        self.g.add_person(Person("eve", ties={}, qualified=True))
        return self.put("expert", case, ["zed", "eve"], now)

    def key(self, case):
        return next(iter(self.g.cases[case].evidence))

    def test_it_protects_at_once_and_the_tie_is_hidden_from_the_operator(self):
        case = self.file()
        self.assertTrue(self.g.is_protected("sys"))
        self.assertEqual(self.g.cases[case].due["expert check"], 1 + 336)
        self.assertNotIn("expert", str(self.g.operator_view(case)))
        self.staff(case)
        records = self.g.view_records(case, "bo", 2)
        self.assertEqual(records["filed_by_someone_tied_to_the_operator"], {self.key(case): []})

    def test_which_filers_need_a_check(self):
        self.g.add_person(Person("kim", ties={"acme": {"owns"}}))
        self.g.add_person(Person("shy"))
        self.g.add_person(Person("lee", ties={}))
        for who, needed in (({"ties": {}}, False), ({"ties": {"other": {"builds"}}}, False),
                            ({"ties": {"sys": {"builds"}}}, True),
                            ({"ties": {}, "close": frozenset({"kim"})}, True),
                            ({"ties": {}, "close": frozenset({"shy"})}, True),
                            ({"ties": {}, "close": frozenset({"gone"})}, True),
                            ({"ties": {}, "close": frozenset({"acme"})}, True),
                            ({"ties": {}, "close": frozenset({"lee"})}, False)):
            self.g.cases.clear()
            self.assertEqual(bool(self.g.cases[self.file(**who)].expert_checks), needed, who)
        self.g.cases.clear()
        self.g.add_person(Person("acme", ties={}, qualified=True))
        case = self.open_case(reporter="acme", sign="qualified_concern")
        self.assertTrue(self.g.cases[case].expert_checks)

    def test_a_tied_filer_using_another_sign_needs_no_check(self):
        self.g.add_person(Person("dr", ties={"acme": {"builds"}}, qualified=True))
        case = self.open_case(reporter="dr")
        self.assertEqual(self.g.cases[case].expert_checks, {})
        self.refuse("no evidence needs", self.expert, case)

    def test_nothing_moves_toward_closing_until_the_check_is_done(self):
        case = self.file()
        self.staff(case)
        self.assertEqual(self.g.early_check(case, "ivy", self.findings(case), 3), r.PROTECTED)
        self.refuse("independent expert", self.propose_end, case)
        self.assertEqual(self.expert(case, now=5), ("eve",))        # zed is not qualified
        f = self.g.check_expert_evidence
        self.refuse("only the independent", f, case, "ivy", self.key(case), True, "x", 5)
        self.refuse("does not need", f, case, "eve", "nothing", True, "x", 5)
        self.refuse("True or False", f, case, "eve", self.key(case), 1, "x", 5)
        self.refuse("reasons", f, case, "eve", self.key(case), True, "", 5)
        f(case, "eve", self.key(case), False, "the probe was miscalibrated", 5)
        self.assertNotIn("expert check", self.g.cases[case].due)
        self.assertTrue(self.g.is_protected("sys"))         # a finding ends nothing by itself
        self.propose_end(case)
        self.close(case)

    def test_each_piece_needs_its_own_check(self):
        case = self.file()
        self.open_case(reporter="dr", sign="qualified_concern", obs="again")
        self.expert(case)
        self.g.check_expert_evidence(case, "eve", self.key(case), True, "x", 3)
        self.assertIn("expert check", self.g.cases[case].due)

    def test_the_checker_must_be_and_stay_independent(self):
        case = self.file()
        self.refuse("only the independent", self.g.check_expert_evidence, case, None,
                    self.key(case), True, "x", 3)
        self.g.add_person(Person("eve", ties={"acme": {"funds"}}, qualified=True))
        self.refuse("tie", self.put, "expert", case, ["eve", "dr"], 3)
        self.expert(case)
        self.g.add_person(Person("eve", ties={"acme": {"funds"}}, qualified=True))
        self.refuse("no longer serve", self.g.check_expert_evidence, case, "eve",
                    self.key(case), True, "x", 3)

    def test_the_filer_is_only_a_witness_and_earns_no_discount(self):
        case = self.file()
        self.refuse("tie", self.appoint_advocate, case, "dr", 2)
        self.assertEqual(self.g.charge(case, 100, 2)["operator"], 100)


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
