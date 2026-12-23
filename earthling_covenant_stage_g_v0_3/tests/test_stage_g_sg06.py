"""Stage G v0.3 SG06 RC3 Acceptance & Planted-Fault Verification Suite."""
from __future__ import annotations

from dataclasses import replace
from fractions import Fraction as F
from pathlib import Path
import sqlite3
import tempfile
from types import MappingProxyType
import unittest

from stage_b.models import NeedClass
from stage_b.verification import PanelVote
from stage_f.coupling import HolonTree
from stage_f.holon import CaseKind, Holon, NodeRoundInput, SHORTAGES
from stage_f.ledger import GENESIS
from stage_f.recognition import SharedAuthority
from stage_g.codec import dumps, loads
from stage_g.faults import StageGFaults
from stage_g.host import StageGHost
from stage_g.recovery import RecoveryError
from stage_g.referrals import InMemoryTransport
from stage_g.storage import CrashInjected
from stage_g.topology import (
    AffectedOrderDisposition,
    PanelApproval,
    TopologyHandoffError,
    TopologyHandoffPlan,
    compute_handoff_digest,
    compute_state_digest,
    detect_affected_orders,
    required_approval_holons,
)
from tests.stage_f_fixtures import REVIEWERS, REVIEW_VOTES, commons, evidence, person, recognize


def _make_tree(flows=(6, 6, 20), with_no_commons_group: bool = False) -> HolonTree:
    sub = Holon("sub")
    child = Holon("child", (sub,), commons(100, flow=flows[0]))
    sib = Holon("sib", (), commons(100, flow=flows[1]))
    kids = (child, sib, Holon("group")) if with_no_commons_group else (child, sib)
    root = Holon("root", kids, commons(100, flow=flows[2]))
    return HolonTree(root)


def _real_inputs() -> dict[str, NodeRoundInput]:
    return {
        "sub": NodeRoundInput((person("a", 2, 0, 0), person("b", 2, 0, 0))),
        "child": NodeRoundInput((person("c", 2, 0, 0),)),
        "sib": NodeRoundInput((person("sx", 2, 0, 0),)),
        "root": NodeRoundInput((person("r0", 2, 0, 0),)),
    }


def _build_disjoint_approvals(
    host: StageGHost,
    plan: TopologyHandoffPlan,
    *,
    override_digest: str | None = None,
    omit_holon: str | None = None,
    overlap_voter: bool = False,
) -> list[PanelApproval]:
    cur_epoch = host.store.current_epoch()
    final_head = host.tree.checkpoint().head_hash
    last_audit = host.store.last_audit_entry()
    audit_head = last_audit.entry_hash if last_audit is not None else GENESIS
    state_digest = compute_state_digest(host.tree)
    digest = override_digest or compute_handoff_digest(plan, cur_epoch, final_head, audit_head, state_digest)

    req = required_approval_holons(host.tree, plan.moved_holon_id, plan.old_parent_id, plan.new_parent_id)
    roster = [m for m in host.authorized_roster if m.strip()]
    approvals: list[PanelApproval] = []
    for idx, hid in enumerate(req):
        if hid == omit_holon:
            continue
        if len(roster) >= 2 * len(req):
            if overlap_voter and idx == 1:
                voters = (roster[0], roster[2 * idx + 1])
            else:
                voters = (roster[2 * idx], roster[2 * idx + 1])
        else:
            voters = (f"ext_{idx}_a", f"ext_{idx}_b")
        votes = tuple(PanelVote(v, True) for v in voters)
        approvals.append(PanelApproval(holon_id=hid, voters=voters, handoff_digest=digest, votes=votes))
    return approvals


def _recognize_at_sib(host: StageGHost, inp: dict[str, NodeRoundInput], *, include_existing_sx: bool = True) -> None:
    """Apply Stage F recognition at sib for sub's claimants (and optionally sib's existing member sx)."""
    sib_node = host.tree.topology.nodes["sib"]
    if sib_node.authority is None:
        object.__setattr__(sib_node, "authority", SharedAuthority("sib"))
    sib_auth = sib_node.authority
    nxt = (host.tree.state.round_num or 0) + 1
    child_auth = host.tree.topology.nodes["child"].authority
    for _sk, hist in child_auth._by_slot.items():
        if hist and hist[-1].claimant[0] == "sub":
            dec = hist[-1]
            if sib_auth.latest_for(dec.claimant, dec.need_class, dec.obligation_id) is not None:
                continue
            sib_auth.review(
                dec.claimant, dec.need_class, dec.obligation_id, dec.amount,
                evidence(dec.amount, floor=dec.floor), REVIEWERS, REVIEW_VOTES, nxt,
                dec.assignment_id, dec.commitment_id, dec.floor, valid_through=10**6,
            )
    if include_existing_sx:
        root_auth = host.tree.topology.nodes["root"].authority
        for _sk, hist in root_auth._by_slot.items():
            if hist and hist[-1].claimant == ("sib", "sx"):
                dec = hist[-1]
                if sib_auth.latest_for(dec.claimant, dec.need_class, dec.obligation_id) is not None:
                    continue
                sib_auth.review(
                    dec.claimant, dec.need_class, dec.obligation_id, dec.amount,
                    evidence(dec.amount, floor=dec.floor), REVIEWERS, REVIEW_VOTES, nxt,
                    dec.assignment_id, dec.commitment_id, dec.floor, valid_through=10**6,
                )
    host.persist_recognition("sib_recognized_sub_and_sx")


