"""Regression tests for the three Stage G v0.2 host-layer blockers:
1. Checkpoint recovery after a failed write.
2. External anchoring for post-round decision journals.
3. Non-blocking cold boot with durable pending referrals during transport outages.
"""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stage_f.coupling import HolonTree
from stage_f.holon import Holon, NodeRoundInput
from stage_g.codec import ReferralRecord, ReferralStatus, ReferralTrigger
from stage_g.host import StageGHost
from stage_g.recovery import RecoveryError
from tests.stage_f_fixtures import commons, person, recognize


def _make_tree():
    sub = Holon("sub")
    child = Holon("child", (sub,), commons(100, flow=3))
    sib = Holon("sib", (), commons(100, flow=2))
    root = Holon("root", (child, sib), commons(100, flow=6))
    tree = HolonTree(root)
    x = {
        "sub": NodeRoundInput((person("a", 2, 0, 0), person("b", 2, 0, 0))),
        "child": NodeRoundInput((person("c", 2, 0, 0),)),
        "sib": NodeRoundInput((person("sx", 2, 0, 0), person("sy", 2, 0, 0))),
        "root": NodeRoundInput((person("r0", 2, 0, 0),)),
    }
    return tree, x


class StageGHostBlockersTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = Path(tempfile.mkdtemp(prefix="stage_g_blockers_"))
        self.db_path = self.tmpdir / "host.sqlite3"
        self.cp_path = self.tmpdir / "checkpoint.json"

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_1_checkpoint_recovery_after_failed_write(self) -> None:
        """Failed write_checkpoint cleans up .tmp, preserves prior checkpoint, and recovers on cold boot."""
        host = StageGHost.open(
            lambda: _make_tree()[0], self.db_path, self.cp_path, authorized_roster=("r1", "r2")
        )
        _, x = _make_tree()
        recognize(host.tree, x)
        host.persist_recognition()
        host.run_round(1, x)
        cp1 = host.store.read_checkpoint()
        self.assertIsNotNone(cp1)
        self.assertEqual(cp1.seq, 1)

        # Fail os.replace during round 2 checkpoint export
        with mock.patch("stage_g.storage.os.replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                host.run_round(2, x)

        tmp_path = self.cp_path.with_name(self.cp_path.name + ".tmp")
        self.assertFalse(tmp_path.exists(), "partial .tmp sidecar must be cleaned up on failed write")
        cp_after_fail = host.store.read_checkpoint()
        self.assertEqual(cp_after_fail, cp1)
        host.close()

        # Plant a stale corrupt .tmp file to verify cold boot cleans it up
        tmp_path.write_bytes(b"{corrupt partial write")

        reopened = StageGHost.open(
            lambda: _make_tree()[0], self.db_path, self.cp_path, authorized_roster=("r1", "r2")
        )
        try:
            self.assertFalse(tmp_path.exists())
            self.assertTrue(reopened.recovered.reconciled_sidecar)
            self.assertEqual(reopened.checkpoint.seq, 2)
            cp2 = reopened.store.read_checkpoint()
            self.assertEqual(cp2.seq, 2)
            self.assertEqual(cp2.head_hash, reopened.checkpoint.head_hash)
        finally:
            reopened.close()

    def test_2_external_anchoring_for_post_round_decision_journals(self) -> None:
        """Post-round decisions anchor audit_seq/audit_head_hash externally and detect DB rollback."""
        host = StageGHost.open(
            lambda: _make_tree()[0], self.db_path, self.cp_path, authorized_roster=("r1", "r2")
        )
        _, x = _make_tree()
        recognize(host.tree, x)
        host.persist_recognition()
        host.run_round(1, x)
        _, audit_seq_r1, _ = host.store.read_checkpoint_anchor()
        self.assertIsNotNone(audit_seq_r1)
        self.assertGreater(audit_seq_r1, 0)

        host.close()
        db_backup = self.tmpdir / "host_r1.sqlite3"
        shutil.copy2(self.db_path, db_backup)

        host2 = StageGHost.open(
            lambda: _make_tree()[0], self.db_path, self.cp_path, authorized_roster=("r1", "r2")
        )
        entry = host2.persist_recognition(note="post_round_decision_1")
        _, audit_seq_r2, audit_hash_r2 = host2.store.read_checkpoint_anchor()
        self.assertEqual(audit_seq_r2, entry.seq)
        self.assertEqual(audit_hash_r2, entry.entry_hash)
        self.assertGreater(audit_seq_r2, audit_seq_r1)
        host2.close()

        shutil.copy2(db_backup, self.db_path)
        for suffix in ("-wal", "-shm"):
            p = Path(str(self.db_path) + suffix)
            if p.exists():
                p.unlink()

        with self.assertRaises(RecoveryError) as ctx:
            StageGHost.open(
                lambda: _make_tree()[0], self.db_path, self.cp_path, authorized_roster=("r1", "r2")
            )
        self.assertIn("decision-journal anchor", str(ctx.exception))

    def test_3_non_blocking_cold_boot_during_transport_outage(self) -> None:
        """Cold boot succeeds with durable pending referrals when external transport is down."""
        host = StageGHost.open(
            lambda: _make_tree()[0],
            self.db_path,
            self.cp_path,
            authorized_roster=("r1", "r2"),
            external_recipients=("ext1",),
        )
        _, x = _make_tree()
        recognize(host.tree, x)
        host.persist_recognition()
        host.run_round(1, x)

        ref = ReferralRecord(
            referral_id="ref-outage-1",
            case_id="case-outage-1",
            node_id="child",
            trigger=ReferralTrigger.PANEL_EXHAUSTED,
            as_of_round=1,
            due_after_round=3,
            barred_snapshot=("r1", "r2"),
            recipient_id="ext1",
            status=ReferralStatus.PENDING_DISPATCH,
            referral_digest="a" * 64,
        )
        host.store.persist_side_state(
            host.tree,
            "referral_queued_test",
            {"referral_id": ref.referral_id},
            referrals=[ref],
        )
        host.close()

        def failing_transport(_ref):
            raise ConnectionError("external transport unreachable")

        booted = StageGHost.open(
            lambda: _make_tree()[0],
            self.db_path,
            self.cp_path,
            authorized_roster=("r1", "r2"),
            external_recipients=("ext1",),
            transport=failing_transport,
        )
        try:
            self.assertIsInstance(booted.boot_dispatch_error, ConnectionError)
            pending = booted.store.load_referrals(status=ReferralStatus.PENDING_DISPATCH)
            self.assertEqual(len(pending), 1)
            self.assertEqual(pending[0].referral_id, "ref-outage-1")

            delivered = []
            booted.referrals.transport = delivered.append
            drained = booted.referrals.dispatch_pending(current_round=1)
            self.assertEqual(len(drained), 1)
            self.assertEqual(len(delivered), 1)
            self.assertEqual(
                len(booted.store.load_referrals(status=ReferralStatus.PENDING_DISPATCH)), 0
            )
            self.assertEqual(
                len(booted.store.load_referrals(status=ReferralStatus.DISPATCHED)), 1
            )
        finally:
            booted.close()


if __name__ == "__main__":
    unittest.main()
