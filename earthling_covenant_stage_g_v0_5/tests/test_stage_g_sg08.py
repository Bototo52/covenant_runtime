"""Native Stage G v0.5 (SG08) verification suite."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from fractions import Fraction as F
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import MappingProxyType
import unittest

from stage_b.models import AssignmentClaim, EntityRoundInput, NeedClass
from stage_b.verification import PanelVote
from stage_e.ecology import EcosystemState
from stage_f.coupling import HolonTree
from stage_f.holon import Commons, Holon, NodeRoundInput
from stage_f.ledger import verify_records
from stage_f.supply import CommonsPolicy, Source, SupplyRule, plan_supply
from stage_g.codec import dumps
from stage_g.ecology import (
    RegrowthEnvelope,
    SG08Error,
    allocate_live_aid_proportionally,
    compute_scope_for_commons,
    compute_sg08_payload_digest,
    floor_viability_diagnostic,
    plan_supply_under_envelope,
)
from stage_g.host import StageGHost
from stage_g.recovery import RecoveryError
from stage_g.storage import StorageError
from stage_g.topology import TopologyHandoffError, TopologyHandoffPlan
from tests.stage_f_fixtures import REVIEWERS, REVIEW_VOTES, evidence, recognize as _rec_f
from tests.stage_g_test_helpers import attest_register_loss, host_recognize
from tests.test_stage_g_sg07 import _build_approvals

REFUSAL = (SG08Error, RecoveryError, StorageError, TopologyHandoffError)


def _pilot_tree(stock: F = F(100), reserve: F = F(16)) -> HolonTree:
    eco = EcosystemState(stock, reserve, F(120), F(20), F(16))
    pol = CommonsPolicy(F(60), F(15, 2), F(1), F(1, 4), True, SupplyRule.STAGE_F)
    return HolonTree(Holon("root", (Holon("c1"), Holon("c2")), Commons(eco, pol)))


def _pilot_inputs(shock: F = F(0)) -> dict[str, NodeRoundInput]:
    e1 = EntityRoundInput("a1", "a1", F(2), F(2), (AssignmentClaim("j1", "k1", F(2), F(2)),))
    e2 = EntityRoundInput("a2", "a2", F(2), F(2), (AssignmentClaim("j2", "k2", F(2), F(2)),))
    return {
        "root": NodeRoundInput((), shock=shock),
        "c1": NodeRoundInput((e1,)),
        "c2": NodeRoundInput((e2,)),
    }


def _handoff_tree() -> HolonTree:
    def mk_c() -> Commons:
        return Commons(EcosystemState(F(25), F(0), F(120), F(20), F(16)), CommonsPolicy(F(60), F(15, 2)))
    return HolonTree(Holon("root", (Holon("c1"), Holon("c2", (), mk_c())), mk_c()))


def _votes(start: int, yes: int = 2) -> tuple[PanelVote, ...]:
    return tuple(PanelVote(f"J{start + i}", i < yes) for i in range(3))


class TestStageGSG08(unittest.TestCase):

    def test_01_envelope_math_floor_isolation_and_aid_primitives(self) -> None:
        pol = CommonsPolicy(F(60), F(15, 2), F(1), F(1, 4), True, SupplyRule.STAGE_F)
        eco25 = EcosystemState(F(25), F(0), F(120), F(20), F(16))
        for dem, exp_src, exp_cap in (
            (F(39, 10), Source.FULL_EXCEPTION, F(39, 10)),
            (F(4), Source.PARTIAL_EXCEPTION, F(59, 19)),
            (F(5), Source.PARTIAL_EXCEPTION, F(55, 19)),
            (F(8), Source.PARTIAL_EXCEPTION, F(45, 19)),
        ):
            pf = plan_supply(eco25, pol, dem)
            p8 = plan_supply_under_envelope(eco25, pol, dem, None)
            self.assertEqual((pf, p8.source, p8.preservation_capacity), (p8, exp_src, exp_cap))

        for alpha, exp_v, exp_fg in ((F(2, 5), False, F(3, 2)), (F(1, 2), True, F(15, 8)), (F(4, 5), True, F(3))):
            self.assertEqual(floor_viability_diagnostic(eco25, pol, alpha), (exp_v, exp_fg, F(15, 8)))
        env_2_5 = RegrowthEnvelope("phys:root", "root", 1, alpha="2/5", configured=True)
        self.assertEqual(plan_supply_under_envelope(EcosystemState(F(60), F(0), F(120), F(20), F(16)), pol, F(2), env_2_5).preservation_capacity, F(2))
        self.assertEqual(plan_supply_under_envelope(EcosystemState(F(21), F(0), F(120), F(20), F(16)), pol, F(15, 2), env_2_5).preservation_capacity, F(0))

        shared_eco = EcosystemState(F(25), F(0), F(120), F(20), F(16))
        root_eco = EcosystemState(F(100), F(16), F(120), F(20), F(16))
        root_pol = CommonsPolicy(F(60), F(15), F(1), F(1, 4), True, SupplyRule.STAGE_F)

        def run_iso(rev: bool) -> tuple[F, F]:
            ch = (Holon("c_b", (), Commons(shared_eco, pol)), Holon("c_a", (), Commons(shared_eco, pol))) if rev else (
                Holon("c_a", (), Commons(shared_eco, pol)), Holon("c_b", (), Commons(shared_eco, pol))
            )
            mk = lambda: HolonTree(Holon("root", ch, Commons(root_eco, root_pol)))
            inp = {
                "c_a": NodeRoundInput((EntityRoundInput("ea", "ea", F(4), F(0)),)),
                "c_b": NodeRoundInput((EntityRoundInput("eb", "eb", F(4), F(0)),)),
            }
            with tempfile.TemporaryDirectory() as td:
                h = StageGHost.open(mk, Path(td)/"db", Path(td)/"cp", tuple(f"J{i}" for i in range(12)))
                try:
                    host_recognize(h, inp)
                    h.set_regrowth_envelope("c_a", F(0), "ev_a")
                    h.set_regrowth_envelope("c_b", F(1), "ev_b")
                    orig_rr = HolonTree.run_round
                    rep = h.run_round(1, inp, transaction_id="r1")
                    self.assertIs(HolonTree.run_round, orig_rr)
                    self.assertEqual(h.verify_host(), [])
                    return rep.nodes["c_a"].awards["ea"].preservation, rep.nodes["c_b"].awards["eb"].preservation
                finally:
                    h.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(pool.submit(run_iso, False).result(), (F(0), F(59, 19)))
            self.assertEqual(pool.submit(run_iso, True).result(), (F(0), F(59, 19)))

        self.assertEqual(allocate_live_aid_proportionally([], F(3)), {})
        with tempfile.TemporaryDirectory() as td:
            mk_cap = lambda: HolonTree(Holon("root", (Holon("c1"),), Commons(EcosystemState(F(117), F(0), F(120), F(20), F(16)), CommonsPolicy(F(60), F(15, 2)))))
            h = StageGHost.open(mk_cap, Path(td)/"db", Path(td)/"cp", tuple(f"J{i}" for i in range(8)))
            try:
                sdig = compute_scope_for_commons(h.tree, "root")[2]
                for rid, amt in (("a", F(2)), ("b", F(4))):
                    pdig = compute_sg08_payload_digest("sg08_authorize_replenishment", {
                        "replenishment_id": rid, "physical_id": "phys:root", "target_pool": "live_stock",
                        "amount": str(amt), "target_round": 1, "scope_digest": sdig, "evidence_digest": "ev_" + rid,
                    })
                    h.record_sg08_attestation("donor", "sg08_authorize_replenishment", "phys:root", "ev_" + rid, pdig, 0)
                    h.authorize_live_replenishment(rid, "root", amt, 1, "donor", "ev_" + rid, (PanelVote("J0", True), PanelVote("J1", True)))
                rep = h.run_round(1, {"root": NodeRoundInput((), shock=F(-9, 16))}, transaction_id="r1")
                self.assertEqual(rep.nodes["root"].flow.step.closing_stock, F(120))
                st = h.ecology_status()["replenishments"]
                self.assertEqual((F(st["a"].credited_amount), F(st["a"].overflow_amount)), (F(1), F(1)))
                self.assertEqual((F(st["b"].credited_amount), F(st["b"].overflow_amount)), (F(2), F(2)))
                with self.assertRaises(SG08Error):
                    h.authorize_live_replenishment("bad_res", "root", F(5), 2, "donor", "ev", (PanelVote("J0", True), PanelVote("J1", True)), target_pool="reserve")
                self.assertEqual(h.verify_host(), [])
            finally:
                h.close()

        for field_name in ("stock", "reserve"):
            t_mut = _pilot_tree(F(0), F(0))
            inp_z = {"c1": NodeRoundInput((EntityRoundInput("a1", "a1", F(2), F(0)),))}
            _rec_f(t_mut, inp_z)
            t_mut.run_round(1, inp_z, transaction_id="m1")
            old_eco = t_mut._state.nodes["root"].commons
            new_nodes = dict(t_mut._state.nodes)
            new_nodes["root"] = replace(new_nodes["root"], commons=replace(old_eco, **{field_name: getattr(old_eco, field_name) + F(1)}))
            t_mut._state = replace(t_mut._state, nodes=MappingProxyType(new_nodes))
            t_mut.run_round(2, inp_z, transaction_id="m2")
            topo = t_mut.topology
            probs = verify_records(t_mut.state.records, topo.children, topo.paths, topo.root_id, topo.version, t_mut.checkpoint())
            self.assertTrue(any("opening state is not the previous closing state" in p for p in probs))

    def test_02_boundary_70_at_100_live_aid_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            op = lambda: StageGHost.open(_pilot_tree, Path(td)/"db", Path(td)/"cp", ("J1", "J2", "J3", "J4"), ("E1", "E2"))
            h = op()
            host_recognize(h, _pilot_inputs())
            for r in range(1, 105):
                rep = h.run_round(r, _pilot_inputs(F(-70) if r == 100 else F(0)), transaction_id=f"r{r}")
                step = rep.nodes["root"].flow.step
                self.assertTrue(step.conservation_holds())
                if r >= 100:
                    self.assertEqual((step.closing_stock, step.closing_reserve), (F(0), F(4 * (104 - r))))
            purpose = "sg08_authorize_replenishment"
            payload = dict(
                replenishment_id="live24", physical_id="phys:root", target_pool="live_stock",
                amount="24", target_round=105,
                scope_digest=compute_scope_for_commons(h.tree, "root")[2],
                evidence_digest="receipt24",
            )
            h.record_sg08_attestation("donor", purpose, "phys:root", "receipt24", compute_sg08_payload_digest(purpose, payload), 104)
            h.authorize_live_replenishment("live24", "root", F(24), 105, "donor", "receipt24", (PanelVote("J1", True), PanelVote("J2", True)))
            rep105 = h.run_round(105, _pilot_inputs(), transaction_id="r105")
            flow105 = rep105.nodes["root"].flow
            self.assertEqual((flow105.preservation_paid, flow105.step.closing_stock), (F(0), F(24)))
            self.assertTrue(flow105.step.conservation_holds())
            self.assertEqual(h.verify_host(), [])
            cp105 = h.tree.checkpoint()
            h.close()

            h = op()
            self.assertEqual(dumps(h.run_round(105, _pilot_inputs(), transaction_id="r105")), dumps(rep105))
            self.assertEqual(h.tree.checkpoint(), cp105)
            flow106 = h.run_round(106, _pilot_inputs(), transaction_id="r106").nodes["root"].flow
            self.assertEqual((flow106.step.opening_stock, flow106.preservation_paid, flow106.step.growth), (F(24), F(56, 19), F(75, 19)))
            self.assertEqual(F(h.ecology_status()["accounting"]["r106:root"].credited_live_aid), F(0))
            self.assertEqual(h.verify_host(), [])
            h.close()

    def test_03_b1_quarantine_and_b2_postcommit_tightening(self) -> None:
        mk25 = lambda: _pilot_tree(F(25), F(0))
        for explicit in (True, False):
            for reboot in (False, True):
                with self.subTest(b="B1", explicit=explicit, reboot=reboot), tempfile.TemporaryDirectory() as td:
                    op = lambda: StageGHost.open(mk25, Path(td)/"db", Path(td)/"cp", ("J1", "J2", "J3"))
                    h = op()
                    try:
                        host_recognize(h, _pilot_inputs())
                        if explicit:
                            h.set_regrowth_envelope("root", F(1), "identity")
                        step = h.run_round(1, _pilot_inputs()).nodes["root"].flow.step
                        obs = step.closing_stock - 1
                        self.assertEqual(obs, F(25))
                        pdig = compute_sg08_payload_digest("sg08_observe_stock", {
                            "physical_id": "phys:root", "round_num": 1, "observed_close": str(obs), "evidence_digest": "obs",
                        })
                        h.record_sg08_attestation("sensor", "sg08_observe_stock", "phys:root", "obs", pdig, 1)
                        growth, breach = h.record_stock_observation("root", 1, obs, "sensor", "obs")
                        self.assertEqual(growth, F(59, 19))
                        self.assertIsNotNone(breach)
                        if reboot:
                            h.close()
                            h = op()
                        flow = h.run_round(2, _pilot_inputs()).nodes["root"].flow
                        self.assertEqual((flow.plan.exception, flow.preservation_paid), (F(0), F(0)))
                        self.assertEqual(h.verify_host(), [])
                    finally:
                        h.close()

        for phase in ("before_publish", "mid_write", "after_publish"):
            for reboot in (True, False):
                with self.subTest(b="B2", phase=phase, reboot=reboot), tempfile.TemporaryDirectory() as td:
                    op = lambda: StageGHost.open(mk25, Path(td)/"db", Path(td)/"cp", ("J1", "J2", "J3"))
                    h = op()
                    try:
                        host_recognize(h, _pilot_inputs())
                        h.run_round(1, _pilot_inputs())
                        with self.assertRaises(InterruptedError):
                            h.set_regrowth_envelope("root", F(0), "tighten", crash_hook=lambda pt: (_ for _ in ()).throw(InterruptedError(pt)) if pt == phase else None)
                        if reboot:
                            h.close()
                            h = op()
                        flow = h.run_round(2, _pilot_inputs()).nodes["root"].flow
                        h.close()
                        h = op()
                        self.assertEqual(h.verify_host(), [])
                        actual = (flow.plan.exception, "phys:root" in h.ecology_status()["envelopes"])
                        expected = (F(0), True) if phase == "after_publish" else (F(4), False)
                        self.assertEqual(actual, expected)
                    finally:
                        h.close()

    def test_04_b3_to_b6_handoff_schema_and_revalidation(self) -> None:
        roster = tuple(f"J{i}" for i in range(24))
        inp = {"root": _pilot_inputs()["root"]}
        plan_base = TopologyHandoffPlan("c1", "root", "c2", {})

        def setup(td: str):
            db, cp = Path(td)/"host.db", Path(td)/"cp.json"
            op = lambda: StageGHost.open(_handoff_tree, db, cp, roster)
            h = op()
            host_recognize(h, inp)
            h.run_round(1, inp)
            return db, cp, op, h

        with tempfile.TemporaryDirectory() as td:
            _db, _cp, _op, h = setup(td)
            try:
                a = h.preview_topology_handoff(plan_base, inp)
                h.set_regrowth_envelope("root", F(99, 100), "tighten")
                b = h.preview_topology_handoff(plan_base, inp)
                self.assertEqual(a["projected_settlement"], b["projected_settlement"])
                self.assertNotEqual(a["preview_digest"], b["preview_digest"])
                with self.assertRaisesRegex(TopologyHandoffError, "stale"):
                    h.apply_topology_handoff(plan_base, [], "stale", dry_run_inputs=inp, expected_preview_digest=a["preview_digest"])
            finally:
                h.close()

        with tempfile.TemporaryDirectory() as td:
            _db, _cp, op, h = setup(td)
            try:
                p0 = h.preview_topology_handoff(plan_base, inp)
                plan = replace(plan_base, projected_settlement=p0["projected_settlement"])
                p1 = h.preview_topology_handoff(plan, inp)
                apps = _build_approvals(h, plan)
                with self.assertRaises(InterruptedError):
                    h.apply_topology_handoff(
                        plan, apps, "move", dry_run_inputs=inp, expected_preview_digest=p1["preview_digest"],
                        crash_hook=lambda pt: (_ for _ in ()).throw(InterruptedError(pt)) if pt == "after_publish" else None,
                    )
                self.assertEqual(h.store.current_epoch(), 2)
                h.apply_topology_handoff(plan, apps, "move", dry_run_inputs=inp)
                live = (h.tree.topology.paths["c1"], h.verify_host())
                h.close()
                h = op()
                cold = (h.tree.topology.paths["c1"], h.verify_host())
                self.assertEqual(cold, ("/root/c2/c1", []))
                self.assertEqual(live, cold)
            finally:
                h.close()

        with tempfile.TemporaryDirectory() as td:
            db, _cp, op, h = setup(td)
            h.close()
            conn = sqlite3.connect(db)
            with conn:
                self.assertEqual(conn.execute("UPDATE meta SET value='sg08_v999' WHERE key='sg08_schema_version'").rowcount, 1)
            conn.close()
            with self.assertRaises((RecoveryError, StorageError, SG08Error)):
                op()
            conn = sqlite3.connect(db)
            self.assertEqual(conn.execute("SELECT value FROM meta WHERE key='sg08_schema_version'").fetchone()[0], "sg08_v999")
            conn.close()

        for source, expect_ok in (("donor", True), ("different", False)):
            with self.subTest(b="B6", source=source), tempfile.TemporaryDirectory() as td:
                _db, _cp, op, h = setup(td)
                try:
                    old_s = compute_scope_for_commons(h.tree, "c2")[2]
                    pdig_a = compute_sg08_payload_digest("sg08_authorize_replenishment", {
                        "physical_id": "phys:c2", "replenishment_id": "r", "amount": "3",
                        "target_round": 2, "evidence_digest": "e", "scope_digest": old_s, "target_pool": "live_stock",
                    })
                    h.record_sg08_attestation("donor", "sg08_authorize_replenishment", "phys:c2", "e", pdig_a, 1)
                    h.authorize_live_replenishment("r", "c2", F(3), 2, "donor", "e", _votes(10))
                    p0 = h.preview_topology_handoff(plan_base, inp)
                    plan = replace(plan_base, projected_settlement=p0["projected_settlement"])
                    p1 = h.preview_topology_handoff(plan, inp)
                    h.apply_topology_handoff(plan, _build_approvals(h, plan), "mv", dry_run_inputs=inp, expected_preview_digest=p1["preview_digest"])
                    new_s = compute_scope_for_commons(h.tree, "c2")[2]
                    pdig_r = compute_sg08_payload_digest("sg08_revalidate_replenishment", {
                        "physical_id": "phys:c2", "replenishment_id": "r", "amount": "3",
                        "target_round": 2, "evidence_digest": "e", "old_scope_digest": old_s, "new_scope_digest": new_s,
                    })
                    h.record_sg08_attestation(source, "sg08_revalidate_replenishment", "phys:c2", "e", pdig_r, 1)
                    if not expect_ok:
                        with self.assertRaises((SG08Error, ValueError)):
                            h.revalidate_live_replenishment("r", _votes(17), source, "e")
                        self.assertEqual(h.ecology_status()["replenishments"]["r"].status, "invalidated_scope_change")
                    else:
                        with self.assertRaises(SG08Error):
                            h.revalidate_live_replenishment("r", _votes(14, 1), source, "e")
                        h.close()
                        h = op()
                        old_r = h.ecology_status()["replenishments"]["r"]
                        self.assertEqual(old_r.status, "invalidated_scope_change")
                        self.assertEqual([b.approved for b in old_r.ballot_history], [True, False])
                        h.revalidate_live_replenishment("r", _votes(17), source, "e")
                        h.close()
                        h = op()
                        h.run_round(2, inp)
                        final = h.ecology_status()["replenishments"]["r"]
                        self.assertEqual(final.ballot_history[:2], old_r.ballot_history)
                        self.assertEqual(final.original_no_voters, ("J12",))
                        self.assertEqual(final.ballot_history[-1].no_voters, ("J19",))
                        self.assertEqual(F(final.credited_amount), F(3))
                        self.assertEqual(h.verify_host(), [])
                finally:
                    h.close()

    def test_05_b7_stale_writer_damaged_tables_and_lock_race(self) -> None:
        mk25 = lambda: _pilot_tree(F(25), F(0))
        with tempfile.TemporaryDirectory() as td:
            db, cp = Path(td)/"db", Path(td)/"cp"
            op = lambda: StageGHost.open(mk25, db, cp, ("J1", "J2", "J3"))
            h1 = op()
            host_recognize(h1, _pilot_inputs())
            h1.run_round(1, _pilot_inputs())
            h2 = op()
            h1.set_regrowth_envelope("root", F(0), "tighten")
            h1.close()
            with self.assertRaises(REFUSAL):
                h2.run_round(2, _pilot_inputs())
            # Repeated attempt on same stale handle must still refuse (never silently adopt h1's head!)
            with self.assertRaises(REFUSAL):
                h2.set_regrowth_envelope("root", F(1), "identity")
            h2.close()
            fresh = op()
            self.assertEqual(fresh.store.last_committed_round(), 1)
            flow = fresh.run_round(2, _pilot_inputs()).nodes["root"].flow
            self.assertEqual((flow.plan.exception, flow.preservation_paid), (F(0), F(0)))
            self.assertEqual(fresh.ecology_status()["envelopes"]["phys:root"].alpha_frac, F(0))
            self.assertEqual(fresh.verify_host(), [])
            fresh.close()

        with tempfile.TemporaryDirectory() as td:
            db, cp = Path(td)/"db", Path(td)/"cp"
            h = StageGHost.open(mk25, db, cp, ("J1", "J2", "J3"))
            host_recognize(h, _pilot_inputs())
            h.run_round(1, _pilot_inputs())
            h.set_regrowth_envelope("root", F(0), "tighten")
            old_head = h.store.last_audit_entry().entry_hash
            conn = sqlite3.connect(db)
            with conn:
                self.assertEqual(conn.execute("DELETE FROM sg08_envelopes").rowcount, 1)
            conn.close()
            with self.assertRaises(REFUSAL):
                h.set_regrowth_envelope("root", F(1), "missing-attestation")
            with self.assertRaises(REFUSAL):
                h.run_round(2, _pilot_inputs())
            h.close()
            conn = sqlite3.connect(db)
            self.assertEqual(conn.execute("SELECT MAX(round_num) FROM round_commits").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT entry_hash FROM host_audit ORDER BY seq DESC LIMIT 1").fetchone()[0], old_head)
            conn.close()

    def test_06_b8_twelve_governance_continuity_cases(self) -> None:
        mk25 = lambda: _pilot_tree(F(25), F(0))
        cases = [
            ("recognition", "same", "round"),
            ("evidence", "same", "round"),
            ("recognition", "fresh", "round"),
            ("evidence", "fresh", "round"),
            ("recognition", "stale", "round"),
            ("evidence", "stale", "round"),
            ("recognition", "race", "round"),
            ("evidence", "race", "round"),
            ("recognition", "stale", "side"),
            ("recognition", "reverse_fresh", "governance"),
            ("recognition", "reverse", "governance"),
            ("evidence", "stale", "side"),
        ]
        for kind, order, operation in cases:
            with self.subTest(kind=kind, order=order, op=operation), tempfile.TemporaryDirectory() as td:
                db, cp = Path(td)/"db", Path(td)/"cp"
                roster = tuple(f"J{i}" for i in range(12))
                op = lambda: StageGHost.open(mk25, db, cp, roster)
                inp = _pilot_inputs()
                a = op()
                b = None
                try:
                    if kind == "evidence":
                        host_recognize(a, inp)
                    a.run_round(1, {"root": inp["root"]})
                    persisted = {}

                    def publish():
                        if kind == "recognition":
                            for i in ("1", "2"):
                                a.review_recognition(
                                    "root", ("c" + i, "a" + i), NeedClass.PRESERVATION,
                                    f"c{i}/a{i}:preservation", F(2), evidence(F(2)),
                                    REVIEWERS, REVIEW_VOTES, 2, None, None, F(0), valid_through=100,
                                )
                            persisted.update(a._sg07_records)
                        else:
                            attest_register_loss(a, "L1", F(1), "units", "event", ["evidence"], 1, "root", "source")
                            persisted.update(a._sg07_attestations)

                    if order == "same":
                        publish()
                        b = a
                    elif order in ("fresh", "reverse_fresh"):
                        publish()
                        if order == "reverse_fresh":
                            a.set_regrowth_envelope("root", F(99, 100), "tightening")
                        a.close()
                        a = None
                        b = op()
                    else:
                        b = op()
                        if order in ("stale", "reverse"):
                            publish()
                            if order == "reverse":
                                a.set_regrowth_envelope("root", F(99, 100), "tightening")
                            a.close()
                            a = None

                    def interleave(pt: str) -> None:
                        if pt == "before_publish" and order == "race" and not persisted:
                            publish()

                    try:
                        if operation == "governance":
                            attest_register_loss(b, "L1", F(1), "units", "event", ["evidence"], 1, "root", "source")
                        elif operation == "side":
                            b.set_regrowth_envelope("root", F(1), "identity")
                        else:
                            b.run_round(2, inp, transaction_id="r2", crash_hook=interleave)
                    except REFUSAL:
                        if order in ("fresh", "reverse_fresh", "same"):
                            raise
                        self.assertEqual(b.store.last_committed_round(), 1)
                finally:
                    if b is not None and b is not a:
                        b.close()
                    if a is not None:
                        a.close()

                c = op()
                try:
                    self.assertEqual(c.verify_host(), [])
                    rep = c.run_round(2, inp, transaction_id="r2")
                finally:
                    c.close()
                cold = op()
                try:
                    if order in ("reverse", "reverse_fresh"):
                        self.assertEqual(cold.ecology_status()["envelopes"]["phys:root"].alpha_frac, F(99, 100))
                    cur = cold._sg07_records if kind == "recognition" else cold._sg07_attestations
                    paid = rep.nodes["root"].flow.preservation_paid
                    retained = sum(cur.get(k) == v for k, v in persisted.items())
                    self.assertEqual((paid, retained, cold.verify_host()), (F(4), len(persisted), []))
                finally:
                    cold.close()

    def test_07_anchor_consistency_postcommit_and_open_windows(self) -> None:
        mk25 = lambda: _pilot_tree(F(25), F(0))
        roster = tuple(f"J{i}" for i in range(12))

        for when in ("control", "postcommit", "open"):
            for kind in ("recognition", "attestation"):
                with self.subTest(when=when, kind=kind), tempfile.TemporaryDirectory() as td:
                    op = lambda: StageGHost.open(mk25, Path(td)/"db", Path(td)/"cp", roster)
                    a = op()
                    a.run_round(1, {"root": _pilot_inputs()["root"]})
                    if when == "open":
                        a.close()
                        a = None
                    published = {}

                    def publish():
                        b = op()
                        try:
                            if kind == "recognition":
                                for i in ("1", "2"):
                                    b.review_recognition(
                                        "root", ("c" + i, "a" + i), NeedClass.PRESERVATION,
                                        f"c{i}/a{i}:preservation", F(2), evidence(F(2)),
                                        REVIEWERS, REVIEW_VOTES, 2, None, None, F(0), valid_through=100,
                                    )
                                published.update(b._sg07_records)
                            else:
                                attest_register_loss(b, "L1", F(1), "units", "event", ["evidence"], 1, "root", "source")
                                published.update(b._sg07_attestations)
                            self.assertEqual(b.verify_host(), [])
                        finally:
                            b.close()

                    def pause(frame, event, arg):
                        if event != "call":
                            return
                        target = StageGHost._bind_initial_sg08_state if when == "open" else StageGHost._on_tx_after_commit
                        if frame.f_code is target.__code__:
                            sys.settrace(None)
                            if when == "postcommit":
                                self.assertFalse(a.store._conn.in_transaction)
                                self.assertEqual(a.store.last_audit_entry().kind, "sg08_envelope_updated")
                            with ThreadPoolExecutor(max_workers=1) as pool:
                                pool.submit(publish).result()

                    try:
                        if when == "control":
                            a.set_regrowth_envelope("root", F(99, 100), "tighten")
                            publish()
                            a.close()
                            a = op()
                        else:
                            sys.settrace(pause)
                            try:
                                if when == "open":
                                    a = op()
                                else:
                                    a.set_regrowth_envelope("root", F(99, 100), "tighten")
                            finally:
                                sys.settrace(None)
                        self.assertTrue(published)
                        a.run_round(2, _pilot_inputs(), transaction_id="r2")
                    except REFUSAL:
                        self.assertTrue(published)
                        tmp_h = op()
                        try:
                            self.assertEqual(tmp_h.store.last_committed_round(), 1)
                        finally:
                            tmp_h.close()
                    finally:
                        if a is not None:
                            a.close()

                    c = op()
                    try:
                        out = c.run_round(2, _pilot_inputs(), transaction_id="r2")
                        paid = out.nodes["root"].flow.preservation_paid
                    finally:
                        c.close()
                    cold = op()
                    try:
                        recs = cold._sg07_records if kind == "recognition" else cold._sg07_attestations
                        kept = sum(recs.get(k) == v for k, v in published.items())
                        if when != "open":
                            self.assertEqual(cold.ecology_status()["envelopes"]["phys:root"].alpha_frac, F(99, 100))
                        self.assertEqual((paid, kept, cold.verify_host()), (F(4 if kind == "recognition" else 0), len(published), []))
                    finally:
                        cold.close()

    def test_08_legacy_pre_sg08_migration_interrupted_and_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db, cp = Path(td)/"db", Path(td)/"cp"
            op = lambda **kw: StageGHost.open(_handoff_tree, db, cp, tuple(f"J{i}" for i in range(8)), **kw)
            inp = {"c1": NodeRoundInput((EntityRoundInput("a1", "a1", F(2), F(0)),))}
            h = op()
            host_recognize(h, inp)
            r1 = h.run_round(1, inp, transaction_id="r1")
            head1 = h.tree.checkpoint().head_hash
            h.close()

            conn = sqlite3.connect(db)
            with conn:
                conn.execute("DELETE FROM meta WHERE key IN ('sg08_schema_version', 'sg08_physical_ids_json')")
                for tbl in ("sg08_envelopes", "sg08_replenishments", "sg08_accounting", "sg08_breaches", "sg08_attestations"):
                    conn.execute(f"DROP TABLE {tbl}")
                from stage_g.codec import GENESIS, loads, make_audit_entry
                rows = conn.execute("SELECT seq, kind, round_num, entry_json FROM host_audit ORDER BY seq ASC").fetchall()
                conn.execute("DELETE FROM host_audit")
                prev_e = None
                prev_h = GENESIS
                for _seq, kind, rnum, ejson in rows:
                    if kind == "sg08_schema_initialized":
                        continue
                    e = loads(ejson)
                    clean_p = {k: v for k, v in e.payload.items() if not k.startswith("sg08_")}
                    ne = make_audit_entry(prev_e, kind, rnum, clean_p)
                    prev_e = ne
                    prev_h = ne.entry_hash
                    conn.execute(
                        "INSERT INTO host_audit (seq, prev_hash, kind, round_num, entry_hash, entry_json) VALUES (?, ?, ?, ?, ?, ?)",
                        (ne.seq, ne.prev_hash, ne.kind, ne.round_num, ne.entry_hash, dumps(ne)),
                    )
                cp_d = loads(cp.read_text(encoding="utf-8"))
                cp_d["audit_seq"] = prev_e.seq if prev_e is not None else 0
                cp_d["audit_head_hash"] = prev_h
                cp.write_text(dumps(cp_d), encoding="utf-8")
            conn.close()

            with self.assertRaises(InterruptedError):
                op(migration_crash_hook=lambda pt: (_ for _ in ()).throw(InterruptedError(pt)) if pt == "before_publish" else None)
            conn = sqlite3.connect(db)
            self.assertIsNone(conn.execute("SELECT value FROM meta WHERE key='sg08_schema_version'").fetchone())
            conn.close()

            h1 = op()
            self.assertEqual(h1.verify_host(), [])
            self.assertEqual(h1.tree.checkpoint().head_hash, head1)
            self.assertEqual(len([e for e in h1.store.load_audit_chain() if e.kind == "sg08_schema_initialized"]), 1)
            h1.close()

            h2 = op()
            self.assertEqual(h2.verify_host(), [])
            self.assertEqual(len([e for e in h2.store.load_audit_chain() if e.kind == "sg08_schema_initialized"]), 1)
            self.assertEqual(h2.run_round(1, inp, transaction_id="r1").nodes["c1"].awards["a1"].preservation, r1.nodes["c1"].awards["a1"].preservation)
            self.assertEqual(h2.run_round(2, inp, transaction_id="r2").nodes["c1"].awards["a1"].preservation, F(2))
            self.assertEqual(h2.verify_host(), [])
            h2.close()


    def test_09_b9_failed_initial_ballots_retry_rule_and_crash_boundaries(self) -> None:
        roster = tuple(f"J{i}" for i in range(24))

        def setup(td: str):
            db, cp = Path(td) / "state.db", Path(td) / "cp"
            op = lambda: StageGHost.open(_handoff_tree, db, cp, roster)
            h = op()
            h.run_round(1, {}, transaction_id="r1")

            def attest(host: StageGHost, donor: str, amount: F) -> None:
                purpose = "sg08_authorize_replenishment"
                payload = dict(
                    replenishment_id="aid", physical_id="phys:root", target_pool="live_stock",
                    amount=str(amount), target_round=2, evidence_digest="ev",
                    scope_digest=compute_scope_for_commons(host.tree, "root")[2],
                )
                host.record_sg08_attestation(
                    donor, purpose, "phys:root", "ev", compute_sg08_payload_digest(purpose, payload), 1
                )

            attest(h, "donor", F(3))
            return db, cp, op, h, attest

        # (a) Failed vote cannot pay and survives restart durably; tie + approval preserves full 3-entry history
        with tempfile.TemporaryDirectory() as td:
            _db, _cp, op, h, _att = setup(td)
            try:
                before = h.store.last_audit_entry().seq
                with self.assertRaisesRegex(SG08Error, "below_quorum"):
                    h.authorize_live_replenishment("aid", "root", F(3), 2, "donor", "ev", _votes(1, 1))
                h.close()
                h = op()
                self.assertEqual(h.store.last_audit_entry().seq, before + 1)
                r0 = h.ecology_status()["replenishments"]["aid"]
                self.assertEqual(r0.status, "authorization_failed")
                self.assertEqual(r0.authorized_voters, ())
                self.assertFalse(r0.ballot_history[0].approved)
                self.assertEqual(r0.ballot_history[0].no_voters, ("J2", "J3"))

                # Second failed attempt (2-2 tie)
                with self.assertRaises(SG08Error):
                    h.authorize_live_replenishment(
                        "aid", "root", F(3), 2, "donor", "ev",
                        tuple(PanelVote(f"J{8+i}", i < 2) for i in range(4)),
                    )
                h.close()
                h = op()
                # Third attempt approves same proposal -> preserves seq 1, 2, 3 and credits 3 exactly once
                h.authorize_live_replenishment("aid", "root", F(3), 2, "donor", "ev", _votes(5, 2))
                h.run_round(2, {}, transaction_id="r2")
                h.close()
                h = op()
                rf = h.ecology_status()["replenishments"]["aid"]
                self.assertEqual(rf.credited_amount, "3")
                self.assertEqual(rf.original_yes_voters, ("J5", "J6"))
                self.assertEqual(rf.original_no_voters, ("J7",))
                self.assertEqual(
                    [(b.seq, b.approved, b.no_voters) for b in rf.ballot_history],
                    [(1, False, ("J2", "J3")), (2, False, ("J10", "J11")), (3, True, ("J7",))],
                )
                self.assertEqual(h.verify_host(), [])
            finally:
                h.close()

        # (b) Failed vote alone cannot pay in round 2
        with tempfile.TemporaryDirectory() as td:
            _db, _cp, op, h, _att = setup(td)
            try:
                with self.assertRaises(SG08Error):
                    h.authorize_live_replenishment("aid", "root", F(3), 2, "donor", "ev", _votes(1, 1))
                h.close()
                h = op()
                h.run_round(2, {}, transaction_id="r2")
                self.assertEqual(h.ecology_status()["accounting"]["r2:root"].credited_live_aid, "0")
                self.assertEqual(h.verify_host(), [])
            finally:
                h.close()

        # (c) Same-ID retry restriction: changed proposal requires a new replenishment_id
        with tempfile.TemporaryDirectory() as td:
            _db, _cp, _op, h, att = setup(td)
            try:
                with self.assertRaises(SG08Error):
                    h.authorize_live_replenishment("aid", "root", F(3), 2, "donor", "ev", _votes(1, 1))
                att(h, "other", F(4))
                with self.assertRaisesRegex(SG08Error, "new ID"):
                    h.authorize_live_replenishment("aid", "root", F(4), 2, "other", "ev", _votes(5, 2))
            finally:
                h.close()

        # (d) Failure persistence crash boundaries (before_publish, mid_write, after_publish)
        for phase in ("before_publish", "mid_write", "after_publish"):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as td:
                _db, _cp, op, h, _att = setup(td)
                try:
                    def crash(pt: str) -> None:
                        if pt == phase:
                            raise InterruptedError(pt)
                    with self.assertRaises(InterruptedError):
                        h.authorize_live_replenishment(
                            "aid", "root", F(3), 2, "donor", "ev", _votes(1, 1), crash_hook=crash
                        )
                    h.close()
                    h = op()
                    rec = h.ecology_status()["replenishments"].get("aid")
                    self.assertEqual(rec is not None, phase == "after_publish")
                    self.assertEqual(h.verify_host(), [])
                finally:
                    h.close()

    def test_10_b10_missing_physical_ids_and_postcommit_handoff_sg07_sync(self) -> None:
        from stage_g.recovery import recover_host
        roster = tuple(f"J{i}" for i in range(24))

        # (a) Missing sg08_physical_ids_json fails closed on reopen, direct recover_host, and lock-held write
        for mode in ("reopen", "direct_recovery", "before_lock"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as td:
                db, cp = Path(td) / "state.db", Path(td) / "cp"
                op = lambda: StageGHost.open(_handoff_tree, db, cp, roster)
                h = op()
                try:
                    h.run_round(1, {}, transaction_id="r1")
                    if mode == "reopen":
                        h.close()
                        h = None
                        with sqlite3.connect(db) as conn:
                            self.assertEqual(conn.execute("DELETE FROM meta WHERE key='sg08_physical_ids_json'").rowcount, 1)
                        with self.assertRaises(REFUSAL):
                            op()
                    elif mode == "direct_recovery":
                        with sqlite3.connect(db) as conn:
                            conn.execute("DELETE FROM meta WHERE key='sg08_physical_ids_json'")
                        with self.assertRaises(REFUSAL):
                            recover_host(_handoff_tree, h.store)
                    else:
                        purpose = "sg08_authorize_replenishment"
                        payload = dict(
                            replenishment_id="aid", physical_id="phys:root", target_pool="live_stock",
                            amount="3", target_round=2, evidence_digest="ev",
                            scope_digest=compute_scope_for_commons(h.tree, "root")[2],
                        )
                        h.record_sg08_attestation(
                            "donor", purpose, "phys:root", "ev", compute_sg08_payload_digest(purpose, payload), 1
                        )
                        before = h.store.last_audit_entry().seq
                        def remove(pt: str) -> None:
                            if pt == "before_publish":
                                with sqlite3.connect(db) as conn:
                                    conn.execute("DELETE FROM meta WHERE key='sg08_physical_ids_json'")
                        with self.assertRaises(REFUSAL):
                            h.authorize_live_replenishment("aid", "root", F(3), 2, "donor", "ev", _votes(5, 2), crash_hook=remove)
                        self.assertEqual(h.store.last_audit_entry().seq, before)
                finally:
                    if h is not None:
                        h.close()

        # (b) Immediate SG07 governance action after after_publish handoff interruption succeeds cleanly!
        with tempfile.TemporaryDirectory() as td:
            op = lambda: StageGHost.open(_handoff_tree, Path(td)/"db", Path(td)/"cp", roster)
            inp = {"root": _pilot_inputs()["root"]}
            h = op()
            try:
                h.run_round(1, inp, transaction_id="r1")
                p = TopologyHandoffPlan("c1", "root", "c2", {})
                p = replace(p, projected_settlement=h.preview_topology_handoff(p, inp)["projected_settlement"])
                with self.assertRaises(InterruptedError):
                    h.apply_topology_handoff(
                        p, _build_approvals(h, p), "mv", dry_run_inputs=inp,
                        crash_hook=lambda pt: (_ for _ in ()).throw(InterruptedError(pt)) if pt == "after_publish" else None,
                    )
                self.assertEqual(h.store.current_epoch(), 2)
                # Direct SG07 attestation & loss registration immediately on same handle (without calling verify_host first)
                attest_register_loss(h, "L", F(1), "unit", "event", ["e"], 1, "root", "lab")
                self.assertEqual(h.tree.topology.paths["c1"], "/root/c2/c1")
                self.assertEqual(h.verify_host(), [])
            finally:
                h.close()

    def test_11_p2_local_margin_and_rise_target_telemetry(self) -> None:
        from stage_g.ecology import compute_rule_a_telemetry

        pol = CommonsPolicy(F(60), F(15, 2), F(1), F(1, 4), True, SupplyRule.STAGE_F)
        env_2_5 = RegrowthEnvelope("phys:root", "root", 1, alpha="2/5", configured=True)

        # 1. Exact Rule A interior binding equality: stock=25, alpha=2/5, demand=4 -> rise=1, h=35/43, local_margin=0
        self.assertEqual(
            compute_rule_a_telemetry(EcosystemState(F(25), F(0), F(120), F(20), F(16)), pol, F(4), env_2_5),
            (True, F(1), F(0)),
        )
        # 2. Local Rule A collapse shortfall near floor: stock=21, alpha=2/5, demand=15/2 -> rise=15/8, h=0, margin=-3/10
        self.assertEqual(
            compute_rule_a_telemetry(EcosystemState(F(21), F(0), F(120), F(20), F(16)), pol, F(15, 2), env_2_5),
            (True, F(15, 8), F(-3, 10)),
        )
        # 3. Rule A capped at top=s-floor with positive slack: stock=22, alpha=1, demand=4 -> rise=1, h=2, margin=3/4
        self.assertEqual(
            compute_rule_a_telemetry(EcosystemState(F(22), F(0), F(120), F(20), F(16)), pol, F(4), None),
            (True, F(1), F(3, 4)),
        )
        # 4. Inapplicable outside Rule A (full exception at stock=60, ordinary at stock=100, reserve cover, quarantine)
        self.assertEqual(
            compute_rule_a_telemetry(EcosystemState(F(60), F(0), F(120), F(20), F(16)), pol, F(2), env_2_5),
            (False, None, None),
        )
        self.assertEqual(
            compute_rule_a_telemetry(EcosystemState(F(100), F(16), F(120), F(20), F(16)), pol, F(4), None),
            (False, None, None),
        )
        self.assertEqual(
            compute_rule_a_telemetry(EcosystemState(F(25), F(0), F(120), F(20), F(16)), pol, F(4), env_2_5, has_unresolved_breach=True),
            (False, None, None),
        )

        # End-to-end persisted SG08RoundAccounting verification across cold boot (equality, shortfall, inapplicable)
        cases = [
            (F(25), F(2, 5), F(4), "partial_exception", True, "1", "0"),
            (F(21), F(2, 5), F(15, 2), "short", True, "15/8", "-3/10"),
            (F(60), F(2, 5), F(2), "full_exception", False, None, None),
        ]
        for stock, alpha, dem, exp_src, exp_app, exp_rise, exp_margin in cases:
            with self.subTest(stock=stock, dem=dem), tempfile.TemporaryDirectory() as td:
                mk = lambda s=stock: _pilot_tree(s, F(0))
                op = lambda: StageGHost.open(mk, Path(td)/"db", Path(td)/"cp", ("J1", "J2", "J3"))
                inp = {"c1": NodeRoundInput((EntityRoundInput("a1", "a1", dem, F(0)),))}
                h = op()
                try:
                    host_recognize(h, inp)
                    h.set_regrowth_envelope("root", alpha, "ev")
                    h.run_round(1, inp, transaction_id="r1")
                    h.close()
                    h = op()
                    acc = h.ecology_status()["accounting"]["r1:root"]
                    self.assertEqual(
                        (acc.supply_source, acc.rule_a_applicable, acc.rule_a_rise_target, acc.rule_a_local_margin),
                        (exp_src, exp_app, exp_rise, exp_margin),
                    )
                    self.assertEqual(h.verify_host(), [])
                finally:
                    h.close()

    def test_12_b11_reserve_last_ordering_shock_and_differential_grid(self) -> None:
        from itertools import product
        from stage_f.supply import piecewise_logistic_growth
        from stage_g.ecology import compute_rule_a_telemetry

        # 1. Two-round shock regression: stock=60, reserve=2, demand=2, round-1 shock=-70
        def run_shock(rule: SupplyRule, alpha: F | None) -> tuple[F, F, F, F]:
            def mk() -> HolonTree:
                eco = EcosystemState(F(60), F(2), F(120), F(20), F(16))
                pol = CommonsPolicy(F(60), F(15, 2), F(1), F(1, 4), True, rule)
                return HolonTree(Holon("root", (Holon("c1"), Holon("c2")), Commons(eco, pol)))

            with tempfile.TemporaryDirectory() as td:
                op = lambda: StageGHost.open(mk, Path(td) / "db", Path(td) / "cp", ("J1", "J2", "J3"))
                inp = {"c1": NodeRoundInput((EntityRoundInput("a1", "a1", F(2), F(0)),))}
                h = op()
                try:
                    host_recognize(h, inp)
                    if alpha is not None:
                        h.set_regrowth_envelope("root", alpha, "ev")
                    inp_s = {**inp, "root": NodeRoundInput((), shock=F(-70))}
                    r1 = h.run_round(1, inp_s, transaction_id="r1")
                    st1 = r1.nodes["root"].flow.step
                    h.close()
                    h = op()
                    self.assertEqual(h.verify_host(), [])
                    self.assertEqual(h.run_round(1, inp_s, transaction_id="r1"), r1)
                    r2 = h.run_round(2, inp, transaction_id="r2")
                    paid2 = r2.nodes["c1"].awards["a1"].preservation
                    h.close()
                    h = op()
                    self.assertEqual(h.verify_host(), [])
                    self.assertEqual(h.run_round(2, inp, transaction_id="r2"), r2)
                    return st1.extraction, st1.reserve_draw, st1.closing_reserve, paid2
                finally:
                    h.close()

        # RESERVE_LAST: implicit identity, explicit alpha=1, and safe alpha=2/5 preserve reserve & pay 2 in round 2;
        # insufficient growth alpha=0 falls back to reserve draw and pays 0 in round 2.
        for alpha in (None, F(1), F(2, 5)):
            self.assertEqual(run_shock(SupplyRule.RESERVE_LAST, alpha), (F(2), F(0), F(2), F(2)))
        self.assertEqual(run_shock(SupplyRule.RESERVE_LAST, F(0)), (F(0), F(2), F(0), F(0)))
        # STAGE_F control draws reserve first across all envelopes
        for alpha in (None, F(1), F(2, 5), F(0)):
            self.assertEqual(run_shock(SupplyRule.STAGE_F, alpha), (F(0), F(2), F(0), F(0)))

        # 2. Quarantined RESERVE_LAST shock regression (with and without cold boot before shock):
        # Round 1 opens at (60, 2) with 0 demand and shock=-15/2 -> closes at exact (60, 2).
        # Verified adverse observation (59 < 60) quarantines phys:root; Round 2 shock MUST NOT extract live!
        for reboot in (False, True):
            with self.subTest(quarantine_reboot=reboot), tempfile.TemporaryDirectory() as td:
                def mk_q() -> HolonTree:
                    eco = EcosystemState(F(60), F(2), F(120), F(20), F(16))
                    pol = CommonsPolicy(F(60), F(15, 2), F(1), F(1, 4), True, SupplyRule.RESERVE_LAST)
                    return HolonTree(Holon("root", (Holon("c1"), Holon("c2")), Commons(eco, pol)))

                op = lambda: StageGHost.open(mk_q, Path(td) / "db", Path(td) / "cp", ("J1", "J2", "J3"))
                inp2 = {"c1": NodeRoundInput((EntityRoundInput("a1", "a1", F(2), F(0)),))}
                h = op()
                try:
                    host_recognize(h, inp2)
                    h.set_regrowth_envelope("root", F(1), "ev_id")
                    r1 = h.run_round(1, {"root": NodeRoundInput((), shock=F(-15, 2))}, transaction_id="r1")
                    self.assertEqual((r1.nodes["root"].flow.step.closing_stock, r1.nodes["root"].flow.step.closing_reserve), (F(60), F(2)))
                    pdig = compute_sg08_payload_digest("sg08_observe_stock", {
                        "physical_id": "phys:root", "round_num": 1, "observed_close": "59", "evidence_digest": "obs",
                    })
                    h.record_sg08_attestation("sensor", "sg08_observe_stock", "phys:root", "obs", pdig, 1)
                    _inf, breach = h.record_stock_observation("root", 1, F(59), "sensor", "obs")
                    self.assertIsNotNone(breach)
                    if reboot:
                        h.close()
                        h = op()
                    r2 = h.run_round(2, {**inp2, "root": NodeRoundInput((), shock=F(-70))}, transaction_id="r2")
                    st2 = r2.nodes["root"].flow.step
                    self.assertEqual((st2.extraction, st2.reserve_draw, st2.closing_reserve), (F(0), F(2), F(0)))
                    r3 = h.run_round(3, inp2, transaction_id="r3")
                    self.assertEqual(r3.nodes["c1"].awards["a1"].preservation, F(0))
                    self.assertEqual(h.verify_host(), [])
                finally:
                    h.close()

        # 3. Exhaustive 6-policy differential grid (4,704 identity cases + 23,520 P2 telemetry cases)
        for rule, s, r, d, partial in product(
            SupplyRule,
            (20, 21, 22, 25, 30, 45, 55, 60, 62, 65, 70, 90, 100, 120),
            (0, 1, 4, 16),
            (0, 1, 2, 4, F(15, 2), 8, 12),
            (False, True),
        ):
            eco = EcosystemState(F(s), F(r), F(120), F(20), F(16))
            pol = CommonsPolicy(F(60), F(15, 2), F(1), F(1, 4), partial, rule, F(3) if rule is SupplyRule.FIXED_CAP else None)
            frozen = plan_supply(eco, pol, F(d))
            for a, bar in ((None, False), (F(1), False), (F(2, 5), False), (F(0), False), (F(1), True)):
                env = RegrowthEnvelope("phys:root", "root", 1, alpha=str(a), configured=True) if a is not None else None
                plan = plan_supply_under_envelope(eco, pol, F(d), env, has_unresolved_breach=bar)
                tel = compute_rule_a_telemetry(eco, pol, F(d), env, has_unresolved_breach=bar)
                if not bar and a in (None, F(1)):
                    self.assertEqual(plan, frozen, (rule, s, r, d, partial, a))
                if bar:
                    self.assertEqual(plan.exception, F(0))
                expected = (False, None, None)
                if (
                    not bar
                    and partial
                    and rule in (SupplyRule.STAGE_F, SupplyRule.RESERVE_LAST)
                    and plan.source in (Source.PARTIAL_EXCEPTION, Source.SHORT)
                ):
                    rise = pol.rise_share * min(F(d) - plan.reserve_draw, pol.max_flow)
                    h_sel = (plan.ordinary + plan.exception) if plan.source is Source.PARTIAL_EXCEPTION else F(0)
                    g_val = piecewise_logistic_growth(F(s) - h_sel, F(120))
                    expected = (True, rise, (a if a is not None else F(1)) * g_val - h_sel - rise)
                self.assertEqual(tel, expected, (rule, s, r, d, partial, a, bar))

if __name__ == "__main__":
    unittest.main()
