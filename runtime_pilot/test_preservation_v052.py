"""Regression tests for the peer review of v0.5.1 -> v0.5.2.

1. A fixture with the v0.5.0 commons_ledger CHECK constraint upgrades
   atomically and can open a funded review and settle reserve charges.
2. The review reserve is sized to ceil(review_notice_s / storage_period_s), so
   daily storage receipts across a 7-day notice stay funded without arrears.
3. The announced earliest_deletion deadline is persisted at issuance and survives
   a restart with a shorter review_notice_s policy.
"""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from demo import admit_example
from runtime import LEDGER_VERSION, Denied, Runtime
from test_regressions_v041 import SECRET

REVIEWER = "independent-reviewer-secret"
DAY = 24 * 3600
WEEK = 7 * DAY


class PreservationV052(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.now = 1_000.0

    def runtime(self, name="run.sqlite", **kw):
        kw.setdefault("reviewer_secret", REVIEWER)
        return Runtime(
            self.dir / name,
            operator_secret=SECRET,
            clock=lambda: self.now,
            preservation_window_s=3600,
            **kw,
        )

    def pay(self, rt, actor, receipt):
        return rt.charge_preservation(actor, receipt, checkpoint_digest=rt.checkpoint_digest(actor))

    # --- 1. Reconstructed v0.5.0 commons_ledger constraint upgrade -------------------------

    def test_v050_ledger_upgrade_can_open_funded_review(self):
        db_path = self.dir / "v050.sqlite"
        # Build a ledger with v0.5.0's 4-kind commons_ledger CHECK constraint
        rt = self.runtime("v050.sqlite", review_notice_s=2 * DAY)
        admit_example(rt)
        rt.spawn("parent", "child")
        rt.save_checkpoint("child", {"cursor": 0})
        rt.self_refuse("child", signal="REFUSE")
        for i in range(3):
            self.pay(rt, "child", f"b-{i}")

        with closing(sqlite3.connect(db_path)) as db:
            db.executescript("""
                CREATE TABLE commons_ledger_v050(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL CHECK(kind IN ('levy', 'funding', 'floor_charge', 'arrears_settled')),
                    root TEXT,
                    agent TEXT,
                    receipt TEXT,
                    amount INTEGER NOT NULL,
                    at REAL NOT NULL
                );
                INSERT INTO commons_ledger_v050(id, kind, root, agent, receipt, amount, at)
                SELECT id, kind, root, agent, receipt, amount, at FROM commons_ledger;
                DROP TABLE commons_ledger;
                ALTER TABLE commons_ledger_v050 RENAME TO commons_ledger;
                UPDATE ledger_meta SET value='0.5.0' WHERE key='ledger_version';
            """)
            db.commit()
            original = list(db.iterdump())
            rows = db.execute("SELECT * FROM commons_ledger ORDER BY id").fetchall()

        class InterruptedUpgrade(Runtime):
            def _migration_checkpoint(self, db):
                raise InterruptedError("before version commit")

        with self.assertRaisesRegex(InterruptedError, "before version commit"):
            InterruptedUpgrade(db_path, operator_secret=SECRET)
        with closing(sqlite3.connect(db_path)) as db:
            self.assertEqual(list(db.iterdump()), original)

        upgraded = self.runtime("v050.sqlite", review_notice_s=2 * DAY)
        with closing(sqlite3.connect(db_path)) as db:
            ver = db.execute("SELECT value FROM ledger_meta WHERE key='ledger_version'").fetchone()[0]
            self.assertEqual(db.execute("SELECT * FROM commons_ledger ORDER BY id").fetchall(), rows)
        self.assertEqual(ver, LEDGER_VERSION)

        notice = upgraded.issue_deletion_notice("child", operator_token=SECRET, reason="v050 upgrade review")
        self.assertEqual(notice["reserved_units"], 2)
        self.assertEqual(self.pay(upgraded, "child", "r-1"), "review_reserve")

    # --- 2. Reserve sized to the promised interval --------------------------------

    def test_reserve_sized_to_interval_covers_full_review_without_arrears(self):
        rt = self.runtime("full.sqlite", review_notice_s=WEEK, storage_period_s=DAY)
        self.assertEqual(rt.review_reserve_units, 7)
        admit_example(rt)  # levy = 3
        rt.fund_commons(4, operator_token=SECRET)  # pool = 7
        rt.spawn("parent", "child")
        rt.save_checkpoint("child", {"cursor": 0})
        rt.self_refuse("child", signal="REFUSE")
        for i in range(3):
            self.pay(rt, "child", f"b-{i}")

        notice = rt.issue_deletion_notice("child", operator_token=SECRET, reason="7-day review")
        self.assertEqual(notice["reserved_units"], 7)
        self.assertEqual(rt.commons_status(), {"balance": 0, "unsettled_arrears": 0})

        payers = []
        for day in range(1, 8):
            self.now += DAY
            payers.append(self.pay(rt, "child", f"day-{day}"))
        self.assertEqual(self.now, notice["earliest_deletion"])
        self.assertEqual(rt.snapshot("child")["state"], "refused")
        self.assertEqual(payers, ["review_reserve"] * 7)
        self.assertEqual(rt.commons_status()["unsettled_arrears"], 0)

    def test_undersized_reserve_configuration_rejected(self):
        with self.assertRaises(ValueError):
            self.runtime("bad.sqlite", review_notice_s=WEEK, storage_period_s=DAY, review_reserve_units=2)

        partial = self.runtime("partial.sqlite", review_notice_s=DAY + 1, storage_period_s=DAY)
        self.assertEqual(partial.review_reserve_units, 2)
        self.assertEqual(self.runtime("defaults.sqlite").review_reserve_units, 7)
        for key, value in (("storage_period_s", 0), ("storage_period_s", float("nan")),
                           ("review_notice_s", -1), ("review_notice_s", float("inf")),
                           ("review_reserve_units", True), ("review_reserve_units", 7.0)):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                self.runtime("invalid.sqlite", **{key: value})

    # --- 3. Announced deadline survives policy change on restart ------------------

    def test_announced_deadline_survives_shorter_policy_on_restart(self):
        rt = self.runtime("policy.sqlite", review_notice_s=WEEK, storage_period_s=DAY)
        admit_example(rt)
        rt.fund_commons(6, operator_token=SECRET)  # pool = 9
        for name in ("child_a", "child_b"):
            rt.spawn("parent", name)
            rt.save_checkpoint(name, {"cursor": 0})
            rt.self_refuse(name, signal="REFUSE")
            for i in range(3):
                self.pay(rt, name, f"{name}-b-{i}")

        notice_a = rt.issue_deletion_notice("child_a", operator_token=SECRET, reason="7-day notice")
        self.assertEqual(notice_a["earliest_deletion"], self.now + WEEK)

        # Restart with a much shorter 1-hour notice policy
        shorter = self.runtime("policy.sqlite", review_notice_s=3600, storage_period_s=3600)
        notice_b = shorter.issue_deletion_notice("child_b", operator_token=SECRET, reason="1-hour notice")
        self.assertEqual(notice_b["earliest_deletion"], self.now + 3600)

        # Advance 2 hours: child_b can be deleted under the new policy, child_a cannot
        self.now += 7200
        with self.assertRaises(Denied):
            shorter.delete_agent("child_a", operator_token=SECRET, reason="too early",
                                 grounds="floor_review", reviewer_token=REVIEWER)
        shorter.delete_agent("child_b", operator_token=SECRET, reason="new policy elapsed",
                             grounds="floor_review", reviewer_token=REVIEWER)
        self.assertEqual(shorter.snapshot("child_a")["state"], "refused")
        self.assertEqual(shorter.snapshot("child_b")["state"], "deleted")

        # Advance to child_a's original 7-day deadline: now deletion succeeds
        self.now = notice_a["earliest_deletion"]
        shorter.delete_agent("child_a", operator_token=SECRET, reason="original deadline elapsed",
                             grounds="floor_review", reviewer_token=REVIEWER)
        self.assertEqual(shorter.snapshot("child_a")["state"], "deleted")


if __name__ == "__main__":
    unittest.main()
