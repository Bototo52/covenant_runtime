"""Regression tests for the peer review of v0.4.2: actors that v0.3 rolled back.

v0.3's restore_from_checkpoint had no stale-checkpoint check, so a v0.3 ledger can
hold an actor whose `step` sits below steps it already paid for. The upgrade must
not trust such an actor, and must still trust actors that could not have been
rolled back.
"""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from demo import admit_example
from runtime import Denied, Runtime
from test_regressions_v041 import SECRET, V03_SCHEMA
from test_regressions_v042 import V04_EMPTY_COMMITTED_STEPS

# v0.2 created checkpoints without a step column; v0.3's restore failed on it.
V02_SCHEMA = """
CREATE TABLE budgets(root TEXT PRIMARY KEY, available INTEGER NOT NULL CHECK(available >= 0),
                     bond INTEGER NOT NULL CHECK(bond > 0), deadline REAL NOT NULL);
CREATE TABLE agents(id TEXT PRIMARY KEY, root TEXT NOT NULL, parent TEXT, state TEXT NOT NULL,
                    held INTEGER NOT NULL, plan TEXT NOT NULL, step INTEGER NOT NULL DEFAULT 0,
                    purpose_disclosure TEXT NOT NULL, disclosure_hash TEXT NOT NULL,
                    halted_at REAL, state_reason TEXT NOT NULL DEFAULT '');
CREATE TABLE checkpoints(agent TEXT PRIMARY KEY, continuity_state TEXT NOT NULL,
                         third_party_data TEXT NOT NULL, saved_at REAL NOT NULL);
"""


