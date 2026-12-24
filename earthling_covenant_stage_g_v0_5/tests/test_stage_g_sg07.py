"""Stage G v0.4 SG07 Acceptance Suite: A01-A15 + Emergency Preservation & Continuing Independence."""
from __future__ import annotations

from fractions import Fraction as F
from pathlib import Path
import sqlite3
import tempfile
import unittest

from stage_b.models import AssignmentClaim, EntityRoundInput, NeedClass
from stage_b.verification import PanelVote, VerifierProfile
from stage_d.appeals import EvidenceBundle
from stage_d.sanctions import SanctionTier
from stage_f.coupling import ContinuityException, HolonTree
from stage_f.holon import Holon, NodeRoundInput, SHORTAGES
from stage_f.ledger import GENESIS
from stage_f.recognition import SharedClaim, SharedEvidence, Viability
from stage_g.codec import canonical_digest_g
from stage_g.host import StageGHost
from stage_g.independence import (
    PanelAppointment,
    SG07Error,
    compute_source_payload_digest,
    evaluate_sg07_merits_panel,
)
from stage_g.storage import CrashInjected, HostStore, StorageError
from stage_g.topology import (
    PanelApproval,
    TopologyHandoffError,
    TopologyHandoffPlan,
    compute_handoff_digest,
    compute_state_digest,
    required_approval_holons,
)
from tests.stage_f_fixtures import commons, recognize as legacy_recognize
from tests.stage_g_test_helpers import (
    attest_approve_effect,
    attest_exception,
    attest_register_loss,
    host_recognize,
)


def _vp(vid: str) -> VerifierProfile:
    return VerifierProfile(vid, "indep-org", (), ())


def _pv(*ids: str) -> tuple[PanelVote, ...]:
    return tuple(PanelVote(i, True) for i in ids)


def _ev(amt: F, flr: F = F(0), attested_by: str = "lab") -> SharedEvidence:
    return SharedEvidence(f"ev-{amt}-{flr}-{attested_by}", attested_by, True, amt, flr, True, True, True)


def _ent(eid: str, p: int | F, op: int | F = 0, flr: int | F = 0, disc: int | F = 0, indiv: bool = False) -> EntityRoundInput:
    assigns = (AssignmentClaim(f"{eid}_job", f"{eid}_com", F(flr), F(op)),) if op > 0 else ()
    return EntityRoundInput(eid, eid, F(p), F(disc), assigns, preservation_indivisible=indiv)


def _build_approvals(host: StageGHost, plan: TopologyHandoffPlan) -> list[PanelApproval]:
    cur_epoch = host.store.current_epoch()
    final_head = host.tree.checkpoint().head_hash
    last_audit = host.store.last_audit_entry()
    audit_head = last_audit.entry_hash if last_audit is not None else GENESIS
    state_digest = compute_state_digest(host.tree)
    digest = compute_handoff_digest(plan, cur_epoch, final_head, audit_head, state_digest)
    req = required_approval_holons(host.tree, plan.moved_holon_id, plan.old_parent_id, plan.new_parent_id)
    roster = [m for m in host.authorized_roster if m.strip()]
    out = []
    for idx, hid in enumerate(req):
        voters = (roster[2 * idx], roster[2 * idx + 1])
        out.append(PanelApproval(hid, voters, digest, tuple(PanelVote(v, True) for v in voters)))
    return out