class TestStageGSG06(unittest.TestCase):
    ROSTER = ("P1", "P2", "P3", "P4", "P5", "P6", "P7", "P8")

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.db_path = self.tmp_path / "host.sqlite3"
        self.cp_path = self.tmp_path / "checkpoint.json"
        self.transport = InMemoryTransport()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _open_host(self, flows=(6, 6, 20), roster=None, ext=("EXT1", "EXT2"), with_group=False, faults=StageGFaults()) -> StageGHost:
        return StageGHost.open(
            lambda: _make_tree(flows, with_no_commons_group=with_group),
            self.db_path, self.cp_path,
            authorized_roster=self.ROSTER if roster is None else roster,
            external_recipients=ext,
            transport=self.transport,
            faults=faults,
        )

    def test_sg06_t1_existing_member_and_mover_preservation_protected(self) -> None:
        host = self._open_host()
        try:
            inp = _real_inputs()
            recognize(host.tree, inp)
            host.persist_recognition()
            r1 = host.run_round(1, inp, transaction_id="r1")
            self.assertEqual(r1.nodes["sib"].awards["sx"].preservation, F(2))

            plan = TopologyHandoffPlan("sub", "child", "sib", {"sub": "unchanged", "sib": "unchanged"})
            # Refused when sib has not recognized movers
            with self.assertRaises(TopologyHandoffError):
                host.apply_topology_handoff(plan, _build_disjoint_approvals(host, plan), "h_unrec")

            # Refused when sib recognizes movers ONLY, leaving existing member sx uncounted!
            _recognize_at_sib(host, inp, include_existing_sx=False)
            with self.assertRaises(TopologyHandoffError):
                host.apply_topology_handoff(plan, _build_disjoint_approvals(host, plan), "h_drop_sx")

            # Succeeds when both movers and existing member sx are recognized; dry run leaves state unchanged
            _recognize_at_sib(host, inp, include_existing_sx=True)
            receipt = host.apply_topology_handoff(plan, _build_disjoint_approvals(host, plan), "h1", dry_run_inputs=inp)
            self.assertEqual(receipt.to_epoch, 2)
            r2 = host.run_round(2, inp, transaction_id="r2")
            self.assertEqual(r2.nodes["sub"].awards["a"].preservation, F(2))
            self.assertEqual(r2.nodes["sub"].awards["b"].preservation, F(2))
            self.assertEqual(r2.nodes["sib"].awards["sx"].preservation, F(2))
            self.assertEqual(host.verify_host(), [])
        finally:
            host.close()

    def test_sg06_t2_effective_amount_future_date_and_rival_refusal(self) -> None:
        # Partial amount (1/2) and future-dated (round 9) both refused
        for bad_amt, bad_round in ((F(1, 2), 2), (F(2), 9)):
            with tempfile.TemporaryDirectory() as td:
                host = StageGHost.open(_make_tree, Path(td)/"h.db", Path(td)/"c.json", self.ROSTER, ("EXT1",))
                inp = _real_inputs()
                recognize(host.tree, inp)
                host.persist_recognition()
                host.run_round(1, inp, transaction_id="r1")
                sib_node = host.tree.topology.nodes["sib"]
                object.__setattr__(sib_node, "authority", SharedAuthority("sib"))
                for _sk, hist in host.tree.topology.nodes["child"].authority._by_slot.items():
                    if hist and hist[-1].claimant[0] == "sub":
                        d = hist[-1]
                        sib_node.authority.review(d.claimant, d.need_class, d.obligation_id, bad_amt, evidence(bad_amt), REVIEWERS, REVIEW_VOTES, bad_round, valid_through=10**6)
                host.persist_recognition("bad_rec")
                plan = TopologyHandoffPlan("sub", "child", "sib", {"sub": "unchanged"})
                with self.assertRaises(TopologyHandoffError):
                    host.apply_topology_handoff(plan, _build_disjoint_approvals(host, plan), "h_bad")
                host.close()

    def test_sg06_t3_dry_run_catches_false_projection_and_no_commons_move_works(self) -> None:
        # False projection ("unchanged" on tight flow=3 at sib) caught by dry run
        host = self._open_host(flows=(6, 3, 20))
        try:
            inp = _real_inputs()
            recognize(host.tree, inp)
            host.persist_recognition()
            host.run_round(1, inp, transaction_id="r1")
            _recognize_at_sib(host, inp)
            plan = TopologyHandoffPlan("sub", "child", "sib", {"sub": "unchanged"})
            with self.assertRaises(TopologyHandoffError):
                host.apply_topology_handoff(plan, _build_disjoint_approvals(host, plan), "h_false_proj", dry_run_inputs=inp)
        finally:
            host.close()

        # Move under holon with no commons succeeds
        with tempfile.TemporaryDirectory() as td:
            host2 = StageGHost.open(lambda: _make_tree(with_no_commons_group=True), Path(td)/"h.db", Path(td)/"c.json", self.ROSTER, ("EXT1",))
            inp = _real_inputs()
            recognize(host2.tree, inp)
            host2.persist_recognition()
            host2.run_round(1, inp, transaction_id="r1")
            plan = TopologyHandoffPlan("sub", "child", "group", {"sub": "unchanged"})
            host2.apply_topology_handoff(plan, _build_disjoint_approvals(host2, plan), "h_noc", dry_run_inputs=inp)
            r2 = host2.run_round(2, inp, transaction_id="r2")
            self.assertEqual(r2.nodes["sub"].awards["a"].preservation, F(2))
            host2.close()

    def test_sg06_t4_real_panel_votes_and_seating_rules(self) -> None:
        host = self._open_host()
        try:
            inp = _real_inputs()
            recognize(host.tree, inp)
            host.persist_recognition()
            host.run_round(1, inp, transaction_id="r1")
            _recognize_at_sib(host, inp)
            plan = TopologyHandoffPlan("sub", "child", "sib", {"sub": "unchanged"})
            base = _build_disjoint_approvals(host, plan)

            bad_cases = [
                # No votes attached
                replace(base[0], votes=()),
                # 3 of 5 voted no
                replace(base[0], votes=(PanelVote("P1", True), PanelVote("P2", True), PanelVote("P3", False), PanelVote("P4", False), PanelVote("P5", False))),
                # Conflicted voters
                replace(base[0], votes=(PanelVote("P1", True, conflicted=True), PanelVote("P2", True, conflicted=True))),
                # Claimant as dissenter
                replace(base[0], votes=(PanelVote("P1", True), PanelVote("P2", True), PanelVote("a", False))),
                # Claimant as alternate
                replace(base[0], votes=(PanelVote("P1", True, alternate_id="a"), PanelVote("P2", True))),
            ]
            for idx, bad0 in enumerate(bad_cases):
                ap = [bad0] + base[1:]
                with self.assertRaises(TopologyHandoffError):
                    host.apply_topology_handoff(plan, ap, f"h_vote_{idx}")

            # Retry with flipped votes raises ValueError
            host.apply_topology_handoff(plan, base, "h_ok", dry_run_inputs=inp)
            flipped = [replace(base[0], votes=(PanelVote("P1", False), PanelVote("P2", False)))] + base[1:]
            with self.assertRaises(ValueError):
                host.apply_topology_handoff(plan, flipped, "h_ok", dry_run_inputs=inp)
        finally:
            host.close()

        # Empty roster refused
        with tempfile.TemporaryDirectory() as td:
            h_empty = StageGHost.open(_make_tree, Path(td)/"h.db", Path(td)/"c.json", (), ("EXT1",))
            inp = _real_inputs()
            recognize(h_empty.tree, inp)
            h_empty.persist_recognition()
            h_empty.run_round(1, inp, transaction_id="r1")
            _recognize_at_sib(h_empty, inp)
            plan = TopologyHandoffPlan("sub", "child", "sib", {"sub": "unchanged"})
            with self.assertRaises(TopologyHandoffError):
                h_empty.apply_topology_handoff(plan, _build_disjoint_approvals(h_empty, plan), "h_emp")
            h_empty.close()

    def test_sg06_t5_affected_orders_strict_status_and_set_aside_withdrawal(self) -> None:
        host = self._open_host(flows=(6, 6, 5))
        try:
            inp = _real_inputs()
            recognize(host.tree, inp)
            host.persist_recognition()
            host.run_round(1, inp, transaction_id="r1")
            cid = next(c for c in host.tree.state.nodes["root"].open_cases if c.kind in SHORTAGES).case_id
            host.issue_panel_order(
                "ro", cid,
                {("sub", "a"): F(0), ("sub", "b"): F(0), ("child", "c"): F(2), ("sib", "sx"): F(1), ("root", "r0"): F(2)},
                "w", (PanelVote("P1", True), PanelVote("P2", True)), {"P1", "P2"}, 2, 6,
            )
            _recognize_at_sib(host, inp)

            # Arbitrary status refused
            bad_plan = TopologyHandoffPlan(
                "sub", "child", "sib", {"sub": "unchanged"},
                affected_orders=(AffectedOrderDisposition("ro", "root", "r", status="nothing to see"),),
            )
            with self.assertRaises(TopologyHandoffError):
                host.apply_topology_handoff(bad_plan, _build_disjoint_approvals(host, bad_plan), "h_arb")

            # set_aside_for_independent_review withdraws order citing handoff_digest so it does NOT govern round 2
            from stage_g.topology import compute_projected_settlement
            proj, _ = compute_projected_settlement(host.tree, "sub", "sib", inp, set_aside_orders=[("ro", "dry")])
            good_plan = TopologyHandoffPlan(
                "sub", "child", "sib", proj,
                affected_orders=(AffectedOrderDisposition("ro", "root", "names_moved_claimant", status="set_aside_for_independent_review"),),
            )
            receipt = host.apply_topology_handoff(good_plan, _build_disjoint_approvals(host, good_plan), "h_sa", dry_run_inputs=inp)
            self.assertIn("ro", host.tree.withdrawals)
            self.assertEqual(host.tree.withdrawals["ro"].voters, ())
            self.assertEqual(host.tree.withdrawals["ro"].digest, receipt.handoff_digest)
            r2 = host.run_round(2, inp, transaction_id="r2")
            self.assertIsNone(r2.nodes["root"].panel_order_applied)
        finally:
            host.close()

    def test_sg06_t6_bars_block_alternates_referral_recipients_and_table_deletion(self) -> None:
        host = self._open_host(flows=(3, 6, 20), ext=("a", "EXT1"))
        try:
            inp = _real_inputs()
            recognize(host.tree, inp)
            host.persist_recognition()
            host.run_round(1, inp, transaction_id="r1")
            cid = next(c for c in host.tree.state.nodes["child"].open_cases if c.kind in SHORTAGES).case_id
            _recognize_at_sib(host, inp)
            from stage_g.topology import compute_projected_settlement
            proj_b, _ = compute_projected_settlement(host.tree, "sub", "sib", inp)
            plan = TopologyHandoffPlan("sub", "child", "sib", proj_b)
            host.apply_topology_handoff(plan, _build_disjoint_approvals(host, plan), "h_b", dry_run_inputs=inp)

            # Barred claimant as alternate reviewer blocked
            with self.assertRaises(ValueError):
                host.complete_review(cid, "ok", (PanelVote("P1", True, alternate_id="a"), PanelVote("P2", True)), {"P1", "P2", "a"})

            # Referral recipient skips barred 'a' and selects 'EXT1'
            host.update_roster(("P1",))
            refs = host.store.load_referrals()
            for r in refs:
                self.assertNotEqual(r.recipient_id, "a")
        finally:
            host.close()

        # Deleting review_bars table fails closed on reboot (audit-anchored digest)
        conn = sqlite3.connect(str(self.db_path))
        conn.execute("DELETE FROM review_bars")
        conn.commit()
        conn.close()
        with self.assertRaises(RecoveryError):
            self._open_host(flows=(3, 6, 20), ext=("a", "EXT1"))

    def test_sg06_t7_crash_points_back_to_back_and_v02_upgrade(self) -> None:
        # Crash points (before_publish, mid_write, after_publish)
        for pt in ("before_publish", "mid_write", "after_publish"):
            with tempfile.TemporaryDirectory() as td:
                db, cp = Path(td)/"h.db", Path(td)/"c.json"
                h = StageGHost.open(_make_tree, db, cp, self.ROSTER, ("EXT1",))
                inp = _real_inputs()
                recognize(h.tree, inp)
                h.persist_recognition()
                h.run_round(1, inp, transaction_id="r1")
                _recognize_at_sib(h, inp)
                plan = TopologyHandoffPlan("sub", "child", "sib", {"sub": "unchanged"})
                def _cr(stage: str, target: str = pt) -> None:
                    if stage == target:
                        raise CrashInjected(target)
                with self.assertRaises(CrashInjected):
                    h.apply_topology_handoff(plan, _build_disjoint_approvals(h, plan), f"h_{pt}", crash_hook=_cr, dry_run_inputs=inp)
                h.close()
                rec = StageGHost.open(_make_tree, db, cp, self.ROSTER, ("EXT1",))
                self.assertEqual(rec.store.current_epoch(), 1 if pt != "after_publish" else 2)
                self.assertEqual(rec.verify_host(), [])
                rec.close()

        # v0.2 upgrade + epoch-1 retry + away-and-back
        host = self._open_host()
        inp = _real_inputs()
        recognize(host.tree, inp)
        host.persist_recognition()
        host.run_round(1, inp, transaction_id="r1")
        host.close()

        conn = sqlite3.connect(str(self.db_path))
        conn.execute("CREATE TABLE hr_old (node_id TEXT NOT NULL, seq INTEGER NOT NULL, round_num INTEGER NOT NULL, entry_hash TEXT NOT NULL, record_json TEXT NOT NULL, PRIMARY KEY (node_id, seq))")
        conn.execute("INSERT INTO hr_old SELECT node_id, seq, round_num, entry_hash, record_json FROM holon_records")
        conn.execute("DROP TABLE holon_records")
        conn.execute("ALTER TABLE hr_old RENAME TO holon_records")
        for tbl in ("epochs", "handoffs", "review_bars", "outbox_path_maps", "affected_orders"):
            conn.execute(f"DROP TABLE {tbl}")
        conn.execute("DELETE FROM meta WHERE key IN ('current_epoch', 'epoch_base_round', 'last_state_digest')")
        conn.commit()
        conn.close()

        up = self._open_host()
        try:
            _recognize_at_sib(up, inp)
            p1 = TopologyHandoffPlan("sub", "child", "sib", {"sub": "unchanged"})
            up.apply_topology_handoff(p1, _build_disjoint_approvals(up, p1), "h1", dry_run_inputs=inp)
            # Exact retry of final epoch-1 round succeeds
            self.assertEqual(up.run_round(1, inp, transaction_id="r1").round_num, 1)
            # Back-to-back move away and back (epoch 2 -> 3)
            p2 = TopologyHandoffPlan("sub", "sib", "child", {"sub": "unchanged"})
            r2 = up.apply_topology_handoff(p2, _build_disjoint_approvals(up, p2), "h2", dry_run_inputs=inp)
            self.assertEqual(r2.to_epoch, 3)
            up.run_round(2, inp, transaction_id="r2")
            self.assertEqual(up.verify_host(), [])
        finally:
            up.close()


    def test_sg06_t8_rc4_empty_holon_and_shortage_full_need_and_existing_op_loss(self) -> None:
        host = self._open_host()
        try:
            inp_empty = {**_real_inputs(), "sub": NodeRoundInput()}
            recognize(host.tree, inp_empty)
            host.persist_recognition()
            host.run_round(1, inp_empty, transaction_id="r1")
            plan = TopologyHandoffPlan("sub", "child", "sib", {"sib": "unchanged"})
            with self.assertRaises(TopologyHandoffError):
                host.apply_topology_handoff(plan, _build_disjoint_approvals(host, plan), "h_emp_sub", dry_run_inputs=inp_empty)
        finally:
            host.close()

        with tempfile.TemporaryDirectory() as td:
            h2 = StageGHost.open(lambda: _make_tree((6, 1, 20)), Path(td)/"h.db", Path(td)/"c.json", self.ROSTER, ("EXT1",))
            inp = _real_inputs()
            recognize(h2.tree, inp)
            h2.persist_recognition()
            h2.run_round(1, inp, transaction_id="r1")
            _recognize_at_sib(h2, inp, include_existing_sx=False)
            sib_auth = h2.tree.topology.nodes["sib"].authority
            sib_auth.review(("sib", "sx"), NeedClass.PRESERVATION, "sib/sx:preservation", F(1), evidence(F(1)), REVIEWERS, REVIEW_VOTES, 2, valid_through=10**6)
            h2.persist_recognition("sx_only_1")
            plan = TopologyHandoffPlan("sub", "child", "sib", {"sub": "unchanged"})
            with self.assertRaises(TopologyHandoffError):
                h2.apply_topology_handoff(plan, _build_disjoint_approvals(h2, plan), "h_short_sx", dry_run_inputs=inp)
            h2.close()

        with tempfile.TemporaryDirectory() as td:
            h3 = StageGHost.open(lambda: _make_tree((12, 12, 40)), Path(td)/"h.db", Path(td)/"c.json", self.ROSTER, ("EXT1",))
            inp_op = {k: NodeRoundInput(tuple(person(e.entity_id, 2, 2, 0) for e in v.entities)) for k, v in _real_inputs().items()}
            recognize(h3.tree, inp_op)
            h3.persist_recognition()
            h3.run_round(1, inp_op, transaction_id="r1")
            sib_node = h3.tree.topology.nodes["sib"]
            object.__setattr__(sib_node, "authority", SharedAuthority("sib"))
            for src_id, c_node in (("child", "sub"), ("root", "sib")):
                for _sk, hist in h3.tree.topology.nodes[src_id].authority._by_slot.items():
                    if hist and hist[-1].claimant[0] == c_node and hist[-1].need_class is NeedClass.PRESERVATION:
                        d = hist[-1]
                        sib_node.authority.review(d.claimant, d.need_class, d.obligation_id, d.amount, evidence(d.amount), REVIEWERS, REVIEW_VOTES, 2, valid_through=10**6)
            h3.persist_recognition("pres_only_at_sib")
            mover_ops = tuple(d.obligation_id for d in h3.tree.topology.nodes["child"].authority.log if d.need_class is NeedClass.OPERATING and d.claimant[0] == "sub")
            plan = TopologyHandoffPlan("sub", "child", "sib", {"sub": "unchanged"}, discontinued_recognitions=mover_ops)
            with self.assertRaises(TopologyHandoffError):
                h3.apply_topology_handoff(plan, _build_disjoint_approvals(h3, plan), "h_op_sx", dry_run_inputs=inp_op)
            h3.close()

    def test_sg06_t9_rc4_mandatory_dry_run_unrelated_orders_still_applies_and_review_queue(self) -> None:
        host = self._open_host(flows=(6, 3, 20))
        try:
            inp = _real_inputs()
            recognize(host.tree, inp)
            host.persist_recognition()
            host.run_round(1, inp, transaction_id="r1")
            _recognize_at_sib(host, inp)
            p1 = TopologyHandoffPlan("sub", "child", "sib", {"sub": "unchanged"})
            with self.assertRaises(TopologyHandoffError):
                host.apply_topology_handoff(p1, _build_disjoint_approvals(host, p1), "h_nodry")
            p2 = TopologyHandoffPlan("sub", "child", "sib", {"sub": "no change"})
            with self.assertRaises(TopologyHandoffError):
                host.apply_topology_handoff(p2, _build_disjoint_approvals(host, p2), "h_nochg", dry_run_inputs=inp)
            p3 = TopologyHandoffPlan("sub", "child", "sib", {"root": "unchanged"})
            with self.assertRaises(TopologyHandoffError):
                host.apply_topology_handoff(p3, _build_disjoint_approvals(host, p3), "h_unrel", dry_run_inputs=inp)
            from stage_g.topology import compute_projected_settlement
            proj, _ = compute_projected_settlement(host.tree, "sub", "sib", inp)
            p_ok = TopologyHandoffPlan("sub", "child", "sib", proj)
            rec_ok = host.apply_topology_handoff(p_ok, _build_disjoint_approvals(host, p_ok), "h_disc", dry_run_inputs=inp)
            self.assertEqual(rec_ok.host_projected_settlement, proj)
            self.assertEqual(host.store.load_audit_chain()[-1].payload["host_projected_settlement"], proj)
        finally:
            host.close()

        with tempfile.TemporaryDirectory() as td:
            def mk_far():
                sub = Holon("sub")
                child = Holon("child", (sub,), commons(100, flow=3))
                sib = Holon("sib", (), commons(100, flow=6))
                far = Holon("far", (), commons(100, flow=1))
                return HolonTree(Holon("root", (child, sib, far), commons(100, flow=40)))
            h2 = StageGHost.open(mk_far, Path(td)/"h.db", Path(td)/"c.json", self.ROSTER, ("a", "EXT1"))
            inp = {**_real_inputs(), "far": NodeRoundInput((person("f1", 2, 0, 0), person("f2", 2, 0, 0)))}
            recognize(h2.tree, inp)
            h2.persist_recognition()
            h2.run_round(1, inp, transaction_id="r1")
            cid = next(c for c in h2.tree.state.nodes["child"].open_cases if c.kind in SHORTAGES).case_id
            far_cid = next(c for c in h2.tree.state.nodes["far"].open_cases if c.kind in SHORTAGES).case_id
            h2.issue_panel_order("o", cid, {("sub", "a"): F(2), ("sub", "b"): F(1), ("child", "c"): F(0)}, "w", (PanelVote("P1", True), PanelVote("P2", True)), {"P1", "P2"}, 2, 6)
            h2.issue_panel_order("far_order", far_cid, {("far", "f1"): F(1, 2), ("far", "f2"): F(1, 2)}, "w", (PanelVote("P1", True), PanelVote("P2", True)), {"P1", "P2"}, 2, 6)
            _recognize_at_sib(h2, inp)

            from stage_g.topology import compute_projected_settlement
            proj, _ = compute_projected_settlement(h2.tree, "sub", "sib", inp, set_aside_orders=[("o", "dry")])

            p_far = TopologyHandoffPlan("sub", "child", "sib", proj, affected_orders=(AffectedOrderDisposition("o", "child", "r"), AffectedOrderDisposition("far_order", "far", "r")))
            with self.assertRaises(TopologyHandoffError):
                h2.apply_topology_handoff(p_far, _build_disjoint_approvals(h2, p_far), "h_far", dry_run_inputs=inp)

            p_ghost = TopologyHandoffPlan("sub", "child", "sib", proj, affected_orders=(AffectedOrderDisposition("o", "child", "r"), AffectedOrderDisposition("ghost", "child", "r")))
            with self.assertRaises(TopologyHandoffError):
                h2.apply_topology_handoff(p_ghost, _build_disjoint_approvals(h2, p_ghost), "h_ghost", dry_run_inputs=inp)

            p_still = TopologyHandoffPlan("sub", "child", "sib", proj, affected_orders=(AffectedOrderDisposition("o", "child", "r", status="still_applies"),))
            with self.assertRaises(TopologyHandoffError):
                h2.apply_topology_handoff(p_still, _build_disjoint_approvals(h2, p_still), "h_still", dry_run_inputs=inp)

            p_sa = TopologyHandoffPlan("sub", "child", "sib", proj, affected_orders=(AffectedOrderDisposition("o", "child", "r", status="set_aside_for_independent_review"),))
            h2.apply_topology_handoff(p_sa, _build_disjoint_approvals(h2, p_sa), "h_sa_ref", dry_run_inputs=inp)
            sa_refs = [r for r in h2.store.load_referrals() if r.referral_id == "sg06-order-review:h_sa_ref:o"]
            self.assertEqual(len(sa_refs), 1)
            self.assertEqual(sa_refs[0].recipient_id, "EXT1")
            self.assertNotIn("far_order", h2.tree.withdrawals)
            h2.close()

    def test_sg06_t10_rc4_strict_majority_enforced(self) -> None:
        # Fixture fix #2: pick disjoint NO voters from roster members NOT seated on other panels
        host = self._open_host(roster=("P1", "P2", "P3", "P4", "P5", "P6", "P7", "P8", "P9", "P10"))
        try:
            inp = _real_inputs()
            recognize(host.tree, inp)
            host.persist_recognition()
            host.run_round(1, inp, transaction_id="r1")
            _recognize_at_sib(host, inp)
            plan = TopologyHandoffPlan("sub", "child", "sib", {"sub": "unchanged", "sib": "unchanged"})
            base = _build_disjoint_approvals(host, plan)
            other_seats = {m for a in base[1:] for m in a.voters}
            yes_pair = base[0].voters
            unused = [m for m in host.authorized_roster if m not in other_seats and m not in yes_pair]
            self.assertGreaterEqual(len(unused), 3)

            # 2 yes vs 3 no: Stage F's 2-yes rule would pass, RC4 strict majority MUST refuse
            minority_yes = tuple(PanelVote(m, True) for m in yes_pair) + tuple(PanelVote(m, False) for m in unused[:3])
            bad_appr = [replace(base[0], voters=yes_pair + tuple(unused[:3]), votes=minority_yes)] + base[1:]
            with self.assertRaises(TopologyHandoffError):
                host.apply_topology_handoff(plan, bad_appr, "h_min", dry_run_inputs=inp)

            # 2 yes vs 2 no (tie): strict majority (yes > no) MUST refuse
            tie_votes = tuple(PanelVote(m, True) for m in yes_pair) + tuple(PanelVote(m, False) for m in unused[:2])
            tie_appr = [replace(base[0], voters=yes_pair + tuple(unused[:2]), votes=tie_votes)] + base[1:]
            with self.assertRaises(TopologyHandoffError):
                host.apply_topology_handoff(plan, tie_appr, "h_tie", dry_run_inputs=inp)

            # 2 yes vs 1 no: strict majority PASSES
            maj_votes = tuple(PanelVote(m, True) for m in yes_pair) + (PanelVote(unused[0], False),)
            maj_appr = [replace(base[0], voters=yes_pair + (unused[0],), votes=maj_votes)] + base[1:]
            rec = host.apply_topology_handoff(plan, maj_appr, "h_maj", dry_run_inputs=inp)
            self.assertEqual(rec.to_epoch, 2)
        finally:
            host.close()


    def test_sg06_t11_rc5_restart_after_every_post_handoff_activity(self) -> None:
        host = self._open_host(flows=(3, 4, 20), ext=("EXT1", "EXT2"))
        inp = _real_inputs()
        recognize(host.tree, inp)
        host.persist_recognition()
        host.run_round(1, inp, transaction_id="r1")
        cid = next(c for c in host.tree.state.nodes["child"].open_cases if c.kind in SHORTAGES).case_id
        host.issue_panel_order(
            "o1", cid, {("sub", "a"): F(2), ("sub", "b"): F(1), ("child", "c"): F(0)},
            "w", (PanelVote("P1", True), PanelVote("P2", True)), {"P1", "P2"}, 2, 6,
        )
        # Use supported atomic host.ensure_authority("sib", initial_reviews=...) for sib's first log
        init_specs = []
        child_auth = host.tree.topology.nodes["child"].authority
        for _sk, hist in child_auth._by_slot.items():
            if hist and hist[-1].claimant[0] == "sub":
                d = hist[-1]
                init_specs.append({
                    "claimant": d.claimant, "need_class": d.need_class, "obligation_id": d.obligation_id,
                    "requested": d.amount, "evidence": evidence(d.amount, floor=d.floor),
                    "reviewers": REVIEWERS, "votes": REVIEW_VOTES, "round_num": 2,
                    "assignment_id": d.assignment_id, "commitment_id": d.commitment_id,
                    "floor": d.floor, "valid_through": 10**6,
                })
        root_auth = host.tree.topology.nodes["root"].authority
        for _sk, hist in root_auth._by_slot.items():
            if hist and hist[-1].claimant == ("sib", "sx"):
                d = hist[-1]
                init_specs.append({
                    "claimant": d.claimant, "need_class": d.need_class, "obligation_id": d.obligation_id,
                    "requested": d.amount, "evidence": evidence(d.amount, floor=d.floor),
                    "reviewers": REVIEWERS, "votes": REVIEW_VOTES, "round_num": 2,
                    "assignment_id": d.assignment_id, "commitment_id": d.commitment_id,
                    "floor": d.floor, "valid_through": 10**6,
                })
        host.ensure_authority("sib", initial_reviews=init_specs)

        from stage_g.topology import compute_projected_settlement
        proj, _ = compute_projected_settlement(host.tree, "sub", "sib", inp, set_aside_orders=[("o1", "dry")])
        plan = TopologyHandoffPlan(
            "sub", "child", "sib", proj,
            affected_orders=(AffectedOrderDisposition("o1", "child", "names_moved_claimant"),),
        )
        host.apply_topology_handoff(plan, _build_disjoint_approvals(host, plan), "h_act", dry_run_inputs=inp)
        host.close()

        # (1) Restart immediately after set-aside handoff + dispatch (epoch_seq == 0)
        host = self._open_host(flows=(3, 4, 20), ext=("EXT1", "EXT2"))
        self.assertEqual(host.verify_host(), [])
        sa_ref = next(r for r in host.store.load_referrals() if r.referral_id == "sg06-order-review:h_act:o1")

        # (2) Acknowledge referral at epoch_seq == 0, then restart
        host.acknowledge_referral(sa_ref.referral_id, sa_ref.recipient_id, sa_ref.referral_digest)
        host.close()
        host = self._open_host(flows=(3, 4, 20), ext=("EXT1", "EXT2"))
        self.assertEqual(host.verify_host(), [])

        # (3) Roster change at epoch_seq == 0, then restart
        host.update_roster(("P3", "P4", "P5", "P6"))
        host.close()
        host = self._open_host(flows=(3, 4, 20), roster=("P3", "P4", "P5", "P6"), ext=("EXT1", "EXT2"))
        self.assertEqual(host.verify_host(), [])

        # (4) Update external recipients at epoch_seq == 0, then restart
        host.update_external_recipients(("EXT1", "EXT2", "EXT3"))
        host.close()
        host = self._open_host(flows=(3, 4, 20), roster=("P3", "P4", "P5", "P6"), ext=("EXT1", "EXT2", "EXT3"))
        self.assertEqual(host.verify_host(), [])

        # (5) Issue a panel order at epoch_seq == 0, then restart
        host.issue_panel_order(
            "o2", cid, {("child", "c"): F(1)}, "reissued",
            (PanelVote("P3", True), PanelVote("P4", True)), {"P3", "P4"}, 2, 4,
        )
        host.close()
        host = self._open_host(flows=(3, 4, 20), roster=("P3", "P4", "P5", "P6"), ext=("EXT1", "EXT2", "EXT3"))
        self.assertEqual(host.verify_host(), [])

        # (6) Run round 2 (epoch_seq == 1): sib has flow 4 for a(2)+b(2)+sx(2)=6 -> shortage opens at sib
        host.run_round(2, inp, transaction_id="r2")
        sib_cid = next(c for c in host.tree.state.nodes["sib"].open_cases if c.kind in SHORTAGES).case_id
        host.issue_panel_order(
            "o3", sib_cid, {("sub", "a"): F(2), ("sub", "b"): F(1), ("sib", "sx"): F(1)}, "sib_cut",
            (PanelVote("P3", True), PanelVote("P4", True)), {"P3", "P4"}, 3, 5,
        )
        host.run_round(3, inp, transaction_id="r3")
        cut_cid = next(c for c in host.tree.state.nodes["sib"].open_cases if c.kind is CaseKind.REALLOCATION_CUT).case_id

        # (7) Trigger and acknowledge an ordinary PANEL_EXHAUSTED referral at epoch_seq == 2, then restart
        host.update_roster(("P3",))
        r3_refs = [r for r in host.store.load_referrals() if r.case_id == cut_cid and r.as_of_round == 3]
        self.assertTrue(len(r3_refs) >= 1)
        rr = r3_refs[0]
        host.acknowledge_referral(rr.referral_id, rr.recipient_id, rr.referral_digest)
        host.close()
        host = self._open_host(flows=(3, 4, 20), roster=("P3",), ext=("EXT1", "EXT2", "EXT3"))
        self.assertEqual(host.verify_host(), [])

        # (8) Complete review on cut_cid after restart, then restart again
        host.update_roster(("P5", "P6"))
        host.complete_review(cut_cid, "approved", (PanelVote("P5", True), PanelVote("P6", True)), {"P5", "P6"})
        host.close()
        host = self._open_host(flows=(3, 4, 20), roster=("P5", "P6"), ext=("EXT1", "EXT2", "EXT3"))
        self.assertEqual(host.verify_host(), [])

        # (9) Create authority/review_recognition after handoff (verify restart works cleanly)
        host.ensure_authority("sib")
        host.close()
        host = self._open_host(flows=(3, 4, 20), roster=("P5", "P6"), ext=("EXT1", "EXT2", "EXT3"))
        self.assertEqual(host.verify_host(), [])
        host.close()

    def test_sg06_t12_rc5_expired_ignored_and_future_order_verified(self) -> None:
        host = self._open_host(flows=(3, 6, 20))
        try:
            inp = _real_inputs()
            recognize(host.tree, inp)
            host.persist_recognition()
            host.run_round(1, inp, transaction_id="r1")
            cid = next(c for c in host.tree.state.nodes["child"].open_cases if c.kind in SHORTAGES).case_id
            host.issue_panel_order(
                "exp_o", cid, {("sub", "a"): F(1), ("sub", "b"): F(1), ("child", "c"): F(1)},
                "short", (PanelVote("P1", True), PanelVote("P2", True)), {"P1", "P2"}, 2, 2,
            )
            host.run_round(2, inp, transaction_id="r2")
            host.run_round(3, inp, transaction_id="r3")
            _recognize_at_sib(host, inp)
            from stage_g.topology import compute_projected_settlement
            proj, _ = compute_projected_settlement(host.tree, "sub", "sib", inp)

            for bad_st in ("still_applies", "set_aside_for_independent_review"):
                p_bad = TopologyHandoffPlan("sub", "child", "sib", proj, affected_orders=(AffectedOrderDisposition("exp_o", "child", "r", status=bad_st),))
                with self.assertRaises(TopologyHandoffError):
                    host.apply_topology_handoff(p_bad, _build_disjoint_approvals(host, p_bad), f"h_exp_{bad_st}", dry_run_inputs=inp)

            p_ok = TopologyHandoffPlan("sub", "child", "sib", proj)
            host.apply_topology_handoff(p_ok, _build_disjoint_approvals(host, p_ok), "h_exp_ok", dry_run_inputs=inp)
            self.assertNotIn("exp_o", host.tree.withdrawals)
            self.assertEqual(host.store.load_referrals(), ())
        finally:
            host.close()

        with tempfile.TemporaryDirectory() as td:
            h2 = StageGHost.open(lambda: _make_tree((6, 6, 5)), Path(td)/"h.db", Path(td)/"c.json", self.ROSTER, ("EXT1",))
            inp = _real_inputs()
            recognize(h2.tree, inp)
            h2.persist_recognition()
            h2.run_round(1, inp, transaction_id="r1")
            cid = next(c for c in h2.tree.state.nodes["root"].open_cases if c.kind in SHORTAGES).case_id
            h2.issue_panel_order(
                "ro", cid,
                {("sub", "a"): F(1), ("sub", "b"): F(1), ("child", "c"): F(1), ("sib", "sx"): F(1), ("root", "r0"): F(1)},
                "future", (PanelVote("P1", True), PanelVote("P2", True)), {"P1", "P2"}, 4, 8,
            )
            _recognize_at_sib(h2, inp)
            from stage_g.topology import compute_projected_settlement
            proj, _ = compute_projected_settlement(h2.tree, "sub", "sib", inp)
            p_fut = TopologyHandoffPlan(
                "sub", "child", "sib", proj,
                affected_orders=(AffectedOrderDisposition("ro", "root", "names_moved_claimant", status="still_applies"),),
            )
            h2.apply_topology_handoff(p_fut, _build_disjoint_approvals(h2, p_fut), "h_fut", dry_run_inputs=inp)
            for r_i in (2, 3, 4):
                rep = h2.run_round(r_i, inp, transaction_id=f"r{r_i}")
            self.assertEqual(rep.nodes["root"].panel_order_applied, "ro")
            h2.close()

    def test_sg06_t13_rc5_set_aside_bars_exception_panel_loss_and_uses_distinct_trigger(self) -> None:
        from stage_f.coupling import ContinuityException as CE
        from stage_g.codec import ReferralTrigger
        host = self._open_host(flows=(3, 6, 20), ext=("X1", "J1", "lab", "a", "EXT_CLEAN"))
        try:
            inp = _real_inputs()
            recognize(host.tree, inp)
            host.persist_recognition()
            host.run_round(1, inp, transaction_id="r1")
            cid = next(c for c in host.tree.state.nodes["child"].open_cases if c.kind in SHORTAGES).case_id
            host.register_loss("L", F(1), "preservation units", "fnd", ("doc",), 2, "child", "lab", True, (PanelVote("J1", True), PanelVote("J2", True)), {"J1", "J2"})
            exc = CE(F(1), "fnd", "doc", "lab", True, True, (PanelVote("X1", True), PanelVote("X2", True)), frozenset({"X1", "X2"}), "L")
            host.issue_panel_order(
                "o", cid, {("sub", "a"): F(1), ("sub", "b"): F(1), ("child", "c"): F(0)},
                "w", (PanelVote("P1", True), PanelVote("P2", True)), {"P1", "P2"}, 2, 6, exc,
            )
            _recognize_at_sib(host, inp)
            from stage_g.topology import compute_projected_settlement
            proj, _ = compute_projected_settlement(host.tree, "sub", "sib", inp, set_aside_orders=[("o", "dry")])
            plan = TopologyHandoffPlan(
                "sub", "child", "sib", proj,
                affected_orders=(AffectedOrderDisposition("o", "child", "names_moved_claimant"),),
            )
            host.apply_topology_handoff(plan, _build_disjoint_approvals(host, plan), "h_exc", dry_run_inputs=inp)
            sa_refs = [r for r in host.store.load_referrals() if r.referral_id == "sg06-order-review:h_exc:o"]
            self.assertEqual(len(sa_refs), 1)
            self.assertIs(sa_refs[0].trigger, ReferralTrigger.ORDER_SET_ASIDE_REVIEW)
            self.assertEqual(sa_refs[0].recipient_id, "EXT_CLEAN")
            self.assertTrue({"X1", "X2", "J1", "J2", "lab", "a"}.issubset(set(sa_refs[0].barred_snapshot)))
        finally:
            host.close()

    def test_sg06_t14_rc5_custom_obligation_id_and_operating_floor_drop(self) -> None:
        from stage_f.recognition import SharedClaim
        host = self._open_host()
        try:
            inp_custom = {
                **_real_inputs(),
                "sib": NodeRoundInput((person("sx", 2, 0, 0),), claims=(SharedClaim("d1", "sx", "sx", NeedClass.PRESERVATION, "custom-duty", F(2)),)),
            }
            recognize(host.tree, inp_custom)
            host.persist_recognition()
            host.run_round(1, inp_custom, transaction_id="r1")
            _recognize_at_sib(host, inp_custom)
            plan = TopologyHandoffPlan("sub", "child", "sib", {"sub": "unchanged", "sib": "unchanged"})
            rec = host.apply_topology_handoff(plan, _build_disjoint_approvals(host, plan), "h_cust", dry_run_inputs=inp_custom)
            self.assertEqual(rec.to_epoch, 2)
            r2 = host.run_round(2, inp_custom, transaction_id="r2")
            self.assertEqual(r2.nodes["sib"].awards["sx"].preservation, F(2))
        finally:
            host.close()

        with tempfile.TemporaryDirectory() as td:
            h2 = StageGHost.open(lambda: _make_tree((12, 12, 40)), Path(td)/"h.db", Path(td)/"c.json", self.ROSTER, ("EXT1",))
            inp_op = {k: NodeRoundInput(tuple(person(e.entity_id, 2, 2, 0) for e in v.entities)) for k, v in _real_inputs().items()}
            recognize(h2.tree, inp_op)
            h2.persist_recognition()
            h2.run_round(1, inp_op, transaction_id="r1")
            init_specs = []
            seen_slots = set()
            for src_id, cl_node in (("child", "sub"), ("root", "sib")):
                for _sk, hist in h2.tree.topology.nodes[src_id].authority._by_slot.items():
                    if hist and hist[-1].claimant[0] == cl_node and hist[-1].need_class is NeedClass.PRESERVATION:
                        d = hist[-1]
                        slot = (d.claimant, d.need_class, d.obligation_id)
                        if slot not in seen_slots:
                            seen_slots.add(slot)
                            init_specs.append((d.claimant, d.need_class, d.obligation_id, d.amount, evidence(d.amount, floor=d.floor), REVIEWERS, REVIEW_VOTES, 2, d.assignment_id, d.commitment_id, d.floor, 10**6))
            # Recognize OPERATING obligations with same amount (2) but dropped floor (0 instead of 2)
            dropped_oids = []
            for d in [d for d in h2.tree.topology.nodes["root"].authority.log if d.need_class is NeedClass.OPERATING and d.claimant[0] in ("sub", "sib")]:
                slot = (d.claimant, d.need_class, d.obligation_id)
                if slot not in seen_slots:
                    seen_slots.add(slot)
                    init_specs.append((d.claimant, d.need_class, d.obligation_id, d.amount, evidence(d.amount, floor=F(0)), REVIEWERS, REVIEW_VOTES, 2, d.assignment_id, d.commitment_id, F(0), 10**6))
                dropped_oids.append(d.obligation_id)
            h2.ensure_authority("sib", initial_reviews=init_specs)
            plan_undisc = TopologyHandoffPlan("sub", "child", "sib", {"sub": "unchanged", "sib": "unchanged"})
            with self.assertRaises(TopologyHandoffError):
                h2.apply_topology_handoff(plan_undisc, _build_disjoint_approvals(h2, plan_undisc), "h_fl_no", dry_run_inputs=inp_op)
            plan_disc = TopologyHandoffPlan("sub", "child", "sib", {"sub": "unchanged", "sib": "unchanged"}, discontinued_recognitions=tuple(sorted(set(dropped_oids))))
            rec = h2.apply_topology_handoff(plan_disc, _build_disjoint_approvals(h2, plan_disc), "h_fl_ok", dry_run_inputs=inp_op)
            self.assertEqual(rec.to_epoch, 2)
            h2.close()

    def test_sg06_t15_rc5_ensure_authority_and_review_recognition_survive_reboot(self) -> None:
        host = self._open_host(with_group=True)
        try:
            with self.assertRaises(ValueError):
                host.ensure_authority("group")
            with self.assertRaises(ValueError):
                host.ensure_authority("nonexistent")
            auth = host.ensure_authority("sib", quorum=3)
            self.assertEqual(auth.quorum, 3)
            host.close()

            reopened = self._open_host(with_group=True)
            self.assertIsNotNone(reopened.tree.topology.nodes["sib"].authority)
            self.assertEqual(reopened.tree.topology.nodes["sib"].authority.quorum, 3)
            self.assertEqual(reopened.verify_host(), [])
            reopened.close()
        finally:
            try:
                host.close()
            except Exception:
                pass


    def test_sg06_t16_rc6_guarded_first_recognition_log(self) -> None:
        # Case 1 (k1): bare ensure_authority('sib') when sx is already counted MUST fail closed and leave no log
        host = self._open_host()
        try:
            inp = _real_inputs()
            recognize(host.tree, inp)
            host.persist_recognition()
            r1 = host.run_round(1, inp, transaction_id="r1")
            self.assertEqual(r1.nodes["sib"].awards["sx"].preservation, F(2))
            self.assertIsNone(host.tree.topology.nodes["sib"].authority)

            with self.assertRaises(ValueError):
                host.ensure_authority("sib")
            self.assertIsNone(host.tree.topology.nodes["sib"].authority)
            r2 = host.run_round(2, inp, transaction_id="r2")
            self.assertEqual(r2.nodes["sib"].awards["sx"].preservation, F(2))
            self.assertEqual(
                [c.case_id for n in host.tree.state.nodes.values() for c in n.open_cases], []
            )
            host.close()

            reopened = self._open_host()
            self.assertIsNone(reopened.tree.topology.nodes["sib"].authority)
            self.assertEqual(reopened.verify_host(), [])
            reopened.close()
        finally:
            try:
                host.close()
            except Exception:
                pass

        # Case 2 (k2): recognizing only movers (via review_recognition or ensure_authority initial_reviews)
        # MUST fail closed, leave no log behind, and leave sx at 2 in the next round
        with tempfile.TemporaryDirectory() as td:
            h2 = StageGHost.open(_make_tree, Path(td)/"h.db", Path(td)/"c.json", self.ROSTER, ("EXT1",))
            inp = _real_inputs()
            recognize(h2.tree, inp)
            h2.persist_recognition()
            h2.run_round(1, inp, transaction_id="r1")
            mover_d = next(d for d in h2.tree.topology.nodes["child"].authority.log if d.claimant == ("sub", "a"))
            sx_d = next(d for d in h2.tree.topology.nodes["root"].authority.log if d.claimant == ("sib", "sx"))

            with self.assertRaises(ValueError):
                h2.review_recognition(
                    "sib", mover_d.claimant, mover_d.need_class, mover_d.obligation_id,
                    mover_d.amount, evidence(mover_d.amount, floor=mover_d.floor),
                    REVIEWERS, REVIEW_VOTES, 2, mover_d.assignment_id, mover_d.commitment_id,
                    mover_d.floor, valid_through=10**6,
                )
            self.assertIsNone(h2.tree.topology.nodes["sib"].authority)

            with self.assertRaises(ValueError):
                h2.ensure_authority(
                    "sib",
                    initial_reviews=[{
                        "claimant": sx_d.claimant, "need_class": sx_d.need_class,
                        "obligation_id": sx_d.obligation_id, "requested": F(1),
                        "evidence": evidence(F(1)), "reviewers": REVIEWERS,
                        "votes": REVIEW_VOTES, "round_num": 2, "valid_through": 10**6,
                    }],
                )
            self.assertIsNone(h2.tree.topology.nodes["sib"].authority)

            with self.assertRaises(ValueError):
                h2.ensure_authority(
                    "sib",
                    initial_reviews=[{
                        "claimant": mover_d.claimant, "need_class": mover_d.need_class,
                        "obligation_id": mover_d.obligation_id, "requested": mover_d.amount,
                        "evidence": evidence(mover_d.amount, floor=mover_d.floor),
                        "reviewers": REVIEWERS, "votes": REVIEW_VOTES, "round_num": 2,
                        "assignment_id": mover_d.assignment_id, "commitment_id": mover_d.commitment_id,
                        "floor": mover_d.floor, "valid_through": 10**6,
                    }],
                )
            self.assertIsNone(h2.tree.topology.nodes["sib"].authority)

            r2 = h2.run_round(2, inp, transaction_id="r2")
            self.assertEqual(r2.nodes["sib"].awards["sx"].preservation, F(2))

            mover_b = next(d for d in h2.tree.topology.nodes["child"].authority.log if d.claimant == ("sub", "b"))
            full_specs = [
                {
                    "claimant": d.claimant, "need_class": d.need_class, "obligation_id": d.obligation_id,
                    "requested": d.amount, "evidence": evidence(d.amount, floor=d.floor),
                    "reviewers": REVIEWERS, "votes": REVIEW_VOTES, "round_num": 3,
                    "assignment_id": d.assignment_id, "commitment_id": d.commitment_id,
                    "floor": d.floor, "valid_through": 10**6,
                }
                for d in (sx_d, mover_d, mover_b)
            ]
            auth = h2.ensure_authority("sib", initial_reviews=full_specs)
            self.assertEqual(len(auth.log), 3)
            with self.assertRaises(ValueError):
                h2.ensure_authority("sib", initial_reviews=full_specs[:1])
            r3 = h2.run_round(3, inp, transaction_id="r3")
            self.assertEqual(r3.nodes["sib"].awards["sx"].preservation, F(2))
            self.assertEqual(h2.verify_host(), [])
            h2.close()


if __name__ == "__main__":
    unittest.main()
