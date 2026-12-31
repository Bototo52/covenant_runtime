"""v0.5.3: lack of money never leads to deletion (updated for v0.5.4).

1. Upgrade: open notices become funding reviews with their own reserve and date.
2. Safety deletion: explained by the reviewer, never about money. No deletion refunds the lineage.
3. Funding review: an empty pool leads to arrears, never to deletion.
"""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from demo import admit_example
from runtime import LEDGER_VERSION, Denied, Runtime
from testing_tools import UNLOCK_VERSION, use_up_family_credits

SECRET = "operator-secret"
REVIEWER = "independent-reviewer-secret"
DAY = 24 * 3600
WEEK = 7 * DAY
WHY = "the saved copy itself spreads to other machines"

# What v0.5.2 looked like, for ledgers this test turns back into v0.5.2 ones.
MAKE_V052 = UNLOCK_VERSION + """
    DROP TRIGGER shared_payment_is_family_debt;
    DROP TRIGGER no_new_deletion_notices;
    DROP TRIGGER deletion_grounds_are_limited;
    DROP TRIGGER safety_deletion_is_explained;
    DROP TABLE funding_reviews;
    DROP TABLE family_debts;
    ALTER TABLE agents DROP COLUMN promised_window_s;
    ALTER TABLE deletion_log DROP COLUMN why_sealed_insufficient;
    CREATE TABLE old_ledger(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kind TEXT NOT NULL CHECK(kind IN ('levy', 'funding', 'floor_charge', 'arrears_settled',
                                          'review_reserve', 'reserve_charge', 'reserve_released')),
        root TEXT, agent TEXT, receipt TEXT, amount INTEGER NOT NULL, at REAL NOT NULL);
    INSERT INTO old_ledger SELECT * FROM commons_ledger;
    DROP TABLE commons_ledger;
    ALTER TABLE old_ledger RENAME TO commons_ledger;
    UPDATE ledger_meta SET value='0.5.2' WHERE key='ledger_version';
"""


