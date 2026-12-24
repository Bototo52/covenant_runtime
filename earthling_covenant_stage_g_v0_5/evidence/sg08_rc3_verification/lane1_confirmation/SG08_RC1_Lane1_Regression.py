"""Run from an extracted RC1 root with python3 -B SG08_RC1_Lane1_Regression.py."""
from fractions import Fraction as F
from pathlib import Path
import sqlite3
import tempfile
import unittest

from stage_b.verification import PanelVote
from stage_g.host import StageGHost
from stage_g.recovery import RecoveryError
from stage_g.storage import StorageError
from stage_g.ecology import SG08Error, compute_scope_for_commons, compute_sg08_payload_digest
from tests.test_stage_g_sg08 import _handoff_tree

REFUSAL = (RecoveryError, SG08Error, StorageError)


def votes(start, yes, n=3):
    return tuple(PanelVote("J"+str(start+i), i < yes) for i in range(n))


class InitialBallots(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name)/"state.db"
        self.h = None
        self.addCleanup(self.close)
        self.reopen()
        self.h.run_round(1, {})
        self.attest("donor", F(3))

    def close(self):
        if self.h is not None:
            self.h.close()
            self.h = None

    def reopen(self):
        self.close()
        self.h = StageGHost.open(_handoff_tree, self.db, Path(self.tmp.name)/"cp",
                                 tuple(f"J{i}" for i in range(24)))

    def attest(self, donor, amount):
        purpose = "sg08_authorize_replenishment"
        payload = dict(replenishment_id="aid", physical_id="phys:root", target_pool="live_stock",
                       amount=str(amount), target_round=2, evidence_digest="ev",
                       scope_digest=compute_scope_for_commons(self.h.tree, "root")[2])
        self.h.record_sg08_attestation(donor, purpose, "phys:root", "ev",
                                       compute_sg08_payload_digest(purpose, payload), 1)

    def submit(self, panel, donor="donor", amount=F(3), hook=None):
        return self.h.authorize_live_replenishment("aid", "root", amount, 2, donor, "ev", panel,
                                                  crash_hook=hook)

    def reject(self):
        with self.assertRaisesRegex(SG08Error, "below_quorum"):
            self.submit(votes(1, 1))

    def record(self):
        return self.h.ecology_status()["replenishments"].get("aid")

    def test_valid_control_and_replay(self):
        self.submit(votes(5, 2))
        first = self.h.run_round(2, {})
        self.reopen()
        self.assertEqual(first, self.h.run_round(2, {}))
        self.assertEqual(self.record().credited_amount, "3")
        self.assertEqual(self.h.verify_host(), [])

    def test_failed_vote_cannot_pay(self):
        self.reject()
        self.reopen()
        self.h.run_round(2, {})
        self.assertEqual(self.h.ecology_status()["accounting"]["r2:root"].credited_live_aid, "0")
        self.assertEqual(self.h.verify_host(), [])

    def test_failed_vote_durable(self):
        before = self.h.store.last_audit_entry().seq
        self.reject()
        self.reopen()
        self.assertEqual(self.h.store.last_audit_entry().seq, before+1)
        r = self.record()
        self.assertIsNotNone(r)
        self.assertNotEqual(r.status, "confirmed")
        self.assertFalse(r.authorized_voters)
        self.assertFalse(r.ballot_history[0].approved)
        self.assertEqual(r.ballot_history[0].no_voters, ("J2","J3"))

    def test_fail_tie_then_approve(self):
        self.reject()
        self.reopen()
        with self.assertRaises(SG08Error):
            self.submit(votes(8,2,4))
        self.reopen()
        self.submit(votes(5,2))
        self.h.run_round(2,{})
        self.reopen()
        r = self.record()
        self.assertEqual(r.credited_amount, "3")
        self.assertEqual(r.original_yes_voters, ("J5","J6"))
        self.assertEqual(r.original_no_voters, ("J7",))
        self.assertEqual([(b.seq,b.approved,b.no_voters) for b in r.ballot_history],
                         [(1,False,("J2","J3")), (2,False,("J10","J11")), (3,True,("J7",))])
        self.assertEqual(self.h.verify_host(), [])

    def test_failure_crash_boundaries(self):
        for phase in ("before_publish","mid_write","after_publish"):
            with self.subTest(phase=phase):
                def crash(point):
                    if point == phase:
                        raise InterruptedError(phase)
                try:
                    self.submit(votes(1,1), hook=crash)
                except InterruptedError:
                    pass
                except SG08Error as exc:
                    self.fail(f"Failed vote never reached {phase}: {exc}")
                else:
                    self.fail("No interruption")
                self.reopen()
                self.assertEqual(self.record() is not None, phase=="after_publish")
                self.assertEqual(self.h.verify_host(), [])

    def test_missing_physical_map(self):
        self.close()
        conn = sqlite3.connect(self.db)
        try:
            with conn:
                self.assertEqual(conn.execute("DELETE FROM meta WHERE key='sg08_physical_ids_json'").rowcount,1)
        finally:
            conn.close()
        with self.assertRaises(REFUSAL):
            self.reopen()

    def test_missing_map_direct_recovery(self):
        from stage_g.recovery import recover_host
        with sqlite3.connect(self.db) as conn:
            conn.execute("DELETE FROM meta WHERE key='sg08_physical_ids_json'")
        conn.close()
        with self.assertRaises(REFUSAL):
            recover_host(_handoff_tree, self.h.store)

    def test_missing_map_before_lock(self):
        def remove(phase):
            if phase == "before_publish":
                with sqlite3.connect(self.db) as conn:
                    conn.execute("DELETE FROM meta WHERE key='sg08_physical_ids_json'")
                conn.close()
        before = self.h.store.last_audit_entry().seq
        with self.assertRaises(REFUSAL):
            self.submit(votes(5,2), hook=remove)
        self.assertEqual(self.h.store.last_audit_entry().seq, before)

    def test_no_rebind_on_retry(self):
        # Proposed same-ID rule for preserving the identity of failed attempts.
        self.reject()
        self.attest("other",F(4))
        with self.assertRaises(SG08Error):
            self.submit(votes(5,2), "other", F(4))

if __name__ == "__main__":
    unittest.main(verbosity=2)
