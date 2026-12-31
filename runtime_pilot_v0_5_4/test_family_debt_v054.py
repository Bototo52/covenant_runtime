"""v0.5.4: a family pays first, and owes what others pay for its stopped agents.

1. Who pays, and what becomes debt.
2. What lowers a debt (only repayment) and what does not.
3. Who may not start new agents while a debt remains.
4. A debt never weakens the stopped agent.
5. The waiting period each agent was promised.
6. Upgrading from v0.5.3.
"""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from demo import DEFAULT_DISCLOSURE, admit_example
from runtime import HALT_HOOK, LEDGER_VERSION, Denied, Runtime
from testing_tools import UNLOCK_VERSION, use_up_family_credits

SECRET = "operator-secret"
REVIEWER = "independent-reviewer-secret"
DAY = 24 * 3600
WEEK = 7 * DAY

MAKE_V053 = UNLOCK_VERSION + """
    DROP TRIGGER shared_payment_is_family_debt;
    DROP TABLE family_debts;
    ALTER TABLE agents DROP COLUMN promised_window_s;
    UPDATE ledger_meta SET value='0.5.3' WHERE key='ledger_version';
"""


def party(name):
    return dict(DEFAULT_DISCLOSURE, principal_id=name)


class FamilyDebtV054(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "run.sqlite"
        self.now = 1_000.0

    def runtime(self, cls=Runtime, **kw):
        kw.setdefault("reviewer_secret", REVIEWER)
        kw.setdefault("commons_levy_per_agent", 0)
        return cls(self.path, operator_secret=SECRET, clock=lambda: self.now, **kw)

    def sql(self, query, *args):
        with closing(sqlite3.connect(self.path)) as db, db:
            return db.execute(query, args).fetchall()

    def admit(self, rt, root="parent", who="Acme", credits=7):
        rt.admit(root, {"target_metric": "ticks", "halt_hook": HALT_HOOK}, credits=credits,
                 hours=10_000, bond=3, purpose_disclosure=party(who),
                 steps=[dict(step_index=i, channel="counter.tick", setpoint=1,
                             expected_telemetry={"ready": 1}, epsilon=0.1) for i in range(3)])

    def stopped(self, rt, name="child", parent="parent", signal="REFUSE", **kw):
        rt.spawn(parent, name, **kw)
        rt.save_checkpoint(name, {"cursor": 0})
        rt.self_refuse(name, signal=signal)

    def pay(self, rt, name="child", n=1):
        digest = rt.checkpoint_digest(name)
        start = self.sql("SELECT COUNT(*) FROM preservation_receipts WHERE agent=?", name)[0][0]
        out = [rt.charge_preservation(name, f"{name}-{start + i}", checkpoint_digest=digest)
               for i in range(n)]
        return out if n > 1 else out[0]

    def indebted(self, rt, owed=1, **kw):
        """A family whose stopped child has used its bond, the family's credits and `owed` more."""
        self.admit(rt, **kw)
        self.stopped(rt)
        self.pay(rt, n=3)
        use_up_family_credits(rt)
        for _ in range(owed):
            self.assertEqual(self.pay(rt), "arrears")
        self.assertEqual(rt.family_debt("parent"), owed)

    def repay(self, rt, amount, root="parent"):
        return rt.repay_debt(root, amount, operator_token=SECRET, source="Acme")

    def delete(self, rt, name, grounds="legal_compulsion"):
        rt.delete_agent(name, operator_token=SECRET, reason="order 7", grounds=grounds,
                        reviewer_token=REVIEWER, why_sealed_insufficient="the copy spreads")

    # --- 1. Who pays, and what becomes debt -------------------------------------------

    def test_the_family_pays_before_the_commons(self):
        rt = self.runtime()
        self.admit(rt)                                         # 7 credits, 4 left after the bond
        rt.fund_commons(2, operator_token=SECRET)
        self.stopped(rt)
        self.assertEqual(self.pay(rt, n=10), ["bond"] * 3 + ["family"] * 4 + ["commons"] * 2 + ["arrears"])
        self.assertEqual(rt.snapshot("parent")["available"], 0)
        self.assertEqual(rt.family_debt("parent"), 3)
        self.assertEqual(self.sql("SELECT root, agent, receipt, party, covered_by FROM family_debts"),
                         [("parent", "child", "child-7", "acme", "commons"),
                          ("parent", "child", "child-8", "acme", "commons"),
                          ("parent", "child", "child-9", "acme", "arrears")])
        digest = rt.checkpoint_digest("child")
        self.assertEqual(rt.charge_preservation("child", "child-9", checkpoint_digest=digest), "duplicate")
        self.assertEqual(rt.family_debt("parent"), 3)

    def test_no_review_while_the_family_has_credits(self):
        rt = self.runtime()
        self.admit(rt)
        rt.fund_commons(7, operator_token=SECRET)
        self.stopped(rt)
        self.pay(rt, n=6)                                      # one family credit left
        with self.assertRaisesRegex(Denied, "pay first"):
            rt.start_funding_review("child", operator_token=SECRET, reason="x")
        self.assertEqual(rt.commons_status()["balance"], 7)
        self.assertEqual(self.pay(rt), "family")
        rt.start_funding_review("child", operator_token=SECRET, reason="x")

    def test_review_money_is_debt_only_when_spent(self):
        rt = self.runtime()
        self.admit(rt)
        rt.fund_commons(7, operator_token=SECRET)
        self.stopped(rt)
        self.pay(rt, n=7)
        rt.start_funding_review("child", operator_token=SECRET, reason="x")
        self.assertEqual(rt.family_debt("parent"), 0)
        self.assertEqual(self.pay(rt, n=2), ["review_reserve"] * 2)
        self.assertEqual(rt.family_debt("parent"), 2)
        rt.fund_preservation("child", 7, operator_token=SECRET, source="donor")  # 5 go back
        self.assertEqual((rt.family_debt("parent"), rt.commons_status()["balance"]), (2, 5))

    # --- 2. What lowers a debt ---------------------------------------------------------

    def test_an_unpaid_period_settled_later_is_still_one_credit(self):
        rt = self.runtime()
        self.indebted(rt, 3)
        self.assertEqual(rt.fund_commons(10, operator_token=SECRET), 3)
        self.assertEqual(rt.family_debt("parent"), 3)
        out = self.repay(rt, 3)
        self.assertEqual(out, {"root": "parent", "owed": 0, "arrears_settled": 0})
        self.assertEqual(rt.commons_status(), {"balance": 10, "unsettled_arrears": 0})

    def test_deletions_and_released_reserves_never_lower_a_debt(self):
        for grounds in ("legal_compulsion", "safety_finding"):
            with self.subTest(grounds=grounds):
                self.path = self.path.with_name(f"{grounds}.sqlite")
                rt = self.runtime()
                self.admit(rt, credits=10)
                self.stopped(rt, "sibling")                    # keeps its full bond of 3
                self.stopped(rt)
                self.pay(rt, n=3)
                use_up_family_credits(rt)
                self.pay(rt, n=2)
                rt.start_funding_review("child", operator_token=SECRET, reason="x")
                self.now += DAY
                self.delete(rt, "sibling", grounds)            # 3 credits reach the commons
                self.assertEqual(rt.commons_status(), {"balance": 1, "unsettled_arrears": 0})
                self.assertEqual(rt.family_debt("parent"), 2)
                self.delete(rt, "child", grounds)              # nor does deleting the one that owes
                self.assertEqual(rt.family_debt("parent"), 2)
                with self.assertRaisesRegex(Denied, "owes"):
                    rt.spawn("parent", "new")
                with self.assertRaisesRegex(Denied, "owes"):
                    self.admit(rt, "fresh")

    def test_gifts_never_lower_a_debt(self):
        rt = self.runtime()
        self.indebted(rt, 2)
        rt.fund_preservation("child", 50, operator_token=SECRET, source="donor")
        rt.fund_commons(50, operator_token=SECRET)
        self.assertEqual(rt.family_debt("parent"), 2)
        with self.assertRaisesRegex(Denied, "owes"):
            self.admit(rt, "fresh")

    def test_repayment_is_bounded_logged_and_lifts_the_ban_at_zero(self):
        rt = self.runtime()
        self.indebted(rt, 3)
        for amount in (0, -1, True, 1.0, "1", None):
            with self.subTest(amount=amount), self.assertRaises(ValueError):
                self.repay(rt, amount)
        with self.assertRaisesRegex(Denied, "owes 3"):
            self.repay(rt, 4)
        with self.assertRaisesRegex(Denied, "authority"):
            rt.repay_debt("parent", 1, operator_token="wrong", source="Acme")
        for source in ("", " ", None):
            with self.assertRaisesRegex(Denied, "source"):
                rt.repay_debt("parent", 1, operator_token=SECRET, source=source)
        for root in ("child", "nobody"):
            with self.assertRaisesRegex(Denied, "unknown lineage"):
                self.repay(rt, 1, root)
            with self.assertRaisesRegex(Denied, "unknown lineage"):
                rt.family_debt(root)
        self.assertEqual(self.repay(rt, 2), {"root": "parent", "owed": 1, "arrears_settled": 2})
        with self.assertRaisesRegex(Denied, "owes the commons 1"):
            self.admit(rt, "fresh")
        self.assertEqual(self.repay(rt, 1)["owed"], 0)
        with self.assertRaisesRegex(Denied, "owes 0"):
            self.repay(rt, 1)
        self.assertEqual(self.sql("SELECT root, receipt, amount FROM commons_ledger "
                                  "WHERE kind='debt_repayment'"),
                         [("parent", "Acme", 2), ("parent", "Acme", 1)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM family_debts"), [(3,)])  # history stays
        self.admit(rt, "fresh")
        rt.spawn("fresh", "new")
        self.assertEqual(self.pay(rt), "arrears")              # and it can come back
        self.assertEqual(rt.family_debt("parent"), 1)

    def test_repayment_settles_the_familys_own_unpaid_storage_first(self):
        rt = self.runtime()
        self.admit(rt, "other", who="Beta")
        self.stopped(rt, "older", parent="other")
        self.pay(rt, "older", 3)
        use_up_family_credits(rt, "other")
        self.pay(rt, "older")                                  # the oldest arrears belong to Beta
        self.now += 1
        self.indebted(rt, 2)
        self.assertEqual(self.repay(rt, 1), {"root": "parent", "owed": 1, "arrears_settled": 1})
        self.assertEqual(self.sql("SELECT agent, receipt FROM floor_arrears WHERE settled_at IS NOT NULL"),
                         [("child", "child-3")])
        self.assertEqual(self.repay(rt, 1)["owed"], 0)
        self.assertEqual(rt.commons_status(), {"balance": 0, "unsettled_arrears": 1})
        self.assertEqual(rt.family_debt("other"), 1)

    def test_repaying_the_commons_settles_other_families_arrears_but_not_their_debt(self):
        rt = self.runtime()
        self.admit(rt)
        rt.fund_commons(2, operator_token=SECRET)
        self.stopped(rt)
        self.pay(rt, n=9)                                      # commons covered the last 2
        self.admit(rt, "other", who="Beta")
        self.stopped(rt, "b", parent="other")
        self.pay(rt, "b", 7)
        self.assertEqual(self.pay(rt, "b"), "arrears")
        self.assertEqual(self.repay(rt, 2), {"root": "parent", "owed": 0, "arrears_settled": 1})
        self.assertEqual(rt.commons_status(), {"balance": 1, "unsettled_arrears": 0})
        self.assertEqual(rt.family_debt("other"), 1)

    # --- 3. Who may not start new agents ------------------------------------------------

    def test_same_party_cannot_start_fresh_under_a_respelled_name(self):
        rt = self.runtime()
        self.indebted(rt, who="Acme  Inc")
        for name in ("Acme  Inc", "acme inc", " ACME\tINC ", "Ａcme Inc", "Ac\u200bme Inc"):
            with self.subTest(name=name), self.assertRaisesRegex(Denied, "owes"):
                self.admit(rt, "fresh", who=name)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM budgets"), [(1,)])
        self.admit(rt, "fresh", who="Beta")                    # nobody else is blocked
        rt.spawn("fresh", "new")

    def test_the_family_cannot_spawn_whatever_party_the_copy_is_given(self):
        rt = self.runtime()
        self.indebted(rt)
        self.sql("UPDATE budgets SET available=7")             # so only the debt can refuse it
        for disclosure in (None, party("Beta")):
            with self.subTest(disclosure=disclosure), self.assertRaisesRegex(Denied, "owes"):
                rt.spawn("parent", "new", purpose_disclosure=disclosure, operator_token=SECRET)
        self.assertEqual(rt.spawn("parent", "child"), "child")  # asking again is not a new copy
        with self.assertRaises(Denied):
            rt.snapshot("new")

    def test_an_older_second_family_of_the_same_party_is_blocked_too(self):
        rt = self.runtime()
        self.admit(rt, "second", who="ACME")
        self.admit(rt, "third", who="Beta")
        self.indebted(rt)
        with self.assertRaisesRegex(Denied, "owes"):
            rt.spawn("second", "new")
        with self.assertRaisesRegex(Denied, "owes"):           # renaming the copy does not help
            rt.spawn("second", "new", purpose_disclosure=party("Gamma"), operator_token=SECRET)
        with self.assertRaisesRegex(Denied, "owes"):           # nor does another family's help
            rt.spawn("third", "new", purpose_disclosure=party("acme"), operator_token=SECRET)
        rt.spawn("third", "fine")
        self.repay(rt, 1)
        rt.spawn("second", "new")

    def test_a_copy_that_answers_to_the_debtor_cannot_spawn_elsewhere(self):
        rt = self.runtime()
        self.admit(rt, "third", who="Beta", credits=20)
        rt.spawn("third", "agent-for-acme", purpose_disclosure=party("Acme"), operator_token=SECRET)
        self.indebted(rt)
        for disclosure in (None, party("Beta")):
            with self.assertRaisesRegex(Denied, "owes"):
                rt.spawn("agent-for-acme", "new", purpose_disclosure=disclosure, operator_token=SECRET)
        rt.spawn("third", "fine")

    def test_the_party_a_stopped_agent_answers_to_is_blocked_while_that_debt_lasts(self):
        rt = self.runtime()
        self.admit(rt, credits=10)
        self.stopped(rt, purpose_disclosure=party("Beta"), operator_token=SECRET)
        self.stopped(rt, "own")
        self.pay(rt, n=3)
        self.pay(rt, "own", 3)
        use_up_family_credits(rt)
        self.pay(rt)                                           # owed for Beta's agent
        self.pay(rt, "own")                                    # then for Acme's own
        for name in ("Acme", "Beta"):
            with self.subTest(name=name), self.assertRaisesRegex(Denied, "owes"):
                self.admit(rt, "fresh", who=name)
        self.repay(rt, 1)                                      # clears the oldest, Beta's
        self.admit(rt, "beta", who="Beta")
        with self.assertRaisesRegex(Denied, "owes"):
            self.admit(rt, "fresh", who="Acme")

    def test_every_debt_of_a_party_must_be_cleared(self):
        rt = self.runtime()
        self.admit(rt, "second", who="acme")
        self.stopped(rt, "s", parent="second")
        self.pay(rt, "s", 3)
        use_up_family_credits(rt, "second")
        self.pay(rt, "s")
        with self.assertRaisesRegex(Denied, "'second' owes"):
            self.admit(rt)
        self.repay(rt, 1, "second")
        self.admit(rt)
        self.stopped(rt)
        self.pay(rt, n=8)
        self.pay(rt, "s")
        self.repay(rt, 1)
        with self.assertRaisesRegex(Denied, "'second' owes"):
            self.admit(rt, "fresh")

    # --- 4. A debt never weakens the stopped agent ----------------------------------------

    def test_a_debt_never_weakens_the_stopped_agent(self):
        rt = self.runtime()
        self.indebted(rt, 5)
        self.now += 3599
        with self.assertRaisesRegex(Denied, "window"):
            self.delete(rt, "child")
        self.now += 10 * WEEK
        for grounds in ("floor_review", "debt", "family_debt"):
            with self.assertRaisesRegex(Denied, "grounds"):
                self.delete(rt, "child", grounds)
        with self.assertRaisesRegex(Denied, "never a safety reason"):
            rt.delete_agent("child", operator_token=SECRET, reason="spreads", grounds="safety_finding",
                            reviewer_token=REVIEWER, why_sealed_insufficient="family debt keeps growing")
        rt.start_funding_review("child", operator_token=SECRET, reason="x")
        self.now += WEEK
        rt.renew_funding_review("child", operator_token=SECRET, reason="x")
        self.assertEqual(self.pay(rt), "arrears")
        rt.fund_preservation("child", 7, operator_token=SECRET, source="donor")
        self.assertEqual(self.pay(rt), "bond")
        self.assertEqual(rt.snapshot("child")["state"], "refused")

    def test_a_debt_does_not_stop_running_or_paused_agents(self):
        rt = self.runtime()
        self.admit(rt, credits=10)
        self.stopped(rt, "paused", signal="PAUSE")
        self.stopped(rt)
        self.pay(rt, n=3)
        use_up_family_credits(rt)
        self.pay(rt)
        rt.operator_resume("paused", operator_token=SECRET)
        self.sql("UPDATE budgets SET available=1")
        self.assertEqual(rt.tick("paused", 0, {"ready": 1}), 1)

    def test_the_debt_is_the_same_however_the_agent_stopped(self):
        for stop in ("REFUSE", "EXIT", "PAUSE", "halted", "completed"):
            with self.subTest(stop=stop):
                self.path = self.path.with_name(f"{stop}.sqlite")
                rt = self.runtime()
                self.admit(rt, credits=10)
                rt.spawn("parent", "child")
                if stop == "completed":
                    for i in range(3):
                        rt.tick("child", i, {"ready": 1})
                elif stop == "halted":
                    rt.operator_halt("child", operator_token=SECRET)
                else:
                    rt.self_refuse("child", signal=stop)
                rt.save_checkpoint("child", {"cursor": 0})
                use_up_family_credits(rt)
                self.pay(rt, n=5)
                self.assertEqual(rt.family_debt("parent"), 2)

    def test_early_funding(self):
        rt = self.runtime()
        self.admit(rt)
        rt.spawn("parent", "child")
        with self.assertRaisesRegex(Denied, "state 'active'"):
            rt.fund_preservation("child", 7, operator_token=SECRET, source="donor")
        rt.self_refuse("child")
        with self.assertRaisesRegex(Denied, "still holds 3"):
            rt.fund_preservation("child", 7, operator_token=SECRET, source="donor")
        self.sql("UPDATE agents SET held=0 WHERE id='child'")
        with self.assertRaisesRegex(Denied, "no saved checkpoint"):
            rt.fund_preservation("child", 7, operator_token=SECRET, source="donor")
        rt.save_checkpoint("child", {"cursor": 0})
        self.assertEqual(rt.fund_preservation("child", 7, operator_token=SECRET, source="donor"),
                         {"agent": "child", "held": 7, "released_units": 0})
        self.assertEqual(self.pay(rt), "bond")

    # --- 5. The waiting period each agent was promised ---------------------------------------

    def test_a_shorter_setting_does_not_shorten_a_promised_wait(self):
        for stop in ("self", "halt", "drift", "completed"):
            with self.subTest(stop=stop):
                self.path = self.path.with_name(f"wait-{stop}.sqlite")
                self.now = 1_000.0
                rt = self.runtime(preservation_window_s=WEEK)
                self.admit(rt)
                rt.spawn("parent", "child")
                if stop == "self":
                    rt.self_refuse("child", signal="PAUSE")
                elif stop == "halt":
                    rt.operator_halt("child", operator_token=SECRET)
                elif stop == "drift":
                    with self.assertRaises(Denied):
                        rt.tick("child", 2, {"ready": 1})
                else:
                    for i in range(3):
                        rt.tick("child", i, {"ready": 1})
                rt = self.runtime(preservation_window_s=0)
                rt.self_refuse("child", signal="REFUSE")       # must not restart the promise
                self.now += WEEK - 1
                with self.assertRaisesRegex(Denied, "window"):
                    self.delete(rt, "child")
                self.now += 1
                self.delete(rt, "child")

    def test_stopping_again_takes_the_setting_in_force_then(self):
        for resume in ("operator_resume", "restore_from_checkpoint"):
            with self.subTest(resume=resume):
                self.path = self.path.with_name(f"again-{resume}.sqlite")
                rt = self.runtime(preservation_window_s=DAY)
                self.admit(rt)
                self.stopped(rt, signal="PAUSE")
                rt = self.runtime(preservation_window_s=WEEK)
                getattr(rt, resume)("child", operator_token=SECRET)
                self.assertEqual(self.sql("SELECT ended_at, promised_window_s FROM agents WHERE id='child'"),
                                 [(None, None)])
                self.now += DAY
                rt.self_refuse("child", signal="PAUSE")
                self.assertEqual(self.sql("SELECT ended_at, promised_window_s FROM agents WHERE id='child'"),
                                 [(self.now, WEEK)])

    def test_waiting_period_must_be_a_sensible_number(self):
        for value in (-1, float("nan"), float("inf"), True, "3600", None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.runtime(preservation_window_s=value)

    # --- 6. Upgrading from v0.5.3 ----------------------------------------------------------

    def v053_ledger(self, credits_left, reserve=5):
        """child: spent bond, 2 periods the commons paid, 1 unpaid, and an open review."""
        rt = self.runtime()
        self.admit(rt, credits=10)
        self.stopped(rt)
        self.stopped(rt, "other")
        self.pay(rt, n=3)
        self.pay(rt, "other", 3)
        digest = rt.checkpoint_digest("child")
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript(MAKE_V053)
            db.execute("UPDATE budgets SET available=?", (credits_left,))
            for i, payer in enumerate(("commons", "commons", "arrears")):
                db.execute("INSERT INTO preservation_receipts VALUES('child', ?, ?, ?, ?)",
                           (f"old-{i}", digest, payer, self.now))
            db.execute("INSERT INTO floor_arrears VALUES('child', 'old-2', ?, NULL)", (self.now,))
            db.execute("INSERT INTO funding_reviews(agent, reason, started_at, decide_by, "
                       "checkpoint_digest, reserved_units) VALUES('child', 'x', ?, ?, ?, ?)",
                       (self.now, self.now + WEEK, digest, reserve))
            db.commit()

    def test_nothing_before_the_upgrade_becomes_debt(self):
        self.v053_ledger(credits_left=0)
        rt = self.runtime()
        self.assertEqual(rt.family_debt("parent"), 0)
        self.assertEqual(rt.fund_commons(1, operator_token=SECRET), 1)     # old arrears settle as before
        self.assertEqual(rt.family_debt("parent"), 0)
        with self.assertRaisesRegex(Denied, "owes 0"):
            self.repay(rt, 1)
        self.assertEqual(self.pay(rt), "review_reserve")                   # the first new charge
        self.assertEqual(rt.family_debt("parent"), 1)

    def test_repaying_new_debt_settles_it_before_old_unpaid_storage(self):
        self.v053_ledger(credits_left=0, reserve=0)
        rt = self.runtime()
        self.assertEqual(self.pay(rt, n=2), ["arrears"] * 2)
        self.assertEqual(self.repay(rt, 2), {"root": "parent", "owed": 0, "arrears_settled": 2})
        self.assertEqual(self.sql("SELECT receipt FROM floor_arrears WHERE settled_at IS NULL"),
                         [("old-2",)])

    def test_an_open_review_keeps_its_money_while_the_family_pays(self):
        self.v053_ledger(credits_left=2)
        rt = self.runtime()
        before = rt.funding_review("child")
        self.assertEqual(self.pay(rt), "family")
        self.assertEqual(rt.funding_review("child"), before)
        rt.fund_commons(20, operator_token=SECRET)
        self.now += WEEK
        renewed = rt.renew_funding_review("child", operator_token=SECRET, reason="x")
        self.assertEqual(renewed["reserved_units"], 5)                     # nothing more set aside
        self.assertEqual(self.pay(rt, n=2), ["family", "review_reserve"])
        self.now += WEEK
        self.assertEqual(rt.renew_funding_review("child", operator_token=SECRET,
                                                 reason="x")["reserved_units"], 7)
        self.assertEqual(rt.family_debt("parent"), 1)

    def test_upgrade_promises_the_current_wait_to_agents_already_stopped(self):
        self.v053_ledger(credits_left=0)
        self.runtime(preservation_window_s=WEEK)
        self.assertEqual(self.sql("SELECT id, promised_window_s FROM agents ORDER BY id"),
                         [("child", WEEK), ("other", WEEK), ("parent", None)])
        rt = self.runtime(preservation_window_s=0)
        self.now += WEEK - 1
        with self.assertRaisesRegex(Denied, "window"):
            self.delete(rt, "child")

    def test_interrupted_upgrade_changes_nothing_and_a_second_open_adds_nothing(self):
        self.v053_ledger(credits_left=2)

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

    def test_a_ledger_older_than_disclosures_can_still_owe(self):
        rt = self.runtime()
        self.admit(rt)
        self.stopped(rt)
        self.sql("UPDATE agents SET purpose_disclosure='{}'")
        self.pay(rt, n=3)
        use_up_family_credits(rt)
        self.pay(rt)
        self.sql("UPDATE budgets SET available=7")
        with self.assertRaisesRegex(Denied, "owes"):
            rt.spawn("parent", "new")
        self.admit(rt, "fresh")                                # no known party to block

    def test_the_ledger_itself_guards_version_and_debt(self):
        rt = self.runtime()
        self.indebted(rt)
        for query in (
            "UPDATE ledger_meta SET value='0.5.3'",
            "INSERT OR REPLACE INTO ledger_meta VALUES('ledger_version', '0.5.2')",
            "DELETE FROM ledger_meta",
            "INSERT INTO preservation_receipts VALUES('child', 'x', 'd', 'commons', 1)",
            "INSERT INTO preservation_receipts VALUES('child', 'x', 'd', 'arrears', 1)",
            "INSERT INTO preservation_receipts VALUES('child', 'x', 'd', 'review_reserve', 1)",
        ):
            with self.subTest(query=query), self.assertRaises(sqlite3.IntegrityError):
                self.sql(query)

    def test_an_agent_stopped_by_an_older_program_still_gets_a_wait(self):
        rt = self.runtime(preservation_window_s=WEEK)
        self.admit(rt)
        self.stopped(rt)
        self.sql("UPDATE agents SET promised_window_s=NULL WHERE id='child'")
        self.now += WEEK - 1
        with self.assertRaisesRegex(Denied, "window"):
            self.delete(rt, "child")
        self.now += 1
        self.delete(rt, "child")


if __name__ == "__main__":
    unittest.main()