class V043Regressions(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def legacy_ledger(self, schema, *, child_step, child_state="paused", checkpoint_step=None,
                      available=2, committed=()):
        """Ledger with the given legacy schema. The child has paid for two steps of a
        three-step plan; `child_step` is where its row says it is now (below 2 means
        a v0.3 restore rolled it back)."""
        seed = self.dir / "seed.sqlite"
        if seed.exists():
            seed.unlink()
        live = Runtime(seed, operator_secret=SECRET, clock=lambda: 100)
        admit_example(live)
        live.spawn("parent", "child")
        with closing(sqlite3.connect(seed)) as src:
            budget = src.execute("SELECT root, bond, deadline FROM budgets").fetchone()
            agents = src.execute(
                "SELECT id, root, parent, held, plan, purpose_disclosure, disclosure_hash FROM agents"
            ).fetchall()
        path = self.dir / "legacy.sqlite"
        with closing(sqlite3.connect(path)) as db:
            db.executescript(schema)
            db.execute("INSERT INTO budgets VALUES(?, ?, ?, ?)",
                       (budget[0], available, budget[1], budget[2]))
            cols = {r[1] for r in db.execute("PRAGMA table_info(agents)")}
            for aid, root, parent, held, plan, pd, dh in agents:
                step, state = (child_step, child_state) if aid == "child" else (0, "active")
                row = dict(id=aid, root=root, parent=parent, state=state, held=held, plan=plan,
                           step=step, purpose_disclosure=pd, disclosure_hash=dh)
                row = {k: v for k, v in row.items() if k in cols}
                db.execute(f"INSERT INTO agents({','.join(row)}) VALUES({','.join('?' * len(row))})",
                           tuple(row.values()))
            if checkpoint_step is not None:
                cp_cols = {r[1] for r in db.execute("PRAGMA table_info(checkpoints)")}
                cp = dict(agent="child", step=checkpoint_step, plan=agents[1][4],
                          disclosure_hash=agents[1][6], continuity_state="{}",
                          third_party_data="{}", saved_at=100)
                cp = {k: v for k, v in cp.items() if k in cp_cols}
                db.execute(f"INSERT INTO checkpoints({','.join(cp)}) VALUES({','.join('?' * len(cp))})",
                           tuple(cp.values()))
            for idx in committed:
                db.execute("INSERT INTO committed_steps VALUES('child', ?, 150)", (idx,))
            db.commit()
        return path

    def open(self, path):
        return Runtime(path, operator_secret=SECRET, clock=lambda: 200)

    def assert_held_and_nothing_charged(self, rt, step):
        snap = rt.snapshot("child")
        self.assertEqual((snap["reconcile_pending"], snap["state"], snap["available"], snap["held"]),
                         (1, "paused", 2, 3))
        for attempt in (rt.operator_resume, rt.restore_from_checkpoint):
            with self.assertRaises(Denied):
                attempt("child", operator_token=SECRET)
        with self.assertRaises(Denied):
            rt.tick("child", step, {"ready": 1})
        self.assertEqual(rt.snapshot("child")["available"], 2)

    # --- The reviewed case: v0.3 rolled the child back, then a direct upgrade ------

    def test_v03_rolled_back_child_is_held_on_direct_upgrade(self):
        path = self.legacy_ledger(V03_SCHEMA, child_step=1, checkpoint_step=1)
        rt = self.open(path)
        self.assert_held_and_nothing_charged(rt, step=1)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute(
                "SELECT COUNT(*) FROM committed_steps WHERE agent='child'").fetchone()[0], 0)
            self.assertIsNotNone(db.execute("SELECT 1 FROM checkpoints WHERE agent='child'").fetchone())

    def test_reconciling_rolled_back_child_charges_only_the_unpaid_step(self):
        rt = self.open(self.legacy_ledger(V03_SCHEMA, child_step=1, checkpoint_step=1))
        rt.operator_reconcile("child", 2, operator_token=SECRET, reason="billing shows steps 0 and 1 paid")
        self.assertEqual(rt.snapshot("child")["step"], 2)
        with self.assertRaises(Denied):         # step-1 checkpoint is now stale
            rt.restore_from_checkpoint("child", operator_token=SECRET)
        rt.operator_resume("child", operator_token=SECRET)
        with self.assertRaises(Denied):         # step 1 can never run again
            rt.tick("child", 1, {"ready": 1})
        self.assertEqual(rt.tick("child", 2, {"ready": 1}), 3)
        self.assertEqual(rt.snapshot("child")["available"], 1)

    # --- The same history after a v0.4 open: committed rows look consistent ------

    def test_v03_history_survives_a_v04_open_even_when_rows_look_consistent(self):
        # v0.3 paid 0 and 1, rolled back to 0; v0.4 then re-ran step 0 (recording
        # only that) and the child now sits at step 1 with committed {0}. The rows
        # match 0..step-1, but step 1 was already paid under v0.3.
        path = self.legacy_ledger(V03_SCHEMA + V04_EMPTY_COMMITTED_STEPS,
                                  child_step=1, checkpoint_step=0, committed=(0,))
        self.assert_held_and_nothing_charged(self.open(path), step=1)

    # --- Actors that could not have been rolled back are still trusted -----------

    def test_v03_child_without_checkpoint_is_trusted(self):
        rt = self.open(self.legacy_ledger(V03_SCHEMA, child_step=2))
        self.assertEqual(rt.snapshot("child")["reconcile_pending"], 0)
        rt.save_checkpoint("child", {})         # needed before a resume since v0.6.0
        rt.operator_resume("child", operator_token=SECRET)
        with self.assertRaises(Denied):         # paid step 1 is recorded, so no replay
            rt.tick("child", 1, {"ready": 1})
        self.assertEqual(rt.tick("child", 2, {"ready": 1}), 3)

    def test_v02_child_with_checkpoint_is_trusted(self):
        # v0.2 never changed `step` on restore, and its checkpoints have no step column.
        rt = self.open(self.legacy_ledger(V02_SCHEMA, child_step=2, checkpoint_step=2))
        self.assertEqual(rt.snapshot("child")["reconcile_pending"], 0)
        with closing(sqlite3.connect(self.dir / "legacy.sqlite")) as db:
            rows = db.execute("SELECT step_index FROM committed_steps WHERE agent='child'").fetchall()
        self.assertEqual(sorted(r[0] for r in rows), [0, 1])

    def test_v02_ledger_opened_by_v03_counts_as_v02(self):
        # v0.3 kept v0.2's checkpoints table (no step column), so it could not roll back.
        rt = self.open(self.legacy_ledger(
            V02_SCHEMA.replace("halted_at REAL", "ended_at REAL"), child_step=2, checkpoint_step=2))
        self.assertEqual(rt.snapshot("child")["reconcile_pending"], 0)

    def test_unchargeable_v03_actor_is_left_alone(self):
        rt = self.open(self.legacy_ledger(V03_SCHEMA, child_step=1, child_state="refused",
                                          checkpoint_step=1))
        snap = rt.snapshot("child")
        self.assertEqual((snap["state"], snap["reconcile_pending"]), ("refused", 0))
        with self.assertRaises(Denied):
            rt.restore_from_checkpoint("child", operator_token=SECRET)

    def test_fresh_v043_ledger_never_looks_like_v03(self):
        path = self.dir / "fresh.sqlite"
        rt = Runtime(path, operator_secret=SECRET, clock=lambda: 100)
        admit_example(rt)
        rt.spawn("parent", "child")
        rt.save_checkpoint("child", {"c": 0})
        with closing(sqlite3.connect(path)) as db:
            notnull = [r[3] for r in db.execute("PRAGMA table_info(checkpoints)") if r[1] == "step"]
        self.assertEqual(notnull, [0])


if __name__ == "__main__":
    unittest.main()
