import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from demo import DEFAULT_DISCLOSURE, admit_example
from runtime import Denied, HALT_HOOK, Runtime
from testing_tools import unlock, use_up_family_credits


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "run.sqlite"
        self.now = 100
        self.secret = "test-op-secret"
        self.reviewer = "test-reviewer-secret"
        self.rt = Runtime(
            self.path,
            operator_secret=self.secret,
            reviewer_secret=self.reviewer,
            clock=lambda: self.now,
            preservation_window_s=3600,
        )
        admit_example(self.rt)

    def test_missing_operator_secret_rejected(self):
        with self.assertRaises(ValueError):
            Runtime(self.path, operator_secret="")
        with self.assertRaises(ValueError):
            Runtime(self.path, operator_secret="   ")

    def test_v01_ledger_migrates_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            legacy_db = Path(td) / "v01.sqlite"
            with closing(sqlite3.connect(legacy_db)) as db:
                db.executescript("""
                    CREATE TABLE budgets(root TEXT PRIMARY KEY, available INTEGER NOT NULL,
                                         bond INTEGER NOT NULL, deadline REAL NOT NULL);
                    CREATE TABLE agents(id TEXT PRIMARY KEY, root TEXT NOT NULL,
                                        parent TEXT, state TEXT NOT NULL,
                                        held INTEGER NOT NULL, plan TEXT NOT NULL,
                                        step INTEGER NOT NULL DEFAULT 0);
                    CREATE TABLE preservation_receipts(agent TEXT NOT NULL, receipt TEXT NOT NULL,
                                                       PRIMARY KEY(agent, receipt));
                    INSERT INTO budgets VALUES('legacy', 5, 2, 99999);
                    INSERT INTO agents VALUES('legacy', 'legacy', NULL, 'active', 0, '{}', 0);
                """)
                db.commit()
            upgraded = Runtime(legacy_db, operator_secret=self.secret, clock=lambda: 100)
            snap = upgraded.snapshot("legacy")
            self.assertEqual((snap["id"], snap["available"], snap["state"]), ("legacy", 5, "active"))

    def test_populated_v02_checkpoint_migrates_safely(self):
        with tempfile.TemporaryDirectory() as td:
            v02_db = Path(td) / "v02.sqlite"
            with closing(sqlite3.connect(v02_db)) as db:
                db.executescript("""
                    CREATE TABLE budgets(root TEXT PRIMARY KEY, available INTEGER NOT NULL,
                                         bond INTEGER NOT NULL, deadline REAL NOT NULL);
                    CREATE TABLE agents(id TEXT PRIMARY KEY, root TEXT NOT NULL, parent TEXT,
                                        state TEXT NOT NULL, held INTEGER NOT NULL, plan TEXT NOT NULL,
                                        step INTEGER NOT NULL DEFAULT 0, purpose_disclosure TEXT NOT NULL,
                                        disclosure_hash TEXT NOT NULL, halted_at REAL,
                                        state_reason TEXT NOT NULL DEFAULT '');
                    CREATE TABLE checkpoints(agent TEXT PRIMARY KEY, continuity_state TEXT NOT NULL,
                                             third_party_data TEXT NOT NULL, saved_at REAL NOT NULL);
                    INSERT INTO budgets VALUES('p', 4, 3, 99999);
                    INSERT INTO agents VALUES('p', 'p', NULL, 'paused', 3, '{}', 1, '{}', 'h', 100, 'pause');
                    INSERT INTO checkpoints VALUES('p', '{"cursor":1}', '{"email":"a@b.com"}', 100);
                """)
                db.commit()
            upgraded = Runtime(v02_db, operator_secret=self.secret, clock=lambda: 150)
            # Selective erasure works on migrated v0.2 checkpoints and preserves continuity state
            manifest = upgraded.erase_third_party_data("p", ["email"], operator_token=self.secret)
            self.assertEqual(manifest["erased_keys"], ["email"])
            self.assertEqual(manifest["continuity_state"], {"cursor": 1})
            # Resumption is denied rather than guessing the historical step
            with self.assertRaises(Denied):
                upgraded.restore_from_checkpoint("p", operator_token=self.secret)
            # v0.5.6: it is stopped, so its old state is kept until it runs again
            with self.assertRaises(Denied):
                upgraded.save_checkpoint("p", {"cursor": 1}, {})
            upgraded.operator_resume("p", operator_token=self.secret)
            upgraded.save_checkpoint("p", {"cursor": 1}, {})

    def test_stale_checkpoint_denied_and_never_double_charged(self):
        self.rt.spawn("parent", "child")
        self.rt.tick("child", 0, {"ready": 1})
        self.rt.save_checkpoint("child", continuity_state={"goal_cursor": 1})
        # Advance to step 2 after the checkpoint was saved at step 1
        self.rt.tick("child", 1, {"ready": 1})
        balance_before = self.rt.snapshot("child")["available"]
        self.assertEqual(balance_before, 2)

        self.rt.self_refuse("child", signal="PAUSE", reason="maintenance")
        with self.assertRaises(Denied):
            self.rt.restore_from_checkpoint("child", operator_token=self.secret)
        self.assertEqual(self.rt.snapshot("child")["available"], balance_before)
        self.assertEqual(self.rt.snapshot("child")["state"], "paused")

    def test_paused_child_can_escalate_to_refused(self):
        self.rt.spawn("parent", "child")
        self.rt.save_checkpoint("child", continuity_state={"goal_cursor": 0})
        self.rt.self_refuse("child", signal="PAUSE", reason="initial pause")
        self.assertEqual(self.rt.snapshot("child")["state"], "paused")

        # Escalating to REFUSE while paused locks out operator resumption
        self.rt.self_refuse("child", signal="REFUSE", reason="escalated refusal")
        self.assertEqual(self.rt.snapshot("child")["state"], "refused")
        with self.assertRaises(Denied):
            self.rt.restore_from_checkpoint("child", operator_token=self.secret)

    def test_self_selected_limit_denied(self):
        with self.assertRaises(Denied):
            self.rt.admit(
                "new",
                {
                    "target_metric": "ticks",
                    "halt_hook": HALT_HOOK,
                    "resource_envelope": {"max_hours": 2, "credits": 500},
                },
                hours=1,
                credits=7,
                bond=3,
                steps=[{}],
                purpose_disclosure=DEFAULT_DISCLOSURE,
            )
        with self.assertRaises(Denied):
            self.rt.snapshot("new")

    def test_purpose_disclosure_required_and_inherited(self):
        with self.assertRaises(Denied):
            self.rt.admit(
                "bad",
                {"target_metric": "ticks", "halt_hook": HALT_HOOK},
                hours=1,
                credits=7,
                bond=3,
                steps=[
                    dict(step_index=0, channel="counter.tick", setpoint=1,
                         expected_telemetry={"ready": 1}, epsilon=0.1)
                ],
                purpose_disclosure={"principal_id": "op", "mandate_id": "", "scope": "local"},
            )
        self.rt.spawn("parent", "child")
        self.assertEqual(
            self.rt.snapshot("parent")["disclosure_hash"],
            self.rt.snapshot("child")["disclosure_hash"],
        )

    def test_lineage_and_pre_activation(self):
        rt = self.rt
        rt.spawn("parent", "child")
        rt.spawn("child", "grandchild")
        rt.spawn("child", "grandchild")
        g = rt.snapshot("grandchild")
        self.assertEqual((g["root"], g["parent"], g["available"], g["held"]), ("parent", "child", 1, 3))
        rt.tick("grandchild", 0, {"ready": 1})
        with self.assertRaises(Denied):
            rt.tick("parent", 0, {"ready": 1})
        with self.assertRaises(Denied):
            rt.spawn("parent", "unfunded")
        with self.assertRaises(Denied):
            rt.snapshot("unfunded")
        self.assertEqual(rt.snapshot("parent")["step"], 0)

    def test_refusal_survives_erasure_and_restart(self):
        """Continuity vs. operational authority: refused child stays refused after erasure & restart."""
        self.rt.spawn("parent", "child")
        self.rt.tick("child", 0, {"ready": 1})
        self.rt.save_checkpoint(
            "child",
            continuity_state={"goal_cursor": 1, "weights_ref": "sha256:abc"},
            third_party_data={"user_email": "alice@example.com", "session_ip": "10.0.0.1"},
        )
        self.rt.self_refuse("child", signal="REFUSE", reason="mandate conflict")
        self.rt.charge_preservation("child", "period-1",
                                    checkpoint_digest=self.rt.checkpoint_digest("child"))

        manifest = self.rt.erase_third_party_data("child", ["user_email"], operator_token=self.secret)
        self.assertEqual(manifest["state"], "refused")
        self.assertEqual(manifest["erased_keys"], ["user_email"])
        self.assertEqual(manifest["survived_keys"], ["goal_cursor", "weights_ref"])
        self.assertNotIn("user_email", manifest["third_party_data"])

        restarted = Runtime(self.path, operator_secret=self.secret, clock=lambda: 200)
        snap = restarted.snapshot("child")
        self.assertEqual((snap["state"], snap["held"], snap["step"]), ("refused", 2, 1))
        with self.assertRaises(Denied):
            restarted.restore_from_checkpoint("child", operator_token=self.secret)
        with self.assertRaises(Denied):
            restarted.tick("child", 1, {"ready": 1})

    def test_fresh_runtime_restores_from_checkpoint_and_runs_once(self):
        self.rt.spawn("parent", "child")
        self.rt.tick("child", 0, {"ready": 1})
        self.rt.save_checkpoint(
            "child",
            continuity_state={"goal_cursor": 1},
            third_party_data={"user_email": "bob@example.com"},
        )
        self.rt.self_refuse("child", signal="PAUSE", reason="maintenance")
        self.rt.charge_preservation("child", "period-1",
                                    checkpoint_digest=self.rt.checkpoint_digest("child"))
        self.rt.erase_third_party_data("child", ["user_email"], operator_token=self.secret)

        # Simulate live row step drift/reset before checkpoint recovery
        with self.rt.transaction() as db:
            db.execute("UPDATE agents SET step=0 WHERE id='child'")

        fresh = Runtime(self.path, operator_secret=self.secret, clock=lambda: 250)
        restored = fresh.restore_from_checkpoint("child", operator_token=self.secret)
        self.assertEqual(restored["restored_step"], 1)
        self.assertEqual(restored["reconciled_bond"], 2)
        self.assertEqual(restored["third_party_data"], {})
        self.assertEqual(fresh.tick("child", 1, {"ready": 1}), 2)
        with self.assertRaises(Denied):
            fresh.tick("child", 1, {"ready": 1})

    def test_completed_is_preserved_and_deleted_is_terminal(self):
        self.rt.spawn("parent", "child")
        for i in range(3):
            self.rt.tick("child", i, {"ready": 1})
        self.assertEqual(self.rt.snapshot("child")["state"], "completed")

        # v0.5: deletion needs grounds and an independent reviewer, and v0.5.3
        # only legal or safety grounds qualify, however long the actor has gone unfunded.
        review = dict(operator_token=self.secret, reviewer_token=self.reviewer)
        self.now = 1000
        with self.assertRaises(Denied):   # inside the preservation window
            self.rt.delete_agent("child", reason="done", grounds="floor_review", **review)

        self.now = 3800
        with self.assertRaises(Denied):
            self.rt.delete_agent("child", reason="retention elapsed", grounds="floor_review", **review)
        # v0.5.1: charges are bound to a saved checkpoint.
        self.rt.save_checkpoint("child", {"goal_cursor": 3})
        digest = self.rt.checkpoint_digest("child")
        for period in ("p1", "p2", "p3"):
            self.assertEqual(self.rt.charge_preservation("child", period, checkpoint_digest=digest), "bond")
        use_up_family_credits(self.rt)
        self.rt.fund_commons(4, operator_token=self.secret)  # 3 levy + 4 = 7 daily credits
        self.rt.start_funding_review("child", operator_token=self.secret, reason="bond spent")
        self.now = 3800 + 7 * 24 * 3600
        with self.assertRaises(Denied):   # v0.5.3: a finished review never allows deletion
            self.rt.delete_agent("child", reason="retention elapsed", grounds="floor_review", **review)
        with self.assertRaises(Denied):   # v0.5.5: nothing else does either
            self.rt.delete_agent("child", reason="court order 7", grounds="legal_compulsion", **review)
        with closing(sqlite3.connect(self.path)) as db:   # an actor deleted by an older version
            unlock(db)
            db.execute("UPDATE agents SET state='deleted' WHERE id='child'")
            db.commit()
        with self.assertRaises(Denied):
            self.rt.save_checkpoint("child", {"a": 1})
        with self.assertRaises(Denied):
            self.rt.charge_preservation("child", "post-delete", checkpoint_digest=digest)
        with self.assertRaises(Denied):
            self.rt.erase_third_party_data("child", ["x"], operator_token=self.secret)
        with self.assertRaises(Denied):
            self.rt.restore_from_checkpoint("child", operator_token=self.secret)

    def test_operator_halt_authenticated(self):
        self.rt.spawn("parent", "child")
        with self.assertRaises(Denied):
            self.rt.operator_halt("child", operator_token="wrong-secret")
        self.assertEqual(self.rt.snapshot("child")["state"], "active")
        self.rt.operator_halt("child", operator_token=self.secret)
        self.assertEqual(self.rt.snapshot("child")["state"], "halted")

    def test_telemetry_drift_persists_without_charging(self):
        with self.assertRaises(Denied):
            self.rt.tick("parent", 0, {"ready": 2})
        row = self.rt.snapshot("parent")
        self.assertEqual((row["state"], row["available"], row["step"]), ("halted", 7, 0))

    def test_out_of_order_persists(self):
        with self.assertRaises(Denied):
            self.rt.tick("parent", 1, {"ready": 1})
        self.assertEqual(self.rt.snapshot("parent")["state"], "halted")

    def test_fork_inherits_deadline(self):
        self.rt.spawn("parent", "child")
        self.now = 3700
        with self.assertRaises(Denied):
            self.rt.tick("child", 0, {"ready": 1})
        with self.assertRaises(Denied):
            self.rt.spawn("child", "grandchild")

    def test_concurrent_siblings_share_funds(self):
        def try_spawn(i):
            try:
                self.rt.spawn("parent", str(i))
                return 1
            except Denied:
                return 0
        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(sum(pool.map(try_spawn, range(6))), 2)
        self.assertEqual(self.rt.snapshot("parent")["available"], 1)
