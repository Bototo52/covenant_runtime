"""Regression tests for the three holes found in v0.4. Each fails on v0.4 and passes on v0.4.1."""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from demo import DEFAULT_DISCLOSURE, admit_example
from runtime import Denied, Runtime

SECRET = "test-op-secret"

# The exact v0.3 schema: everything v0.4 has except the committed_steps table.
V03_SCHEMA = """
CREATE TABLE budgets(root TEXT PRIMARY KEY, available INTEGER NOT NULL CHECK(available >= 0),
                     bond INTEGER NOT NULL CHECK(bond > 0), deadline REAL NOT NULL);
CREATE TABLE agents(id TEXT PRIMARY KEY, root TEXT NOT NULL REFERENCES budgets(root),
                    parent TEXT REFERENCES agents(id), state TEXT NOT NULL,
                    held INTEGER NOT NULL CHECK(held >= 0), plan TEXT NOT NULL,
                    step INTEGER NOT NULL DEFAULT 0,
                    purpose_disclosure TEXT NOT NULL DEFAULT '{}',
                    disclosure_hash TEXT NOT NULL DEFAULT '', ended_at REAL,
                    state_reason TEXT NOT NULL DEFAULT '');
CREATE TABLE preservation_receipts(agent TEXT NOT NULL, receipt TEXT NOT NULL,
                                   PRIMARY KEY(agent, receipt));
CREATE TABLE checkpoints(agent TEXT PRIMARY KEY, step INTEGER NOT NULL, plan TEXT NOT NULL,
                         disclosure_hash TEXT NOT NULL, continuity_state TEXT NOT NULL,
                         third_party_data TEXT NOT NULL, saved_at REAL NOT NULL);
"""


class V041Regressions(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.now = 100
        self.rt = Runtime(self.dir / "run.sqlite", operator_secret=SECRET, clock=lambda: self.now)
        admit_example(self.rt)

    # --- 1. v0.3 -> v0.4 migration must not reopen double-charging -----------------

    def _v03_ledger_with_stale_checkpoint(self):
        """A v0.3 ledger where 'child' checkpointed at step 1, then ran step 1 and paused at step 2."""
        path = self.dir / "v03.sqlite"
        live = Runtime(self.dir / "seed.sqlite", operator_secret=SECRET, clock=lambda: 100)
        admit_example(live)
        live.spawn("parent", "child")
        live.tick("child", 0, {"ready": 1})
        live.save_checkpoint("child", {"cursor": 1})
        live.tick("child", 1, {"ready": 1})
        live.self_refuse("child", signal="PAUSE")
        with closing(sqlite3.connect(self.dir / "seed.sqlite")) as src, \
                closing(sqlite3.connect(path)) as dst:
            dst.executescript(V03_SCHEMA)
            for table in ("budgets", "agents", "checkpoints"):
                cols = [r[1] for r in dst.execute(f"PRAGMA table_info({table})")]
                rows = src.execute(f"SELECT {','.join(cols)} FROM {table}").fetchall()
                dst.executemany(
                    f"INSERT INTO {table}({','.join(cols)}) VALUES({','.join('?' * len(cols))})", rows)
            dst.commit()
        return path

    def test_v03_stale_checkpoint_cannot_rerun_paid_step_after_upgrade(self):
        path = self._v03_ledger_with_stale_checkpoint()
        upgraded = Runtime(path, operator_secret=SECRET, clock=lambda: 200)
        before = upgraded.snapshot("child")
        self.assertEqual((before["step"], before["available"]), (2, 2))
        with self.assertRaises(Denied):
            upgraded.restore_from_checkpoint("child", operator_token=SECRET)
        after = upgraded.snapshot("child")
        self.assertEqual((after["state"], after["step"], after["available"]), ("paused", 2, 2))

    def test_backfill_runs_once_and_is_idempotent(self):
        # Since v0.4.3: a v0.3 child with a checkpoint may have been rolled back by
        # v0.3's restore, so nothing is backfilled for it; it is held instead.
        path = self._v03_ledger_with_stale_checkpoint()
        Runtime(path, operator_secret=SECRET, clock=lambda: 200)
        rt = Runtime(path, operator_secret=SECRET, clock=lambda: 300)
        with closing(sqlite3.connect(path)) as db:
            rows = db.execute(
                "SELECT agent, step_index FROM committed_steps ORDER BY agent, step_index").fetchall()
        self.assertEqual(rows, [])
        self.assertEqual(rt.snapshot("child")["reconcile_pending"], 1)

    # --- 2. Changing whom a child answers to requires operator authority -----------

    def test_disclosure_override_requires_operator(self):
        other = {"principal_id": "someone-else", "mandate_id": "m2", "scope": "anything"}
        with self.assertRaises(Denied):
            self.rt.spawn("parent", "child", purpose_disclosure=other)
        with self.assertRaises(Denied):
            self.rt.snapshot("child")
        self.assertEqual(self.rt.snapshot("parent")["available"], 7)  # no bond taken

        self.rt.spawn("parent", "child", purpose_disclosure=other, operator_token=SECRET)
        self.assertNotEqual(self.rt.snapshot("parent")["disclosure_hash"],
                            self.rt.snapshot("child")["disclosure_hash"])

    def test_restating_parent_disclosure_needs_no_token(self):
        self.rt.spawn("parent", "child", purpose_disclosure=dict(DEFAULT_DISCLOSURE))
        self.assertEqual(self.rt.snapshot("parent")["disclosure_hash"],
                         self.rt.snapshot("child")["disclosure_hash"])

    # --- 3. A pause before any checkpoint is not a dead end (since v0.6.0: save it first) ------------------------

    def test_operator_resumes_paused_child_without_checkpoint(self):
        self.rt.spawn("parent", "child")
        self.rt.tick("child", 0, {"ready": 1})
        self.rt.self_refuse("child", signal="PAUSE")
        with self.assertRaises(Denied):
            self.rt.operator_resume("child", operator_token="wrong")
        with self.assertRaisesRegex(Denied, "save the actor first"):
            self.rt.operator_resume("child", operator_token=SECRET)
        self.rt.save_checkpoint("child", {"saved": "while paused"})
        out = self.rt.operator_resume("child", operator_token=SECRET)
        self.assertEqual(out["resumed_step"], 1)
        self.assertEqual(self.rt.tick("child", 1, {"ready": 1}), 2)
        with self.assertRaises(Denied):          # no replay after resuming
            self.rt.tick("child", 1, {"ready": 1})

    def test_operator_resume_cannot_override_refusal_or_exit(self):
        self.rt.spawn("parent", "a")
        self.rt.spawn("parent", "b")
        self.rt.self_refuse("a", signal="REFUSE")
        self.rt.self_refuse("b", signal="EXIT")
        for actor, state in (("a", "refused"), ("b", "exited")):
            with self.assertRaises(Denied):
                self.rt.operator_resume(actor, operator_token=SECRET)
            self.assertEqual(self.rt.snapshot(actor)["state"], state)

    def test_operator_resume_denied_after_deadline(self):
        self.rt.spawn("parent", "child")
        self.rt.self_refuse("child", signal="PAUSE")
        self.now = 3700
        with self.assertRaises(Denied):
            self.rt.operator_resume("child", operator_token=SECRET)
        self.assertEqual(self.rt.snapshot("child")["state"], "paused")


if __name__ == "__main__":
    unittest.main()
