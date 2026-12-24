"""Additional Stage G v0.1 host integration and edge-case tests."""
from __future__ import annotations

from dataclasses import replace
from fractions import Fraction as F
from pathlib import Path
import tempfile
import unittest

from stage_b.verification import PanelVote
from stage_f.coupling import ContinuityException, HolonTree
from stage_f.holon import CaseKind, Holon, NodeRoundInput, SHORTAGES
from stage_g.codec import ReferralStatus, ReferralTrigger, verify_audit_chain
from stage_g.host import StageGHost
from stage_g.referrals import InMemoryTransport, ReferralError
from stage_g.storage import CrashInjected
from tests.stage_g_test_helpers import attest_approve_effect, attest_exception, attest_register_loss, host_recognize
from tests.stage_f_fixtures import commons, person, recognize


def _pv(a: str, b: str):
    return (PanelVote(a, True), PanelVote(b, True))


def _auth(*panels):
    return {v.member_id for p in panels for v in p}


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


class StageGHostIntegrationTests(unittest.TestCase):
    def test_unroutable_fail_closed_then_reroutes_when_recipient_configured(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "host.sqlite3"
            cp = Path(tmp) / "checkpoint.json"
            transport = InMemoryTransport()
            sib_p = _pv("SBP1", "SBP2")
            # Zero external recipients configured (or only barred panelist configured)
            host = StageGHost.open(
                lambda: _make_tree()[0],
                db,
                cp,
                authorized_roster=_auth(sib_p),
                external_recipients=("SBP1",),
                transport=transport,
            )
            try:
                _, x = _make_tree()
                host_recognize(host, x)
                r1 = host.run_round(1, x, transaction_id="txn-1")
                s_cid = next(c for c in r1.nodes["sib"].open_cases if c.kind in SHORTAGES).case_id
                host.issue_panel_order(
                    "ord_sib", s_cid, {("sib", "sx"): F(1, 2), ("sib", "sy"): F(3, 2)},
                    "shift", sib_p, _auth(sib_p), 2, 4,
                )
                r2 = host.run_round(2, x, transaction_id="txn-2")
                cut_cid = next(c for c in r2.nodes["sib"].open_cases if c.kind is CaseKind.REALLOCATION_CUT).case_id

                # Must persist ESCALATION_UNROUTABLE without dispatching
                refs = host.store.load_referrals()
                self.assertEqual(len(refs), 1)
                self.assertIs(refs[0].status, ReferralStatus.ESCALATION_UNROUTABLE)
                self.assertIsNone(refs[0].recipient_id)
                self.assertEqual(refs[0].due_after_round, 2)
                self.assertEqual(transport.sent, [])

                # Cannot acknowledge an unroutable referral
                with self.assertRaises(ReferralError):
                    host.acknowledge_referral(refs[0].referral_id, "EXT_LATE", refs[0].referral_digest)

                # Adding an eligible external recipient routes a new PENDING_DISPATCH -> DISPATCHED referral
                new_refs = host.update_external_recipients(("SBP1", "EXT_LATE"))
                self.assertEqual(len(new_refs), 1)
                self.assertEqual(new_refs[0].recipient_id, "EXT_LATE")
                self.assertEqual(len(transport.sent), 1)
                self.assertEqual(transport.sent[0].recipient_id, "EXT_LATE")
                self.assertEqual(host.verify_host(), [])
            finally:
                host.close()

    def test_after_publish_crash_drains_pending_outbox_on_cold_boot(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "host.sqlite3"
            cp = Path(tmp) / "checkpoint.json"
            transport1 = InMemoryTransport()
            sib_p = _pv("SBP1", "SBP2")
            host = StageGHost.open(
                lambda: _make_tree()[0],
                db,
                cp,
                authorized_roster=_auth(sib_p),
                external_recipients=("EXT_1",),
                transport=transport1,
            )
            try:
                _, x = _make_tree()
                host_recognize(host, x)
                r1 = host.run_round(1, x, transaction_id="txn-1")
                s_cid = next(c for c in r1.nodes["sib"].open_cases if c.kind in SHORTAGES).case_id
                host.issue_panel_order(
                    "ord_sib", s_cid, {("sib", "sx"): F(1, 2), ("sib", "sy"): F(3, 2)},
                    "shift", sib_p, _auth(sib_p), 2, 4,
                )
                # Crash at after_publish: DB committed round 2 + PENDING_DISPATCH referral,
                # but sidecar export and external dispatch never ran!
                with self.assertRaises(CrashInjected):
                    host.run_round(
                        2, x, transaction_id="txn-2",
                        crash_hook=lambda s: (_ for _ in ()).throw(CrashInjected(s)) if s == "after_publish" else None,
                    )
                self.assertEqual(transport1.sent, [])
            finally:
                host.close()

            # Cold boot: reconciles sidecar AND automatically dispatches the pending referral!
            transport2 = InMemoryTransport()
            reopened = StageGHost.open(
                lambda: _make_tree()[0],
                db,
                cp,
                authorized_roster=_auth(sib_p),
                external_recipients=("EXT_1",),
                transport=transport2,
            )
            try:
                self.assertTrue(reopened.recovered.reconciled_sidecar)
                self.assertEqual(len(reopened.recovered.pending_referrals), 1)
                self.assertEqual(len(transport2.sent), 1)
                self.assertEqual(transport2.sent[0].recipient_id, "EXT_1")
                # Status is now DISPATCHED in DB
                all_refs = reopened.store.load_referrals()
                self.assertEqual(len(all_refs), 1)
                self.assertIs(all_refs[0].status, ReferralStatus.DISPATCHED)
                self.assertEqual(reopened.verify_host(), [])
            finally:
                reopened.close()

    def test_transport_failure_keeps_outbox_durable_and_drains_on_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "host.sqlite3"
            cp = Path(tmp) / "checkpoint.json"
            transport = InMemoryTransport(fail_next=1)
            sib_p = _pv("SBP1", "SBP2")
            host = StageGHost.open(
                lambda: _make_tree()[0],
                db,
                cp,
                authorized_roster=_auth(sib_p),
                external_recipients=("EXT_1",),
                transport=transport,
            )
            try:
                _, x = _make_tree()
                host_recognize(host, x)
                r1 = host.run_round(1, x, transaction_id="txn-1")
                s_cid = next(c for c in r1.nodes["sib"].open_cases if c.kind in SHORTAGES).case_id
                host.issue_panel_order(
                    "ord_sib", s_cid, {("sib", "sx"): F(1, 2), ("sib", "sy"): F(3, 2)},
                    "shift", sib_p, _auth(sib_p), 2, 4,
                )
                with self.assertRaises(RuntimeError):
                    host.run_round(2, x, transaction_id="txn-2")

                # Round 2 IS durably committed; referral stays PENDING_DISPATCH
                self.assertEqual(host.store.last_committed_round(), 2)
                pending = host.store.load_referrals(status=ReferralStatus.PENDING_DISPATCH)
                self.assertEqual(len(pending), 1)

                # Idempotent retry of round 2 returns stored report AND drains outbox cleanly!
                rep2 = host.run_round(2, x, transaction_id="txn-2")
                self.assertEqual(rep2.round_num, 2)
                self.assertEqual(len(transport.sent), 1)
                self.assertEqual(host.store.load_referrals(status=ReferralStatus.PENDING_DISPATCH), ())
                self.assertEqual(host.verify_host(), [])
            finally:
                host.close()

    def test_post_dispatch_conflict_blocks_acknowledgment(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "host.sqlite3"
            cp = Path(tmp) / "checkpoint.json"
            sib_p = _pv("SBP1", "SBP2")
            host = StageGHost.open(
                lambda: _make_tree()[0],
                db,
                cp,
                authorized_roster=_auth(sib_p),
                external_recipients=("EXT_TURNED_SPONSOR",),
            )
            try:
                _, x = _make_tree()
                host_recognize(host, x)
                r1 = host.run_round(1, x, transaction_id="txn-1")
                s_cid = next(c for c in r1.nodes["sib"].open_cases if c.kind in SHORTAGES).case_id
                host.issue_panel_order(
                    "ord_sib", s_cid, {("sib", "sx"): F(1, 2), ("sib", "sy"): F(3, 2)},
                    "shift", sib_p, _auth(sib_p), 2, 4,
                )
                host.run_round(2, x, transaction_id="txn-2")
                ref = host.store.load_referrals()[0]
                self.assertEqual(ref.recipient_id, "EXT_TURNED_SPONSOR")

                # In round 3, recipient acquires a stake in sib:sx before acknowledging -> must fail closed!
                x_r3 = dict(x)
                x_r3["sib"] = replace(x["sib"], sponsors={"sx": "EXT_TURNED_SPONSOR"})
                host.run_round(3, x_r3, transaction_id="txn-3")

                with self.assertRaises(ReferralError):
                    host.acknowledge_referral(ref.referral_id, "EXT_TURNED_SPONSOR", ref.referral_digest, "late")
                self.assertEqual(host.store.load_acks(), ())
                self.assertEqual(host.verify_host(), [])
            finally:
                host.close()

    def test_exception_case_keeps_extra_round_deadline_under_exhaustion(self):
        """Exception WITHHELD case has due_after_round = round + 1 (not reset or shortened by referral)."""
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "host.sqlite3"
            cp = Path(tmp) / "checkpoint.json"
            reg_p, ap_p = _pv("RG1", "RG2"), _pv("AP1", "AP2")
            ch_p1, ch_p2 = _pv("CP1", "CP2"), _pv("CE1", "CE2")
            host = StageGHost.open(
                lambda: _make_tree()[0],
                db,
                cp,
                authorized_roster=_auth(ch_p1, ch_p2),
                external_recipients=("EXT_EXC",),
            )
            try:
                _, x = _make_tree()
                host_recognize(host, x)
                r1 = host.run_round(1, x, transaction_id="txn-1")
                attest_register_loss(host, "L", F(2), "preservation units", "loss L", ["docL"], 2, "root", "lab1")
                host.register_loss("L", F(2), "preservation units", "loss L", ["docL"], 2, "root", "lab1", True, reg_p, _auth(reg_p))
                attest_approve_effect(host, "L", "sub", {("sub", "a"): F(1)}, "ok", "lab_ap", 2, 5)
                host.approve_effect("L", "sub", {("sub", "a"): F(1)}, "ok", "lab_ap", True, ap_p, _auth(ap_p), 2, 5)
                c_cid = next(c for c in r1.nodes["child"].open_cases if c.kind in SHORTAGES).case_id
                attest_exception(host, c_cid, "child", "L", "docL", F(2), "hold", "lab_c", 2, 5)
                host.issue_panel_order(
                    "ord_child", c_cid, {("sub", "a"): F(1, 2), ("sub", "b"): F(1), ("child", "c"): F(1)},
                    "hold A", ch_p1, _auth(ch_p1), 2, 5,
                    ContinuityException(F(2), "hold", "docL", "lab_c", True, True, ch_p2, _auth(ch_p2), loss_id="L"),
                )
                r2 = host.run_round(2, x, transaction_id="txn-2")
                w_cid = next(c for c in r2.nodes["child"].open_cases if c.kind is CaseKind.WITHHELD).case_id
                ref = next(r for r in host.store.load_referrals() if r.case_id == w_cid)
                # Exception cut opened in round 2 -> due_after_round == 3 (1 additional round per Amendment 3)
                self.assertEqual(ref.due_after_round, 3)

                # Round 3: still within deadline -> ord_child still applies!
                r3 = host.run_round(3, x, transaction_id="txn-3")
                self.assertEqual(r3.nodes["child"].panel_order_applied, "ord_child")

                # Round 4: now overdue -> ord_child pauses!
                r4 = host.run_round(4, x, transaction_id="txn-4")
                self.assertIsNone(r4.nodes["child"].panel_order_applied)
                self.assertEqual(r4.award("sub", "a").preservation, F(1))
                self.assertEqual(host.verify_host(), [])
            finally:
                host.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