class TestStageGSG07(unittest.TestCase):
    ROSTER = tuple(f"H{i}" for i in range(1, 15))

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.db = self.tmp / "host.sqlite3"
        self.cp = self.tmp / "checkpoint.json"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _make_a01_tree(self) -> HolonTree:
        return HolonTree(Holon("root", (
            Holon("left", (Holon("sub"), Holon("peer")), commons(100, flow=4)),
            Holon("ctrl", (), commons(100, flow=4)),
        ), commons(100, flow=10)))

    def _make_a01_inputs(self, alice_sponsor: str | None = None) -> dict[str, NodeRoundInput]:
        return {
            "sub": NodeRoundInput((_ent("alice", 1, 2, 2),), sponsors={"alice": alice_sponsor} if alice_sponsor else {}),
            "peer": NodeRoundInput((_ent("bob", 1, 2, 2),)),
            "ctrl": NodeRoundInput((_ent("carol", 1, 2, 2), _ent("dave", 1, 2, 2))),
        }

    def _register_a01(self, host: StageGHost) -> None:
        for nid, eid, clist, revs in [
            ("sub", "alice", ("left", "root"), ("R_A1", "R_A2")),
            ("peer", "bob", ("left", "root"), ("R_B1", "R_B2")),
            ("ctrl", "carol", ("root",), ("R_C1", "R_C2")),
            ("ctrl", "dave", ("root",), ("R_D1", "R_D2")),
        ]:
            for cid in clist:
                host.review_recognition(cid, (nid, eid), NeedClass.PRESERVATION, f"{nid}/{eid}:preservation", F(1), _ev(F(1)), [_vp(revs[0]), _vp(revs[1])], _pv(*revs), 0)
                host.review_recognition(cid, (nid, eid), NeedClass.OPERATING, f"{nid}/{eid}:{eid}_job", F(2), _ev(F(2), F(2)), [_vp(revs[0]), _vp(revs[1])], _pv(*revs), 0, assignment_id=f"{eid}_job", commitment_id=f"{eid}_com", floor=F(2))

    def test_a01_incoming_sponsor_conflict_departure_and_control(self) -> None:
        op = lambda: StageGHost.open(self._make_a01_tree, self.db, self.cp, self.ROSTER, ("EXT1", "EXT2"))
        host = op()
        self._register_a01(host)
        inp1 = self._make_a01_inputs()
        terms_before = {nid: canonical_digest_g(n.authority.record_terms()) for nid, n in host.tree.topology.nodes.items() if n.authority}

        r1 = host.run_round(1, inp1, transaction_id="r1", as_of_ts=0)
        self.assertEqual((r1.nodes["sub"].awards["alice"].preservation, r1.nodes["sub"].awards["alice"].operating), (F(1), F(1)))
        self.assertEqual((r1.nodes["peer"].awards["bob"].preservation, r1.nodes["peer"].awards["bob"].operating), (F(1), F(1)))

        inp2 = self._make_a01_inputs(alice_sponsor="R_A1")
        r2 = host.run_round(2, inp2, transaction_id="r2", as_of_ts=10)
        self.assertEqual((r2.nodes["sub"].awards["alice"].preservation, r2.nodes["sub"].awards["alice"].operating), (F(1), F(0)))
        self.assertEqual((r2.nodes["peer"].awards["bob"].preservation, r2.nodes["peer"].awards["bob"].operating), (F(1), F(2)))
        self.assertEqual(r2.nodes["ctrl"].awards["carol"].operating, F(1))
        self.assertEqual(r2.nodes["ctrl"].awards["dave"].operating, F(1))
        self.assertEqual(terms_before, {nid: canonical_digest_g(n.authority.record_terms()) for nid, n in host.tree.topology.nodes.items() if n.authority})

        dig2 = compute_state_digest(host.tree)
        host.close()
        host = op()
        self.assertEqual(host.verify_host(), [])
        self.assertEqual(compute_state_digest(host.tree), dig2)

        r3 = host.run_round(3, self._make_a01_inputs(alice_sponsor=None), transaction_id="r3", as_of_ts=20)
        self.assertEqual((r3.nodes["sub"].awards["alice"].preservation, r3.nodes["sub"].awards["alice"].operating), (F(1), F(0)))
        self.assertEqual(r3.nodes["peer"].awards["bob"].operating, F(2))
        self.assertEqual(r3.nodes["ctrl"].awards["carol"].operating, F(1))
        host.close()

    def test_a02_accepted_appointments_and_eligible_dissenter(self) -> None:
        host = StageGHost.open(self._make_a01_tree, self.db, self.cp, self.ROSTER, ("EXT1",))
        votes1 = (PanelVote("R_A1", True, alternate_id="ALT_UNCONF"), PanelVote("R_A2", True), PanelVote("DISS1", False))
        appts1 = (
            PanelAppointment("R_A1", "member", True),
            PanelAppointment("R_A2", "member", True),
            PanelAppointment("DISS1", "member", True),
            PanelAppointment("ALT_UNCONF", "alternate", False, replaces_member="R_A1"),
        )
        host.review_recognition(
            "left", ("sub", "alice"), NeedClass.OPERATING, "sub/alice:alice_job", F(2), _ev(F(2), F(2)),
            [_vp("R_A1"), _vp("R_A2"), _vp("DISS1"), _vp("ALT_UNCONF")], votes1, 0,
            assignment_id="alice_job", commitment_id="alice_com", floor=F(2), appointments=appts1,
        )
        rec1 = next(iter(host.independence_status()["records"].values()))
        self.assertNotIn("ALT_UNCONF", rec1.all_seats)
        self.assertIn("DISS1", rec1.all_seats)
        self.assertIn("DISS1", rec1.dissenting_voters)
        host.close()

        with tempfile.TemporaryDirectory() as td:
            h2 = StageGHost.open(self._make_a01_tree, Path(td)/"h.db", Path(td)/"c.json", self.ROSTER, ("EXT1",))
            votes2 = (
                PanelVote("R_A1", False, conflicted=True, alternate_id="ALT_CONF", alternate_approve=True),
                PanelVote("R_A2", True),
                PanelVote("R_A3", True),
            )
            appts2 = (
                PanelAppointment("R_A1", "member", True),
                PanelAppointment("R_A2", "member", True),
                PanelAppointment("R_A3", "member", True),
                PanelAppointment("ALT_CONF", "alternate", True, replaces_member="R_A1"),
            )
            h2.review_recognition(
                "left", ("sub", "alice"), NeedClass.OPERATING, "sub/alice:alice_job", F(2), _ev(F(2), F(2)),
                [_vp("R_A1"), _vp("R_A2"), _vp("R_A3"), _vp("ALT_CONF")], votes2, 0,
                assignment_id="alice_job", commitment_id="alice_com", floor=F(2), appointments=appts2,
            )
            rec2 = next(iter(h2.independence_status()["records"].values()))
            self.assertIn("ALT_CONF", rec2.all_seats)
            self.assertIn("R_A1", rec2.recused_voters)
            h2.close()

    def test_a03_lapsed_reassessment_cap_never_enlarges_grant(self) -> None:
        def mk():
            return HolonTree(Holon("root", (Holon("sub"),), commons(100, flow=12)))
        host = StageGHost.open(mk, self.db, self.cp, self.ROSTER, ("EXT1",))
        inp_base = {"sub": NodeRoundInput((_ent("alice", 1, 0, 0, disc=10), _ent("bob", 1, 0, 0, disc=10)))}
        host.review_recognition("root", ("sub", "alice"), NeedClass.PRESERVATION, "sub/alice:preservation", F(1), _ev(F(1)), [_vp("P1"), _vp("P2")], _pv("P1", "P2"), 0)
        host.review_recognition("root", ("sub", "bob"), NeedClass.PRESERVATION, "sub/bob:preservation", F(1), _ev(F(1)), [_vp("P3"), _vp("P4")], _pv("P3", "P4"), 0)
        host.review_recognition("root", ("sub", "bob"), NeedClass.DISCRETIONARY, "sub/bob:request", F(10), _ev(F(10)), [_vp("B1"), _vp("B2")], _pv("B1", "B2"), 1, valid_through=10)
        host.review_recognition("root", ("sub", "alice"), NeedClass.DISCRETIONARY, "sub/alice:request", F(8), _ev(F(8)), [_vp("G1"), _vp("G2")], _pv("G1", "G2"), 1, valid_through=10)
        host.appeal_recognition("root", ("sub", "alice"), NeedClass.DISCRETIONARY, "sub/alice:request", F(5), _ev(F(5)), [_vp("G3"), _vp("G4")], _pv("G3", "G4"), 1, valid_through=10)
        host.reassess_recognition("root", "sub/alice:request", _ev(F(3)), [_vp("C1"), _vp("C2")], _pv("C1", "C2"), 1)

        r1 = host.run_round(1, inp_base, transaction_id="r1", as_of_ts=0)
        s1 = r1.nodes["sub"].awards["alice"].surplus
        self.assertLessEqual(s1, F(3))

        inp2 = {"sub": NodeRoundInput(inp_base["sub"].entities, sponsors={"alice": "C1"})}
        r2 = host.run_round(2, inp2, transaction_id="r2", as_of_ts=10)
        self.assertEqual(r2.nodes["sub"].awards["alice"].surplus, s1)

        inp3 = {"sub": NodeRoundInput(inp_base["sub"].entities, sponsors={"alice": "G3"})}
        r3 = host.run_round(3, inp3, transaction_id="r3", as_of_ts=20)
        self.assertLessEqual(r3.nodes["sub"].awards["alice"].surplus, s1)
        host.close()

    def test_a04_viability_lapse_returns_uncertain_and_preserves_entitlement(self) -> None:
        def mk():
            return HolonTree(Holon("root", (Holon("sub"),), commons(100, flow=20)))
        host = StageGHost.open(mk, self.db, self.cp, self.ROSTER, ("EXT1",))
        inp1 = {"sub": NodeRoundInput((_ent("alice", 10, indiv=True),))}
        host.review_recognition("root", ("sub", "alice"), NeedClass.PRESERVATION, "sub/alice:preservation", F(6), _ev(F(6)), [_vp("R1"), _vp("R2")], _pv("R1", "R2"), 0)
        vf = host.find_viability("root", ("sub", "alice"), F(10), Viability.COVERED, "external grant covers 4", _ev(F(4)), [_vp("V1"), _vp("V2")], _pv("V1", "V2"), 1, complement=F(4))
        self.assertIsNotNone(vf)

        r1 = host.run_round(1, inp1, transaction_id="r1", as_of_ts=0)
        self.assertEqual(r1.nodes["sub"].awards["alice"].viability, Viability.COVERED)
        self.assertEqual(r1.nodes["sub"].awards["alice"].complement, F(4))
        self.assertEqual(r1.nodes["sub"].awards["alice"].entitlement, F(6))

        inp2 = {"sub": NodeRoundInput((_ent("alice", 10, indiv=True),), sponsors={"alice": "V1"})}
        r2 = host.run_round(2, inp2, transaction_id="r2", as_of_ts=10)
        aw2 = r2.nodes["sub"].awards["alice"]
        self.assertEqual(aw2.viability, Viability.UNCERTAIN)
        self.assertEqual(aw2.complement, F(0))
        self.assertEqual(aw2.entitlement, F(6))
        self.assertTrue(any(c.decision_kind == "viability" and c.status == "open" for c in host.independence_status()["cases"].values()))
        host.close()

    def test_a05_lapsed_criterion_challenge_holds_struck_and_allows_fresh_ruling(self) -> None:
        def mk():
            return HolonTree(Holon("root", (Holon("sub"),), commons(100, flow=20)))
        host = StageGHost.open(mk, self.db, self.cp, self.ROSTER, ("EXT1",))
        host.adopt_criterion("root", "c-test", "custom rule", 0)
        host.challenge_criterion("root", "c-test", "chall", "unfair", [_vp("CR1"), _vp("CR2")], _pv("CR1", "CR2"), 1)
        self.assertFalse(host.tree.topology.nodes["root"].authority.criteria["c-test"].in_force(1))

        inp1 = {"sub": NodeRoundInput((_ent("alice", 1),), sponsors={"alice": "CR1"})}
        host.run_round(1, inp1, transaction_id="r1", as_of_ts=10)
        self.assertFalse(host.tree.topology.nodes["root"].authority.criteria["c-test"].in_force(2))
        with self.assertRaises(SG07Error):
            host.review_recognition("root", ("sub", "alice"), NeedClass.DISCRETIONARY, "sub/alice:d1", F(1), _ev(F(1)), [_vp("R1"), _vp("R2")], _pv("R1", "R2"), 2, valid_through=5, criterion_id="c-test")

        host.challenge_criterion("root", "c-test", "chall2", "reconfirmed struck", [_vp("NEW1"), _vp("NEW2")], _pv("NEW1", "NEW2"), 2)
        case = host.independence_status()["cases"]["sg07_case:criterion_ruling:criterion:c-test"]
        self.assertEqual(case.status, "closed")
        host.adopt_criterion("root", "c-replacement", "new fair rule", 2)
        self.assertTrue(host.tree.topology.nodes["root"].authority.criteria["c-replacement"].in_force(2))
        host.close()

    def test_a06_sanction_overturn_lapse_financial_idempotency(self) -> None:
        def mk():
            t = HolonTree(Holon("root", (Holon("sub"),), commons(100, flow=20)))
            t.topology.nodes["sub"].governance.sanctions.restitution.escrow_balances["alice"] = F(2)
            return t
        op = lambda: StageGHost.open(mk, self.db, self.cp, self.ROSTER, ("EXT1",))
        host = op()
        ev = EvidenceBundle("ev1", "dig1", 1, True)
        host.issue_sanction(
            "sub", "s1", SanctionTier.TIER_2_PRIVILEGE_SUSPENSION, "alice", "sp_orig",
            ev, _pv("J1", "J2"), {"J1", "J2", "J3"}, 1, 5,
            verified_harm=F(5), restitution_amount=F(5), as_of_ts=0,
        )
        rest = host.tree.topology.nodes["sub"].governance.sanctions.restitution
        self.assertEqual(rest.escrow_balances["alice"], F(0))
        self.assertEqual(rest.sponsor_restitution_debt["sp_orig"], F(3))

        host.overturn_sanction("sub", "s1", _pv("A1", "A2"), {"A1", "A2", "A3"}, 1, as_of_ts=5)
        self.assertEqual(rest.escrow_balances["alice"], F(2))
        self.assertEqual(rest.sponsor_restitution_debt["sp_orig"], F(0))

        inp1 = {"sub": NodeRoundInput((_ent("alice", 1, disc=2), _ent("bob", 1)), sponsors={"alice": "J1", "bob": "A1"})}
        r1 = host.run_round(1, inp1, transaction_id="r1", as_of_ts=10)
        self.assertEqual(rest.escrow_balances["alice"], F(2))
        self.assertEqual(rest.sponsor_restitution_debt["sp_orig"], F(0))
        self.assertEqual(r1.nodes["sub"].awards["alice"].surplus, F(2))

        host.close()
        host = op()
        self.assertEqual(host.verify_host(), [])
        host.overturn_sanction("sub", "s1", _pv("A1", "A2"), {"A1", "A2", "A3"}, 1, as_of_ts=15)
        host.issue_sanction("sub", "s1", SanctionTier.TIER_2_PRIVILEGE_SUSPENSION, "alice", "sp_orig", ev, _pv("J1", "J2"), {"J1", "J2"}, 1, 5, verified_harm=F(5), restitution_amount=F(5), as_of_ts=15)
        rest2 = host.tree.topology.nodes["sub"].governance.sanctions.restitution
        self.assertEqual(rest2.escrow_balances["alice"], F(2))
        self.assertEqual(rest2.sponsor_restitution_debt["sp_orig"], F(0))
        host.close()

    def test_a07_strict_majority_merits_voting_rules(self) -> None:
        roster = {"P1", "P2", "P3", "P4", "P5", "P6"}
        d1 = evaluate_sg07_merits_panel((PanelVote("P1", True), PanelVote("P2", True), PanelVote("P3", False), PanelVote("P4", False), PanelVote("P5", False)), roster)
        self.assertFalse(d1.approved)
        self.assertTrue(d1.unresolved)
        d2 = evaluate_sg07_merits_panel((PanelVote("P1", True), PanelVote("P2", True), PanelVote("P3", False), PanelVote("P4", False)), roster)
        self.assertFalse(d2.approved)
        self.assertTrue(d2.unresolved)
        d3 = evaluate_sg07_merits_panel((PanelVote("P1", True), PanelVote("P2", True), PanelVote("P3", True), PanelVote("P4", False), PanelVote("P5", False)), roster)
        self.assertTrue(d3.approved)
        self.assertFalse(d3.unresolved)
        d_dup = evaluate_sg07_merits_panel((PanelVote("P1", True), PanelVote("P1", True)), roster)
        self.assertFalse(d_dup.approved)
        appts = (PanelAppointment("P1", "member", True), PanelAppointment("P2", "member", True), PanelAppointment("P3", "member", True))
        d_miss = evaluate_sg07_merits_panel((PanelVote("P1", True), PanelVote("P2", True)), roster, appointments=appts)
        self.assertFalse(d_miss.approved)
        self.assertEqual(d_miss.missing_seats, ("P3",))
        d_ualt = evaluate_sg07_merits_panel((PanelVote("P1", False, conflicted=True, alternate_id="ROGUE", alternate_approve=True), PanelVote("P2", True)), roster)
        self.assertFalse(d_ualt.approved)

    def test_a08_source_attestation_payload_binding_no_reservation_and_idempotency(self) -> None:
        def mk():
            return HolonTree(Holon("root", (Holon("sub"),), commons(100, flow=4)))
        host = StageGHost.open(mk, self.db, self.cp, self.ROSTER, ("EXT1",))
        inp = {"sub": NodeRoundInput((_ent("a", 2), _ent("b", 2), _ent("c", 2)))}
        host_recognize(host, inp)
        host.run_round(1, inp, transaction_id="r1", as_of_ts=0)

        pd = compute_source_payload_digest("register_loss", loss_id="L1", jurisdiction="root", evidence_digests=("doc1",), ceiling=F(1), units="u", finding="f", first_round=2, last_round=4)
        a1 = host.record_source_attestation("src1", "register_loss", "root", "doc1", pd, 1, loss_id="L1", threat_key="winter-2026")
        a2 = host.record_source_attestation("src1", "register_loss", "root", "doc1", pd, 1, loss_id="L1", threat_key="winter-2026")
        self.assertEqual(a1.attestation_id, a2.attestation_id)

        with self.assertRaises(SG07Error):
            host.register_loss("L1", F(2), "u", "f", ("doc1",), 2, "root", "src1", True, _pv("H1", "H2"), {"H1", "H2"}, last_round=4)
        with self.assertRaises(SG07Error):
            host.register_loss("L1", F(1), "u", "f", ("doc1",), 2, "root", "src1", True, _pv("H1", "H2"), {"H1", "H2"}, last_round=6)

        pd_real = compute_source_payload_digest("register_loss", loss_id="L1", jurisdiction="root", evidence_digests=("doc_real",), ceiling=F(1), units="u", finding="real", first_round=2, last_round=5)
        host.record_source_attestation("src2", "register_loss", "root", "doc_real", pd_real, 1, loss_id="L1")
        rec = host.register_loss("L1", F(1), "u", "real", ("doc_real",), 2, "root", "src2", True, _pv("H1", "H2"), {"H1", "H2"}, last_round=5)
        self.assertEqual(rec.loss_id, "L1")
        host.close()

    def test_a09_reciprocal_source_griefing_both_orders_blocked(self) -> None:
        def mk():
            return HolonTree(Holon("root", (Holon("sub"),), commons(100, flow=3)))
        host = StageGHost.open(mk, self.db, self.cp, self.ROSTER, ("EXT1",))
        inp = {"sub": NodeRoundInput((_ent("a", 2), _ent("b", 2)))}
        host_recognize(host, inp)
        r1 = host.run_round(1, inp, transaction_id="r1", as_of_ts=0)
        cid = next(c for c in r1.nodes["root"].open_cases if c.kind in SHORTAGES).case_id

        attest_register_loss(host, "L", F(1), "u", "f", ("docL",), 2, "root", "src_reg", last_round=6)
        host.register_loss("L", F(1), "u", "f", ("docL",), 2, "root", "src_reg", True, _pv("H1", "H2"), {"H1", "H2"}, last_round=6)
        attest_approve_effect(host, "L", "sub", {("sub", "a"): F(1)}, "ok", "src_ap", 4, 6)
        app = host.approve_effect("L", "sub", {("sub", "a"): F(1)}, "ok", "src_ap", True, _pv("AP1", "AP2"), {"AP1", "AP2"}, 4, 6)

        attest_exception(host, cid, "root", "L", "docL", F(1), "exc", "AP1", 2, 6)
        with self.assertRaises(SG07Error):
            host.issue_panel_order(
                "o_grief", cid, {("sub", "a"): F(1), ("sub", "b"): F(2)}, "w", _pv("H3", "H4"), {"H3", "H4"}, 2, 6,
                ContinuityException(F(1), "exc", "docL", "AP1", True, True, _pv("H5", "H6"), frozenset({"H5", "H6"}), loss_id=None),
            )
        self.assertNotIn(("approval", app.approval_id, 0), host.tree._lapsed())
        host.close()

        with tempfile.TemporaryDirectory() as td:
            h2 = StageGHost.open(mk, Path(td)/"h.db", Path(td)/"c.json", self.ROSTER, ("EXT1",))
            host_recognize(h2, inp)
            r1b = h2.run_round(1, inp, transaction_id="r1", as_of_ts=0)
            cid2 = next(c for c in r1b.nodes["root"].open_cases if c.kind in SHORTAGES).case_id
            attest_register_loss(h2, "L", F(1), "u", "f", ("docL",), 2, "root", "src_reg", last_round=6)
            h2.register_loss("L", F(1), "u", "f", ("docL",), 2, "root", "src_reg", True, _pv("H1", "H2"), {"H1", "H2"}, last_round=6)
            attest_exception(h2, cid2, "root", "L", "docL", F(1), "exc", "SRC_E", 2, 6)
            h2.issue_panel_order(
                "o_ok", cid2, {("sub", "a"): F(1), ("sub", "b"): F(2)}, "w", _pv("H3", "H4"), {"H3", "H4"}, 2, 6,
                ContinuityException(F(1), "exc", "docL", "SRC_E", True, True, _pv("H5", "H6"), frozenset({"H5", "H6"}), loss_id="L"),
            )
            attest_approve_effect(h2, "L", "sub", {("sub", "a"): F(1)}, "ok", "src_ap", 4, 6)
            with self.assertRaises(SG07Error):
                h2.approve_effect("L", "sub", {("sub", "a"): F(1)}, "ok", "src_ap", True, _pv("SRC_E", "AP2"), {"SRC_E", "AP2"}, 4, 6)
            h2.close()

    def test_a10_sg07_case_lifecycle_reroute_ack_and_elapsed_deadlines(self) -> None:
        host = StageGHost.open(
            self._make_a01_tree, self.db, self.cp, self.ROSTER, ("EXT1", "EXT2", "EXT3"),
            emergency_roster=("EM1", "EM2", "EM3"), emergency_cap_fraction=F(1, 2),
        )
        self._register_a01(host)
        host.run_round(1, self._make_a01_inputs(), transaction_id="r1", as_of_ts=0)
        host.run_round(2, self._make_a01_inputs(alice_sponsor="R_A1"), transaction_id="r2", as_of_ts=10)
        self.assertEqual(host.tree.review_queue(), [])
        pcid = "sg07_case:recognition:preservation:sub/alice:preservation"
        c0 = host.independence_status()["cases"][pcid]
        self.assertEqual((c0.recipient_id, c0.deadline_ts, c0.alt_deadline_ts), ("EXT1", 58, 82))

        c_ack = host.acknowledge_sg07_case(pcid, "EXT1", note="received", as_of_ts=20)
        self.assertEqual(c_ack.status, "open")
        self.assertEqual((c_ack.deadline_ts, c_ack.alt_deadline_ts), (58, 82))

        # Round 3 (t=30h): EXT1 becomes sponsor AND primary round deadline (> due_before_round=2) fires ->
        # transfers to independent alternate EXT2 under the SAME immutable 48h/72h elapsed deadlines (58, 82)!
        inp3 = self._make_a01_inputs(alice_sponsor="EXT1")
        host.run_round(3, inp3, transaction_id="r3", as_of_ts=30)
        c_rerouted = host.independence_status()["cases"][pcid]
        # EXT1 became barred (primary rerouted to EXT2, alt EXT3), then R3 > due_before_round (2)
        # transferred immediately to alternate EXT3 while keeping immutable (58, 82) timestamps!
        self.assertEqual(c_rerouted.recipient_id, "EXT3")
        self.assertEqual(c_rerouted.status, "transferred_to_alternate")
        self.assertEqual((c_rerouted.deadline_ts, c_rerouted.alt_deadline_ts), (58, 82))

        # Stop rounds and advance elapsed time through the 72h outer hard stop!
        host.advance_clock(82)
        c_72 = host.independence_status()["cases"][pcid]
        self.assertEqual(c_72.status, "hard_stop_withheld")

        grant = host.authorize_emergency_preservation(pcid, _pv("EM1", "EM2"), interval_round=4, as_of_ts=83)
        self.assertEqual(grant.cap_amount, "1/2")
        self.assertEqual(grant.authorized_voters, ("EM1", "EM2"))
        with self.assertRaises(SG07Error):
            host.authorize_emergency_preservation(pcid, _pv("EM1", "EM2"), interval_round=5, as_of_ts=84)

        r4 = host.run_round(4, self._make_a01_inputs(), transaction_id="r4", as_of_ts=85)
        self.assertEqual(r4.nodes["sub"].awards["alice"].preservation, F(1, 2))
        r5 = host.run_round(5, self._make_a01_inputs(), transaction_id="r5", as_of_ts=90)
        self.assertEqual(r5.nodes["sub"].awards["alice"].preservation, F(0))
        host.close()

        with tempfile.TemporaryDirectory() as td:
            h_emp = StageGHost.open(self._make_a01_tree, Path(td)/"h.db", Path(td)/"c.json", self.ROSTER, ("EXT1",))
            self._register_a01(h_emp)
            h_emp.run_round(1, self._make_a01_inputs(), transaction_id="r1", as_of_ts=0)
            h_emp.run_round(2, self._make_a01_inputs(alice_sponsor="R_A1"), transaction_id="r2", as_of_ts=10)
            h_emp.advance_clock(82)
            with self.assertRaises(SG07Error):
                h_emp.authorize_emergency_preservation(pcid, _pv("EM1", "EM2"), interval_round=3, as_of_ts=83)
            h_emp.close()

    def test_a11_handoff_preview_abort_stale_rejection_and_recovery(self) -> None:
        def mk():
            return HolonTree(Holon("root", (
                Holon("left", (Holon("sub"), Holon("peer")), commons(100, flow=4)),
                Holon("ctrl", (Holon("mover"),), commons(100, flow=4)),
            ), commons(100, flow=12)))
        inp = {
            "sub": NodeRoundInput((_ent("alice", 1, 2, 2),)),
            "peer": NodeRoundInput((_ent("bob", 1, 2, 2),)),
            "ctrl": NodeRoundInput((_ent("carol", 1, 0, 0),)),
            "mover": NodeRoundInput((_ent("rev_m", 0, 0, 0),)),
        }
        op = lambda: StageGHost.open(mk, self.db, self.cp, self.ROSTER, ("EXT1",))
        host = op()
        host.review_recognition("left", ("sub", "alice"), NeedClass.PRESERVATION, "sub/alice:preservation", F(1), _ev(F(1)), [_vp("R_A1"), _vp("R_A2")], _pv("R_A1", "R_A2"), 0)
        host.review_recognition("left", ("sub", "alice"), NeedClass.OPERATING, "sub/alice:alice_job", F(2), _ev(F(2), F(2)), [_vp("rev_m"), _vp("R_A2")], _pv("rev_m", "R_A2"), 0, assignment_id="alice_job", commitment_id="alice_com", floor=F(2))
        host.review_recognition("root", ("sub", "alice"), NeedClass.PRESERVATION, "sub/alice:preservation", F(1), _ev(F(1)), [_vp("R_A1"), _vp("R_A2")], _pv("R_A1", "R_A2"), 0)
        host.review_recognition("root", ("sub", "alice"), NeedClass.OPERATING, "sub/alice:alice_job", F(2), _ev(F(2), F(2)), [_vp("R_A1"), _vp("R_A2")], _pv("R_A1", "R_A2"), 0, assignment_id="alice_job", commitment_id="alice_com", floor=F(2))
        for cid in ("left", "root"):
            host.review_recognition(cid, ("peer", "bob"), NeedClass.PRESERVATION, "peer/bob:preservation", F(1), _ev(F(1)), [_vp("R_B1"), _vp("R_B2")], _pv("R_B1", "R_B2"), 0)
            host.review_recognition(cid, ("peer", "bob"), NeedClass.OPERATING, "peer/bob:bob_job", F(2), _ev(F(2), F(2)), [_vp("R_B1"), _vp("R_B2")], _pv("R_B1", "R_B2"), 0, assignment_id="bob_job", commitment_id="bob_com", floor=F(2))
        host.review_recognition("ctrl", ("ctrl", "carol"), NeedClass.PRESERVATION, "ctrl/carol:preservation", F(1), _ev(F(1)), [_vp("R_C1"), _vp("R_C2")], _pv("R_C1", "R_C2"), 0)
        host.review_recognition("root", ("ctrl", "carol"), NeedClass.PRESERVATION, "ctrl/carol:preservation", F(1), _ev(F(1)), [_vp("R_C1"), _vp("R_C2")], _pv("R_C1", "R_C2"), 0)

        r1 = host.run_round(1, inp, transaction_id="r1", as_of_ts=0)
        self.assertEqual((r1.nodes["sub"].awards["alice"].operating, r1.nodes["peer"].awards["bob"].operating), (F(1), F(1)))

        plan = TopologyHandoffPlan("mover", "ctrl", "left", {"sub": "unchanged", "peer": "unchanged", "ctrl": "unchanged", "mover": "unchanged"})
        dig0 = compute_state_digest(host.tree)
        prev = host.preview_topology_handoff(plan, inp, as_of_ts=15)
        self.assertEqual(prev["awards_summary"]["sub"]["alice"], ("1", "0"))
        self.assertEqual(prev["awards_summary"]["peer"]["bob"], ("1", "2"))
        self.assertIn("rev_m", prev["sg07_bars"])
        self.assertEqual(compute_state_digest(host.tree), dig0)
        self.assertEqual(host.independence_status()["open_cases"], {})

        host.review_recognition("root", ("ctrl", "carol"), NeedClass.DISCRETIONARY, "ctrl/carol:extra", F(1), _ev(F(1)), [_vp("X1"), _vp("X2")], _pv("X1", "X2"), 2, valid_through=10)
        with self.assertRaises(TopologyHandoffError):
            host.apply_topology_handoff(plan, _build_approvals(host, plan), "h_stale", dry_run_inputs=inp, as_of_ts=16, expected_preview_digest=prev["preview_digest"])

        fresh = host.preview_topology_handoff(plan, inp, as_of_ts=16)
        host.apply_topology_handoff(plan, _build_approvals(host, plan), "h1", dry_run_inputs=inp, as_of_ts=16, expected_preview_digest=fresh["preview_digest"])
        r2 = host.run_round(2, inp, transaction_id="r2", as_of_ts=17)
        self.assertEqual((str(r2.nodes["sub"].awards["alice"].preservation), str(r2.nodes["sub"].awards["alice"].operating)), fresh["awards_summary"]["sub"]["alice"])
        self.assertEqual((str(r2.nodes["peer"].awards["bob"].preservation), str(r2.nodes["peer"].awards["bob"].operating)), fresh["awards_summary"]["peer"]["bob"])
        dig_c = compute_state_digest(host.tree)
        host.close()
        host = op()
        self.assertEqual(host.verify_host(), [])
        self.assertEqual(compute_state_digest(host.tree), dig_c)
        host.close()

    def test_a12_direct_mutation_blocked_everywhere_and_rollback_on_save_error(self) -> None:
        host = StageGHost.open(self._make_a01_tree, self.db, self.cp, self.ROSTER, ("EXT1",))
        inp = self._make_a01_inputs()
        self._register_a01(host)
        host.run_round(1, inp, transaction_id="r1", as_of_ts=0)

        host.tree.topology.nodes["root"].authority.adopt_criterion("sneaky", "unvalidated", 2)
        with self.assertRaises(ValueError):
            host.persist_recognition("sneaky")
        with self.assertRaises(ValueError):
            host.update_roster(self.ROSTER)
        with self.assertRaises(ValueError):
            host.run_round(2, inp, transaction_id="r2", as_of_ts=5)
        host.close()

        host = StageGHost.open(self._make_a01_tree, self.db, self.cp, self.ROSTER, ("EXT1",))
        orig_persist = host.store.persist_side_state
        def _boom(*a, **k):
            raise IOError("disk full")
        host.store.persist_side_state = _boom  # type: ignore[method-assign]
        try:
            with self.assertRaises(IOError):
                host.adopt_criterion("root", "fail_crit", "nope", 2)
        finally:
            host.store.persist_side_state = orig_persist  # type: ignore[method-assign]
        self.assertNotIn("fail_crit", host.tree.topology.nodes["root"].authority.criteria)
        self.assertEqual(host.verify_host(), [])
        host.close()

    def test_a13_legacy_migration_interruption_and_missing_table_fail_closed(self) -> None:
        tree_v3 = self._make_a01_tree()
        inp = self._make_a01_inputs()
        legacy_recognize(tree_v3, inp)
        store_v3 = HostStore(self.db, self.cp)
        store_v3.initialize_tree(tree_v3)
        store_v3.persist_side_state(tree_v3, "recognition_updated", {"note": "legacy_v03"})
        tree_v3.run_round(1, inp, transaction_id="r1")
        store_v3.commit_round(tree_v3, referrals=())
        store_v3.close()
        conn = sqlite3.connect(str(self.db))
        for tbl in ("sg07_panel_records", "sg07_source_attestations", "sg07_review_cases", "sg07_emergency_grants"):
            conn.execute(f"DROP TABLE IF EXISTS {tbl}")
        conn.commit()
        conn.close()

        def _crash_mid(pt: str) -> None:
            if pt == "mid_write":
                raise CrashInjected("mid_write")
        with self.assertRaises(CrashInjected):
            StageGHost.open(self._make_a01_tree, self.db, self.cp, self.ROSTER, ("EXT1",), migration_crash_hook=_crash_mid)

        h_mig = StageGHost.open(self._make_a01_tree, self.db, self.cp, self.ROSTER, ("EXT1",))
        st = h_mig.independence_status()
        self.assertTrue(len(st["records"]) > 0)
        self.assertTrue(all(r.provenance_status == "legacy_unverified" for r in st["records"].values()))
        self.assertTrue(len(st["open_cases"]) > 0)
        self.assertEqual(len([e for e in h_mig.store.load_audit_chain() if e.kind == "sg07_legacy_migration"]), 1)
        h_mig.close()

        h_again = StageGHost.open(self._make_a01_tree, self.db, self.cp, self.ROSTER, ("EXT1",))
        self.assertEqual(len([e for e in h_again.store.load_audit_chain() if e.kind == "sg07_legacy_migration"]), 1)
        h_again.close()

        conn = sqlite3.connect(str(self.db))
        conn.execute("DROP TABLE sg07_panel_records")
        conn.commit()
        conn.close()
        with self.assertRaises(StorageError):
            StageGHost.open(self._make_a01_tree, self.db, self.cp, self.ROSTER, ("EXT1",))

    def test_a14_handoff_later_lapse_failed_sidecar_restart_and_replay(self) -> None:
        def mk():
            return HolonTree(Holon("root", (
                Holon("left", (Holon("sub"), Holon("peer")), commons(100, flow=4)),
                Holon("ctrl", (Holon("mover"),), commons(100, flow=4)),
            ), commons(100, flow=12)))
        inp1 = {
            "sub": NodeRoundInput((_ent("alice", 1, 2, 2),)),
            "peer": NodeRoundInput((_ent("bob", 1, 2, 2),)),
            "ctrl": NodeRoundInput((_ent("carol", 1, 0, 0),)),
            "mover": NodeRoundInput((_ent("rev_m", 0, 0, 0),)),
        }
        op = lambda: StageGHost.open(mk, self.db, self.cp, self.ROSTER, ("EXT1", "EXT2"))
        host = op()
        for cid in ("left", "root"):
            host.review_recognition(cid, ("sub", "alice"), NeedClass.PRESERVATION, "sub/alice:preservation", F(1), _ev(F(1)), [_vp("R_A1"), _vp("R_A2")], _pv("R_A1", "R_A2"), 0)
            host.review_recognition(cid, ("sub", "alice"), NeedClass.OPERATING, "sub/alice:alice_job", F(2), _ev(F(2), F(2)), [_vp("R_A1"), _vp("R_A2")], _pv("R_A1", "R_A2"), 0, assignment_id="alice_job", commitment_id="alice_com", floor=F(2))
            host.review_recognition(cid, ("peer", "bob"), NeedClass.PRESERVATION, "peer/bob:preservation", F(1), _ev(F(1)), [_vp("R_B1"), _vp("R_B2")], _pv("R_B1", "R_B2"), 0)
            host.review_recognition(cid, ("peer", "bob"), NeedClass.OPERATING, "peer/bob:bob_job", F(2), _ev(F(2), F(2)), [_vp("R_B1"), _vp("R_B2")], _pv("R_B1", "R_B2"), 0, assignment_id="bob_job", commitment_id="bob_com", floor=F(2))
        host.review_recognition("ctrl", ("ctrl", "carol"), NeedClass.PRESERVATION, "ctrl/carol:preservation", F(1), _ev(F(1)), [_vp("R_C1"), _vp("R_C2")], _pv("R_C1", "R_C2"), 0)
        host.review_recognition("root", ("ctrl", "carol"), NeedClass.PRESERVATION, "ctrl/carol:preservation", F(1), _ev(F(1)), [_vp("R_C1"), _vp("R_C2")], _pv("R_C1", "R_C2"), 0)

        host.run_round(1, inp1, transaction_id="r1", as_of_ts=0)
        plan = TopologyHandoffPlan("mover", "ctrl", "left", {"sub": "unchanged", "peer": "unchanged", "ctrl": "unchanged", "mover": "unchanged"})
        apprs = _build_approvals(host, plan)
        rec_h1 = host.apply_topology_handoff(plan, apprs, "h1", dry_run_inputs=inp1, as_of_ts=5)
        self.assertEqual(rec_h1.to_epoch, 2)

        inp2 = {**inp1, "sub": NodeRoundInput(inp1["sub"].entities, sponsors={"alice": "R_A1"})}
        def _after_pub(pt: str) -> None:
            if pt == "after_publish":
                raise CrashInjected("after_publish")
        with self.assertRaises(CrashInjected):
            host.run_round(2, inp2, transaction_id="r2", crash_hook=_after_pub, as_of_ts=12)
        host.close()

        host = op()
        self.assertEqual(host.verify_host(), [])
        oc = host.independence_status()["cases"]["sg07_case:recognition:operating:sub/alice:alice_job"]
        self.assertEqual((oc.deadline_ts, oc.alt_deadline_ts), (60, 84))
        audit_pre = host.store.last_audit_entry().seq

        rep_h1 = host.apply_topology_handoff(plan, apprs, "h1", dry_run_inputs=inp1, as_of_ts=5)
        rep_r2 = host.run_round(2, inp2, transaction_id="r2", as_of_ts=12)
        self.assertEqual(rep_h1.transaction_id, "h1")
        self.assertEqual(rep_r2.nodes["sub"].awards["alice"].operating, F(0))
        self.assertEqual(host.store.last_audit_entry().seq, audit_pre)
        host.close()

    def test_a15_preservation_transfer_single_cap_and_conflicted_replacement_blocked(self) -> None:
        def mk():
            return HolonTree(Holon("root", (Holon("sub"),), commons(100, flow=10)))
        host = StageGHost.open(mk, self.db, self.cp, self.ROSTER, ("EXT1",))
        host.review_recognition("root", ("sub", "alice"), NeedClass.PRESERVATION, "duty-1", F(2), _ev(F(2)), [_vp("R1"), _vp("R2")], _pv("R1", "R2"), 0)
        host.review_recognition("root", ("sub", "bob"), NeedClass.PRESERVATION, "duty-1", F(3), _ev(F(3)), [_vp("R3"), _vp("R4")], _pv("R3", "R4"), 0)
        host.appeal_recognition("root", ("sub", "bob"), NeedClass.PRESERVATION, "duty-1", F(3), _ev(F(3)), [_vp("T1"), _vp("T2")], _pv("T1", "T2"), 1)

        inp1 = {
            "sub": NodeRoundInput(
                (_ent("alice", 2), _ent("bob", 3)),
                claims=(
                    SharedClaim("d_a", "alice", "alice", NeedClass.PRESERVATION, "duty-1", F(2)),
                    SharedClaim("d_b", "bob", "bob", NeedClass.PRESERVATION, "duty-1", F(3)),
                ),
                sponsors={"bob": "T1"},
            )
        }
        r1 = host.run_round(1, inp1, transaction_id="r1", as_of_ts=10)
        total_paid = r1.nodes["sub"].awards["alice"].preservation + r1.nodes["sub"].awards["bob"].preservation
        self.assertEqual(total_paid, F(2))
        self.assertEqual(r1.nodes["sub"].awards["bob"].preservation, F(0))

        with self.assertRaises(SG07Error):
            host.appeal_recognition("root", ("sub", "bob"), NeedClass.PRESERVATION, "duty-1", F(2), _ev(F(2)), [_vp("T2"), _vp("N1"), _vp("N2")], _pv("T2", "N1", "N2"), 2)
        host.appeal_recognition("root", ("sub", "bob"), NeedClass.PRESERVATION, "duty-1", F(2), _ev(F(2), attested_by="lab_new"), [_vp("N1"), _vp("N2")], _pv("N1", "N2"), 2)
        self.assertEqual(host.independence_status()["cases"]["sg07_case:recognition:preservation:duty-1"].status, "closed")
        host.close()


    # -- RC2 Finding 1: Per-authority replacement closure (both orders + restart + second lapse) -----
    def test_rc2_1_per_authority_closure_both_orders_and_second_lapse(self) -> None:
        pcid = "sg07_case:recognition:preservation:sub/alice:preservation"

        # Test both replacement orders: (left only -> paid=0, then root -> closed & paid=1)
        # and (root only -> paid=0, then left -> closed & paid=1)
        for first_auth, second_auth in (("left", "root"), ("root", "left")):
            with tempfile.TemporaryDirectory() as td:
                db, cp = Path(td)/"h.db", Path(td)/"c.json"
                op = lambda: StageGHost.open(self._make_a01_tree, db, cp, self.ROSTER, ("EXT1", "EXT2"))
                h = op()
                self._register_a01(h)
                h.run_round(1, self._make_a01_inputs(), transaction_id="r1", as_of_ts=0)
                h.run_round(2, self._make_a01_inputs(alice_sponsor="R_A1"), transaction_id="r2", as_of_ts=10)
                h.advance_clock(82)

                # Replace ONLY `first_auth`: case MUST stay unresolved (hard_stop_withheld) & pay 0 after restart!
                h.appeal_recognition(
                    first_auth, ("sub", "alice"), NeedClass.PRESERVATION, "sub/alice:preservation",
                    F(1), _ev(F(1), attested_by=f"lab_{first_auth}"),
                    [_vp(f"{first_auth}N1"), _vp(f"{first_auth}N2")], _pv(f"{first_auth}N1", f"{first_auth}N2"), 3,
                )
                self.assertEqual(h.independence_status()["cases"][pcid].status, "hard_stop_withheld")
                h.close()
                h = op()
                r3 = h.run_round(3, self._make_a01_inputs(), transaction_id="r3", as_of_ts=85)
                self.assertEqual(r3.nodes["sub"].awards["alice"].preservation, F(0))
                self.assertEqual(h.independence_status()["cases"][pcid].status, "hard_stop_withheld")

                # Now replace `second_auth`: case closes and round 4 pays 1 after restart!
                h.appeal_recognition(
                    second_auth, ("sub", "alice"), NeedClass.PRESERVATION, "sub/alice:preservation",
                    F(1), _ev(F(1), attested_by=f"lab_{second_auth}"),
                    [_vp(f"{second_auth}N1"), _vp(f"{second_auth}N2")], _pv(f"{second_auth}N1", f"{second_auth}N2"), 4,
                )
                self.assertEqual(h.independence_status()["cases"][pcid].status, "closed")
                h.close()
                h = op()
                r4 = h.run_round(4, self._make_a01_inputs(), transaction_id="r4", as_of_ts=90)
                self.assertEqual(r4.nodes["sub"].awards["alice"].preservation, F(1))

                # Second lapse AFTER closure: second_auth's replacement voter becomes sponsor -> fresh open case!
                r5 = h.run_round(5, self._make_a01_inputs(alice_sponsor=f"{second_auth}N1"), transaction_id="r5", as_of_ts=100)
                c_second = h.independence_status()["cases"][pcid]
                self.assertEqual(c_second.status, "open")
                self.assertEqual((c_second.deadline_ts, c_second.alt_deadline_ts), (148, 172))
                self.assertEqual(len(c_second.record_ids), 1)  # only the newly lapsed second_auth record
                h.close()

    # -- RC2 Finding 2: Emergency voter independence (clean control, prior stake, incoming, handoff) --
    def test_rc2_2_emergency_voter_independence_prior_incoming_and_handoff(self) -> None:
        pcid = "sg07_case:recognition:preservation:sub/alice:preservation"

        # 1. Prior stake: EM1 sponsors alice in R3 -> EM1 barred from emergency authorization at hard stop!
        with tempfile.TemporaryDirectory() as td:
            h = StageGHost.open(
                self._make_a01_tree, Path(td)/"h.db", Path(td)/"c.json", self.ROSTER, ("EXT1", "EXT2"),
                emergency_roster=("EM1", "EM2", "EM3"), emergency_cap_fraction=F(1, 2),
            )
            self._register_a01(h)
            h.run_round(1, self._make_a01_inputs(), transaction_id="r1", as_of_ts=0)
            h.run_round(2, self._make_a01_inputs(alice_sponsor="R_A1"), transaction_id="r2", as_of_ts=10)
            h.run_round(3, self._make_a01_inputs(alice_sponsor="EM1"), transaction_id="r3", as_of_ts=40)
            h.advance_clock(82)
            self.assertIn("EM1", h.independence_status()["cases"][pcid].barred_actors)
            with self.assertRaises(SG07Error):
                h.authorize_emergency_preservation(pcid, _pv("EM1", "EM2"), interval_round=4, as_of_ts=83)
            # Clean independent pair (EM2, EM3) STILL succeeds!
            g = h.authorize_emergency_preservation(pcid, _pv("EM2", "EM3"), interval_round=4, as_of_ts=83)
            self.assertEqual(g.authorized_voters, ("EM2", "EM3"))
            r4 = h.run_round(4, self._make_a01_inputs(), transaction_id="r4", as_of_ts=84)
            self.assertEqual(r4.nodes["sub"].awards["alice"].preservation, F(1, 2))
            h.close()

        # 2. Incoming stake at delivery: EM1 independent at auth, sponsors alice in grant round -> invalidated, paid=0!
        with tempfile.TemporaryDirectory() as td:
            db, cp = Path(td)/"h.db", Path(td)/"c.json"
            op = lambda: StageGHost.open(
                self._make_a01_tree, db, cp, self.ROSTER, ("EXT1", "EXT2"),
                emergency_roster=("EM1", "EM2", "EM3"), emergency_cap_fraction=F(1, 2),
            )
            h = op()
            self._register_a01(h)
            h.run_round(1, self._make_a01_inputs(), transaction_id="r1", as_of_ts=0)
            h.run_round(2, self._make_a01_inputs(alice_sponsor="R_A1"), transaction_id="r2", as_of_ts=10)
            h.advance_clock(82)
            g = h.authorize_emergency_preservation(pcid, _pv("EM1", "EM2"), interval_round=3, as_of_ts=83)
            r3 = h.run_round(3, self._make_a01_inputs(alice_sponsor="EM1"), transaction_id="r3", as_of_ts=84)
            self.assertEqual(r3.nodes["sub"].awards["alice"].preservation, F(0))
            g_after = h.independence_status()["grants"][g.grant_id]
            self.assertEqual(g_after.status, "invalidated_conflict")
            self.assertIn("EM1", g_after.invalidation_reason or "")
            h.close()
            h = op()
            self.assertEqual(h.verify_host(), [])
            self.assertEqual(h.independence_status()["grants"][g.grant_id].status, "invalidated_conflict")
            h.close()

        # 3. Handoff pulls emergency voter EM1 into left's subtree -> grant invalidated on handoff!
        with tempfile.TemporaryDirectory() as td:
            def mk_em_mv():
                return HolonTree(Holon("root", (
                    Holon("left", (Holon("sub"), Holon("peer")), commons(100, flow=4)),
                    Holon("ctrl", (Holon("mover"),), commons(100, flow=4)),
                ), commons(100, flow=12)))
            inp = {
                "sub": NodeRoundInput((_ent("alice", 1, 2, 2),)),
                "peer": NodeRoundInput((_ent("bob", 1, 2, 2),)),
                "ctrl": NodeRoundInput((_ent("carol", 1, 0, 0),)),
                "mover": NodeRoundInput((_ent("EM1", 0, 0, 0),)),
            }
            h = StageGHost.open(
                mk_em_mv, Path(td)/"h.db", Path(td)/"c.json", self.ROSTER, ("EXT1", "EXT2"),
                emergency_roster=("EM1", "EM2", "EM3"), emergency_cap_fraction=F(1, 2),
            )
            # Only `left` recognizes alice's preservation with R_A1/R_A2 (EM1 is in mover under ctrl, outside left)
            h.review_recognition("left", ("sub", "alice"), NeedClass.PRESERVATION, "sub/alice:preservation", F(1), _ev(F(1)), [_vp("R_A1"), _vp("R_A2")], _pv("R_A1", "R_A2"), 0)
            h.review_recognition("root", ("sub", "alice"), NeedClass.PRESERVATION, "sub/alice:preservation", F(1), _ev(F(1)), [_vp("R_R1"), _vp("R_R2")], _pv("R_R1", "R_R2"), 0)
            for cid in ("left", "root"):
                h.review_recognition(cid, ("peer", "bob"), NeedClass.PRESERVATION, "peer/bob:preservation", F(1), _ev(F(1)), [_vp("R_B1"), _vp("R_B2")], _pv("R_B1", "R_B2"), 0)
            h.review_recognition("ctrl", ("ctrl", "carol"), NeedClass.PRESERVATION, "ctrl/carol:preservation", F(1), _ev(F(1)), [_vp("R_C1"), _vp("R_C2")], _pv("R_C1", "R_C2"), 0)
            h.review_recognition("root", ("ctrl", "carol"), NeedClass.PRESERVATION, "ctrl/carol:preservation", F(1), _ev(F(1)), [_vp("R_C1"), _vp("R_C2")], _pv("R_C1", "R_C2"), 0)
            h.run_round(1, inp, transaction_id="r1", as_of_ts=0)
            inp2 = {**inp, "sub": NodeRoundInput(inp["sub"].entities, sponsors={"alice": "R_A1"})}
            h.run_round(2, inp2, transaction_id="r2", as_of_ts=10)
            h.advance_clock(82)
            # EM1 is outside `left` (case only involves `left`), so EM1+EM2 can authorize for round 3
            g = h.authorize_emergency_preservation(pcid, _pv("EM1", "EM2"), interval_round=3, as_of_ts=83)
            # Handoff moves `mover` (containing EM1) into `left` -> preview & commit invalidate EM1's grant!
            plan = TopologyHandoffPlan("mover", "ctrl", "left", {"sub": {"alice": "1->0"}, "peer": "unchanged", "ctrl": "unchanged", "mover": "unchanged"})
            prev = h.preview_topology_handoff(plan, inp2, as_of_ts=83)
            self.assertEqual(prev["awards_summary"]["sub"]["alice"], ("0", "0"))
            h.apply_topology_handoff(plan, _build_approvals(h, plan), "h_em", dry_run_inputs=inp2, as_of_ts=83, expected_preview_digest=prev["preview_digest"])
            self.assertEqual(h.independence_status()["grants"][g.grant_id].status, "invalidated_conflict")
            r3 = h.run_round(3, inp2, transaction_id="r3", as_of_ts=84)
            self.assertEqual(r3.nodes["sub"].awards["alice"].preservation, F(0))
            h.close()

    # -- RC2 Finding 3: Round deadline enforced even when elapsed hours do not advance ----------------
    def test_rc2_3_round_deadline_enforced_without_elapsed_hours(self) -> None:
        pcid = "sg07_case:recognition:preservation:sub/alice:preservation"
        for advance_ts in (False, True):
            with tempfile.TemporaryDirectory() as td:
                db, cp = Path(td)/"h.db", Path(td)/"c.json"
                op = lambda: StageGHost.open(self._make_a01_tree, db, cp, self.ROSTER, ("EXT1", "EXT2", "EXT3"))
                h = op()
                self._register_a01(h)
                h.run_round(1, self._make_a01_inputs(), transaction_id="r1", as_of_ts=0)
                h.run_round(2, self._make_a01_inputs(alice_sponsor="R_A1"), transaction_id="r2", as_of_ts=10)
                self.assertEqual(h.independence_status()["cases"][pcid].status, "open")

                # Round 3 (before 48h elapsed!): primary round deadline triggers transfer to alternate!
                r3 = h.run_round(3, self._make_a01_inputs(), transaction_id="r3", as_of_ts=13 if advance_ts else None)
                c3 = h.independence_status()["cases"][pcid]
                self.assertEqual(c3.status, "transferred_to_alternate")
                self.assertEqual(c3.recipient_id, "EXT2")
                self.assertEqual(c3.alt_deadline_ts, 82)  # immutable outer bound preserved
                self.assertEqual(r3.nodes["sub"].awards["alice"].preservation, F(1))

                # Round 4 (still before 72h elapsed!): alternate round deadline hits hard stop -> withheld (0)!
                r4 = h.run_round(4, self._make_a01_inputs(), transaction_id="r4", as_of_ts=14 if advance_ts else None)
                c4 = h.independence_status()["cases"][pcid]
                self.assertEqual(c4.status, "hard_stop_withheld")
                self.assertEqual(r4.nodes["sub"].awards["alice"].preservation, F(0))

                # Survives restart cleanly
                h.close()
                h = op()
                self.assertEqual(h.verify_host(), [])
                self.assertEqual(h.independence_status()["cases"][pcid].status, "hard_stop_withheld")
                h.close()

    # -- RC2 Finding 4: Invalid/premature grant intervals rejected WITHOUT consuming single-use grant -
    def test_rc2_4_invalid_emergency_intervals_rejected_without_consuming_grant(self) -> None:
        pcid = "sg07_case:recognition:preservation:sub/alice:preservation"
        op = lambda: StageGHost.open(
            self._make_a01_tree, self.db, self.cp, self.ROSTER, ("EXT1", "EXT2"),
            emergency_roster=("EM1", "EM2", "EM3"), emergency_cap_fraction=F(1, 2),
        )
        h = op()
        self._register_a01(h)
        h.run_round(1, self._make_a01_inputs(), transaction_id="r1", as_of_ts=0)
        h.run_round(2, self._make_a01_inputs(alice_sponsor="R_A1"), transaction_id="r2", as_of_ts=10)

        # 1. Premature authorization (hour 11, before hard stop at 82) -> rejected, grant NOT consumed!
        with self.assertRaises(SG07Error):
            h.authorize_emergency_preservation(pcid, _pv("EM1", "EM2"), interval_round=3, as_of_ts=11)
        c_after_early = h.independence_status()["cases"][pcid]
        self.assertEqual(c_after_early.status, "open")
        self.assertFalse(c_after_early.emergency_grant_used)
        self.assertEqual(h.independence_status()["grants"], {})

        # 2. Advance to hard stop (82h); already-settled interval 1 and skipped interval 5 -> rejected, NOT consumed!
        h.advance_clock(82)
        with self.assertRaises(ValueError):
            h.authorize_emergency_preservation(pcid, _pv("EM1", "EM2"), interval_round=1, as_of_ts=83)
        with self.assertRaises(ValueError):
            h.authorize_emergency_preservation(pcid, _pv("EM1", "EM2"), interval_round=5, as_of_ts=83)
        c_after_bad = h.independence_status()["cases"][pcid]
        self.assertEqual(c_after_bad.status, "hard_stop_withheld")
        self.assertFalse(c_after_bad.emergency_grant_used)

        # 3. Legitimate authorization for next unsettled round (3) STILL succeeds, pays 1/2, marks status="used", and survives restart!
        g = h.authorize_emergency_preservation(pcid, _pv("EM1", "EM2"), interval_round=3, as_of_ts=83)
        self.assertEqual(g.status, "active")
        h.close()
        h = op()
        self.assertEqual(h.verify_host(), [])
        r3 = h.run_round(3, self._make_a01_inputs(), transaction_id="r3", as_of_ts=84)
        self.assertEqual(r3.nodes["sub"].awards["alice"].preservation, F(1, 2))
        self.assertEqual(h.independence_status()["grants"][g.grant_id].status, "used")
        self.assertTrue(h.independence_status()["cases"][pcid].emergency_grant_used)
        h.close()


    # -- RC3 B1: Persistent provisional_ended + emergency caps (1/4 & 1/2, round & elapsed, w/ restart) -
    def test_rc3_1_b1_emergency_caps_round_and_elapsed_with_restarts(self) -> None:
        pcid = "sg07_case:recognition:preservation:sub/alice:preservation"
        for cap_frac in (F(1, 4), F(1, 2)):
            for trigger in ("elapsed", "round"):
                for reboot in (False, True):
                    with tempfile.TemporaryDirectory() as td:
                        db, cp = Path(td)/"h.db", Path(td)/"c.json"
                        op = lambda: StageGHost.open(
                            self._make_a01_tree, db, cp, self.ROSTER, ("EXT1", "EXT2", "EXT3"),
                            emergency_roster=("EM1", "EM2", "EM3"), emergency_cap_fraction=cap_frac,
                        )
                        h = op()
                        self._register_a01(h)
                        h.run_round(1, self._make_a01_inputs(), transaction_id="r1", as_of_ts=0)
                        h.run_round(2, self._make_a01_inputs(alice_sponsor="R_A1"), transaction_id="r2", as_of_ts=10)
                        if trigger == "elapsed":
                            h.advance_clock(82)
                            r_idx, ts_auth = 3, 83
                        else:
                            h.run_round(3, self._make_a01_inputs(), transaction_id="r3", as_of_ts=13)
                            r4 = h.run_round(4, self._make_a01_inputs(), transaction_id="r4", as_of_ts=14)
                            self.assertEqual(r4.nodes["sub"].awards["alice"].preservation, F(0))
                            r_idx, ts_auth = 5, 15
                        c_hs = h.independence_status()["cases"][pcid]
                        self.assertTrue(c_hs.provisional_ended)
                        self.assertEqual(c_hs.status, "hard_stop_withheld")

                        g = h.authorize_emergency_preservation(pcid, _pv("EM1", "EM2"), interval_round=r_idx, as_of_ts=ts_auth)
                        self.assertEqual(g.cap_amount, str(cap_frac))
                        self.assertTrue(h.independence_status()["cases"][pcid].provisional_ended)
                        if reboot:
                            h.close()
                            h = op()
                            self.assertEqual(h.verify_host(), [])
                            self.assertTrue(h.independence_status()["cases"][pcid].provisional_ended)

                        rep = h.run_round(r_idx, self._make_a01_inputs(), transaction_id=f"r{r_idx}", as_of_ts=ts_auth + 1)
                        self.assertEqual(rep.nodes["sub"].awards["alice"].preservation, cap_frac)
                        g_after = h.independence_status()["grants"][g.grant_id]
                        self.assertEqual(g_after.status, "used")
                        self.assertTrue(g_after.expired)
                        # Following round withholds again (no renewal)
                        rep_next = h.run_round(r_idx + 1, self._make_a01_inputs(), transaction_id=f"r{r_idx+1}", as_of_ts=ts_auth + 2)
                        self.assertEqual(rep_next.nodes["sub"].awards["alice"].preservation, F(0))
                        h.close()

    # -- RC3 B2: Handoff preview matches round hard-stop settlement (read-only + false rejected + restart)
    def test_rc3_2_b2_handoff_preview_matches_settlement_and_rejects_false_unchanged(self) -> None:
        def mk():
            return HolonTree(Holon("root", (
                Holon("left", (Holon("sub"), Holon("peer")), commons(100, flow=4)),
                Holon("ctrl", (Holon("mover"),), commons(100, flow=4)),
            ), commons(100, flow=12)))

        for reboot_before_r4 in (False, True):
            with tempfile.TemporaryDirectory() as td:
                db, cp = Path(td)/"h.db", Path(td)/"c.json"
                op = lambda: StageGHost.open(mk, db, cp, self.ROSTER, ("EXT1", "EXT2", "EXT3"))
                h = op()
                self._register_a01(h)
                h.run_round(1, self._make_a01_inputs(), transaction_id="r1", as_of_ts=0)
                h.run_round(2, self._make_a01_inputs(alice_sponsor="R_A1"), transaction_id="r2", as_of_ts=10)
                h.run_round(3, self._make_a01_inputs(), transaction_id="r3", as_of_ts=13)

                inputs = self._make_a01_inputs()
                dig_before = compute_state_digest(h.tree)
                cases_before = dict(h.independence_status()["cases"])

                bad_plan = TopologyHandoffPlan("mover", "ctrl", "left", {"mover": "unchanged", "peer": "unchanged", "sub": "unchanged", "ctrl": "unchanged"})
                prev = h.preview_topology_handoff(bad_plan, inputs, as_of_ts=14)
                # Preview MUST predict round 4 hard-stop withholding (0) and remain 100% read-only!
                self.assertEqual(prev["awards_summary"]["sub"]["alice"], ("0", "0"))
                self.assertEqual(prev["projected_settlement"]["sub"], {"alice": "1->0"})
                self.assertEqual(compute_state_digest(h.tree), dig_before)
                self.assertEqual(h.independence_status()["cases"], cases_before)

                # False 'unchanged' plan rejected!
                with self.assertRaises(TopologyHandoffError):
                    h.apply_topology_handoff(bad_plan, _build_approvals(h, bad_plan), "h_bad", dry_run_inputs=inputs, as_of_ts=14, expected_preview_digest=prev["preview_digest"])

                # Honest plan using prev["projected_settlement"] succeeds and matches round 4 actual!
                good_plan = TopologyHandoffPlan("mover", "ctrl", "left", prev["projected_settlement"])
                good_prev = h.preview_topology_handoff(good_plan, inputs, as_of_ts=14)
                receipt = h.apply_topology_handoff(good_plan, _build_approvals(h, good_plan), "h_ok", dry_run_inputs=inputs, as_of_ts=14, expected_preview_digest=good_prev["preview_digest"])
                self.assertEqual(receipt.host_projected_settlement["sub"], {"alice": "1->0"})

                if reboot_before_r4:
                    h.close()
                    h = op()
                    self.assertEqual(h.verify_host(), [])

                r4 = h.run_round(4, inputs, transaction_id="r4", as_of_ts=14)
                self.assertEqual(r4.nodes["sub"].awards["alice"].preservation, F(good_prev["awards_summary"]["sub"]["alice"][0]))
                self.assertEqual(r4.nodes["sub"].awards["alice"].preservation, F(0))
                h.close()

    # -- RC3 B3 + Clock-Order Invariance: all 8 traces + immutability on later tick ------------------
    def test_rc3_3_b3_and_clock_order_all_eight_traces(self) -> None:
        pcid = "sg07_case:recognition:preservation:sub/alice:preservation"
        for roster in (("EXT1", "EXT2", "EXT3"), ()):
            expected = (
                ("transferred_to_alternate" if roster else "escalation_unroutable", 3, 82, F(1)),
                ("hard_stop_withheld", 3, 82, F(0)),
            )
            for reboot in (False, True):
                for tick_first in (False, True):
                    with tempfile.TemporaryDirectory() as td:
                        db, cp = Path(td)/"h.db", Path(td)/"c.json"
                        op = lambda: StageGHost.open(self._make_a01_tree, db, cp, self.ROSTER, roster)
                        h = op()
                        self._register_a01(h)
                        h.run_round(1, self._make_a01_inputs(), transaction_id="r1", as_of_ts=0)
                        h.run_round(2, self._make_a01_inputs(alice_sponsor="R_A1"), transaction_id="r2", as_of_ts=10)
                        if tick_first:
                            h.advance_clock(58)
                        if reboot:
                            h.close()
                            h = op()
                        r3 = h.run_round(3, self._make_a01_inputs(), transaction_id="r3", as_of_ts=58)
                        c3 = h.independence_status()["cases"][pcid]
                        res3 = (c3.status, c3.alt_due_before_round, c3.alt_deadline_ts, r3.nodes["sub"].awards["alice"].preservation)
                        # A later tick between round 3 and round 4 must never move alt_due_before_round later!
                        h.advance_clock(59)
                        self.assertEqual(h.independence_status()["cases"][pcid].alt_due_before_round, 3)
                        r4 = h.run_round(4, self._make_a01_inputs(), transaction_id="r4", as_of_ts=59)
                        c4 = h.independence_status()["cases"][pcid]
                        res4 = (c4.status, c4.alt_due_before_round, c4.alt_deadline_ts, r4.nodes["sub"].awards["alice"].preservation)
                        self.assertEqual((res3, res4), expected)
                        self.assertTrue(c4.provisional_ended)
                        h.close()

    # -- RC3 P1: Continuing strict majority at emergency delivery (3-2 -> 2-2 fails; 3-1 -> 2-1 passes)
    def test_rc3_4_p1_continuing_strict_majority_tie_vs_control(self) -> None:
        pcid = "sg07_case:recognition:preservation:sub/alice:preservation"

        # 1. 3-2 -> EM1 becomes sponsor -> 2-2 tie -> invalidated_conflict, paid=0, original ballots preserved
        with tempfile.TemporaryDirectory() as td:
            db, cp = Path(td)/"h.db", Path(td)/"c.json"
            op = lambda: StageGHost.open(
                self._make_a01_tree, db, cp, self.ROSTER, ("EXT1", "EXT2", "EXT3"),
                emergency_roster=("EM1", "EM2", "EM3", "EM4", "EM5"), emergency_cap_fraction=F(1, 2),
            )
            h = op()
            self._register_a01(h)
            h.run_round(1, self._make_a01_inputs(), transaction_id="r1", as_of_ts=0)
            h.run_round(2, self._make_a01_inputs(alice_sponsor="R_A1"), transaction_id="r2", as_of_ts=10)
            h.advance_clock(82)
            votes_3_2 = _pv("EM1", "EM2", "EM3") + (PanelVote("EM4", False), PanelVote("EM5", False))
            g = h.authorize_emergency_preservation(pcid, votes_3_2, interval_round=3, as_of_ts=83)
            self.assertEqual(g.original_yes_voters, ("EM1", "EM2", "EM3"))
            self.assertEqual(g.original_no_voters, ("EM4", "EM5"))

            r3 = h.run_round(3, self._make_a01_inputs(alice_sponsor="EM1"), transaction_id="r3", as_of_ts=84)
            self.assertEqual(r3.nodes["sub"].awards["alice"].preservation, F(0))
            h.close()
            h = op()
            self.assertEqual(h.verify_host(), [])
            stored = h.independence_status()["grants"][g.grant_id]
            self.assertEqual(stored.status, "invalidated_conflict")
            self.assertIn("lost_strict_majority", stored.invalidation_reason or "")
            self.assertEqual(stored.original_yes_voters, ("EM1", "EM2", "EM3"))
            self.assertEqual(stored.original_no_voters, ("EM4", "EM5"))
            self.assertEqual(stored.authorized_voters, ("EM2", "EM3"))
            self.assertEqual(stored.eligible_no_voters, ("EM4", "EM5"))
            h.close()

        # 2. Control: 3-1 -> EM1 becomes sponsor -> 2-1 still strict majority + quorum -> paid=1/2, status=used
        with tempfile.TemporaryDirectory() as td:
            db, cp = Path(td)/"h.db", Path(td)/"c.json"
            op = lambda: StageGHost.open(
                self._make_a01_tree, db, cp, self.ROSTER, ("EXT1", "EXT2", "EXT3"),
                emergency_roster=("EM1", "EM2", "EM3", "EM4"), emergency_cap_fraction=F(1, 2),
            )
            h = op()
            self._register_a01(h)
            h.run_round(1, self._make_a01_inputs(), transaction_id="r1", as_of_ts=0)
            h.run_round(2, self._make_a01_inputs(alice_sponsor="R_A1"), transaction_id="r2", as_of_ts=10)
            h.advance_clock(82)
            votes_3_1 = _pv("EM1", "EM2", "EM3") + (PanelVote("EM4", False),)
            g = h.authorize_emergency_preservation(pcid, votes_3_1, interval_round=3, as_of_ts=83)
            r3 = h.run_round(3, self._make_a01_inputs(alice_sponsor="EM1"), transaction_id="r3", as_of_ts=84)
            self.assertEqual(r3.nodes["sub"].awards["alice"].preservation, F(1, 2))
            h.close()
            h = op()
            stored = h.independence_status()["grants"][g.grant_id]
            self.assertEqual(stored.status, "used")
            self.assertEqual(stored.original_yes_voters, ("EM1", "EM2", "EM3"))
            self.assertEqual(stored.authorized_voters, ("EM2", "EM3"))
            self.assertEqual(stored.eligible_no_voters, ("EM4",))
            h.close()


    # -- RC4 B4: Identifier independence (permutations, unequal amounts, reversed insertion, 1 vs 2 lapsed, partial resolution, lower requested cap)
    def test_rc4_1_b4_identifier_independence_and_frozen_effective_entitlement(self) -> None:
        pcid = "sg07_case:recognition:preservation:sub/alice:preservation"

        # 1. All 16 identifier x clock x unequal-amount combinations + reversed insertion order
        for label in ("left", "west"):
            for reverse_order in (False, True):
                for clock in ("elapsed", "round"):
                    for left_amt, root_amt in ((2, 2), (2, 4), (4, 2), (4, 4)):
                        with tempfile.TemporaryDirectory() as td:
                            def mk(lbl=label):
                                return HolonTree(Holon("root", (Holon(lbl, (Holon("sub"),), commons(100, flow=10)),), commons(100, flow=10)))
                            db, cp = Path(td)/"h.db", Path(td)/"c.json"
                            op = lambda: StageGHost.open(mk, db, cp, ("J1", "J2"), ("E1", "E2"), emergency_roster=("M1", "M2"), emergency_cap_fraction=F(1, 2))
                            h = op()
                            pairs = [(label, left_amt), ("root", root_amt)]
                            if reverse_order:
                                pairs = list(reversed(pairs))
                            for n, a in pairs:
                                h.review_recognition(n, ("sub", "alice"), NeedClass.PRESERVATION, "sub/alice:preservation", F(a), _ev(F(a)), [_vp("R1"), _vp("R2")], _pv("R1", "R2"), 0)
                            def pay(i, ts):
                                inp = {"sub": NodeRoundInput((_ent("alice", 4),), sponsors={"alice": "R1"} if i == 2 else {})}
                                return h.run_round(i, inp, transaction_id=f"r{i}", as_of_ts=ts).nodes["sub"].awards["alice"].preservation
                            base = pay(1, 0)
                            self.assertEqual(base, F(min(left_amt, root_amt)))
                            self.assertEqual(pay(2, 10), base)
                            if clock == "elapsed":
                                h.advance_clock(82)
                                r, ts = 3, 83
                            else:
                                pay(3, 13)
                                self.assertEqual(pay(4, 14), F(0))
                                r, ts = 5, 15
                            g = h.authorize_emergency_preservation(pcid, _pv("M1", "M2"), interval_round=r, as_of_ts=ts)
                            self.assertEqual(F(g.cap_amount), base / 2)
                            h.close()
                            h = op()
                            self.assertEqual(h.verify_host(), [])
                            actual = pay(r, ts + 1)
                            self.assertEqual(actual, base / 2)
                            h.close()

        # 2. Only ONE authority lapses (root=4 lapses while west=2 stays independent) + lower requested_cap
        with tempfile.TemporaryDirectory() as td:
            def mk_w():
                return HolonTree(Holon("root", (Holon("west", (Holon("sub"),), commons(100, flow=10)),), commons(100, flow=10)))
            db, cp = Path(td)/"h.db", Path(td)/"c.json"
            h = StageGHost.open(mk_w, db, cp, ("J1", "J2"), ("E1", "E2"), emergency_roster=("M1", "M2"), emergency_cap_fraction=F(1, 2))
            h.review_recognition("west", ("sub", "alice"), NeedClass.PRESERVATION, "sub/alice:preservation", F(2), _ev(F(2), attested_by="lab_w"), [_vp("W1"), _vp("W2")], _pv("W1", "W2"), 0)
            h.review_recognition("root", ("sub", "alice"), NeedClass.PRESERVATION, "sub/alice:preservation", F(4), _ev(F(4), attested_by="lab_r"), [_vp("R1"), _vp("R2")], _pv("R1", "R2"), 0)
            inp1 = {"sub": NodeRoundInput((_ent("alice", 4),))}
            self.assertEqual(h.run_round(1, inp1, transaction_id="r1", as_of_ts=0).nodes["sub"].awards["alice"].preservation, F(2))
            inp2 = {"sub": NodeRoundInput((_ent("alice", 4),), sponsors={"alice": "R1"})}
            h.run_round(2, inp2, transaction_id="r2", as_of_ts=10)
            h.advance_clock(82)
            g = h.authorize_emergency_preservation(pcid, _pv("M1", "M2"), interval_round=3, requested_cap=F(3, 4), as_of_ts=83)
            self.assertEqual(F(g.cap_amount), F(3, 4))
            r3 = h.run_round(3, inp1, transaction_id="r3", as_of_ts=84)
            self.assertEqual(r3.nodes["sub"].awards["alice"].preservation, F(3, 4))
            h.close()

        # 3. Partial resolution before emergency grant MUST NOT inflate cap above frozen pre-lapse entitlement!
        with tempfile.TemporaryDirectory() as td:
            def mk_w():
                return HolonTree(Holon("root", (Holon("west", (Holon("sub"),), commons(100, flow=10)),), commons(100, flow=10)))
            db, cp = Path(td)/"h.db", Path(td)/"c.json"
            h = StageGHost.open(mk_w, db, cp, ("J1", "J2"), ("E1", "E2"), emergency_roster=("M1", "M2"), emergency_cap_fraction=F(1, 2))
            h.review_recognition("west", ("sub", "alice"), NeedClass.PRESERVATION, "sub/alice:preservation", F(2), _ev(F(2)), [_vp("R1"), _vp("R2")], _pv("R1", "R2"), 0)
            h.review_recognition("root", ("sub", "alice"), NeedClass.PRESERVATION, "sub/alice:preservation", F(4), _ev(F(4)), [_vp("R1"), _vp("R2")], _pv("R1", "R2"), 0)
            inp1 = {"sub": NodeRoundInput((_ent("alice", 4),))}
            h.run_round(1, inp1, transaction_id="r1", as_of_ts=0)
            h.run_round(2, {"sub": NodeRoundInput((_ent("alice", 4),), sponsors={"alice": "R1"})}, transaction_id="r2", as_of_ts=10)
            h.advance_clock(82)
            h.appeal_recognition("west", ("sub", "alice"), NeedClass.PRESERVATION, "sub/alice:preservation", F(4), _ev(F(4), attested_by="lab_new"), [_vp("N1"), _vp("N2")], _pv("N1", "N2"), 3)
            self.assertEqual(h.independence_status()["cases"][pcid].status, "hard_stop_withheld")
            g = h.authorize_emergency_preservation(pcid, _pv("M1", "M2"), interval_round=3, as_of_ts=83)
            self.assertEqual(F(g.cap_amount), F(1))
            self.assertEqual(h.run_round(3, inp1, transaction_id="r3", as_of_ts=84).nodes["sub"].awards["alice"].preservation, F(1))
            h.close()

    # -- RC4 B5: Authorization fidelity (beneficiary & decision-scope bound across transfer & restart)
    def test_rc4_2_b5_emergency_beneficiary_fidelity_and_explicit_disposition(self) -> None:
        cid = "sg07_case:recognition:preservation:duty-1"
        def mk():
            return HolonTree(Holon("root", (Holon("sub"),), commons(100, flow=10)))

        # 1. Both sponsor='T1' (control) and sponsor='lab' (shared source lapsing Alice+refusal+Bob) bind Bob and pay Bob 3/2
        for sponsor in ("T1", "lab"):
            with tempfile.TemporaryDirectory() as td:
                db, cp = Path(td)/"h.db", Path(td)/"c.json"
                op = lambda: StageGHost.open(mk, db, cp, ("J1", "J2"), ("E1", "E2"), emergency_roster=("M1", "M2"), emergency_cap_fraction=F(1, 2))
                h = op()
                for method, name, amt, x, y, r in [
                    (h.review_recognition, "alice", 2, "R1", "R2", 0),
                    (h.review_recognition, "bob", 3, "R3", "R4", 0),
                    (h.appeal_recognition, "bob", 3, "T1", "T2", 1),
                ]:
                    method("root", ("sub", name), NeedClass.PRESERVATION, "duty-1", F(amt), _ev(F(amt)), [_vp(x), _vp(y)], _pv(x, y), r)
                def settle(i, ts, who):
                    inp = {"sub": NodeRoundInput(
                        (_ent("alice", 2), _ent("bob", 3)),
                        claims=(
                            SharedClaim("d_a", "alice", "alice", NeedClass.PRESERVATION, "duty-1", F(2)),
                            SharedClaim("d_b", "bob", "bob", NeedClass.PRESERVATION, "duty-1", F(3)),
                        ),
                        sponsors={"bob": who} if who else {},
                    )}
                    return h.run_round(i, inp, transaction_id=f"r{i}", as_of_ts=ts)
                settle(1, 10, sponsor)
                h.advance_clock(82)
                g = h.authorize_emergency_preservation(cid, _pv("M1", "M2"), interval_round=2, as_of_ts=83)
                self.assertEqual(g.claimant, ("sub", "bob"))
                self.assertEqual(F(g.cap_amount), F(3, 2))
                h.close()
                h = op()
                rep2 = settle(2, 84, None)
                self.assertEqual(rep2.nodes["sub"].awards["alice"].preservation, F(0))
                self.assertEqual(rep2.nodes["sub"].awards["bob"].preservation, F(3, 2))
                h.close()
                h = op()
                self.assertEqual(h.verify_host(), [])
                saved = h.independence_status()["grants"][g.grant_id]
                self.assertEqual(saved.claimant, ("sub", "bob"))
                self.assertEqual(saved.status, "used")
                h.close()

        # 2. Explicit beneficiary=('sub', 'alice') binds Alice's decision (cap 1) -> pays Alice 1, Bob 0, saved claimant Alice!
        with tempfile.TemporaryDirectory() as td:
            db, cp = Path(td)/"h.db", Path(td)/"c.json"
            op = lambda: StageGHost.open(mk, db, cp, ("J1", "J2"), ("E1", "E2"), emergency_roster=("M1", "M2"), emergency_cap_fraction=F(1, 2))
            h = op()
            for method, name, amt, x, y, r in [
                (h.review_recognition, "alice", 2, "R1", "R2", 0),
                (h.review_recognition, "bob", 3, "R3", "R4", 0),
                (h.appeal_recognition, "bob", 3, "T1", "T2", 1),
            ]:
                method("root", ("sub", name), NeedClass.PRESERVATION, "duty-1", F(amt), _ev(F(amt)), [_vp(x), _vp(y)], _pv(x, y), r)
            inp1 = {"sub": NodeRoundInput(
                (_ent("alice", 2), _ent("bob", 3)),
                claims=(
                    SharedClaim("d_a", "alice", "alice", NeedClass.PRESERVATION, "duty-1", F(2)),
                    SharedClaim("d_b", "bob", "bob", NeedClass.PRESERVATION, "duty-1", F(3)),
                ),
                sponsors={"bob": "lab"},
            )}
            h.run_round(1, inp1, transaction_id="r1", as_of_ts=10)
            h.advance_clock(82)
            with self.assertRaises(SG07Error):
                h.authorize_emergency_preservation(cid, _pv("M1", "M2"), interval_round=2, beneficiary=("sub", "stranger"), as_of_ts=83)
            g_a = h.authorize_emergency_preservation(cid, _pv("M1", "M2"), interval_round=2, beneficiary=("sub", "alice"), as_of_ts=83)
            self.assertEqual(g_a.claimant, ("sub", "alice"))
            self.assertEqual(F(g_a.cap_amount), F(1))
            h.close()
            h = op()
            inp2 = {"sub": NodeRoundInput(
                (_ent("alice", 2), _ent("bob", 3)),
                claims=(
                    SharedClaim("d_a", "alice", "alice", NeedClass.PRESERVATION, "duty-1", F(2)),
                    SharedClaim("d_b", "bob", "bob", NeedClass.PRESERVATION, "duty-1", F(3)),
                ),
            )}
            r2 = h.run_round(2, inp2, transaction_id="r2", as_of_ts=84)
            self.assertEqual(r2.nodes["sub"].awards["alice"].preservation, F(1))
            self.assertEqual(r2.nodes["sub"].awards["bob"].preservation, F(0))
            saved = h.independence_status()["grants"][g_a.grant_id]
            self.assertEqual(saved.claimant, ("sub", "alice"))
            self.assertEqual(saved.status, "used")
            h.close()

        # 3. Unresolved split ownership across authorities refuses implicit beneficiary
        with tempfile.TemporaryDirectory() as td:
            def mk_split():
                return HolonTree(Holon("root", (Holon("left", (Holon("sub"),), commons(100, flow=10)),), commons(100, flow=10)))
            h = StageGHost.open(mk_split, Path(td)/"h.db", Path(td)/"c.json", ("J1", "J2"), ("E1", "E2"), emergency_roster=("M1", "M2"), emergency_cap_fraction=F(1, 2))
            h.review_recognition("left", ("sub", "alice"), NeedClass.PRESERVATION, "duty-split", F(2), _ev(F(2)), [_vp("R1"), _vp("R2")], _pv("R1", "R2"), 0)
            h.review_recognition("root", ("sub", "bob"), NeedClass.PRESERVATION, "duty-split", F(2), _ev(F(2)), [_vp("R1"), _vp("R2")], _pv("R1", "R2"), 0)
            inp_s = {"sub": NodeRoundInput(
                (_ent("alice", 2), _ent("bob", 2)),
                claims=(
                    SharedClaim("d_a", "alice", "alice", NeedClass.PRESERVATION, "duty-split", F(2)),
                    SharedClaim("d_b", "bob", "bob", NeedClass.PRESERVATION, "duty-split", F(2)),
                ),
                sponsors={"alice": "R1"},
            )}
            h.run_round(1, inp_s, transaction_id="r1", as_of_ts=10)
            h.advance_clock(82)
            with self.assertRaises(SG07Error):
                h.authorize_emergency_preservation("sg07_case:recognition:preservation:duty-split", _pv("M1", "M2"), interval_round=2, as_of_ts=83)
            h.close()


    # -- RC5 B6: Obligation-specific emergency grant attribution (single, simultaneous/partial, restart, replay, non-renewability)
    def test_rc5_1_b6_obligation_specific_grant_attribution(self) -> None:
        p = NeedClass.PRESERVATION
        def mk(flow: int = 10):
            return HolonTree(Holon("root", (Holon("sub"),), commons(100, flow=flow)))

        # 1. All 4 obligation.py traces + restart + transaction replay + non-renewability
        for duty in ("A", "B"):
            for use_grant in (False, True):
                with tempfile.TemporaryDirectory() as td:
                    db, cp = Path(td)/"h.db", Path(td)/"c.json"
                    op = lambda: StageGHost.open(mk, db, cp, ("J1", "J2"), ("E1", "E2"), emergency_roster=("M1", "M2"), emergency_cap_fraction=F(1, 2))
                    h = op()
                    for ob, x, y in [("A", "R1", "R2"), ("B", "R3", "R4")]:
                        h.review_recognition("root", ("sub", "alice"), p, ob, F(2), _ev(F(2), attested_by="lab" + ob), [_vp(x), _vp(y)], _pv(x, y), 0)
                    inp1 = {"sub": NodeRoundInput((_ent("alice", 2),), claims=(SharedClaim("fileA", "alice", "alice", p, "A", F(2)),), sponsors={"alice": "R1"})}
                    h.run_round(1, inp1, transaction_id="r1", as_of_ts=10)
                    h.advance_clock(82)
                    g = None
                    if use_grant:
                        g = h.authorize_emergency_preservation("sg07_case:recognition:preservation:A", _pv("M1", "M2"), interval_round=2, as_of_ts=83)
                    inp2 = {"sub": NodeRoundInput((_ent("alice", 2),), claims=(SharedClaim("file" + duty, "alice", "alice", p, duty, F(2)),))}
                    r2 = h.run_round(2, inp2, transaction_id="r2", as_of_ts=84)
                    paid = r2.nodes["sub"].awards["alice"].preservation
                    audit_seq_after_r2 = h.store.last_audit_entry().seq
                    h.close()

                    # Reboot & verify status + exact replay of r2
                    h = op()
                    self.assertEqual(h.verify_host(), [])
                    if not use_grant:
                        self.assertEqual(paid, F(2) if duty == "B" else F(0))
                    else:
                        saved = h.independence_status()["grants"][g.grant_id]
                        if duty == "A":
                            self.assertEqual(paid, F(1))
                            self.assertEqual(saved.status, "used")
                            self.assertEqual(saved.used_in_round, 2)
                            self.assertEqual(F(saved.attributed_amount), F(1))
                        else:
                            self.assertEqual(paid, F(2))
                            self.assertEqual(saved.status, "expired_unused")
                            self.assertIsNone(saved.used_in_round)
                            self.assertEqual(F(saved.attributed_amount), F(0))
                        # Non-renewability: cannot authorize a second grant for A even after expired_unused!
                        with self.assertRaises(SG07Error):
                            h.authorize_emergency_preservation("sg07_case:recognition:preservation:A", _pv("M1", "M2"), interval_round=3, as_of_ts=85)

                    # Idempotent replay of r2 produces identical report and zero audit/grant mutation
                    r2_rep = h.run_round(2, inp2, transaction_id="r2", as_of_ts=84)
                    self.assertEqual(r2_rep.nodes["sub"].awards["alice"].preservation, paid)
                    self.assertEqual(h.store.last_audit_entry().seq, audit_seq_after_r2)
                    if use_grant:
                        saved2 = h.independence_status()["grants"][g.grant_id]
                        self.assertEqual(saved2.status, "used" if duty == "A" else "expired_unused")
                        self.assertEqual(saved2.used_in_round, 2 if duty == "A" else None)
                    h.close()

        # 2. Simultaneous claims A (emergency cap=1) + B (ordinary=2) with partial vs full funding
        #    flow=2 (paid=2 <= ordinary 2 -> A unused); flow=5/2 (paid=5/2 -> A attributed 1/2 -> used); flow=10 (paid=3 -> A attributed 1 -> used)
        for flow_val, exp_paid, exp_status, exp_attr in (
            (F(2), F(2), "expired_unused", F(0)),
            (F(5, 2), F(5, 2), "used", F(1, 2)),
            (F(10), F(3), "used", F(1)),
        ):
            with tempfile.TemporaryDirectory() as td:
                db, cp = Path(td)/"h.db", Path(td)/"c.json"
                mk_sc = lambda fl=flow_val: HolonTree(Holon("root", (Holon("sub"),), commons(100, flow=fl)))
                op = lambda: StageGHost.open(mk_sc, db, cp, ("J1", "J2"), ("E1", "E2"), emergency_roster=("M1", "M2"), emergency_cap_fraction=F(1, 2))
                h = op()
                for ob, x, y in [("A", "R1", "R2"), ("B", "R3", "R4")]:
                    h.review_recognition("root", ("sub", "alice"), p, ob, F(2), _ev(F(2), attested_by="lab" + ob), [_vp(x), _vp(y)], _pv(x, y), 0)
                inp1 = {"sub": NodeRoundInput((_ent("alice", 2),), claims=(SharedClaim("fA1", "alice", "alice", p, "A", F(2)),), sponsors={"alice": "R1"})}
                h.run_round(1, inp1, transaction_id="r1", as_of_ts=10)
                h.advance_clock(82)
                g = h.authorize_emergency_preservation("sg07_case:recognition:preservation:A", _pv("M1", "M2"), interval_round=2, as_of_ts=83)
                inp2 = {"sub": NodeRoundInput(
                    (_ent("alice", 3),),
                    claims=(
                        SharedClaim("fA2", "alice", "alice", p, "A", F(2)),
                        SharedClaim("fB2", "alice", "alice", p, "B", F(2)),
                    ),
                )}
                r2 = h.run_round(2, inp2, transaction_id="r2", as_of_ts=84)
                self.assertEqual(r2.nodes["sub"].awards["alice"].preservation, exp_paid)
                h.close()
                h = op()
                self.assertEqual(h.verify_host(), [])
                saved = h.independence_status()["grants"][g.grant_id]
                self.assertEqual(saved.status, exp_status)
                self.assertEqual(F(saved.attributed_amount), exp_attr)
                self.assertEqual(saved.used_in_round, 2 if exp_status == "used" else None)
                h.close()

        # 3. Simultaneous two emergency grants A (cap=1) & C (cap=1), no ordinary B, scarce flow=1 -> proportional 1/2 each, both used!
        with tempfile.TemporaryDirectory() as td:
            db, cp = Path(td)/"h.db", Path(td)/"c.json"
            mk_one = lambda: HolonTree(Holon("root", (Holon("sub"),), commons(100, flow=F(1))))
            op = lambda: StageGHost.open(mk_one, db, cp, ("J1", "J2"), ("E1", "E2"), emergency_roster=("M1", "M2"), emergency_cap_fraction=F(1, 2))
            h = op()
            for ob, x, y in [("A", "R1", "R2"), ("C", "R1", "R3")]:
                h.review_recognition("root", ("sub", "alice"), p, ob, F(2), _ev(F(2), attested_by="lab" + ob), [_vp(x), _vp(y)], _pv(x, y), 0)
            inp1 = {"sub": NodeRoundInput((_ent("alice", 2),), claims=(SharedClaim("fA", "alice", "alice", p, "A", F(2)),), sponsors={"alice": "R1"})}
            h.run_round(1, inp1, transaction_id="r1", as_of_ts=10)
            h.advance_clock(82)
            gA = h.authorize_emergency_preservation("sg07_case:recognition:preservation:A", _pv("M1", "M2"), interval_round=2, as_of_ts=83)
            gC = h.authorize_emergency_preservation("sg07_case:recognition:preservation:C", _pv("M1", "M2"), interval_round=2, as_of_ts=83)
            inp2 = {"sub": NodeRoundInput(
                (_ent("alice", 2),),
                claims=(
                    SharedClaim("fA2", "alice", "alice", p, "A", F(2)),
                    SharedClaim("fC2", "alice", "alice", p, "C", F(2)),
                ),
            )}
            r2 = h.run_round(2, inp2, transaction_id="r2", as_of_ts=84)
            self.assertEqual(r2.nodes["sub"].awards["alice"].preservation, F(1))
            h.close()
            h = op()
            st_g = h.independence_status()["grants"]
            for gg in (gA, gC):
                self.assertEqual(st_g[gg.grant_id].status, "used")
                self.assertEqual(F(st_g[gg.grant_id].attributed_amount), F(1, 2))
            h.close()


    def test_rc6_1_b7_emergency_grant_scope_on_handoff(self) -> None:
        p = NeedClass.PRESERVATION
        roster = tuple(f"J{i}" for i in range(16))

        for reboot in (False, True):
            for revalidate in (False, True):
                with tempfile.TemporaryDirectory() as td:
                    def mk_rem():
                        return HolonTree(Holon("root", (Holon("left", (Holon("sub"), Holon("peer")), commons(100, flow=8)),), commons(100, flow=10)))
                    db, cp = Path(td)/"h.db", Path(td)/"c.json"
                    op = lambda: StageGHost.open(mk_rem, db, cp, roster, ("E1", "E2"), emergency_roster=("M1", "M2"), emergency_cap_fraction=F(1, 2))
                    h = op()
                    for node in ("root", "left"):
                        h.review_recognition(node, ("sub", "alice"), p, "sub/alice:preservation", F(2), _ev(F(2)), [_vp(node + "1"), _vp(node + "2")], _pv(node + "1", node + "2"), 0)
                    inp = {"sub": NodeRoundInput((_ent("alice", 2),), sponsors={"alice": "root1"})}
                    h.run_round(1, inp, transaction_id="r1", as_of_ts=10)
                    h.advance_clock(82)
                    g = h.authorize_emergency_preservation("sg07_case:recognition:preservation:sub/alice:preservation", _pv("M1", "M2"), interval_round=2, as_of_ts=83)

                    dig_pre = compute_state_digest(h.tree)
                    plan0 = TopologyHandoffPlan("sub", "left", "root", {})
                    prev0 = h.preview_topology_handoff(plan0, inp, as_of_ts=84)
                    self.assertEqual(compute_state_digest(h.tree), dig_pre)
                    self.assertEqual(prev0["awards_summary"]["sub"]["alice"][0], "0")
                    self.assertEqual(h.independence_status()["grants"][g.grant_id].status, "active")

                    plan = TopologyHandoffPlan("sub", "left", "root", prev0["projected_settlement"])
                    prev = h.preview_topology_handoff(plan, inp, as_of_ts=84)
                    h.apply_topology_handoff(plan, _build_approvals(h, plan), "h1", dry_run_inputs=inp, as_of_ts=84, expected_preview_digest=prev["preview_digest"])
                    self.assertEqual(h.independence_status()["grants"][g.grant_id].status, "invalidated_scope_change")

                    if revalidate:
                        g_rev = h.revalidate_emergency_preservation(g.grant_id, _pv("M1", "M2"), as_of_ts=84)
                        self.assertEqual(g_rev.authority_scope, ("root",))
                        self.assertEqual(g_rev.status, "active")
                        self.assertEqual(g_rev.cap_amount, "1")

                    if reboot:
                        h.close()
                        h = op()
                        self.assertEqual(h.verify_host(), [])

                    r2 = h.run_round(2, inp, transaction_id="r2", as_of_ts=84)
                    paid = r2.nodes["sub"].awards["alice"].preservation
                    h.close()
                    h = op()
                    self.assertEqual(h.verify_host(), [])
                    self.assertEqual(h.run_round(2, inp, transaction_id="r2", as_of_ts=84).nodes["sub"].awards["alice"].preservation, paid)
                    saved = h.independence_status()["grants"][g.grant_id]
                    if revalidate:
                        self.assertEqual(paid, F(1))
                        self.assertEqual(saved.status, "used")
                        self.assertEqual(F(saved.attributed_amount), F(1))
                        self.assertEqual(h.run_round(3, inp, transaction_id="r3", as_of_ts=85).nodes["sub"].awards["alice"].preservation, F(0))
                        with self.assertRaises(SG07Error):
                            h.revalidate_emergency_preservation(g.grant_id, _pv("M1", "M2"), as_of_ts=85)
                    else:
                        self.assertEqual(paid, F(0))
                        self.assertEqual(saved.status, "invalidated_scope_change")
                        self.assertEqual(F(saved.attributed_amount), F(0))
                        self.assertIsNone(saved.used_in_round)
                    h.close()

        with tempfile.TemporaryDirectory() as td:
            def mk_unch():
                return HolonTree(Holon("root", (
                    Holon("left", (Holon("sub"),), commons(100, flow=8)),
                    Holon("ctrl", (Holon("other"),), commons(100, flow=8)),
                ), commons(100, flow=12)))
            db, cp = Path(td)/"h.db", Path(td)/"c.json"
            op = lambda: StageGHost.open(mk_unch, db, cp, roster, ("E1", "E2"), emergency_roster=("M1", "M2"), emergency_cap_fraction=F(1, 2))
            h = op()
            for node in ("root", "left"):
                h.review_recognition(node, ("sub", "alice"), p, "sub/alice:preservation", F(2), _ev(F(2)), [_vp(node + "1"), _vp(node + "2")], _pv(node + "1", node + "2"), 0)
            inp = {"sub": NodeRoundInput((_ent("alice", 2),), sponsors={"alice": "root1"})}
            h.run_round(1, inp, transaction_id="r1", as_of_ts=10)
            h.advance_clock(82)
            g = h.authorize_emergency_preservation("sg07_case:recognition:preservation:sub/alice:preservation", _pv("M1", "M2"), interval_round=2, as_of_ts=83)
            plan0 = TopologyHandoffPlan("other", "ctrl", "root", {})
            prev0 = h.preview_topology_handoff(plan0, inp, as_of_ts=84)
            self.assertEqual(prev0["awards_summary"]["sub"]["alice"][0], "1")
            plan = TopologyHandoffPlan("other", "ctrl", "root", prev0["projected_settlement"])
            prev = h.preview_topology_handoff(plan, inp, as_of_ts=84)
            h.apply_topology_handoff(plan, _build_approvals(h, plan), "h_unch", dry_run_inputs=inp, as_of_ts=84, expected_preview_digest=prev["preview_digest"])
            h.close()
            h = op()
            r2 = h.run_round(2, inp, transaction_id="r2", as_of_ts=84)
            self.assertEqual(r2.nodes["sub"].awards["alice"].preservation, F(1))
            saved = h.independence_status()["grants"][g.grant_id]
            self.assertEqual(saved.status, "used")
            self.assertEqual(F(saved.attributed_amount), F(1))
            self.assertEqual(h.verify_host(), [])
            h.close()

        with tempfile.TemporaryDirectory() as td:
            def mk_add():
                return HolonTree(Holon("root", (Holon("sub"), Holon("mid", (), commons(100, flow=8))), commons(100, flow=12)))
            db, cp = Path(td)/"h.db", Path(td)/"c.json"
            op = lambda: StageGHost.open(mk_add, db, cp, roster, ("E1", "E2"), emergency_roster=("M1", "M2"), emergency_cap_fraction=F(1, 2))
            h = op()
            h.review_recognition("root", ("sub", "alice"), p, "sub/alice:preservation", F(2), _ev(F(2)), [_vp("root1"), _vp("root2")], _pv("root1", "root2"), 0)
            h.review_recognition("root", ("mid", "mx"), p, "mid/mx:preservation", F(2), _ev(F(2)), [_vp("x1"), _vp("x2")], _pv("x1", "x2"), 0)
            inp = {"sub": NodeRoundInput((_ent("alice", 2),), sponsors={"alice": "root1"}), "mid": NodeRoundInput((_ent("mx", 2),))}
            h.run_round(1, inp, transaction_id="r1", as_of_ts=10)
            h.advance_clock(82)
            g = h.authorize_emergency_preservation("sg07_case:recognition:preservation:sub/alice:preservation", _pv("M1", "M2"), interval_round=2, as_of_ts=83)
            self.assertEqual(g.authority_scope, ("root",))
            h.ensure_authority("mid", initial_reviews=[
                (("sub", "alice"), p, "sub/alice:preservation", F(2), _ev(F(2), attested_by="lab_mid"), [_vp("m1"), _vp("m2")], _pv("m1", "m2"), 2, None, None, F(0), 10**6),
                (("mid", "mx"), p, "mid/mx:preservation", F(2), _ev(F(2), attested_by="lab_mid"), [_vp("m1"), _vp("m2")], _pv("m1", "m2"), 2, None, None, F(0), 10**6),
            ])
            plan0 = TopologyHandoffPlan("sub", "root", "mid", {})
            prev0 = h.preview_topology_handoff(plan0, inp, as_of_ts=84)
            self.assertEqual(prev0["awards_summary"]["sub"]["alice"][0], "0")
            plan = TopologyHandoffPlan("sub", "root", "mid", prev0["projected_settlement"])
            prev = h.preview_topology_handoff(plan, inp, as_of_ts=84)
            h.apply_topology_handoff(plan, _build_approvals(h, plan), "h_add", dry_run_inputs=inp, as_of_ts=84, expected_preview_digest=prev["preview_digest"])
            h.close()
            h = op()
            r2 = h.run_round(2, inp, transaction_id="r2", as_of_ts=84)
            self.assertEqual(r2.nodes["sub"].awards["alice"].preservation, F(0))
            saved = h.independence_status()["grants"][g.grant_id]
            self.assertEqual(saved.status, "invalidated_scope_change")
            self.assertEqual(F(saved.attributed_amount), F(0))
            self.assertEqual(h.verify_host(), [])
            h.close()

        with tempfile.TemporaryDirectory() as td:
            def mk_rep():
                return HolonTree(Holon("root", (
                    Holon("left", (Holon("sub"),), commons(100, flow=8)),
                    Holon("right", (), commons(100, flow=8)),
                ), commons(100, flow=12)))
            db, cp = Path(td)/"h.db", Path(td)/"c.json"
            op = lambda: StageGHost.open(mk_rep, db, cp, roster, ("E1", "E2"), emergency_roster=("M1", "M2"), emergency_cap_fraction=F(1, 2))
            h = op()
            for node in ("root", "left"):
                h.review_recognition(node, ("sub", "alice"), p, "sub/alice:preservation", F(2), _ev(F(2)), [_vp(node + "1"), _vp(node + "2")], _pv(node + "1", node + "2"), 0)
            h.review_recognition("root", ("right", "rx"), p, "right/rx:preservation", F(2), _ev(F(2)), [_vp("x1"), _vp("x2")], _pv("x1", "x2"), 0)
            inp = {"sub": NodeRoundInput((_ent("alice", 2),), sponsors={"alice": "root1"}), "right": NodeRoundInput((_ent("rx", 2),))}
            h.run_round(1, inp, transaction_id="r1", as_of_ts=10)
            h.advance_clock(82)
            g = h.authorize_emergency_preservation("sg07_case:recognition:preservation:sub/alice:preservation", _pv("M1", "M2"), interval_round=2, as_of_ts=83)
            self.assertEqual(g.authority_scope, ("left", "root"))
            h.ensure_authority("right", initial_reviews=[
                (("sub", "alice"), p, "sub/alice:preservation", F(2), _ev(F(2), attested_by="lab_right"), [_vp("r1"), _vp("r2")], _pv("r1", "r2"), 2, None, None, F(0), 10**6),
                (("right", "rx"), p, "right/rx:preservation", F(2), _ev(F(2), attested_by="lab_right"), [_vp("r1"), _vp("r2")], _pv("r1", "r2"), 2, None, None, F(0), 10**6),
            ])
            plan0 = TopologyHandoffPlan("sub", "left", "right", {})
            prev0 = h.preview_topology_handoff(plan0, inp, as_of_ts=84)
            self.assertEqual(prev0["awards_summary"]["sub"]["alice"][0], "0")
            plan = TopologyHandoffPlan("sub", "left", "right", prev0["projected_settlement"])
            prev = h.preview_topology_handoff(plan, inp, as_of_ts=84)
            h.apply_topology_handoff(plan, _build_approvals(h, plan), "h_rep", dry_run_inputs=inp, as_of_ts=84, expected_preview_digest=prev["preview_digest"])
            h.close()
            h = op()
            r2 = h.run_round(2, inp, transaction_id="r2", as_of_ts=84)
            self.assertEqual(r2.nodes["sub"].awards["alice"].preservation, F(0))
            saved = h.independence_status()["grants"][g.grant_id]
            self.assertEqual(saved.status, "invalidated_scope_change")
            self.assertEqual(F(saved.attributed_amount), F(0))
            self.assertEqual(h.verify_host(), [])
            h.close()

        with tempfile.TemporaryDirectory() as td:
            def mk_two():
                return HolonTree(Holon("root", (
                    Holon("left", (Holon("sub"),), commons(100, flow=8)),
                    Holon("sib"),
                ), commons(100, flow=12)))
            db, cp = Path(td)/"h.db", Path(td)/"c.json"
            op = lambda: StageGHost.open(mk_two, db, cp, roster, ("E1", "E2"), emergency_roster=("M1", "M2"), emergency_cap_fraction=F(1, 2))
            h = op()
            for node in ("root", "left"):
                h.review_recognition(node, ("sub", "alice"), p, "sub/alice:preservation", F(2), _ev(F(2)), [_vp(node + "1"), _vp(node + "2")], _pv(node + "1", node + "2"), 0)
            h.review_recognition("root", ("sib", "bob"), p, "sib/bob:preservation", F(2), _ev(F(2)), [_vp("root1"), _vp("b2")], _pv("root1", "b2"), 0)
            inp = {
                "sub": NodeRoundInput((_ent("alice", 2),), sponsors={"alice": "root1"}),
                "sib": NodeRoundInput((_ent("bob", 2),)),
            }
            h.run_round(1, inp, transaction_id="r1", as_of_ts=10)
            h.advance_clock(82)
            gA = h.authorize_emergency_preservation("sg07_case:recognition:preservation:sub/alice:preservation", _pv("M1", "M2"), interval_round=2, as_of_ts=83)
            gB = h.authorize_emergency_preservation("sg07_case:recognition:preservation:sib/bob:preservation", _pv("M1", "M2"), interval_round=2, as_of_ts=83)
            self.assertEqual(gA.authority_scope, ("left", "root"))
            self.assertEqual(gB.authority_scope, ("root",))

            plan0 = TopologyHandoffPlan("sub", "left", "root", {})
            prev0 = h.preview_topology_handoff(plan0, inp, as_of_ts=84)
            self.assertEqual(prev0["awards_summary"]["sub"]["alice"][0], "0")
            self.assertEqual(prev0["awards_summary"]["sib"]["bob"][0], "1")
            plan = TopologyHandoffPlan("sub", "left", "root", prev0["projected_settlement"])
            prev = h.preview_topology_handoff(plan, inp, as_of_ts=84)
            h.apply_topology_handoff(plan, _build_approvals(h, plan), "h_two", dry_run_inputs=inp, as_of_ts=84, expected_preview_digest=prev["preview_digest"])
            h.close()
            h = op()
            r2 = h.run_round(2, inp, transaction_id="r2", as_of_ts=84)
            self.assertEqual(r2.nodes["sub"].awards["alice"].preservation, F(0))
            self.assertEqual(r2.nodes["sib"].awards["bob"].preservation, F(1))
            h.close()
            h = op()
            self.assertEqual(h.verify_host(), [])
            self.assertEqual(h.run_round(2, inp, transaction_id="r2", as_of_ts=84).nodes["sib"].awards["bob"].preservation, F(1))
            grants_after = h.independence_status()["grants"]
            self.assertEqual(grants_after[gA.grant_id].status, "invalidated_scope_change")
            self.assertEqual(F(grants_after[gA.grant_id].attributed_amount), F(0))
            self.assertEqual(grants_after[gB.grant_id].status, "used")
            self.assertEqual(F(grants_after[gB.grant_id].attributed_amount), F(1))
            h.close()


    # -- RC7 B8: Immutable append-only emergency ballot history & latest-panel governance -----------
    def test_rc7_1_b8_immutable_ballot_history_and_latest_panel_governance(self) -> None:
        p = NeedClass.PRESERVATION
        roster = tuple(f"J{i}" for i in range(16))
        em_roster = ("M1", "M2", "M3", "M4", "M5", "M6", "M7", "M8")

        def mk():
            return HolonTree(Holon("root", (Holon("left", (Holon("sub"), Holon("peer")), commons(100, flow=8)),), commons(100, flow=10)))

        def setup_scope_invalidated(td: str):
            db, cp = Path(td)/"h.db", Path(td)/"c.json"
            op = lambda: StageGHost.open(mk, db, cp, roster, ("E1", "E2"), emergency_roster=em_roster, emergency_cap_fraction=F(1, 2))
            h = op()
            for node in ("root", "left"):
                h.review_recognition(node, ("sub", "alice"), p, "sub/alice:preservation", F(2), _ev(F(2)), [_vp(node + "1"), _vp(node + "2")], _pv(node + "1", node + "2"), 0)
            inp1 = {"sub": NodeRoundInput((_ent("alice", 2),), sponsors={"alice": "root1"})}
            h.run_round(1, inp1, transaction_id="r1", as_of_ts=10)
            h.advance_clock(82)
            # Initial issuance ballot: M1, M2 yes; M3 dissenting!
            g = h.authorize_emergency_preservation(
                "sg07_case:recognition:preservation:sub/alice:preservation",
                _pv("M1", "M2") + (PanelVote("M3", False),),
                interval_round=2,
                as_of_ts=83,
            )
            self.assertEqual(g.original_yes_voters, ("M1", "M2"))
            self.assertEqual(g.original_no_voters, ("M3",))
            self.assertEqual(len(g.ballot_history), 1)
            self.assertEqual((g.ballot_history[0].kind, g.ballot_history[0].seq), ("initial", 1))
            plan0 = TopologyHandoffPlan("sub", "left", "root", {})
            prev0 = h.preview_topology_handoff(plan0, inp1, as_of_ts=84)
            plan = TopologyHandoffPlan("sub", "left", "root", prev0["projected_settlement"])
            prev = h.preview_topology_handoff(plan, inp1, as_of_ts=84)
            h.apply_topology_handoff(plan, _build_approvals(h, plan), "h1", dry_run_inputs=inp1, as_of_ts=84, expected_preview_digest=prev["preview_digest"])
            return h, op, g, inp1

        # 1. Original dissenter (M3) + replacement dissenters (M7, M8) preserved across reboot & replay,
        #    AND failed revalidation (2-2 tie) leaves ballot_history & status intact!
        with tempfile.TemporaryDirectory() as td:
            h, op, g, inp1 = setup_scope_invalidated(td)
            # Unsuccessful revalidation (2-2 tie) fails closed and mutates NOTHING!
            with self.assertRaises(SG07Error):
                h.revalidate_emergency_preservation(
                    g.grant_id,
                    _pv("M4", "M5") + (PanelVote("M7", False), PanelVote("M8", False)),
                    as_of_ts=84,
                )
            st_fail = h.independence_status()["grants"][g.grant_id]
            self.assertEqual(st_fail.status, "invalidated_scope_change")
            self.assertEqual(len(st_fail.ballot_history), 1)
            self.assertEqual(st_fail.original_yes_voters, ("M1", "M2"))
            self.assertEqual(st_fail.original_no_voters, ("M3",))

            # Successful revalidation: M4, M5, M6 approve; M7, M8 dissent (3-2 strict majority)!
            g_rev = h.revalidate_emergency_preservation(
                g.grant_id,
                _pv("M4", "M5", "M6") + (PanelVote("M7", False), PanelVote("M8", False)),
                as_of_ts=84,
            )
            self.assertEqual(g_rev.original_yes_voters, ("M1", "M2"))
            self.assertEqual(g_rev.original_no_voters, ("M3",))
            self.assertEqual(len(g_rev.ballot_history), 2)
            self.assertEqual((g_rev.ballot_history[0].yes_voters, g_rev.ballot_history[0].no_voters), (("M1", "M2"), ("M3",)))
            self.assertEqual((g_rev.ballot_history[1].yes_voters, g_rev.ballot_history[1].no_voters), (("M4", "M5", "M6"), ("M7", "M8")))
            self.assertEqual(g_rev.ballot_history[0].authority_scope, ("left", "root"))
            self.assertEqual(g_rev.ballot_history[1].authority_scope, ("root",))

            # Cold boot before settlement
            h.close()
            h = op()
            self.assertEqual(h.verify_host(), [])
            # Former voter M1 acquires a stake in round 2 -> MUST NOT invalidate latest panel (M4,M5,M6 vs M7,M8)!
            inp2_former = {"sub": NodeRoundInput((_ent("alice", 2),), sponsors={"alice": "M1"})}
            r2 = h.run_round(2, inp2_former, transaction_id="r2", as_of_ts=84)
            self.assertEqual(r2.nodes["sub"].awards["alice"].preservation, F(1))

            # Cold boot + idempotent replay after settlement
            h.close()
            h = op()
            self.assertEqual(h.verify_host(), [])
            self.assertEqual(h.run_round(2, inp2_former, transaction_id="r2", as_of_ts=84).nodes["sub"].awards["alice"].preservation, F(1))
            saved = h.independence_status()["grants"][g.grant_id]
            self.assertEqual(saved.status, "used")
            self.assertEqual(F(saved.attributed_amount), F(1))
            self.assertEqual(saved.original_yes_voters, ("M1", "M2"))
            self.assertEqual(saved.original_no_voters, ("M3",))
            self.assertEqual(len(saved.ballot_history), 2)
            self.assertEqual(saved.ballot_history[0].no_voters, ("M3",))
            self.assertEqual(saved.ballot_history[1].yes_voters, ("M4", "M5", "M6"))
            self.assertEqual(saved.ballot_history[1].no_voters, ("M7", "M8"))
            # Both audit entries preserve dissenting ballots explicitly!
            auds = {a.kind: a.payload for a in h.store.load_audit_chain() if a.kind.startswith("emergency_preservation")}
            self.assertEqual(auds["emergency_preservation"]["original_no_voters"], ["M3"])
            self.assertEqual(auds["emergency_preservation_revalidated"]["revalidation_no_voters"], ["M7", "M8"])
            self.assertEqual(auds["emergency_preservation_revalidated"]["original_no_voters"], ["M3"])
            h.close()

        # 2. Current revalidation voter (M4) acquires a stake in delivery round -> 3-2 falls to 2-2 tie -> invalidated_conflict, paid=0!
        #    Original ballot (M1,M2 vs M3) AND revalidation ballot (M4,M5,M6 vs M7,M8) remain immutable in ballot_history!
        with tempfile.TemporaryDirectory() as td:
            h, op, g, _inp1 = setup_scope_invalidated(td)
            h.revalidate_emergency_preservation(
                g.grant_id,
                _pv("M4", "M5", "M6") + (PanelVote("M7", False), PanelVote("M8", False)),
                as_of_ts=84,
            )
            inp2_curr = {"sub": NodeRoundInput((_ent("alice", 2),), sponsors={"alice": "M4"})}
            r2 = h.run_round(2, inp2_curr, transaction_id="r2", as_of_ts=84)
            self.assertEqual(r2.nodes["sub"].awards["alice"].preservation, F(0))
            h.close()
            h = op()
            self.assertEqual(h.verify_host(), [])
            self.assertEqual(h.run_round(2, inp2_curr, transaction_id="r2", as_of_ts=84).nodes["sub"].awards["alice"].preservation, F(0))
            saved = h.independence_status()["grants"][g.grant_id]
            self.assertEqual(saved.status, "invalidated_conflict")
            self.assertIn("lost_strict_majority", saved.invalidation_reason or "")
            self.assertEqual(saved.original_yes_voters, ("M1", "M2"))
            self.assertEqual(saved.original_no_voters, ("M3",))
            self.assertEqual(saved.authorized_voters, ("M5", "M6"))
            self.assertEqual(saved.eligible_no_voters, ("M7", "M8"))
            self.assertEqual(len(saved.ballot_history), 2)
            self.assertEqual(saved.ballot_history[0].yes_voters, ("M1", "M2"))
            self.assertEqual(saved.ballot_history[0].no_voters, ("M3",))
            self.assertEqual(saved.ballot_history[1].yes_voters, ("M4", "M5", "M6"))
            self.assertEqual(saved.ballot_history[1].no_voters, ("M7", "M8"))
            h.close()


if __name__ == "__main__":
    unittest.main()
