"""SG01 & SG02 tests: durable commit, crash-point invariance, recovery, replay, and planted faults."""
from __future__ import annotations

from dataclasses import replace
from fractions import Fraction as F
from pathlib import Path
import sqlite3
import tempfile
import unittest

from stage_b.verification import PanelVote
from stage_f.coupling import HolonTree
from stage_f.holon import CaseKind, Holon, NodeRoundInput, SHORTAGES
from stage_f.ledger import RootCheckpoint
from stage_g.codec import (
    ReferralRecord,
    ReferralStatus,
    ReferralTrigger,
    canonical_digest_g,
    dumps,
    loads,
    verify_audit_chain,
)
from stage_g.faults import StageGFaults
from stage_g.recovery import RecoveryError, lookup_replay, recover_host
from stage_g.storage import CrashInjected, DurableSync, HostStore
from tests.stage_f_fixtures import commons, person, recognize


def _pv(a: str, b: str):
    return (PanelVote(a, True), PanelVote(b, True))


def _auth(*panels):
    return {v.member_id for p in panels for v in p}


def _make_tree_and_inputs():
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


def _make_referral(ref_id: str, case_id: str, round_num: int, due: int, status: ReferralStatus) -> ReferralRecord:
    digest = canonical_digest_g({"case_id": case_id, "round": round_num, "due": due})
    return ReferralRecord(
        referral_id=ref_id,
        case_id=case_id,
        node_id="sib",
        trigger=ReferralTrigger.PANEL_EXHAUSTED,
        as_of_round=round_num,
        due_after_round=due,
        barred_snapshot=("SBP1", "SBP2"),
        recipient_id="ext_panel" if status is not ReferralStatus.ESCALATION_UNROUTABLE else None,
        status=status,
        referral_digest=digest,
    )


