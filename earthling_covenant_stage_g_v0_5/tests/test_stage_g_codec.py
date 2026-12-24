"""Unit tests for Stage G v0.1 faults and lossless canonical JSON codec."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from fractions import Fraction as F
import json
from types import MappingProxyType
import unittest

from stage_b.verification import PanelVote
from stage_c.meta_auditor import VerifierAction
from stage_f.coupling import ContinuityException, HolonTree
from stage_f.holon import CaseKind, Holon, NodeRoundInput, SHORTAGES
from stage_g.codec import (
    AckRecord,
    CodecError,
    HostAuditEntry,
    ReferralRecord,
    ReferralStatus,
    ReferralTrigger,
    canonical_digest_g,
    dumps,
    loads,
    make_audit_entry,
    restore_tree,
    snapshot_tree,
    verify_audit_chain,
)
from stage_g.faults import SWITCH_TO_GATE, StageGFaults
from tests.stage_f_fixtures import commons, person, recognize


def _pv(a: str, b: str):
    return (PanelVote(a, True), PanelVote(b, True))


def _auth(*panels):
    return {v.member_id for p in panels for v in p}


class FaultsTests(unittest.TestCase):
    def test_default_faults_all_off_and_13_switches_mapped(self):
        f = StageGFaults()
        self.assertFalse(f.any())
        self.assertEqual(f.active(), ())
        self.assertEqual(len(StageGFaults.switch_names()), 72)
        self.assertEqual(set(SWITCH_TO_GATE), set(StageGFaults.switch_names()))
        self.assertEqual(set(SWITCH_TO_GATE.values()), {"SG01", "SG02", "SG03", "SG04", "SG05", "SG06", "SG07", "SG08"})

    def test_only_enables_single_switch_and_rejects_unknown(self):
        for name in StageGFaults.switch_names():
            f = StageGFaults.only(name)
            self.assertTrue(f.any())
            self.assertEqual(f.active(), (name,))
            self.assertTrue(getattr(f, name))
        with self.assertRaises(ValueError):
            StageGFaults.only("nonexistent_switch")


class CodecPrimitiveTests(unittest.TestCase):
    def test_primitives_and_containers_round_trip_with_exact_types(self):
        sample = {
            "none": None,
            "bool_t": True,
            "bool_f": False,
            "int": 42,
            "str": "earthling",
            "frac": F(59, 19),
            "neg_frac": F(-7, 3),
            "tuple": (1, F(1, 2), ("nested",)),
            "list": [1, F(2, 3), "x"],
            "frozenset": frozenset({("a", 1), ("b", 2)}),
            "set": {"x", "y"},
            "proxy": MappingProxyType({("node", "e1"): F(3, 4), "plain": 7}),
            "tuple_key_dict": {("A", "a"): F(1, 3), ("B", "b"): F(2, 3)},
            "reserved_key_dict": {"__g__": "literal_value", "other": 1},
            "enum": ReferralStatus.ESCALATION_UNROUTABLE,
        }
        raw = dumps(sample)
        rebuilt = loads(raw)
        self.assertEqual(rebuilt, sample)
        self.assertIs(type(rebuilt["bool_t"]), bool)
        self.assertIs(type(rebuilt["int"]), int)
        self.assertIs(type(rebuilt["frac"]), F)
        self.assertIsInstance(rebuilt["tuple"], tuple)
        self.assertIsInstance(rebuilt["list"], list)
        self.assertIsInstance(rebuilt["frozenset"], frozenset)
        self.assertIsInstance(rebuilt["set"], set)
        self.assertIsInstance(rebuilt["proxy"], MappingProxyType)
        self.assertIs(rebuilt["enum"], ReferralStatus.ESCALATION_UNROUTABLE)
        self.assertEqual(rebuilt["reserved_key_dict"]["__g__"], "literal_value")
        self.assertEqual(raw, dumps(rebuilt))

    def test_rejects_floats_and_unregistered_types(self):
        with self.assertRaises(CodecError):
            dumps(0.5)
        with self.assertRaises(CodecError):
            loads("0.5")

        @dataclass(frozen=True)
        class Sneaky:
            x: int

        class SneakyEnum(Enum):
            A = 1

        with self.assertRaises(CodecError):
            dumps(Sneaky(1))
        with self.assertRaises(CodecError):
            dumps(SneakyEnum.A)
        with self.assertRaises(CodecError):
            loads(json.dumps({"__g__": "dc", "cls": "os.system", "f": {}}))
        with self.assertRaises(CodecError):
            loads(json.dumps({"__g__": "enum", "cls": "fake.Enum", "v": 1}))
        with self.assertRaises(CodecError):
            loads(json.dumps({"__g__": "frac", "n": 1, "d": 0}))
        with self.assertRaises(CodecError):
            loads(json.dumps({"__g__": "frac", "n": True, "d": 2}))

    def test_host_records_and_audit_chain_verification(self):
        ref = ReferralRecord(
            referral_id="ref-1",
            case_id="A:reallocation_cut:r2",
            node_id="A",
            trigger=ReferralTrigger.PANEL_EXHAUSTED,
            as_of_round=2,
            due_after_round=2,
            barred_snapshot=("P1", "P2"),
            recipient_id="ext_ombudsman",
            status=ReferralStatus.PENDING_DISPATCH,
            referral_digest=canonical_digest_g({"case": "A:reallocation_cut:r2", "round": 2}),
        )
        ack = AckRecord(
            ack_id="ack-1",
            referral_id=ref.referral_id,
            referral_digest=ref.referral_digest,
            recipient_id="ext_ombudsman",
            acknowledged_round=2,
            note="received",
            ack_digest=canonical_digest_g({"ref": ref.referral_digest, "by": "ext_ombudsman"}),
        )
        self.assertEqual(loads(dumps(ref)), ref)
        self.assertEqual(loads(dumps(ack)), ack)

        e1 = make_audit_entry(None, "referral_created", 2, {"referral": ref})
        e2 = make_audit_entry(e1, "referral_acknowledged", 2, {"ack": ack})
        chain = loads(dumps([e1, e2]))
        self.assertEqual(chain, [e1, e2])
        self.assertEqual(verify_audit_chain(chain), [])

        bad_payload = HostAuditEntry(
            e2.seq, e2.prev_hash, e2.kind, e2.round_num,
            MappingProxyType({"ack": "mutated"}), e2.entry_hash,
        )
        self.assertTrue(verify_audit_chain([e1, bad_payload]))
        bad_seq = HostAuditEntry(99, e2.prev_hash, e2.kind, e2.round_num, e2.payload, e2.entry_hash)
        self.assertTrue(verify_audit_chain([e1, bad_seq]))


class FullTreeSnapshotTests(unittest.TestCase):
    def _build_tree(self):
        sub1 = Holon("sub1")
        child = Holon("child", (sub1,), commons(100, flow=3))
        sib = Holon("sib", (), commons(100, flow=2))
        root = Holon("root", (child, sib), commons(100, flow=6))
        tree = HolonTree(root)
        x = {
            "sub1": NodeRoundInput((person("a", 2, 0, 0), person("b", 2, 0, 0)), sponsors={"a": "SP_A"}),
            "child": NodeRoundInput((person("c", 2, 0, 0),)),
            "sib": NodeRoundInput((person("sx", 2, 0, 0), person("sy", 2, 0, 0))),
            "root": NodeRoundInput((person("r0", 2, 0, 0),)),
        }
        return tree, x

    def test_full_holontree_snapshot_round_trip_and_next_round_equivalence(self):
        tree, x = self._build_tree()
        recognize(tree, x)

        # Exercise Stage C vault / auditor / drift and Stage D restitution on a leaf
        sub_gov = tree.topology.nodes["sub1"].governance
        sub_gov.bc_bridge.vault.commit_probe("probe-1", "a-work", "digest-1", 1)
        sub_gov.bc_bridge.auditor.record_action(
            VerifierAction("act-1", "V1", sub_gov.bc_bridge.auditor.active_config_hash, 1)
        )
        sub_gov.bc_bridge.detector.observe_claim_deviation("a-work", F(3, 2))
        sub_gov.sanctions.restitution.escrow_balances["a"] = F(5)
        sub_gov.sanctions.restitution.assess_restitution("sanc-1", "a", "SP_A", F(2), F(2))

        r1 = tree.run_round(1, x, transaction_id="txn-r1")

        reg_p, am_p, ap_p = _pv("REG1", "REG2"), _pv("AM1", "AM2"), _pv("AP1", "AP2")
        ch_p1, ch_p2 = _pv("CP1", "CP2"), _pv("CE1", "CE2")
        sib_p, rev_p, wd_p = _pv("SBP1", "SBP2"), _pv("RV1", "RV2"), _pv("WD1", "WD2")

        tree.register_loss("L", F(2), "preservation units", "loss L", ["docL"], 2, "root", "lab1", True, reg_p, _auth(reg_p))
        tree.amend_loss_ceiling("L", F(3), "expand for round 3", am_p, _auth(am_p), round_num=3)
        tree.approve_effect("L", "sub1", {("sub1", "a"): F(1)}, "approved a", "lab_ap", True, ap_p, _auth(ap_p), 2, 4)

        c_cid = next(c for c in r1.nodes["child"].open_cases if c.kind in SHORTAGES).case_id
        s_cid = next(c for c in r1.nodes["sib"].open_cases if c.kind in SHORTAGES).case_id

        tree.issue_panel_order(
            "ord_child", c_cid,
            {("sub1", "a"): F(1, 2), ("sub1", "b"): F(1), ("child", "c"): F(1)},
            "hold A", ch_p1, _auth(ch_p1), 2, 4,
            ContinuityException(F(2), "child hold", "docL", "lab_c", True, True, ch_p2, _auth(ch_p2), loss_id="L"),
        )
        tree.issue_panel_order(
            "ord_sib", s_cid,
            {("sib", "sx"): F(1, 2), ("sib", "sy"): F(3, 2)},
            "shift sx->sy", sib_p, _auth(sib_p), 2, 4,
        )

        r2 = tree.run_round(2, x, transaction_id="txn-r2")
        sib_cut_case = next(c for c in r2.nodes["sib"].open_cases if c.kind is CaseKind.REALLOCATION_CUT)
        tree.complete_review(sib_cut_case.case_id, "reviewed independently", rev_p, _auth(rev_p))
        tree.withdraw_order("ord_sib", "no longer needed", wd_p, _auth(wd_p))

        snap_json = dumps(snapshot_tree(tree))
        decoded_snap = loads(snap_json)

        restored, _ = self._build_tree()
        restore_tree(restored, decoded_snap)

        # 1. Exact digest, checkpoint, ledger verification, and RoundReport equality
        self.assertEqual(restored.state.digest(), tree.state.digest())
        self.assertEqual(restored.checkpoint(), tree.checkpoint())
        self.assertEqual(restored.problems(restored.checkpoint()), [])
        self.assertEqual(restored.state.report, r2)

        # 2. Exact retry of round 2 returns identical RoundReport without mutating state
        retry_r2 = restored.run_round(2, x, transaction_id="txn-r2")
        self.assertEqual(retry_r2, r2)
        self.assertEqual(restored.state.digest(), tree.state.digest())

        # 3. Node side-state (Stage C/D + SharedAuthority) preserved
        rest_sub_gov = restored.topology.nodes["sub1"].governance
        self.assertIn("probe-1", rest_sub_gov.bc_bridge.vault._probes)
        self.assertEqual(len(rest_sub_gov.bc_bridge.auditor.actions), 1)
        self.assertEqual(rest_sub_gov.bc_bridge.detector._cusum["a-work"], sub_gov.bc_bridge.detector._cusum["a-work"])
        self.assertEqual(rest_sub_gov.sanctions.restitution.escrow_balances["a"], F(3))
        self.assertIn("sanc-1", rest_sub_gov.sanctions.restitution.records)

        # 4. Running round 3 on BOTH live and restored trees yields identical state
        r3_orig = tree.run_round(3, x, transaction_id="txn-r3")
        r3_rest = restored.run_round(3, x, transaction_id="txn-r3")
        self.assertEqual(r3_rest, r3_orig)
        self.assertEqual(restored.state.digest(), tree.state.digest())
        self.assertEqual(restored.checkpoint(), tree.checkpoint())
        self.assertEqual(restored.problems(restored.checkpoint()), [])
        self.assertEqual(restored.review_queue(), tree.review_queue())
        child_hold_case = next(c for c in r2.nodes["child"].open_cases if c.kind is CaseKind.WITHHELD)
        self.assertEqual(
            restored.review_eligibility(child_hold_case.case_id, {"CP1", "CP2", "X1", "X2"}),
            tree.review_eligibility(child_hold_case.case_id, {"CP1", "CP2", "X1", "X2"}),
        )

    def test_restore_rejects_mismatched_topology(self):
        tree, x = self._build_tree()
        recognize(tree, x)
        tree.run_round(1, x)
        snap = loads(dumps(snapshot_tree(tree)))

        other = HolonTree(Holon("root", (Holon("only_child"),), commons(100, flow=5)))
        with self.assertRaises(CodecError):
            restore_tree(other, snap)


if __name__ == "__main__":
    unittest.main(verbosity=2)