class FundingReviewV053(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "run.sqlite"
        self.now = 1_000.0

    def runtime(self, cls=Runtime, **kw):
        kw.setdefault("reviewer_secret", REVIEWER)
        return cls(self.path, operator_secret=SECRET, clock=lambda: self.now, **kw)

    def sql(self, query, *args):
        with closing(sqlite3.connect(self.path)) as db, db:
            return db.execute(query, args).fetchall()

    def pay(self, rt, actor, receipt):
        return rt.charge_preservation(actor, receipt, checkpoint_digest=rt.checkpoint_digest(actor))

    def broke(self, rt, *names, signal="REFUSE"):
        """Stopped children with a checkpoint and a spent bond, in a family with no credits."""
        for name in names:
            rt.spawn("parent", name)
            rt.save_checkpoint(name, {"cursor": 0}, {"email": "a@example.com"})
            rt.self_refuse(name, signal=signal)
            for i in range(3):
                self.assertEqual(self.pay(rt, name, f"bond-{i}"), "bond")
        use_up_family_credits(rt)

    def start(self, rt, actor="child"):
        return rt.start_funding_review(actor, operator_token=SECRET, reason="bond spent")

    def renew(self, rt, actor="child"):
        return rt.renew_funding_review(actor, operator_token=SECRET, reason="no funder yet")

    def delete(self, rt, actor="child", grounds="safety_finding", reason="copies itself", why=WHY):
        rt.delete_agent(actor, operator_token=SECRET, reason=reason, grounds=grounds,
                        reviewer_token=REVIEWER, why_sealed_insufficient=why)

    def assert_not_deletable_for_money(self, rt, actor="child"):
        state = rt.snapshot(actor)["state"]
        for grounds in ("floor_review", "funding_review", "arrears", "", None, ["floor_review"]):
            with self.subTest(grounds=grounds), self.assertRaises(Denied):
                self.delete(rt, actor, grounds)
        self.assertEqual(rt.snapshot(actor)["state"], state)
        self.assertEqual(len(self.sql("SELECT * FROM checkpoints WHERE agent=?", actor)), 1)

    # --- 1. Upgrade -----------------------------------------------------------------

    def v052_ledger(self, notices=("a",), spent=2):
        """A v0.5.2 ledger: a and b have spent bonds, and `notices` have an open notice."""
        rt = self.runtime()
        admit_example(rt)                                      # levy 3
        rt.fund_commons(4 + 7 * (len(notices) - 1), operator_token=SECRET)
        self.broke(rt, "a", "b")
        digests = {n: rt.checkpoint_digest(n) for n in notices}
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript(MAKE_V052)
            for n in notices:
                db.execute("UPDATE commons_pool SET balance=balance-7")
                db.execute("INSERT INTO commons_ledger(kind, root, agent, amount, at) "
                           "VALUES('review_reserve', 'parent', ?, 7, ?)", (n, self.now))
                db.execute("INSERT INTO deletion_notices(agent, reason, issued_at, "
                           "earliest_deletion, checkpoint_digest, reserved_units) "
                           "VALUES(?, 'floor review', ?, ?, ?, ?)",
                           (n, self.now, self.now + WEEK, digests[n], 7 - spent))
            db.commit()

    def test_upgrade_moves_reserve_and_date_into_a_review(self):
        self.v052_ledger()
        started = self.now
        self.now += 2 * DAY
        before = self.sql("SELECT id, agent, reason, issued_at, earliest_deletion, "
                          "checkpoint_digest FROM deletion_notices")
        ledger = self.sql("SELECT * FROM commons_ledger")
        rt = self.runtime(review_notice_s=DAY)                 # a new policy changes nothing promised
        review = rt.funding_review("a")
        self.assertEqual((review["started_at"], review["decide_by"], review["reserved_units"]),
                         (started, started + WEEK, 5))
        self.assertEqual(rt.commons_status(), {"balance": 0, "unsettled_arrears": 0})
        self.assertEqual(self.sql("SELECT * FROM commons_ledger"), ledger)
        self.assertEqual(self.sql("SELECT id, agent, reason, issued_at, earliest_deletion, "
                                  "checkpoint_digest FROM deletion_notices"), before)
        self.assertEqual(self.sql("SELECT closed_at, outcome, reserved_units FROM deletion_notices"),
                         [(self.now, "converted_to_funding_review:1", 0)])
        self.assertEqual(self.sql("SELECT from_notice FROM funding_reviews"), [(1,)])

    def test_a_v051_notice_gets_its_date_and_becomes_a_review(self):
        self.v052_ledger()
        with closing(sqlite3.connect(self.path)) as db:        # v0.5.1 stored no date
            db.executescript("ALTER TABLE deletion_notices DROP COLUMN earliest_deletion;"
                             "UPDATE ledger_meta SET value='0.5.1';")
        review = self.runtime().funding_review("a")
        self.assertEqual((review["decide_by"], review["reserved_units"]), (self.now + WEEK, 5))

    def test_another_agent_cannot_draw_the_converted_reserve(self):
        self.v052_ledger()
        rt = self.runtime()
        self.assertEqual(self.pay(rt, "b", "b-1"), "arrears")
        self.assertEqual([self.pay(rt, "a", f"a-{i}") for i in range(6)],
                         ["review_reserve"] * 5 + ["arrears"])

    def test_upgrade_converts_every_open_notice_and_leaves_closed_ones(self):
        self.v052_ledger(notices=("a", "b"))
        self.sql("INSERT INTO deletion_notices(agent, reason, issued_at, earliest_deletion, "
                 "checkpoint_digest, reserved_units, closed_at, outcome) "
                 "VALUES('a', 'old', 1, 2, 'x', 0, 3, 'withdrawn')")
        rt = self.runtime()
        for name in ("a", "b"):
            self.assertEqual(rt.funding_review(name)["reserved_units"], 5)
        self.assertEqual(self.sql("SELECT closed_at, outcome FROM deletion_notices WHERE reason='old'"),
                         [(3, "withdrawn")])

    def test_interrupted_upgrade_changes_nothing_and_a_second_open_adds_nothing(self):
        self.v052_ledger()

        class Interrupted(Runtime):
            def _migration_checkpoint(self, db):
                raise InterruptedError

        def dump():
            with closing(sqlite3.connect(self.path)) as db:
                return list(db.iterdump())
        original = dump()
        with self.assertRaises(InterruptedError):
            self.runtime(Interrupted)
        self.assertEqual(dump(), original)
        self.runtime()
        upgraded = dump()
        self.runtime()
        self.assertEqual(dump(), upgraded)
        self.assertEqual(self.sql("SELECT value FROM ledger_meta"), [(LEDGER_VERSION,)])

    def test_overdue_notice_does_not_become_deletable(self):
        self.v052_ledger()
        self.now += WEEK + DAY                                 # deletable under v0.5.2
        rt = self.runtime()
        self.assertTrue(rt.funding_review("a")["overdue"])
        self.assert_not_deletable_for_money(rt, "a")

    def test_legal_and_safety_deletion_still_work_after_the_upgrade(self):
        self.v052_ledger()
        self.now += DAY                                        # before the notice's date
        rt = self.runtime()
        self.delete(rt, "a", "legal_compulsion", reason="court order 7", why=None)
        with self.assertRaises(Denied):
            self.delete(rt, "b", why=None)
        self.delete(rt, "b")
        self.assertEqual(self.sql("SELECT agent, grounds, why_sealed_insufficient FROM deletion_log "
                                  "ORDER BY agent"),
                         [("a", "legal_compulsion", None), ("b", "safety_finding", WHY)])
        self.assertEqual(self.sql("SELECT outcome FROM funding_reviews"),
                         [("deleted:legal_compulsion",)])

    def test_past_deletions_stay_in_the_log(self):
        self.v052_ledger(notices=("a",))
        self.sql("INSERT INTO deletion_log(agent, reason, deleted_at, grounds, reviewer_confirmed, "
                 "bond_remaining) VALUES('b', 'old', 5, 'floor_review', 1, 0)")
        self.runtime()
        self.assertEqual(self.sql("SELECT * FROM deletion_log"),
                         [("b", "old", 5, "floor_review", 1, 0, None)])

    def test_the_ledger_itself_blocks_an_older_program(self):
        rt = self.runtime()
        admit_example(rt)
        self.broke(rt, "child")
        for query in (
            "INSERT INTO ledger_meta VALUES('ledger_version', '0.5.2') "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            "INSERT INTO deletion_notices(agent, reason, issued_at, earliest_deletion, "
            "checkpoint_digest, reserved_units) VALUES('child', 'x', 1, 2, 'd', 0)",
            "INSERT OR REPLACE INTO deletion_log(agent, reason, deleted_at, grounds, "
            "reviewer_confirmed) VALUES('child', 'x', 1, 'floor_review', 1)",
            "INSERT OR REPLACE INTO deletion_log(agent, reason, deleted_at, grounds, "
            "reviewer_confirmed) VALUES('child', 'x', 1, 'safety_finding', 1)",
        ):
            with self.subTest(query=query), self.assertRaises(sqlite3.IntegrityError):
                self.sql(query)
        self.assertEqual(self.sql("SELECT value FROM ledger_meta"), [(LEDGER_VERSION,)])

    def test_a_newer_ledger_is_refused(self):
        self.runtime()
        self.sql("UPDATE ledger_meta SET value='0.5.10'")
        with self.assertRaises(Denied):
            self.runtime()
        self.assertEqual(self.sql("SELECT value FROM ledger_meta"), [("0.5.10",)])

    # --- 2. Safety deletion -----------------------------------------------------------

    def stopped_with_full_bond(self, rt):
        admit_example(rt)
        rt.spawn("parent", "child")
        rt.save_checkpoint("child", {"cursor": 0})
        rt.self_refuse("child", signal="REFUSE")
        self.now += 3600

    def test_safety_deletion_needs_the_reviewers_explanation(self):
        rt = self.runtime()
        self.stopped_with_full_bond(rt)
        for why in (None, "", "   ", "...", "\u200b", 7, ["text"]):
            with self.subTest(why=why), self.assertRaises(Denied):
                self.delete(rt, why=why)
        with self.assertRaises(Denied):                        # the explanation replaces no other rule
            rt.delete_agent("child", operator_token=SECRET, reason="x", grounds="safety_finding",
                            why_sealed_insufficient=WHY)
        self.assertEqual(rt.snapshot("child")["state"], "refused")
        self.delete(rt, why=f"  {WHY} ")
        self.assertEqual(self.sql("SELECT reason, grounds, reviewer_confirmed, bond_remaining, "
                                  "why_sealed_insufficient FROM deletion_log"),
                         [("copies itself", "safety_finding", 1, 3, WHY)])

    def test_money_is_never_a_safety_reason(self):
        rt = self.runtime()
        self.stopped_with_full_bond(rt)
        for text in ("Storage costs too much", "storage_cost", "It is in ARREARS", "unpaid debt",
                     "the shared pool is empty", "the commons ran out", "we cannot afford it",
                     "no funding was found", "bond spent", "too expensive to keep", "nobody pays"):
            for field in ("reason", "why"):
                with self.subTest(text=text, field=field), self.assertRaises(Denied):
                    self.delete(rt, **{field: text})
        self.assertEqual(rt.snapshot("child")["state"], "refused")

    def test_no_deletion_gives_the_lineage_anything(self):
        for grounds in ("safety_finding", "legal_compulsion"):
            with self.subTest(grounds=grounds):
                self.path = self.path.with_name(f"refund-{grounds}.sqlite")
                rt = self.runtime()
                self.stopped_with_full_bond(rt)
                available = rt.snapshot("parent")["available"]
                self.delete(rt, grounds=grounds)
                self.assertEqual(rt.snapshot("parent")["available"], available)
                self.assertEqual(rt.snapshot("child")["held"], 0)
                self.assertEqual(rt.commons_status()["balance"], 3 + 3)
                self.assertEqual(self.sql("SELECT amount, destination FROM bond_settlements"),
                                 [(3, "commons")])
                self.assertEqual(
                    self.sql("SELECT kind, amount FROM commons_ledger ORDER BY id DESC LIMIT 1"),
                    [("bond_to_commons", 3)])

    def test_bond_from_a_safety_deletion_settles_arrears(self):
        rt = self.runtime(commons_levy_per_agent=0)
        admit_example(rt)
        rt.spawn("parent", "child")
        rt.self_refuse("child")
        self.broke(rt, "poor")
        self.assertEqual(self.pay(rt, "poor", "p"), "arrears")
        self.now += 3600
        self.delete(rt)
        self.assertEqual(rt.commons_status(), {"balance": 2, "unsettled_arrears": 0})

    def test_the_other_deletion_rules_hold_for_both_grounds(self):
        for grounds in ("safety_finding", "legal_compulsion"):
            with self.subTest(grounds=grounds):
                self.path = self.path.with_name(f"{grounds}.sqlite")
                self.now = 1_000.0
                rt = self.runtime()
                admit_example(rt, hours=10_000)
                rt.spawn("parent", "child")
                rt.save_checkpoint("child", {"cursor": 0})
                self.now += WEEK
                with self.assertRaisesRegex(Denied, "active"):
                    self.delete(rt, grounds=grounds)
                with self.assertRaisesRegex(Denied, "unavailable in state 'active'"):
                    self.pay(rt, "child", "p")
                rt.self_refuse("child", signal="REFUSE")
                self.now += 3599
                with self.assertRaisesRegex(Denied, "window"):
                    self.delete(rt, grounds=grounds)
                self.now += 1
                for reason in ("", " ", None):
                    with self.assertRaisesRegex(Denied, "reason is required"):
                        self.delete(rt, grounds=grounds, reason=reason)
                self.delete(rt, grounds=grounds)
                with self.assertRaisesRegex(Denied, "already deleted"):
                    self.delete(rt, grounds=grounds)

    # --- 3. Funding review --------------------------------------------------------------

    def test_empty_pool_starts_and_renews_reviews_without_ever_allowing_deletion(self):
        rt = self.runtime(commons_levy_per_agent=0)
        admit_example(rt)
        self.broke(rt, "child")
        self.assertEqual(self.start(rt), {"agent": "child", "started_at": 1000.0,
                                          "decide_by": 1000.0 + WEEK, "reserved_units": 0,
                                          "shortfall": 7})
        for week in range(4):
            for day in range(7):
                self.now += DAY
                self.assertEqual(self.pay(rt, "child", f"{week}-{day}"), "arrears")
            self.assert_not_deletable_for_money(rt)
            self.assertEqual(self.renew(rt)["decide_by"], self.now + WEEK)
        self.assertEqual(rt.commons_status(), {"balance": 0, "unsettled_arrears": 28})
        self.now += 10 * WEEK                                  # long overdue
        self.assertTrue(rt.funding_review("child")["overdue"])
        self.assert_not_deletable_for_money(rt)

    def test_pool_that_runs_short_mid_review(self):
        rt = self.runtime()
        admit_example(rt)                                      # levy 3, review wants 7
        self.broke(rt, "child")
        review = self.start(rt)
        self.assertEqual((review["reserved_units"], review["shortfall"]), (3, 4))
        self.assertEqual([self.pay(rt, "child", f"d-{i}") for i in range(5)],
                         ["review_reserve"] * 3 + ["arrears"] * 2)
        self.assert_not_deletable_for_money(rt)

    def test_renewal_waits_for_the_date_and_carries_the_reserve_over(self):
        rt = self.runtime()
        admit_example(rt)
        rt.fund_commons(10, operator_token=SECRET)             # pool 13
        self.broke(rt, "child")
        first = self.start(rt)
        self.pay(rt, "child", "d-1")
        self.now = first["decide_by"] - 1
        with self.assertRaises(Denied):
            self.renew(rt)
        self.now += 1
        self.assertFalse(rt.funding_review("child")["overdue"])
        released = self.sql("SELECT COUNT(*) FROM commons_ledger WHERE kind='reserve_released'")
        second = self.renew(rt)
        self.assertEqual((second["reserved_units"], second["shortfall"]), (7, 0))
        self.assertEqual(rt.commons_status()["balance"], 5)    # only the 1 missing credit was drawn
        self.assertEqual(self.sql("SELECT COUNT(*) FROM commons_ledger "
                                  "WHERE kind='reserve_released'"), released)
        self.assertEqual(self.sql("SELECT outcome, renews, reserved_units FROM funding_reviews"),
                         [("still_preserved", None, 0), (None, 1, 7)])

    def test_carried_reserve_stays_with_the_agent_while_others_are_unpaid(self):
        rt = self.runtime()
        admit_example(rt)
        rt.fund_commons(4, operator_token=SECRET)              # pool 7
        self.broke(rt, "child", "other")
        first = self.start(rt)
        self.assertEqual(self.pay(rt, "other", "o"), "arrears")
        self.now = first["decide_by"]
        self.assertEqual(self.renew(rt)["reserved_units"], 7)
        self.assertEqual(rt.commons_status()["unsettled_arrears"], 1)

    def test_credits_left_when_a_review_ends_pay_others_arrears(self):
        rt = self.runtime()
        admit_example(rt)
        self.broke(rt, "child", "other")
        self.start(rt)                                         # sets aside all 3
        self.assertEqual(self.pay(rt, "other", "o"), "arrears")
        rt.fund_preservation("child", 7, operator_token=SECRET, source="donor")
        self.assertEqual(rt.commons_status(), {"balance": 2, "unsettled_arrears": 0})

    def test_smaller_policy_does_not_shrink_a_carried_reserve(self):
        rt = self.runtime()
        admit_example(rt)
        rt.fund_commons(4, operator_token=SECRET)
        self.broke(rt, "child")
        self.now = self.start(rt)["decide_by"]
        shorter = self.runtime(review_notice_s=DAY)
        renewed = self.renew(shorter)
        self.assertEqual((renewed["reserved_units"], renewed["shortfall"]), (7, 0))

    def test_funding_found(self):
        rt = self.runtime()
        admit_example(rt)
        self.broke(rt, "child", signal="EXIT")
        self.start(rt)
        for credits in (6, 0, -1, True, 7.0, "7", 2**62):
            with self.subTest(credits=credits), self.assertRaises(ValueError):
                rt.fund_preservation("child", credits, operator_token=SECRET, source="donor")
        for source in ("", " ", None):
            with self.subTest(source=source), self.assertRaises(Denied):
                rt.fund_preservation("child", 7, operator_token=SECRET, source=source)
        out = rt.fund_preservation("child", 7, operator_token=SECRET, source="donor")
        self.assertEqual(out, {"agent": "child", "held": 7, "released_units": 3})
        self.assertIsNone(rt.funding_review("child"))
        self.assertEqual(rt.commons_status()["balance"], 3)
        self.assertEqual(self.pay(rt, "child", "later"), "bond")
        self.assertEqual(rt.snapshot("child")["state"], "exited")
        self.assertEqual(self.sql("SELECT agent, receipt, amount FROM commons_ledger "
                                  "WHERE kind='agent_funding'"), [("child", "donor", 7)])

    def test_resuming_never_overrides_a_refusal_or_exit(self):
        rt = self.runtime()
        admit_example(rt, hours=10_000)
        self.broke(rt, "child", signal="PAUSE")
        self.start(rt)
        for signal, state in (("REFUSE", "refused"), ("EXIT", "exited")):
            rt.self_refuse("child", signal=signal)             # said while the review is open
            rt = self.runtime()                                # and kept through a restart
            before = rt.funding_review("child")
            for resume in (rt.operator_resume, rt.restore_from_checkpoint):
                with self.subTest(state=state, resume=resume.__name__), self.assertRaises(Denied):
                    resume("child", operator_token=SECRET)
            self.assertEqual(rt.snapshot("child")["state"], state)
            self.assertEqual(rt.funding_review("child"), before)
        self.now += WEEK
        self.renew(rt)
        rt.fund_preservation("child", 7, operator_token=SECRET, source="donor")
        self.assertEqual(rt.snapshot("child")["state"], "exited")

    def test_a_paused_agent_can_resume_and_its_review_ends(self):
        for resume in ("operator_resume", "restore_from_checkpoint"):
            with self.subTest(resume=resume):
                self.path = self.path.with_name(f"{resume}.sqlite")
                rt = self.runtime()
                admit_example(rt)
                self.broke(rt, "child", signal="PAUSE")
                self.start(rt)
                getattr(rt, resume)("child", operator_token=SECRET)
                self.assertEqual(rt.snapshot("child")["state"], "active")
                self.assertIsNone(rt.funding_review("child"))
                self.assertEqual(rt.commons_status()["balance"], 3)
                with self.assertRaises(Denied):
                    self.renew(rt)
                with self.assertRaises(Denied):                # not for a running agent
                    self.start(rt)

    def test_who_and_when(self):
        rt = self.runtime()
        admit_example(rt, hours=10_000)
        rt.spawn("parent", "bare")
        rt.self_refuse("bare")
        self.broke(rt, "child")
        self.assertIsNone(rt.funding_review("child"))
        with self.assertRaises(Denied):
            rt.start_funding_review("child", operator_token="wrong", reason="x")
        for reason in ("", " ", None):
            with self.assertRaises(Denied):
                rt.start_funding_review("child", operator_token=SECRET, reason=reason)
        self.start(rt)
        with self.assertRaises(Denied):
            self.start(rt)                                     # one at a time
        with self.assertRaises(Denied):
            rt.save_checkpoint("child", {"cursor": 9})
        rt.erase_third_party_data("child", ["email"], operator_token=SECRET)
        self.now += WEEK
        with self.assertRaises(Denied):
            rt.renew_funding_review("child", operator_token="wrong", reason="x")
        for reason in ("", " ", None):
            with self.assertRaises(Denied):
                rt.renew_funding_review("child", operator_token=SECRET, reason=reason)
        with self.assertRaises(Denied):
            rt.fund_preservation("child", 7, operator_token="wrong", source="donor")
        self.renew(rt)
        self.assertEqual(self.sql("SELECT checkpoint_digest FROM funding_reviews WHERE closed_at IS NULL"),
                         [(rt.checkpoint_digest("child"),)])
        self.sql("UPDATE agents SET held=0 WHERE id='bare'")
        with self.assertRaises(Denied):                        # nothing saved to protect
            self.start(rt, "bare")

    def test_old_calls_explain_themselves(self):
        rt = self.runtime()
        with self.assertRaisesRegex(Denied, "start_funding_review"):
            rt.issue_deletion_notice("child", operator_token=SECRET, reason="x")
        with self.assertRaisesRegex(Denied, "no deletion notices"):
            rt.withdraw_deletion_notice("child", operator_token=SECRET)


if __name__ == "__main__":
    unittest.main()
