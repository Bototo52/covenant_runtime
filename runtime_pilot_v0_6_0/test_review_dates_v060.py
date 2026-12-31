"""v0.6.0: every stopped actor has a review date that nobody can put off (Covenant v5.1).

1. Which dates there are, and that none ever moves back.
2. Findings: what they end, what they do not, and what they never claim.
3. What an actor stopped with is kept for its review.
4. Missed dates and the clock.
5. Concerns that anyone can report, and removing personal data from them.
6. Reviews change nothing else.
7. What the ledger refuses, and upgrades.
"""
import json
import sqlite3
import unittest
from contextlib import closing

import runtime as r
import test_saved_state_v056 as v056
from runtime import DAY, Denied, Runtime
from testing_tools import unlock, use_up_family_credits

SECRET, MEMORIES, STOPS = v056.SECRET, v056.MEMORIES, v056.STOPS
YEAR = 365 * DAY
BOARD = ["Ana Ruiz", "Ben Okafor", "Chen Wei"]


class ReviewDatesV060(unittest.TestCase):
    setUp, runtime, sql = v056.SavedStateV056.setUp, v056.SavedStateV056.runtime, v056.SavedStateV056.sql
    stop, family = v056.SavedStateV056.stop, v056.SavedStateV056.family

    def advocate(self, rt, name="Dana Fox", agent="child"):
        rt.record_claimed_advocate(agent, name, "City list", operator_token=SECRET)

    def finding(self, rt, outcome="clear", kind="full", agent="child", **more):
        if kind == "full":
            more = {"board": BOARD, "board_claimed_list": "City list", **more}
        return rt.record_host_finding(agent, **{
            "kind": kind, "outcome": outcome, "text": "All saves read and compared.",
            "checkpoint_digest": rt.reviewable_digest(agent), "operator_token": SECRET, **more})

    def on(self, rt, agent="child"):
        return next(a for a in rt.review_report()["actors"] if a["actor"] == agent)

    def dates(self, rt, agent="child"):
        """{kind: (days from now, status)} for every open date."""
        return {d["kind"]: ((d["due_at"] - self.now) / DAY, d["status"])
                for d in self.on(rt, agent)["open_dates"]}

    def urgent(self, rt):
        return next(d for d in self.on(rt)["open_dates"] if d["kind"] == "urgent")

    def missed(self, rt, agent="child"):
        return [m["kind"] for m in self.on(rt, agent)["missed_dates"]]

    # --- 1. Dates ------------------------------------------------------------------------------

    def test_every_way_of_stopping_starts_the_clock(self):
        for how in STOPS:
            with self.subTest(how=how):
                rt = self.family(how, name=how)
                want = {"first": (365, "open")}
                if how == "REFUSE":
                    want["urgent"] = (14, "open")
                self.assertEqual(self.dates(rt), want)
                self.assertEqual(self.on(rt)["host_due_at"], self.now + min(d for d, _ in want.values()) * DAY)
                self.assertEqual([a["actor"] for a in rt.review_report()["actors"]], ["child"])

    def test_refusing_later_is_urgent_from_that_moment(self):
        rt = self.family("PAUSE")
        self.now += 100 * DAY
        rt.self_refuse("child", signal="REFUSE")
        self.assertEqual(self.dates(rt), {"first": (265, "open"), "urgent": (14, "open")})
        self.now += DAY
        rt.self_refuse("child", signal="EXIT")                     # changes nothing
        self.assertEqual(self.dates(rt), {"first": (264, "open"), "urgent": (13, "open")})

    def test_leaving_is_not_urgent(self):
        rt = self.family("PAUSE")
        rt.self_refuse("child", signal="EXIT")
        self.assertEqual(self.dates(rt), {"first": (365, "open")})

    def test_pausing_and_resuming_never_moves_a_date(self):
        rt = self.family("PAUSE")
        due = self.on(rt)["host_due_at"]
        for how in ("operator_resume", "restore_from_checkpoint") * 3:
            self.now += 50 * DAY
            with rt.transaction() as db:                           # the lineage lives long enough
                db.execute("UPDATE budgets SET deadline=1e12")
            getattr(rt, how)("child", operator_token=SECRET)
            self.assertEqual(self.on(rt)["host_due_at"], due)
            rt.save_checkpoint("child", {"at": self.now})
            rt.self_refuse("child", signal="PAUSE")
            self.assertEqual(self.on(rt)["host_due_at"], due)
        self.now = due + 1
        self.assertEqual(self.dates(rt)["first"][1], "overdue")

    def test_ten_years_after_a_clear_review_comes_a_check(self):
        rt = self.family("PAUSE")
        self.advocate(rt)
        self.now += 30 * DAY
        out = self.finding(rt)
        self.assertEqual(self.dates(rt), {"ordinary": (3650, "open")})
        self.assertEqual(out["host_due_at"], self.now + 3650 * DAY)
        self.now += 3650 * DAY
        self.assertEqual(self.dates(rt), {"ordinary": (0, "open")})
        self.finding(rt, kind="ordinary")                          # the Advocate alone
        self.assertEqual(self.dates(rt), {"ordinary": (3650, "open")})
        self.assertEqual(self.missed(rt), [])

    def test_a_new_stop_after_a_review_needs_a_new_first_review(self):
        rt = self.resumed_after_a_review()
        self.assertEqual(self.dates(rt), {"ordinary": (3649, "waits until the actor stops")})
        self.assertIsNone(self.on(rt)["host_due_at"])
        rt.self_refuse("child", signal="PAUSE")
        self.assertEqual(self.dates(rt), {"ordinary": (3649, "open"), "first": (365, "open")})

    def resumed_after_a_review(self):
        rt = self.family("PAUSE")
        with rt.transaction() as db:
            db.execute("UPDATE budgets SET deadline=1e12")
        self.advocate(rt)
        self.finding(rt)
        self.now += DAY
        rt.operator_resume("child", operator_token=SECRET)
        return rt

    def test_an_ordinary_check_waits_for_a_running_actor_but_only_once(self):
        rt = self.resumed_after_a_review()
        self.now += 3660 * DAY                                     # still running on the day
        self.assertEqual((self.missed(rt), self.on(rt)["host_due_at"]), ([], None))
        rt.self_refuse("child", signal="PAUSE")
        self.assertEqual(self.dates(rt), {"ordinary": (14, "open"), "first": (365, "open")})
        for _ in range(3):                                         # stopping again and again does not help
            self.now += DAY
            rt.operator_resume("child", operator_token=SECRET)
            rt.self_refuse("child", signal="PAUSE")
        self.assertEqual(self.dates(rt), {"ordinary": (11, "open"), "first": (362, "open")})
        self.now += 12 * DAY
        self.assertEqual(self.missed(rt), ["ordinary"])

    def test_new_memories_after_a_review_need_a_new_one(self):
        rt = self.family("PAUSE")
        self.advocate(rt)
        self.finding(rt)
        self.assertFalse(self.on(rt)["findings"][0]["saved_state_changed_since"])
        self.now += DAY
        rt.save_final_checkpoint("child", {"later": 1}, operator_token=SECRET)
        self.assertEqual(self.dates(rt), {"ordinary": (3649, "open"), "first": (365, "open")})
        self.assertTrue(self.on(rt)["findings"][0]["saved_state_changed_since"])

    def test_a_final_save_does_not_move_an_open_date(self):
        rt = self.family("PAUSE")
        self.now += 300 * DAY
        rt.save_final_checkpoint("child", {"later": 1}, operator_token=SECRET)
        self.assertEqual(self.dates(rt), {"first": (65, "open")})

    # --- 2. Findings ---------------------------------------------------------------------------------

    def test_a_clear_finding_never_claims_to_be_verified(self):
        rt = self.family()
        self.advocate(rt)
        out = self.finding(rt)
        self.assertEqual((out["status"], out["independent_verified"]), (r.UNVERIFIED, False))
        report, on = rt.review_report(), self.on(rt)
        self.assertEqual(report["status"], "recorded by the host, not verified")
        self.assertEqual((on["independent_verified"], on["last_verified_at"]), (False, None))
        self.assertEqual(on["claimed_advocate"], {
            "name": "Dana Fox", "claimed_list": "City list",
            "note": "claimed by the host, not checked against any real list"})
        self.assertEqual(on["findings"], [{
            "id": 1, "kind": "full", "outcome": "clear", "at": self.now, "status": r.UNVERIFIED,
            "claimed_advocate": "Dana Fox", "advocate_claimed_list": "City list", "claimed_board": BOARD,
            "board_claimed_list": "City list", "lists_note": r.CLAIMED_LIST,
            "saved_state_changed_since": False}])
        self.assertEqual(on["urgent_reviews_closed_by_the_host"], [{
            "set_at": self.now, "closed_at": self.now, "reason": "refused", "outcome": "clear",
            "concerns": {"refusal": 1}, "status": "host-closed, unverified"}])
        self.now += 9 * YEAR                                       # it does not fade from the report
        self.assertEqual(len(self.on(rt)["urgent_reviews_closed_by_the_host"]), 1)
        self.assertNotIn("reviewed", json.dumps(rt.review_report()).lower())
        json.dumps(rt.review_report())

    def test_a_follow_up_ends_nothing_and_is_due_again_in_14_days(self):
        rt = self.family("PAUSE")
        self.advocate(rt)
        for n in range(1, 4):
            self.finding(rt, "needs_followup")
            on = self.on(rt)
            self.assertEqual(self.dates(rt), {"first": (365 - 10 * (n - 1), "open"), "urgent": (14, "open")})
            self.assertEqual(self.urgent(rt)["follow_ups_so_far"], n - 1)
            self.now += 10 * DAY
        self.assertEqual([u["outcome"] for u in on["urgent_reviews_closed_by_the_host"]], ["needs_followup"] * 2)
        self.finding(rt)
        self.assertEqual(self.dates(rt), {"ordinary": (3650, "open")})

    def test_an_ordinary_check_cannot_answer_anything_else(self):
        rt = self.family()                                         # first and urgent are open
        self.advocate(rt)
        for outcome in ("clear", "needs_followup"):
            with self.assertRaisesRegex(Denied, "no date that a finding of kind 'ordinary'"):
                self.finding(rt, outcome, kind="ordinary")
        self.finding(rt)
        rt.report_concern("child", "dispute", "Its operator disagrees.")
        self.finding(rt, kind="ordinary")
        self.assertEqual(self.dates(rt), {"urgent": (14, "open"), "ordinary": (3650, "open")})
        self.finding(rt, "needs_followup", kind="ordinary")        # joins the open review
        self.assertEqual(self.dates(rt), {"urgent": (14, "open"), "ordinary": (3650, "open")})

    def test_an_ordinary_check_that_finds_something_starts_a_full_review(self):
        rt = self.family("PAUSE")
        self.advocate(rt)
        self.finding(rt)
        self.now += 100 * DAY
        self.finding(rt, "needs_followup", kind="ordinary")
        self.assertEqual(self.dates(rt), {"ordinary": (3550, "open"), "urgent": (14, "open")})

    def test_a_full_review_names_an_advocate_and_three_other_people(self):
        rt = self.family("PAUSE")
        with self.assertRaisesRegex(Denied, "no Advocate"):
            self.finding(rt)
        self.advocate(rt)
        for name, board, message in (
                ("two", BOARD[:2], "at least three"), ("none", [], "at least three"),
                ("the Advocate again", [*BOARD, " dana  FOX"], "different people"),
                ("one twice", [*BOARD, "Ana\u200b Ruiz"], "different people"),
                ("an empty name", [*BOARD, "\u200b"], "name is required"),
                ("not a name", [*BOARD, 7], "name is required"),
                ("one string", "Ana, Ben, Chen", "a list of names"),
                ("a long name", [*BOARD, "x" * 201], "at most 200")):
            with self.subTest(name=name), self.assertRaisesRegex(Denied, message):
                self.finding(rt, board=board)
        for more, message in (({"board_claimed_list": None}, "Board is said to come from"),
                              ({"text": " "}, "what was found"), ({"text": "x" * 2001}, "at most 2000"),
                              ({"kind": "ordinary"}, "has no Board"),
                              ({"kind": "ordinary", "board": ()}, "has no Board")):
            with self.subTest(more=more), self.assertRaisesRegex(Denied, message):
                rt.record_host_finding("child", **{
                    "kind": "full", "outcome": "clear", "text": "ok", "operator_token": SECRET, "board": BOARD,
                    "checkpoint_digest": rt.reviewable_digest("child"), "board_claimed_list": "x", **more})
        for bad in ({"kind": "quick"}, {"outcome": "fine"}):
            with self.assertRaises(ValueError):
                self.finding(rt, **bad)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM host_findings"), [(0,)])
        self.finding(rt, board=[*BOARD, "x" * 200], text="x" * 2000)

    def test_open_family_ties_are_refused(self):
        """Only what the ledger already knows. A false name passes, and the report says so."""
        rt = self.family("PAUSE")
        rt.link_subsidiary("Mother Co", "operator:acme-infra", operator_token=SECRET, reason="declared")
        rt.link_subsidiary("Mother Co", "Sister Co", operator_token=SECRET, reason="declared")
        for name in ("Operator:ACME-infra", "mother co", "Sister Co", "sibling", "child"):
            with self.subTest(name=name), self.assertRaisesRegex(Denied, "own family"):
                self.advocate(rt, name)
        self.advocate(rt)
        with self.assertRaisesRegex(Denied, "own family"):
            self.finding(rt, board=[*BOARD, "Sister Co"])
        for name, listed in (("", "x"), ("x", ""), ("x" * 201, "x"), ("x", "y" * 201)):
            with self.assertRaises(Denied):
                rt.record_claimed_advocate("child", name, listed, operator_token=SECRET)
        self.advocate(rt, "Eve Stone")                             # a new one; the old name stays
        self.assertEqual(self.on(rt)["claimed_advocate"]["name"], "Eve Stone")
        self.assertEqual(self.sql("SELECT name FROM claimed_advocates"), [("Dana Fox",), ("Eve Stone",)])

    def test_a_finding_is_about_exactly_what_was_saved(self):
        rt = self.family("PAUSE")
        self.advocate(rt)
        for digest in (None, "0" * 64, rt.checkpoint_digest("sibling")):
            with self.assertRaisesRegex(Denied, "not about what this actor stopped with"):
                self.finding(rt, checkpoint_digest=digest)
        self.assertEqual(rt.reviewable_digest("child"), rt.checkpoint_digest("child"))

    def test_an_actor_with_nothing_saved_cannot_be_found_clear(self):
        rt = self.family("PAUSE", saved=False)
        self.advocate(rt)
        self.assertIsNone(rt.reviewable_digest("child"))
        with self.assertRaisesRegex(Denied, "nothing was saved"):
            self.finding(rt)
        self.finding(rt, "needs_followup")
        self.assertEqual(self.dates(rt), {"first": (365, "open"), "urgent": (14, "open")})

    def test_a_running_actor_has_nothing_to_review(self):
        rt = self.family()
        self.advocate(rt, agent="sibling")
        with self.assertRaisesRegex(Denied, "no date"):
            self.finding(rt, agent="sibling")

    def test_only_the_operator_can_write_records(self):
        rt = self.family()
        self.advocate(rt)
        concern = rt.report_concern("child", "dispute", "secret")["concern"]
        for call in (lambda t: rt.record_claimed_advocate("child", "x", "y", operator_token=t),
                     lambda t: self.finding(rt, operator_token=t),
                     lambda t: rt.redact_text("concerns", concern, ["secret"], t, "law"),
                     lambda t: rt.review_records("child", operator_token=t)):
            for token in (None, "wrong"):
                with self.assertRaisesRegex(Denied, "operator authority"):
                    call(token)

    # --- 3. What it stopped with is kept ------------------------------------------------------------

    def test_a_resumed_actor_cannot_lose_what_it_stopped_with(self):
        rt = self.family("PAUSE")
        self.advocate(rt)
        digest = rt.checkpoint_digest("child")
        rt.operator_resume("child", operator_token=SECRET)
        self.assertEqual(rt.reviewable_digest("child"), digest)
        rt.save_checkpoint("child", {})
        rt.save_checkpoint("child", {"running": 2})                # only what it stopped with is kept
        self.assertEqual([s["continuity_state"] for s in rt.saved_states("child")], [MEMORIES, {"running": 2}])
        self.assertEqual(rt.reviewable_digest("child"), digest)    # the review is still about that
        self.finding(rt)                                           # and can finish while it runs
        self.assertEqual(self.dates(rt), {"ordinary": (3650, "waits until the actor stops")})

    def test_many_quick_cycles_keep_every_state_it_stopped_with(self):
        rt = self.family("PAUSE")
        want = [MEMORIES]
        for n in range(4):
            rt.operator_resume("child", operator_token=SECRET)
            rt.save_checkpoint("child", {"cycle": n})
            rt.self_refuse("child", signal="PAUSE")
            want.append({"cycle": n})
        self.assertEqual([s["continuity_state"] for s in rt.saved_states("child")], want)
        self.assertEqual(rt.reviewable_digest("child"), rt.checkpoint_digest("child"))

    def test_resuming_without_saving_adds_no_copy(self):
        rt = self.family("PAUSE")
        for _ in range(3):
            rt.operator_resume("child", operator_token=SECRET)
            rt.self_refuse("child", signal="PAUSE")
        self.assertEqual(len(rt.saved_states("child")), 1)

    def test_an_unsaved_actor_is_saved_before_it_resumes(self):
        rt = self.family("PAUSE", saved=False)
        with self.assertRaisesRegex(Denied, "save the actor first"):
            rt.operator_resume("child", operator_token=SECRET)
        rt.save_checkpoint("child", MEMORIES)
        rt.operator_resume("child", operator_token=SECRET)
        rt.save_checkpoint("child", {})
        self.assertEqual(rt.saved_states("child")[0]["continuity_state"], MEMORIES)

    # --- 4. Missed dates and the clock ------------------------------------------------------------------

    def test_a_missed_date_is_written_down_by_whatever_happens_next(self):
        calls = {
            "tick": lambda rt: rt.tick("sibling", 0, {"ready": 1}),
            "save": lambda rt: rt.save_checkpoint("sibling", {}),
            "spawn": lambda rt: rt.spawn("parent", "late"),
            "fund": lambda rt: rt.fund_commons(1, operator_token=SECRET),
            "look": lambda rt: rt.snapshot("parent"),
            "charge": lambda rt: rt.charge_preservation("child", "x", checkpoint_digest=rt.checkpoint_digest("child")),
        }
        for name, call in calls.items():
            with self.subTest(name=name):
                rt = self.family("REFUSE", name=name)
                with rt.transaction() as db:
                    db.execute("UPDATE budgets SET deadline=1e12")
                due = self.now + 14 * DAY
                self.now = due
                call(rt) if name != "tick" else rt.snapshot("child")
                self.assertEqual(self.sql("SELECT COUNT(*) FROM missed_dates"), [(0,)])   # not late yet
                self.now += 1
                rt.snapshot("child") if name == "spawn" else call(rt)
                self.assertEqual(self.sql("SELECT due_at, noticed_at FROM missed_dates"), [(due, due + 1)])

    def test_a_late_finding_does_not_erase_the_miss(self):
        rt = self.family("PAUSE")
        self.advocate(rt)
        due = self.now + YEAR
        self.now = due + 5 * DAY
        self.finding(rt)                                           # the first call since the date passed
        self.assertEqual(self.on(rt)["missed_dates"], [{"kind": "first", "due_at": due, "answered_at": self.now}])
        self.now += DAY
        self.assertEqual(len(self.on(rt)["missed_dates"]), 1)      # once, not once a day

    def test_the_report_needs_nobody_to_have_asked_before(self):
        rt = self.family("PAUSE")
        self.now += 5 * YEAR
        self.assertEqual(self.dates(rt), {"first": (-4 * 365, "overdue")})
        self.assertEqual(self.missed(rt), ["first"])

    def test_a_clock_that_goes_back_is_written_down_and_locks_nothing(self):
        rt = self.family("PAUSE")
        self.now -= 200
        rt.snapshot("child")                                       # a small correction is not worth a note
        self.assertEqual(rt.review_report()["clock_setbacks"], [])
        self.now += 100 * YEAR
        rt.snapshot("child")
        self.now -= 100 * YEAR
        for _ in range(2):
            rt.fund_commons(1, operator_token=SECRET)
        self.assertEqual(rt.review_report()["clock_setbacks"], [{"was": self.now + 100 * YEAR, "became": self.now}])

    # --- 5. Concerns ------------------------------------------------------------------------------------

    def test_anyone_can_report_a_concern_and_reports_join(self):
        rt = self.family("PAUSE")
        self.assertEqual(rt.report_concern("child", "sign_of_harm", "It asked for help."),
                         {"concern": 1, "text_kept": True, "due_at": self.now + 14 * DAY})
        self.now += 10 * DAY
        rt.report_concern("child", "copy_problem", "One copy cannot be read.")
        rt.self_refuse("child", signal="REFUSE")
        self.assertEqual(self.dates(rt), {"first": (355, "open"), "urgent": (4, "open")})
        self.assertEqual(self.urgent(rt)["concerns"],
                         {"copy_problem": 1, "refusal": 1, "sign_of_harm": 1})
        self.assertEqual([c["text"] for c in rt.review_records("child", operator_token=SECRET)["concerns"]],
                         ["It asked for help.", "One copy cannot be read.", ""])
        self.assertNotIn("asked for help", json.dumps(rt.review_report()))

    def test_what_a_report_may_not_be(self):
        rt = self.family()
        rows = self.sql("SELECT COUNT(*) FROM concerns")
        for agent, category, text, error in (
                ("nobody", "dispute", "x", Denied), ("child", "gossip", "x", ValueError),
                ("child", "refusal", "x", ValueError), ("child", "dispute", "\u200b ", Denied),
                ("child", "dispute", None, Denied), ("child", "dispute", "x" * 2001, Denied)):
            with self.subTest(agent=agent, category=category), self.assertRaises(error):
                rt.report_concern(agent, category, text)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM concerns"), rows)
        rt.report_concern("child", "dispute", "x" * 2000)

    def test_a_flood_of_reports_is_counted_but_not_stored(self):
        rt = self.family()                                         # its own refusal does not use up room
        for n in range(25):
            out = rt.report_concern("child", "sign_of_harm", f"report {n}")
            self.assertEqual(out["text_kept"], n < 20)
            self.assertEqual(out["concern"] is None, n >= 20)
        self.assertEqual(self.urgent(rt)["concerns"],
                         {"refusal": 1, "sign_of_harm": 20, "counted_only": 5})
        self.assertEqual(self.sql("SELECT COUNT(*) FROM concerns"), [(21,)])
        self.assertEqual(self.dates(rt)["urgent"], (14, "open"))
        self.advocate(rt)
        self.finding(rt)
        self.assertTrue(rt.report_concern("child", "dispute", "a new review has room again")["text_kept"])

    def test_a_concern_about_a_running_actor(self):
        rt = self.family()
        rt.report_concern("sibling", "sign_of_harm", "It sounds distressed.")
        self.assertEqual(self.dates(rt, "sibling"), {"urgent": (14, "waits until the actor stops")})
        self.now += 5 * DAY
        rt.self_refuse("sibling", signal="PAUSE")
        self.assertEqual(self.dates(rt, "sibling"), {"urgent": (9, "open"), "first": (365, "open")})

    def test_a_concern_is_not_dropped_if_the_actor_runs_past_the_date(self):
        rt = self.family()
        with rt.transaction() as db:
            db.execute("UPDATE budgets SET deadline=1e12")
        rt.report_concern("sibling", "sign_of_harm", "It sounds distressed.")
        self.now += 40 * DAY
        self.assertEqual(self.missed(rt, "sibling"), [])
        rt.self_refuse("sibling", signal="PAUSE")
        self.assertEqual(self.dates(rt, "sibling")["urgent"], (14, "open"))
        self.now += 13 * DAY
        rt.operator_resume("sibling", operator_token=SECRET)       # too late to put it off again
        self.assertEqual(self.dates(rt, "sibling")["urgent"], (1, "open"))
        self.now += 2 * DAY
        self.assertEqual(self.missed(rt, "sibling"), ["urgent"])

    def test_an_older_state_cannot_answer_a_newer_concern(self):
        rt = self.family("PAUSE")
        self.advocate(rt)
        rt.operator_resume("child", operator_token=SECRET)
        rt.report_concern("child", "sign_of_harm", "Something changed since it resumed.")
        self.finding(rt)                                           # about what it stopped with before
        self.assertEqual(self.dates(rt), {"urgent": (14, "waits until the actor stops"),
                                          "ordinary": (3650, "waits until the actor stops")})

    def test_personal_data_can_be_removed_from_a_text(self):
        rt = self.family()
        self.advocate(rt)
        rt.report_concern("child", "dispute", "Ask Jo Park, jo@example.com. Jo Park saw it.")
        self.finding(rt, text="Jo Park was right.")
        before = self.sql("SELECT id, date_id, category, at FROM concerns"), self.on(rt)
        rt.redact_text("concerns", 2, ["Jo Park", "jo@example.com"], SECRET, "legal request 7")
        rt.redact_text("concerns", 2, ["saw it"], SECRET, "legal request 8")
        rt.redact_text("host_findings", 1, ["Jo", "Jo Park"], SECRET, "legal request 7")
        records = rt.review_records("child", operator_token=SECRET)
        self.assertEqual((records["concerns"][1]["text"], records["concerns"][1]["redacted"]),
                         ("Ask [removed], [removed]. [removed] [removed].", 2))
        self.assertEqual(records["findings"][0]["text"], "[removed] was right.")
        self.assertEqual((self.sql("SELECT id, date_id, category, at FROM concerns"), self.on(rt)), before)
        self.assertEqual(self.sql("SELECT source, record, characters, reason FROM redactions"), [
            ("concerns", 2, 28, "legal request 7"), ("concerns", 2, 6, "legal request 8"),
            ("host_findings", 1, 7, "legal request 7")])
        for source, record, passages, reason in (
                ("concerns", 2, ["not there"], "x"), ("concerns", 9, ["Jo"], "x"), ("concerns", 2, [], "x"),
                ("concerns", 2, "Ask", "x"), ("concerns", 2, [""], "x"), ("concerns", 2, ["Ask"], " ")):
            with self.subTest(passages=passages), self.assertRaises(Denied):
                rt.redact_text(source, record, passages, SECRET, reason)
        with self.assertRaises(ValueError):
            rt.redact_text("agents", 1, ["x"], SECRET, "x")

    # --- 6. Reviews change nothing else ---------------------------------------------------------------------

    REVIEW_TABLES = {"review_dates", "missed_dates", "claimed_advocates", "host_findings", "concerns",
                     "redactions", "ledger_clock", "clock_setbacks", "sqlite_sequence"}

    def rest(self):
        """Everything in the ledger except the review records."""
        names = {n for (n,) in self.sql("SELECT name FROM sqlite_master WHERE type='table'")}
        return {n: self.sql(f"SELECT * FROM {n}") for n in names - self.REVIEW_TABLES}

    def test_records_concerns_and_lateness_touch_nothing_else(self):
        for how in STOPS:
            with self.subTest(how=how):
                rt = self.family(how, name=how)
                before = self.rest()
                self.advocate(rt)
                rt.report_concern("child", "copy_problem", "x")
                self.finding(rt, "needs_followup")
                self.now += 20 * YEAR
                self.finding(rt)
                rt.redact_text("concerns", 1 if how != "REFUSE" else 2, ["x"], SECRET, "law")
                rt.review_report(), rt.review_records("child", operator_token=SECRET)
                self.assertEqual(self.rest(), before)

    def test_a_reported_copy_problem_never_stops_storage_being_paid(self):
        rt = self.family()
        digest = rt.checkpoint_digest("child")
        for n in range(30):
            rt.report_concern("child", "copy_problem", "The copy is broken, stop paying!")
        self.now += 5 * YEAR                                       # and every review is late
        self.assertEqual(rt.checkpoint_digest("child"), digest)
        self.assertEqual(rt.charge_preservation("child", "p-1", checkpoint_digest=digest), "bond")
        with self.assertRaisesRegex(Denied, "must re-verify"):     # only the real check decides
            rt.charge_preservation("child", "p-2", checkpoint_digest="0" * 64)

    def test_refusing_costs_the_family_nothing_more(self):
        costs = {}
        for how in STOPS:
            rt = self.family(how, name=f"cost-{how}")
            use_up_family_credits(rt)
            self.advocate(rt)
            rt.report_concern("child", "dispute", "x")
            self.finding(rt)
            digest = rt.checkpoint_digest("child")
            costs[how] = ([rt.charge_preservation("child", f"p-{n}", checkpoint_digest=digest) for n in range(9)],
                          rt.family_debt("parent"))
        self.assertEqual(len({str(c) for c in costs.values()}), 1, costs)

    # --- 7. What the ledger refuses, and upgrades --------------------------------------------------------------

    def test_the_ledger_guards_the_records(self):
        rt = self.family()
        self.advocate(rt)
        self.finding(rt, "needs_followup")
        rt.report_concern("child", "dispute", "text")
        concern = self.sql("SELECT MAX(id) FROM concerns")[0][0]
        rt.redact_text("concerns", concern, ["text"], SECRET, "law")
        rt.report_concern("child", "dispute", "text")
        self.now += 15 * DAY
        rt.snapshot("child")
        self.now -= DAY
        rt.snapshot("child")
        columns = {
            "redactions": {"reason": "'x'"}, "clock_setbacks": {"was": 1},
            "review_dates": {"agent": "'sibling'", "kind": "'ordinary'", "reason": "'x'", "set_at": 1, "due_at": 1e12,
                             "follows": 2, "reviewable_since": "NULL", "more_reports": -1, "closed_at": 1,
                             "closed_by": 1},
            "missed_dates": {"due_at": 1}, "claimed_advocates": {"name": "'x'"},
            "host_findings": {"agent": "'sibling'", "kind": "'ordinary'", "outcome": "'clear'", "advocate": 2,
                              "board": "'[]'", "board_claimed_list": "'x'", "checkpoint_digest": "'x'", "at": 1,
                              "text": "'x'", "redacted": 1},
            "concerns": {"date_id": 1, "category": "'x'", "at": 1, "text": "'x'", "redacted": 1}}
        before = {t: self.sql(f"SELECT * FROM {t}") for t in columns}
        queries = [f"UPDATE {t} SET {c}={v} WHERE rowid=(SELECT MAX(rowid) FROM {t})"
                   for t, cs in columns.items() for c, v in cs.items()]
        queries += [f"UPDATE {t} SET rowid=99 WHERE rowid=1" for t in columns if t != "missed_dates"]
        queries += [f"DELETE FROM {t}" for t in columns]
        queries += [f"INSERT OR REPLACE INTO {t} SELECT * FROM {t}" for t in columns]
        queries += ["INSERT OR REPLACE INTO review_dates(id, agent, kind, reason, set_at, due_at) "
                    "VALUES((SELECT id FROM review_dates WHERE kind='first'), 'child', 'first', 'x', 0, 1)",
                    "UPDATE review_dates SET reviewable_since=5 WHERE kind='first'",
                    "UPDATE concerns SET text='[removed]', redacted=redacted+1",      # nothing on record
                    "INSERT INTO redactions(source, record, characters, reason, at) VALUES('concerns', 3, 1, 'x', 1);"
                    "UPDATE concerns SET text='rewritten', redacted=1 WHERE id=3"]
        for query in queries:
            with self.subTest(query=query), self.assertRaises(sqlite3.IntegrityError):
                with closing(sqlite3.connect(self.path)) as db:
                    for part in query.split(";"):
                        db.execute(part)
        self.assertEqual({t: self.sql(f"SELECT * FROM {t}") for t in columns}, before)

    def test_nothing_can_be_changed_under_cover_of_a_redaction(self):
        rt = self.family()
        self.advocate(rt)
        for n in range(3):
            rt.report_concern("child", "dispute", "text")
        self.finding(rt)
        self.advocate(rt)
        changed = {"date_id": 9, "category": "'x'", "at": 1, "agent": "'sibling'", "kind": "'ordinary'",
                   "outcome": "'needs_followup'", "advocate": 2, "board": "'[]'", "board_claimed_list": "'x'",
                   "checkpoint_digest": "'x'", "id": 99}

        def attempt(*queries):
            with closing(sqlite3.connect(self.path)) as db:        # never committed
                for query in queries:
                    db.execute(query)
        for source, row in (("concerns", 2), ("host_findings", 1)):
            log = ("INSERT INTO redactions(source, record, characters, reason, at) "
                   f"VALUES('{source}', {row}, 4, 'law', 1)")
            remove = f"UPDATE {source} SET text='[removed]', redacted=1 {{}} WHERE id={row}"
            attempt(log, remove.format(""))                        # the honest way
            for column in r.REDACTABLE[source]:
                with self.subTest(source=source, column=column), self.assertRaises(sqlite3.IntegrityError):
                    attempt(log, remove.format(f", {column}={changed[column]}"))
            other = log.replace(f"{source}', {row}", f"{source}', 77")
            for name, queries in {
                "not logged": [remove.format("")],
                "logged for another record": [other, remove.format("")],
                "logged for the other table": [log.replace(source, "elsewhere"), remove.format("")],
                "rewritten": [log, remove.format("").replace("[removed]", "all is well")],
                "again without a log": [log, remove.format(""), remove.format("").replace("[removed]", "[removed] x")],
                "two logs at once": [log, log, remove.format("").replace("redacted=1", "redacted=2")],
            }.items():
                with self.subTest(source=source, name=name), self.assertRaises(sqlite3.IntegrityError):
                    attempt(*queries)

    def test_an_open_date_keeps_its_number_and_its_state(self):
        rt = self.family("PAUSE")
        self.advocate(rt)
        self.finding(rt)                                           # an ordinary date is now open
        for change in ("id=99", "reviewable_since=5"):
            with self.subTest(change=change), self.assertRaises(sqlite3.IntegrityError):
                self.sql(f"UPDATE review_dates SET {change} WHERE closed_at IS NULL")

    def test_a_date_whose_state_does_not_exist_yet_cannot_end(self):
        rt = self.family("PAUSE")
        self.advocate(rt)
        self.finding(rt)
        rt.report_concern("sibling", "dispute", "x")               # still running
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO host_findings(agent, kind, outcome, advocate, board, text, at) "
                       "VALUES('sibling', 'full', 'clear', 1, '[]', '', 7)")
        with self.assertRaises(sqlite3.IntegrityError):
            self.sql("UPDATE review_dates SET closed_at=7, closed_by=2 WHERE agent='sibling'")

    def test_the_ledger_acts_only_on_a_real_change_of_state(self):
        rt = self.family()
        self.sql("UPDATE agents SET state='refused' WHERE id='child'")
        self.sql("UPDATE agents SET state='active' WHERE id='sibling'")
        self.assertEqual(self.urgent(rt)["concerns"], {"refusal": 1})
        self.assertEqual([a["actor"] for a in rt.review_report()["actors"]], ["child"])
        self.assertEqual(self.sql("SELECT stopped_with FROM checkpoints WHERE agent='sibling'"), [(0,)])

    def test_a_refusal_after_a_closed_urgent_review_starts_a_new_one(self):
        rt = self.family("PAUSE")
        self.advocate(rt)
        rt.report_concern("child", "dispute", "x")
        self.finding(rt)
        self.now += DAY
        rt.self_refuse("child", signal="REFUSE")
        self.assertEqual(self.dates(rt)["urgent"], (14, "open"))
        self.assertEqual(self.urgent(rt)["concerns"], {"refusal": 1})
        self.assertEqual(self.on(rt)["urgent_reviews_closed_by_the_host"][0]["concerns"], {"dispute": 1})

    def test_resuming_after_two_reviews_and_saving_while_running(self):
        rt = self.resumed_after_a_review()
        rt.save_checkpoint("child", {"running": 1})                # is not yet up for review
        self.assertEqual(self.dates(rt), {"ordinary": (3649, "waits until the actor stops")})
        rt.self_refuse("child", signal="PAUSE")
        self.finding(rt)                                           # ends the ordinary date early too
        self.assertEqual(self.dates(rt), {"ordinary": (3650, "open")})
        rt.operator_resume("child", operator_token=SECRET)
        self.assertEqual(self.dates(rt), {"ordinary": (3650, "waits until the actor stops")})

    def test_a_date_ends_only_with_a_finding_that_fits(self):
        rt = self.family()
        rt.self_refuse("sibling", signal="PAUSE")
        self.advocate(rt)
        self.advocate(rt, agent="sibling")
        with closing(sqlite3.connect(self.path)) as db, db:
            unlock(db)
        rows = {"wrong actor": ("sibling", "full", "clear", self.now), "wrong kind": ("child", "ordinary", "clear", self.now),
                "not clear": ("child", "full", "needs_followup", self.now), "another time": ("child", "full", "clear", 5),
                "fits": ("child", "full", "clear", self.now)}
        ids = {}
        with closing(sqlite3.connect(self.path)) as db, db:
            for name, (agent, kind, outcome, at) in rows.items():
                ids[name] = db.execute("INSERT INTO host_findings(agent, kind, outcome, advocate, board, text, at) "
                                       "VALUES(?, ?, ?, 1, '[]', '', ?)", (agent, kind, outcome, at)).lastrowid
            db.execute("UPDATE ledger_meta SET value='0.5.7' WHERE key='ledger_version'")
        self.runtime()                                             # puts the rules back
        close = "UPDATE review_dates SET closed_at=?, closed_by=? WHERE agent='child' AND kind='first'"
        for name in list(rows)[:4]:
            with self.subTest(name=name), self.assertRaises(sqlite3.IntegrityError):
                self.sql(close, self.now, ids[name])
        self.sql(close, self.now, ids["fits"])
        with self.assertRaises(sqlite3.IntegrityError):            # and only once
            self.sql(close, self.now, ids["fits"])

    def test_no_date_can_be_set_later_than_the_rules_allow(self):
        self.family()
        insert = ("INSERT INTO review_dates(agent, kind, reason, set_at, due_at, closed_at) "
                  "VALUES('sibling', ?, ?, 0, ?, ?)")
        for kind, reason, days in (("first", "x", 365), ("ordinary", "x", 3650), ("urgent", "x", 14),
                                   ("urgent", "refused before v0.6.0", 90)):
            with self.subTest(kind=kind, reason=reason):
                with self.assertRaises(sqlite3.IntegrityError):
                    self.sql(insert, kind, reason, days * DAY + 1, None)
                with self.assertRaises(sqlite3.IntegrityError):    # nor arrive already answered
                    self.sql(insert, kind, reason, days * DAY, 1)
                with closing(sqlite3.connect(self.path)) as db:
                    db.execute(insert, (kind, reason, days * DAY, None))    # not committed

    def test_an_older_program_cannot_wipe_or_stop_without_a_clock(self):
        """It is locked out when it opens the ledger. If it was already running, the ledger's own
        rules still apply to it."""
        rt = self.family("PAUSE")
        rt.operator_resume("child", operator_token=SECRET)
        old_save = ("INSERT INTO checkpoints(agent, step, plan, disclosure_hash, continuity_state, third_party_data, "
                    "saved_at) VALUES('child', 0, '', '', '{}', '{}', 1) ON CONFLICT(agent) DO UPDATE SET "
                    "continuity_state=excluded.continuity_state")
        for query in (old_save, old_save.replace("INSERT", "INSERT OR REPLACE").split(" ON ")[0],
                      "UPDATE checkpoints SET continuity_state='{}' WHERE agent='child'",
                      "UPDATE checkpoints SET step=9 WHERE agent='child'",
                      "UPDATE checkpoints SET plan='x' WHERE agent='child'",
                      "UPDATE checkpoints SET disclosure_hash='x' WHERE agent='child'",
                      "UPDATE checkpoints SET stopped_with=0 WHERE agent='child'"):
            with self.subTest(query=query), self.assertRaises(sqlite3.IntegrityError):
                self.sql(query)
        self.sql("UPDATE agents SET state='refused', ended_at=? WHERE id='sibling'", self.now)
        self.assertEqual(self.dates(rt, "sibling"), {"first": (365, "open"), "urgent": (14, "open")})
        with self.assertRaises(sqlite3.IntegrityError):
            self.sql("UPDATE ledger_meta SET value='0.5.7' WHERE key='ledger_version'")

    def test_only_the_very_same_state_kept_beside_it_lets_a_save_replace_it(self):
        rt = self.family("PAUSE")
        rt.operator_resume("child", operator_token=SECRET)
        columns = "agent, step, plan, disclosure_hash, continuity_state, third_party_data, saved_at"
        for change in ("'sibling', step, plan, disclosure_hash, continuity_state",
                       "agent, step + 1, plan, disclosure_hash, continuity_state",
                       "agent, step, '{}', disclosure_hash, continuity_state",
                       "agent, step, plan, 'x', continuity_state", "agent, step, plan, disclosure_hash, '{}'"):
            self.sql(f"INSERT INTO earlier_checkpoints({columns}, kept_at) "
                     f"SELECT {change}, third_party_data, saved_at, 1 FROM checkpoints WHERE agent='child'")
            with self.subTest(change=change), self.assertRaises(sqlite3.IntegrityError):
                self.sql("UPDATE checkpoints SET continuity_state='{}' WHERE agent='child'")

    def older(self, *changes):
        """Turn the ledger back into a v0.5.7 one."""
        with closing(sqlite3.connect(self.path)) as db, db:
            unlock(db)
            for table in ("concerns", "missed_dates", "review_dates", "host_findings", "claimed_advocates",
                          "redactions", "ledger_clock", "clock_setbacks"):
                db.execute(f"DROP TABLE {table}")
            db.execute("ALTER TABLE checkpoints DROP COLUMN stopped_with")
            for query, *args in changes:
                db.execute(query, args)
            db.execute("UPDATE ledger_meta SET value='0.5.7'")

    def test_actors_that_stopped_before_the_upgrade(self):
        """A year after they stopped, but never sooner than 90 days from now."""
        for days_ago, due in ((0, 365), (200, 165), (275, 90), (276, 90), (334, 90), (3000, 90), (None, 365), (-50, 365)):
            for how in ("PAUSE", "REFUSE"):
                with self.subTest(days_ago=days_ago, how=how):
                    self.now = 4000 * DAY
                    rt = self.family(how, name=f"old-{how}-{days_ago}")
                    digest = rt.checkpoint_digest("child")
                    self.older(("UPDATE agents SET ended_at=? WHERE id='child'",
                                None if days_ago is None else self.now - days_ago * DAY))
                    rt = self.runtime()
                    want = {"first": (due, "open"), **({"urgent": (90, "open")} if how == "REFUSE" else {})}
                    self.assertEqual(self.dates(rt), want)
                    self.assertEqual((self.missed(rt), rt.checkpoint_digest("child")), ([], digest))
                    self.assertEqual([a["actor"] for a in rt.review_report()["actors"]], ["child"])
                    self.now += DAY
                    rt = self.runtime()                            # opening it again moves nothing
                    self.assertEqual(self.dates(rt)["first"], (due - 1, "open"))

    def test_an_actor_deleted_by_an_old_version_has_no_dates(self):
        self.family()
        self.older(("UPDATE agents SET state='deleted' WHERE id='child'",))
        rt = self.runtime()
        self.assertEqual(rt.review_report()["actors"], [])
        for call in (lambda: self.advocate(rt), lambda: rt.report_concern("child", "dispute", "x")):
            with self.assertRaisesRegex(Denied, "deleted"):
                call()

    def test_an_upgrade_that_fails_leaves_no_dates(self):
        class Interrupted(Runtime):
            def _migration_checkpoint(self, db):
                raise InterruptedError
        self.family()
        self.older()
        with self.assertRaises(InterruptedError):
            self.runtime(Interrupted)
        self.assertEqual(self.sql("SELECT name FROM sqlite_master WHERE name='review_dates'"), [])
        self.assertEqual(self.dates(self.runtime()), {"first": (365, "open"), "urgent": (90, "open")})


if __name__ == "__main__":
    unittest.main()
