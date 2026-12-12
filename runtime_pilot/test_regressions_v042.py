"""Regression tests for the peer review of v0.4.1.

Each upgrade-path test starts from the same v0.3 child: it has paid for two steps,
holds three bond credits, has two spendable credits left, and its checkpoint is one
step behind. The paid steps must never be charged again, whatever path the ledger
took to reach v0.4.2.
"""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from demo import admit_example
from runtime import LEDGER_VERSION, Denied, Runtime
from test_regressions_v041 import SECRET, V03_SCHEMA

# What merely opening a ledger in v0.4 (or in the interrupted v0.4.1 build) leaves behind:
# an empty committed_steps table and no version marker.
V04_EMPTY_COMMITTED_STEPS = """
CREATE TABLE committed_steps(agent TEXT NOT NULL, step_index INTEGER NOT NULL,
                             debited_at REAL NOT NULL, PRIMARY KEY(agent, step_index));
"""


class Interrupted(Exception):
    pass


class CrashingRuntime(Runtime):
    """Dies after every table is created and altered, before the upgrade is recorded."""

    def _migration_checkpoint(self, db):
        raise Interrupted("power cut")


class V042Regressions(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def v03_ledger(self, name="v03.sqlite", extra_ddl=""):
        seed = self.dir / f"seed-{name}"
        live = Runtime(seed, operator_secret=SECRET, clock=lambda: 100)
        admit_example(live)
        live.spawn("parent", "child")
        live.tick("child", 0, {"ready": 1})
        live.save_checkpoint("child", {"cursor": 1})
        live.tick("child", 1, {"ready": 1})
        live.self_refuse("child", signal="PAUSE")
        path = self.dir / name
        with closing(sqlite3.connect(seed)) as src, closing(sqlite3.connect(path)) as dst:
            dst.executescript(V03_SCHEMA + extra_ddl)
            for table in ("budgets", "agents", "checkpoints"):
                cols = [r[1] for r in dst.execute(f"PRAGMA table_info({table})")]
                rows = src.execute(f"SELECT {','.join(cols)} FROM {table}").fetchall()
                dst.executemany(
                    f"INSERT INTO {table}({','.join(cols)}) VALUES({','.join('?' * len(cols))})", rows)
            dst.commit()
        return path

    def assert_no_duplicate_charge(self, rt):
        with self.assertRaises(Denied):
            rt.restore_from_checkpoint("child", operator_token=SECRET)
        with self.assertRaises(Denied):
            rt.tick("child", 1, {"ready": 1})
        snap = rt.snapshot("child")
        self.assertEqual((snap["state"], snap["available"], snap["held"]), ("paused", 2, 3))

    def version(self, path):
        with closing(sqlite3.connect(path)) as db:
            row = db.execute("SELECT value FROM ledger_meta WHERE key='ledger_version'").fetchone()
        return row[0] if row else None

    # --- Path 1: v0.3 -> v0.4.2 directly ------------------------------------------

    def test_direct_upgrade_holds_checkpointed_child_and_records_version(self):
        # Since v0.4.3: v0.3 could have rolled a checkpointed child back, so its
        # position is not trusted even on a direct upgrade.
        path = self.v03_ledger()
        rt = Runtime(path, operator_secret=SECRET, clock=lambda: 200)
        self.assert_no_duplicate_charge(rt)
        self.assertEqual(rt.snapshot("child")["reconcile_pending"], 1)
        self.assertEqual(self.version(path), LEDGER_VERSION)
        rt.operator_reconcile("child", 2, operator_token=SECRET, reason="billing log")
        rt.operator_resume("child", operator_token=SECRET)
        self.assertEqual(rt.tick("child", 2, {"ready": 1}), 3)

    # --- Path 2: v0.3 -> v0.4 (opened) -> v0.4.2 ----------------------------------

    def test_ledger_opened_by_v04_holds_child_for_reconciliation(self):
        path = self.v03_ledger(extra_ddl=V04_EMPTY_COMMITTED_STEPS)
        rt = Runtime(path, operator_secret=SECRET, clock=lambda: 200)
        self.assert_no_duplicate_charge(rt)
        snap = rt.snapshot("child")
        self.assertEqual((snap["reconcile_pending"], snap["state_reason"]),
                         (1, "pending_reconciliation"))
        with self.assertRaises(Denied):
            rt.operator_resume("child", operator_token=SECRET)
        # Checkpoint survives; the root, whose position is consistent, is not held.
        with closing(sqlite3.connect(path)) as db:
            self.assertIsNotNone(db.execute("SELECT 1 FROM checkpoints WHERE agent='child'").fetchone())
        self.assertEqual(rt.snapshot("parent")["reconcile_pending"], 0)

    # --- Path 3: interrupted upgrade, then restart --------------------------------

    def test_interrupted_upgrade_rolls_back_completely(self):
        path = self.v03_ledger()
        with self.assertRaises(Interrupted):
            CrashingRuntime(path, operator_secret=SECRET, clock=lambda: 200)
        with closing(sqlite3.connect(path)) as db:
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertNotIn("committed_steps", tables)   # CREATE was rolled back too
        self.assertNotIn("ledger_meta", tables)
        rt = Runtime(path, operator_secret=SECRET, clock=lambda: 300)
        self.assert_no_duplicate_charge(rt)
        self.assertEqual(rt.snapshot("child")["reconcile_pending"], 1)  # same as a clean direct upgrade
        self.assertEqual(self.version(path), LEDGER_VERSION)

    def test_ledger_left_by_interrupted_v041_is_held_not_trusted(self):
        # The shipped v0.4.1 committed table creation separately from its backfill,
        # so a crash could leave exactly this: an empty table and no version.
        path = self.v03_ledger(extra_ddl=V04_EMPTY_COMMITTED_STEPS)
        rt = Runtime(path, operator_secret=SECRET, clock=lambda: 200)
        self.assert_no_duplicate_charge(rt)
        self.assertEqual(rt.snapshot("child")["reconcile_pending"], 1)

    def test_migration_runs_once(self):
        path = self.v03_ledger(extra_ddl=V04_EMPTY_COMMITTED_STEPS)
        rt = Runtime(path, operator_secret=SECRET, clock=lambda: 200)
        rt.operator_reconcile("child", 2, operator_token=SECRET, reason="billing log shows 2 paid")
        Runtime(path, operator_secret=SECRET, clock=lambda: 300)   # reopen: no re-hold
        self.assertEqual(rt.snapshot("child")["reconcile_pending"], 0)

    # --- Reconciliation -----------------------------------------------------------

    def test_operator_reconciles_then_resumes_without_duplicate_charge(self):
        path = self.v03_ledger(extra_ddl=V04_EMPTY_COMMITTED_STEPS)
        rt = Runtime(path, operator_secret=SECRET, clock=lambda: 200)
        with self.assertRaises(Denied):
            rt.operator_reconcile("child", 2, operator_token="wrong", reason="x")
        with self.assertRaises(Denied):
            rt.operator_reconcile("child", 2, operator_token=SECRET, reason="  ")
        with self.assertRaises(Denied):
            rt.operator_reconcile("child", 4, operator_token=SECRET, reason="too many")
        out = rt.operator_reconcile("child", 2, operator_token=SECRET, reason="billing log")
        self.assertEqual((out["paid_steps"], out["state"]), (2, "paused"))
        # The stale step-1 checkpoint is still refused after reconciliation.
        with self.assertRaises(Denied):
            rt.restore_from_checkpoint("child", operator_token=SECRET)
        rt.operator_resume("child", operator_token=SECRET)
        self.assertEqual(rt.tick("child", 2, {"ready": 1}), 3)
        self.assertEqual(rt.snapshot("child")["available"], 1)
        with self.assertRaises(Denied):
            rt.operator_reconcile("child", 3, operator_token=SECRET, reason="not held")

    def test_reconcile_cannot_unpay_recorded_steps(self):
        path = self.v03_ledger(extra_ddl=V04_EMPTY_COMMITTED_STEPS)
        with closing(sqlite3.connect(path)) as db:   # v0.4 recorded one step after opening
            db.execute("INSERT INTO committed_steps VALUES('child', 1, 150)")
            db.commit()
        rt = Runtime(path, operator_secret=SECRET, clock=lambda: 200)
        self.assertEqual(rt.snapshot("child")["reconcile_pending"], 1)
        with self.assertRaises(Denied):
            rt.operator_reconcile("child", 1, operator_token=SECRET, reason="would rerun step 1")
        rt.operator_reconcile("child", 2, operator_token=SECRET, reason="ok")

    def test_reconciling_full_plan_completes_actor(self):
        path = self.v03_ledger(extra_ddl=V04_EMPTY_COMMITTED_STEPS)
        rt = Runtime(path, operator_secret=SECRET, clock=lambda: 200)
        out = rt.operator_reconcile("child", 3, operator_token=SECRET, reason="all three paid")
        self.assertEqual(out["state"], "completed")
        with self.assertRaises(Denied):
            rt.operator_resume("child", operator_token=SECRET)

    # --- One deadline rule for every route back to active --------------------------

    def test_restore_and_resume_both_deny_after_deadline(self):
        now = [100]
        rt = Runtime(self.dir / "d.sqlite", operator_secret=SECRET, clock=lambda: now[0])
        admit_example(rt)
        rt.spawn("parent", "child")
        rt.tick("child", 0, {"ready": 1})
        rt.save_checkpoint("child", {"cursor": 1})
        rt.self_refuse("child", signal="PAUSE")
        now[0] = 3700
        for attempt in (rt.restore_from_checkpoint, rt.operator_resume):
            with self.assertRaises(Denied):
                attempt("child", operator_token=SECRET)
            self.assertEqual(rt.snapshot("child")["state"], "paused")

    def test_checkpoint_ahead_of_paid_ledger_is_refused(self):
        rt = Runtime(self.dir / "a.sqlite", operator_secret=SECRET, clock=lambda: 100)
        admit_example(rt)
        rt.spawn("parent", "child")
        with rt.transaction() as db:           # live row advanced without paying
            db.execute("UPDATE agents SET step=2 WHERE id='child'")
        rt.save_checkpoint("child", {"cursor": 2})
        rt.self_refuse("child", signal="PAUSE")
        with self.assertRaises(Denied):
            rt.restore_from_checkpoint("child", operator_token=SECRET)


if __name__ == "__main__":
    unittest.main()