class SG01DurableCommitTests(unittest.TestCase):
    def test_clean_multi_round_commit_and_cold_boot_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "host.sqlite3"
            cp = Path(tmp) / "external_checkpoint.json"
            store = HostStore(db, cp)
            try:
                tree, x = _make_tree_and_inputs()
                recognize(tree, x)
                r1 = tree.run_round(1, x, transaction_id="txn-1")
                cp1 = store.commit_round(tree)
                self.assertEqual(cp1, tree.checkpoint())
                self.assertEqual(store.read_checkpoint(tree.topology.version, tree.topology.root_id), cp1)

                # Post-round order persisted durably before round 2
                s_cid = next(c for c in r1.nodes["sib"].open_cases if c.kind in SHORTAGES).case_id
                sib_p = _pv("SBP1", "SBP2")
                tree.issue_panel_order(
                    "ord_sib", s_cid, {("sib", "sx"): F(1, 2), ("sib", "sy"): F(3, 2)},
                    "shift", sib_p, _auth(sib_p), 2, 4,
                )
                store.persist_side_state(tree, "order_issued", {"order_id": "ord_sib"})

                r2 = tree.run_round(2, x, transaction_id="txn-2")
                cut_cid = next(c for c in r2.nodes["sib"].open_cases if c.kind is CaseKind.REALLOCATION_CUT).case_id
                ref = _make_referral("ref-r2", cut_cid, 2, 2, ReferralStatus.PENDING_DISPATCH)
                cp2 = store.commit_round(tree, referrals=[ref])
                self.assertEqual(cp2, tree.checkpoint())

                # Simulated power loss under clean sync loses nothing
                store.simulate_power_loss()
                rec = recover_host(lambda: _make_tree_and_inputs()[0], store)
                self.assertFalse(rec.reconciled_sidecar)
                self.assertEqual(rec.checkpoint, cp2)
                self.assertEqual(rec.tree.state.digest(), tree.state.digest())
                self.assertEqual(rec.tree.state.report, r2)
                self.assertEqual(rec.pending_referrals, (ref,))
                self.assertEqual(verify_audit_chain(store.load_audit_chain()), [])

                # Cold-boot exact retry returns stored RoundReport without state change
                replayed = lookup_replay(store, rec.tree, 2, x, "txn-2")
                self.assertEqual(replayed, r2)
                self.assertEqual(rec.tree.state.digest(), tree.state.digest())
            finally:
                store.close()

    def test_crash_points_before_publish_mid_write_and_after_publish(self):
        for point in ("before_publish", "mid_write", "after_publish"):
            with self.subTest(crash_point=point), tempfile.TemporaryDirectory() as tmp:
                db = Path(tmp) / "host.sqlite3"
                cp = Path(tmp) / "external_checkpoint.json"
                store = HostStore(db, cp)
                try:
                    tree, x = _make_tree_and_inputs()
                    recognize(tree, x)
                    tree.run_round(1, x, transaction_id="txn-1")
                    cp1 = store.commit_round(tree)
                    r1_digest = tree.state.digest()

                    r2 = tree.run_round(2, x, transaction_id="txn-2")
                    r2_digest = tree.state.digest()
                    cp2 = tree.checkpoint()
                    ref = _make_referral("ref-crash", "sib:short:r2", 2, 2, ReferralStatus.PENDING_DISPATCH)

                    def hook(stage: str) -> None:
                        if stage == point:
                            raise CrashInjected(f"boom at {stage}")

                    with self.assertRaises(CrashInjected):
                        store.commit_round(tree, referrals=[ref], crash_hook=hook)

                    # Cold boot into a fresh store + fresh HolonTree
                    store.close()
                    store = HostStore(db, cp)
                    rec = recover_host(lambda: _make_tree_and_inputs()[0], store)

                    if point in ("before_publish", "mid_write"):
                        # Clean rollback to round 1; no orphan referral
                        self.assertFalse(rec.reconciled_sidecar)
                        self.assertEqual(rec.checkpoint, cp1)
                        self.assertEqual(rec.tree.state.round_num, 1)
                        self.assertEqual(rec.tree.state.digest(), r1_digest)
                        self.assertEqual(rec.pending_referrals, ())
                    else:
                        # after_publish: round 2 committed in DB, sidecar caught up to round 2
                        self.assertTrue(rec.reconciled_sidecar)
                        self.assertEqual(rec.checkpoint, cp2)
                        self.assertEqual(store.read_checkpoint(), cp2)
                        self.assertEqual(rec.tree.state.round_num, 2)
                        self.assertEqual(rec.tree.state.digest(), r2_digest)
                        self.assertEqual(rec.tree.state.report, r2)
                        self.assertEqual(rec.pending_referrals, (ref,))
                        # Second recovery is now clean without catch-up
                        rec2 = recover_host(lambda: _make_tree_and_inputs()[0], store)
                        self.assertFalse(rec2.reconciled_sidecar)
                        self.assertEqual(rec2.checkpoint, cp2)
                finally:
                    store.close()

    def test_sg01_planted_fault_publish_child_before_root_caught_on_mid_write_crash(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "host.sqlite3"
            cp = Path(tmp) / "external_checkpoint.json"
            store = HostStore(db, cp, faults=StageGFaults.only("publish_child_before_root"))
            try:
                tree, x = _make_tree_and_inputs()
                recognize(tree, x)
                tree.run_round(1, x, transaction_id="txn-1")
                store.commit_round(tree)

                tree.run_round(2, x, transaction_id="txn-2")
                with self.assertRaises(CrashInjected):
                    store.commit_round(tree, crash_hook=lambda s: (_ for _ in ()).throw(CrashInjected(s)) if s == "mid_write" else None)

                # Orphan child rows were flushed prematurely -> cold boot must detect and fail closed
                store.close()
                clean_store = HostStore(db, cp)
                try:
                    with self.assertRaises(RecoveryError):
                        recover_host(lambda: _make_tree_and_inputs()[0], clean_store)
                finally:
                    clean_store.close()
            finally:
                store.close()

    def test_sg01_planted_fault_skip_durable_sync_loses_round_on_power_loss(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "host.sqlite3"
            cp = Path(tmp) / "external_checkpoint.json"
            sync = DurableSync(db, cp)
            store = HostStore(db, cp, faults=StageGFaults.only("skip_durable_sync"), sync=sync)
            try:
                tree, x = _make_tree_and_inputs()
                recognize(tree, x)
                tree.run_round(1, x, transaction_id="txn-1")
                store.commit_round(tree)
                self.assertTrue(sync.db_dirty)
                self.assertTrue(sync.checkpoint_dirty)

                store.simulate_power_loss()
                rec = recover_host(lambda: _make_tree_and_inputs()[0], store)
                # Unsynced round 1 vanished on power loss (reverted to round 0)
                self.assertIsNone(rec.tree.state.round_num)
                self.assertEqual(rec.checkpoint.seq, 0)
            finally:
                store.close()

    def test_sg01_planted_fault_advance_checkpoint_before_commit_caught_on_mid_write_crash(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "host.sqlite3"
            cp = Path(tmp) / "external_checkpoint.json"
            store = HostStore(db, cp, faults=StageGFaults.only("advance_checkpoint_before_commit"))
            try:
                tree, x = _make_tree_and_inputs()
                recognize(tree, x)
                tree.run_round(1, x, transaction_id="txn-1")
                store.commit_round(tree)

                tree.run_round(2, x, transaction_id="txn-2")
                with self.assertRaises(CrashInjected):
                    store.commit_round(tree, crash_hook=lambda s: (_ for _ in ()).throw(CrashInjected(s)) if s == "mid_write" else None)

                # External sidecar advanced to round 2 while DB rolled back to round 1 -> RecoveryError!
                store.close()
                clean_store = HostStore(db, cp)
                try:
                    with self.assertRaises(RecoveryError):
                        recover_host(lambda: _make_tree_and_inputs()[0], clean_store)
                finally:
                    clean_store.close()
            finally:
                store.close()


class SG02RecoveryAndReplayTests(unittest.TestCase):
    def test_mutated_retry_rejected_clean_and_accepted_under_fault(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "host.sqlite3"
            cp = Path(tmp) / "external_checkpoint.json"
            store = HostStore(db, cp)
            try:
                tree, x = _make_tree_and_inputs()
                recognize(tree, x)
                r1 = tree.run_round(1, x, transaction_id="txn-1")
                store.commit_round(tree)

                rec = recover_host(lambda: _make_tree_and_inputs()[0], store)
                # Mutated transaction_id rejected
                with self.assertRaises(ValueError):
                    lookup_replay(store, rec.tree, 1, x, "txn-different")
                # Mutated input payload rejected
                x_mut = dict(x)
                x_mut["root"] = replace(x["root"], shock=F(-1))
                with self.assertRaises(ValueError):
                    lookup_replay(store, rec.tree, 1, x_mut, "txn-1")
                # Out-of-sequence round rejected
                with self.assertRaises(ValueError):
                    lookup_replay(store, rec.tree, 3, x, "txn-3")

                # Under SG02 planted fault `accept_mutated_retry`, mutated retry erroneously succeeds
                faulty = lookup_replay(
                    store, rec.tree, 1, x_mut, "txn-1",
                    faults=StageGFaults.only("accept_mutated_retry"),
                )
                self.assertEqual(faulty, r1)
            finally:
                store.close()

    def test_tampered_ledger_and_truncated_db_fail_closed_and_bypassed_under_fault(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "host.sqlite3"
            cp = Path(tmp) / "external_checkpoint.json"
            store = HostStore(db, cp)
            try:
                tree, x = _make_tree_and_inputs()
                recognize(tree, x)
                tree.run_round(1, x, transaction_id="txn-1")
                store.commit_round(tree)
                tree.run_round(2, x, transaction_id="txn-2")
                store.commit_round(tree)
                store.close()

                # Tamper with a child ledger record inside last_snapshot_json (simulating history rewrite)
                conn = sqlite3.connect(str(db))
                snap = loads(conn.execute("SELECT value FROM meta WHERE key='last_snapshot_json'").fetchone()[0])
                sub_recs = list(snap["state"].records["sub"])
                tampered_payload = dict(sub_recs[-1].payload)
                tampered_payload["delivered_total"] = F(999)
                sub_recs[-1] = replace(sub_recs[-1], payload=tampered_payload)
                new_recs = dict(snap["state"].records)
                new_recs["sub"] = tuple(sub_recs)
                snap["state"] = replace(snap["state"], records=new_recs)
                conn.execute("UPDATE meta SET value=? WHERE key='last_snapshot_json'", (dumps(snap),))
                conn.commit()
                conn.close()

                reopened = HostStore(db, cp)
                try:
                    # Clean recovery catches tampering and fails closed
                    with self.assertRaises(RecoveryError):
                        recover_host(lambda: _make_tree_and_inputs()[0], reopened)
                    # Planted fault `skip_boot_chain_verification` erroneously accepts tampered state
                    rec_fault = recover_host(
                        lambda: _make_tree_and_inputs()[0],
                        reopened,
                        faults=StageGFaults.only("skip_boot_chain_verification"),
                    )
                    self.assertEqual(rec_fault.tree.state.round_num, 2)
                finally:
                    reopened.close()
            finally:
                if store._conn is not None:
                    store.close()

    def test_sidecar_lag_greater_than_one_round_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "host.sqlite3"
            cp = Path(tmp) / "external_checkpoint.json"
            store = HostStore(db, cp)
            try:
                tree, x = _make_tree_and_inputs()
                recognize(tree, x)
                tree.run_round(1, x, transaction_id="txn-1")
                store.commit_round(tree)
                cp1_bytes = cp.read_bytes()
                tree.run_round(2, x, transaction_id="txn-2")
                store.commit_round(tree)
                tree.run_round(3, x, transaction_id="txn-3")
                store.commit_round(tree)

                # Roll external sidecar back by 2 rounds (seq=1 vs db_round=3) -> must fail closed
                cp.write_bytes(cp1_bytes)
                with self.assertRaises(RecoveryError):
                    recover_host(lambda: _make_tree_and_inputs()[0], store)
            finally:
                store.close()

    def test_tampered_host_audit_chain_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "host.sqlite3"
            cp = Path(tmp) / "external_checkpoint.json"
            store = HostStore(db, cp)
            try:
                tree, x = _make_tree_and_inputs()
                recognize(tree, x)
                tree.run_round(1, x, transaction_id="txn-1")
                store.commit_round(tree)
                store.close()

                conn = sqlite3.connect(str(db))
                row = conn.execute("SELECT seq, entry_json FROM host_audit ORDER BY seq DESC LIMIT 1").fetchone()
                entry = loads(row[1])
                tampered = replace(entry, kind="tampered_kind")
                conn.execute("UPDATE host_audit SET entry_json=? WHERE seq=?", (dumps(tampered), row[0]))
                conn.commit()
                conn.close()

                reopened = HostStore(db, cp)
                try:
                    with self.assertRaises(RecoveryError):
                        recover_host(lambda: _make_tree_and_inputs()[0], reopened)
                finally:
                    reopened.close()
            finally:
                if store._conn is not None:
                    store.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
