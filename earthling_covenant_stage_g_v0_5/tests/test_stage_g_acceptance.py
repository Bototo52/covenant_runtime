"""Stage G gate v1 (v0.1): every blocking case (SG01-SG05), clean and with each planted fault.

A fault counts as caught only if the named check fails. Any other exception is a suite error.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from fractions import Fraction as F
from pathlib import Path
import sqlite3
import sys
import tempfile
from typing import Callable, Dict, Tuple
import unittest

from stage_b.verification import PanelVote
from stage_f.coupling import ContinuityException, HolonTree
from stage_f.experiments import run_arm
from stage_f.holon import CaseKind, Holon, NodeRoundInput, SHORTAGES
from stage_g.codec import (
    ReferralStatus,
    ReferralTrigger,
    dumps,
    loads,
    verify_audit_chain,
)
from stage_g.faults import StageGFaults
from stage_g.host import StageGHost
from stage_g.recovery import RecoveryError
from stage_g.referrals import InMemoryTransport, ReferralError
from stage_g.storage import CrashInjected, DurableSync
from tests.stage_g_test_helpers import host_recognize
from tests.stage_f_fixtures import commons, family, person, recognize, with_shock


class GateFailure(AssertionError):
    def __init__(self, check: str, detail: object = "") -> None:
        super().__init__(f"{check}: {detail}")
        self.check = check


def check(name: str, ok: bool, detail: object = "") -> None:
    if not ok:
        raise GateFailure(name, detail)


def faults_for(name: str = "") -> StageGFaults:
    return StageGFaults(**{name: True}) if name else StageGFaults()


@dataclass(frozen=True)
class GateCase:
    case_id: str
    title: str
    run: Callable[[StageGFaults], None]
    catches: Dict[str, str]


def _pv(a: str, b: str) -> Tuple[PanelVote, PanelVote]:
    return (PanelVote(a, True), PanelVote(b, True))


def _auth(*panels: Tuple[PanelVote, ...]) -> set:
    return {v.member_id for p in panels for v in p}


def _small_tree():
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


def _setup_13_branch_tree():
    names = [f"u{i:02d}" for i in range(13)]
    tree, x = family(
        commons(1000, k=1200, floor=200, target=600, flow=100),
        {j: (person(j + "x", 2, 0, 0), person(j + "y", 2, 0, 0)) for j in names},
        {j: commons(100, flow=1) for j in names},
    )
    return tree, x, names


# -- SG01: Durable atomic commit & external RootCheckpoint boundary -----------------------------------


def sg01a_crash_atomicity(faults: StageGFaults) -> None:
    """Crash at before_publish, mid_write, and after_publish leaves whole old or whole new state."""
    for point in ("before_publish", "mid_write", "after_publish"):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "host.sqlite3"
            cp = Path(tmp) / "checkpoint.json"
            host = StageGHost.open(
                lambda: _small_tree()[0], db, cp, authorized_roster={"V1", "V2"}, faults=faults
            )
            try:
                _, x = _small_tree()
                host_recognize(host, x)
                host.run_round(1, x, transaction_id="txn-1")
                cp1 = host.checkpoint
                d1 = host.tree.state.digest()

                def hook(stage: str) -> None:
                    if stage == point:
                        raise CrashInjected(stage)

                try:
                    host.run_round(2, x, transaction_id="txn-2", crash_hook=hook)
                except CrashInjected:
                    pass
                else:
                    raise GateFailure("crash_hook_fired", f"crash hook did not fire at {point}")
            finally:
                host.close()

            # Reopen cleanly (verify_records enabled) to inspect disk integrity after crash
            try:
                reopened = StageGHost.open(
                    lambda: _small_tree()[0], db, cp, authorized_roster={"V1", "V2"}
                )
            except RecoveryError as exc:
                msg = str(exc)
                if "ahead of DB" in msg or "premature checkpoint" in msg:
                    raise GateFailure("checkpoint_never_advances_before_commit", msg) from exc
                raise GateFailure("no_partial_child_writes_on_crash", msg) from exc

            try:
                if point in ("before_publish", "mid_write"):
                    check("rollback_preserves_previous_round", reopened.tree.state.round_num == 1)
                    check("rollback_preserves_checkpoint", reopened.checkpoint == cp1)
                    check("rollback_preserves_state_digest", reopened.tree.state.digest() == d1)
                else:
                    check("after_publish_reconciles_sidecar", reopened.recovered is not None and reopened.recovered.reconciled_sidecar)
                    check("after_publish_commits_round_2", reopened.tree.state.round_num == 2)
                    check("after_publish_sidecar_matches_root", reopened.store.read_checkpoint() == reopened.checkpoint)
                check("host_verifies_clean_after_crash", reopened.verify_host() == [])
            finally:
                reopened.close()


def sg01b_durable_sync(faults: StageGFaults) -> None:
    """Committed round and external checkpoint must survive simulated power loss."""
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "host.sqlite3"
        cp = Path(tmp) / "checkpoint.json"
        sync = DurableSync(db, cp)
        host = StageGHost.open(
            lambda: _small_tree()[0], db, cp, authorized_roster={"V1", "V2"}, faults=faults, sync=sync
        )
        try:
            _, x = _small_tree()
            host_recognize(host, x)
            host.run_round(1, x, transaction_id="txn-1")
            cp1 = host.checkpoint
            d1 = host.tree.state.digest()
            host.store.simulate_power_loss()
        finally:
            host.close()

        reopened = StageGHost.open(
            lambda: _small_tree()[0], db, cp, authorized_roster={"V1", "V2"}
        )
        try:
            check(
                "committed_round_survives_power_loss",
                reopened.tree.state.round_num == 1 and reopened.checkpoint == cp1 and reopened.tree.state.digest() == d1,
                (reopened.tree.state.round_num, reopened.checkpoint, cp1),
            )
        finally:
            reopened.close()


# -- SG02: Cold-boot crash recovery, anchor verification & idempotent replay --------------------------


def sg02a_idempotent_replay(faults: StageGFaults) -> None:
    """Cold-boot exact retry returns stored RoundReport; mutated retry is rejected."""
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "host.sqlite3"
        cp = Path(tmp) / "checkpoint.json"
        host = StageGHost.open(
            lambda: _small_tree()[0], db, cp, authorized_roster={"V1", "V2"}
        )
        try:
            _, x = _small_tree()
            host_recognize(host, x)
            r1 = host.run_round(1, x, transaction_id="txn-1")
            d1 = host.tree.state.digest()
        finally:
            host.close()

        reopened = StageGHost.open(
            lambda: _small_tree()[0], db, cp, authorized_roster={"V1", "V2"}, faults=faults
        )
        try:
            replayed = reopened.run_round(1, x, transaction_id="txn-1")
            check("exact_retry_returns_stored_report", replayed == r1)
            check("exact_retry_preserves_digest", reopened.tree.state.digest() == d1)

            x_mut = dict(x)
            x_mut["root"] = replace(x["root"], shock=F(-1))
            rejected = False
            try:
                reopened.run_round(1, x_mut, transaction_id="txn-1")
            except ValueError:
                rejected = True
            check("mutated_retry_rejected", rejected, "mutated retry unexpectedly returned a report")
        finally:
            reopened.close()


def sg02b_boot_chain_verification(faults: StageGFaults) -> None:
    """Cold-boot recovery must recompute leaf-to-root chains and reject DB tampering."""
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "host.sqlite3"
        cp = Path(tmp) / "checkpoint.json"
        host = StageGHost.open(
            lambda: _small_tree()[0], db, cp, authorized_roster={"V1", "V2"}
        )
        try:
            _, x = _small_tree()
            host_recognize(host, x)
            host.run_round(1, x, transaction_id="txn-1")
        finally:
            host.close()

        # Tamper directly with a child ledger record in the persisted snapshot
        conn = sqlite3.connect(str(db))
        snap = loads(conn.execute("SELECT value FROM meta WHERE key='last_snapshot_json'").fetchone()[0])
        recs = list(snap["state"].records["sub"])
        bad_payload = dict(recs[-1].payload)
        bad_payload["delivered_total"] = F(777)
        recs[-1] = replace(recs[-1], payload=bad_payload)
        new_records = dict(snap["state"].records)
        new_records["sub"] = tuple(recs)
        snap["state"] = replace(snap["state"], records=new_records)
        conn.execute("UPDATE meta SET value=? WHERE key='last_snapshot_json'", (dumps(snap),))
        conn.commit()
        conn.close()

        rejected = False
        reopened = None
        try:
            reopened = StageGHost.open(
                lambda: _small_tree()[0], db, cp, authorized_roster={"V1", "V2"}, faults=faults
            )
        except RecoveryError:
            rejected = True
        finally:
            if reopened is not None:
                reopened.close()
        check("boot_verifies_ledger_against_anchor", rejected, "tampered DB booted without RecoveryError")


# -- SG03: Immediate exhaustion & computational-overflow referral dispatch ----------------------------


def sg03a_immediate_exhaustion_dispatch(faults: StageGFaults) -> None:
    """Confirmed panel exhaustion dispatches a referral immediately in the opening round (before overdue)."""
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "host.sqlite3"
        cp = Path(tmp) / "checkpoint.json"
        transport = InMemoryTransport()
        # Local roster contains ONLY the panel that issued ord_sib -> immediately exhausted on round 2!
        sib_p = _pv("SBP1", "SBP2")
        host = StageGHost.open(
            lambda: _small_tree()[0],
            db,
            cp,
            authorized_roster=_auth(sib_p),
            external_recipients=("EXT_BODY_1",),
            transport=transport,
            faults=faults,
        )
        try:
            _, x = _small_tree()
            host_recognize(host, x)
            r1 = host.run_round(1, x, transaction_id="txn-1")

            s_cid = next(c for c in r1.nodes["sib"].open_cases if c.kind in SHORTAGES).case_id
            host.issue_panel_order(
                "ord_sib", s_cid, {("sib", "sx"): F(1, 2), ("sib", "sy"): F(3, 2)},
                "shift", sib_p, _auth(sib_p), 2, 4,
            )
            r2 = host.run_round(2, x, transaction_id="txn-2")
            cut_cid = next(c for c in r2.nodes["sib"].open_cases if c.kind is CaseKind.REALLOCATION_CUT).case_id

            # Round 2 is the opening round (due_after_round == 2, NOT yet overdue).
            # Referral must be created AND dispatched immediately in round 2!
            refs = [
                r for r in host.store.load_referrals()
                if r.case_id == cut_cid and r.trigger is ReferralTrigger.PANEL_EXHAUSTED
            ]
            check("exhaustion_referral_dispatched_immediately", len(refs) == 1 and len(transport.sent) >= 1, refs)
            check("exhaustion_referral_preserves_due_round", refs[0].due_after_round == 2, refs[0])
            check("exhaustion_referral_dispatched_status", refs[0].status is ReferralStatus.DISPATCHED, refs[0])
        finally:
            host.close()


def sg03b_overflow_referral_dispatch(faults: StageGFaults) -> None:
    """Computational overflow (>12 admissible orders) dispatches an independent referral even when local roster is ample."""
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "host.sqlite3"
        cp = Path(tmp) / "checkpoint.json"
        transport = InMemoryTransport()
        # Ample local roster so panel exhaustion is False; ONLY computational overflow triggers!
        local_roster = {f"J{i}{s}" for i in range(13) for s in ("a", "b")} | {"EXTRA1", "EXTRA2"}
        host = StageGHost.open(
            lambda: _setup_13_branch_tree()[0],
            db,
            cp,
            authorized_roster=local_roster,
            external_recipients=("EXT_OVF_1",),
            transport=transport,
            faults=faults,
        )
        try:
            _, x, names = _setup_13_branch_tree()
            r1 = host.run_round(1, x, transaction_id="txn-1")
            for i, name in enumerate(names):
                cid = next(c for c in r1.nodes[name].open_cases if c.kind in SHORTAGES).case_id
                p = _pv(f"J{i}a", f"J{i}b")
                alloc = {(name, name + "x"): F(1, 4), (name, name + "y"): F(3, 4)} if i == 0 else {
                    (name, name + "x"): F(1, 2), (name, name + "y"): F(1, 2)
                }
                host.issue_panel_order(f"o{i}", cid, alloc, "local", p, _auth(p), 2, 4)

            r2 = host.run_round(2, x, transaction_id="txn-2")
            u00_cut = next(c for c in r2.nodes["u00"].open_cases if c.kind is CaseKind.REALLOCATION_CUT).case_id
            rec = r2.nodes["u00"].record.payload["causal_review"][0]
            check("thirteen_orders_escalated_in_ledger", rec["escalated"] is True, rec)

            ovf_refs = [
                r for r in host.store.load_referrals()
                if r.case_id == u00_cut and r.trigger is ReferralTrigger.COMPUTATIONAL_OVERFLOW
            ]
            check("overflow_referral_dispatched", len(ovf_refs) == 1, ovf_refs)
            check("overflow_referral_sent_via_transport", any(s.referral_id == ovf_refs[0].referral_id for s in transport.sent))
        finally:
            host.close()


# -- SG04: Recipient independence & digest-bound acknowledgment logging -------------------------------


def sg04a_recipient_independence(faults: StageGFaults) -> None:
    """External recipient must be disjoint from BOTH ledger review_exclusions and current stakeholders."""
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "host.sqlite3"
        cp = Path(tmp) / "checkpoint.json"
        transport = InMemoryTransport()
        sib_p = _pv("SBP1", "SBP2")
        # Candidate list puts barred panelist ("SBP1") first, then current round-3 sponsor ("NEW_SPONSOR"),
        # then clean independent recipient ("EXT_CLEAN") last!
        host = StageGHost.open(
            lambda: _small_tree()[0],
            db,
            cp,
            authorized_roster=_auth(sib_p) | {"TEMP_OK1", "TEMP_OK2"},
            external_recipients=("SBP1", "NEW_SPONSOR", "EXT_CLEAN"),
            transport=transport,
            faults=faults,
        )
        try:
            _, x = _small_tree()
            host_recognize(host, x)
            r1 = host.run_round(1, x, transaction_id="txn-1")

            s_cid = next(c for c in r1.nodes["sib"].open_cases if c.kind in SHORTAGES).case_id
            host.issue_panel_order(
                "ord_sib", s_cid, {("sib", "sx"): F(1, 2), ("sib", "sy"): F(3, 2)},
                "shift", sib_p, _auth(sib_p), 2, 4,
            )
            # Round 2: SBP1 is in review_exclusions; NEW_SPONSOR is NOT yet a sponsor.
            r2 = host.run_round(2, x, transaction_id="txn-2")
            cut_cid = next(c for c in r2.nodes["sib"].open_cases if c.kind is CaseKind.REALLOCATION_CUT).case_id

            # Round 3: NEW_SPONSOR becomes a sponsor of sib:sx!
            x_r3 = dict(x)
            x_r3["sib"] = replace(x["sib"], sponsors={"sx": "NEW_SPONSOR"})
            host.run_round(3, x_r3, transaction_id="txn-3")

            # Now local roster shrinks to only SBP1/SBP2 -> triggers exhaustion referral in round 3!
            host.update_roster(_auth(sib_p))

            refs = [
                r for r in host.store.load_referrals()
                if r.case_id == cut_cid and r.trigger is ReferralTrigger.PANEL_EXHAUSTED
            ]
            check("referral_created_on_roster_drop", len(refs) == 1, refs)
            chosen = refs[0].recipient_id
            check("barred_panelist_never_selected", chosen != "SBP1", chosen)
            check("current_stakeholder_never_selected", chosen != "NEW_SPONSOR", chosen)
            check("independent_external_recipient_selected", chosen == "EXT_CLEAN", chosen)
        finally:
            host.close()


def sg04b_ack_digest_and_separation(faults: StageGFaults) -> None:
    """Dispatch never counts as acknowledgment, and mismatched referral_digest is rejected."""
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "host.sqlite3"
        cp = Path(tmp) / "checkpoint.json"
        transport = InMemoryTransport()
        sib_p = _pv("SBP1", "SBP2")
        host = StageGHost.open(
            lambda: _small_tree()[0],
            db,
            cp,
            authorized_roster=_auth(sib_p),
            external_recipients=("EXT_CLEAN",),
            transport=transport,
            faults=faults,
        )
        try:
            _, x = _small_tree()
            host_recognize(host, x)
            r1 = host.run_round(1, x, transaction_id="txn-1")
            s_cid = next(c for c in r1.nodes["sib"].open_cases if c.kind in SHORTAGES).case_id
            host.issue_panel_order(
                "ord_sib", s_cid, {("sib", "sx"): F(1, 2), ("sib", "sy"): F(3, 2)},
                "shift", sib_p, _auth(sib_p), 2, 4,
            )
            r2 = host.run_round(2, x, transaction_id="txn-2")
            cut_cid = next(c for c in r2.nodes["sib"].open_cases if c.kind is CaseKind.REALLOCATION_CUT).case_id

            ref = next(r for r in host.store.load_referrals() if r.case_id == cut_cid)
            dl_before = next(d for d in host.monitor_deadlines() if d.case_id == cut_cid)
            check(
                "dispatch_not_counted_as_acknowledged",
                ref.status is ReferralStatus.DISPATCHED and not dl_before.acknowledged and len(host.store.load_acks()) == 0,
                (ref.status, dl_before.acknowledged),
            )

            # Mismatched referral_digest must be rejected
            wrong_rejected = False
            try:
                host.acknowledge_referral(ref.referral_id, "EXT_CLEAN", "0" * 64, "forged")
            except ReferralError:
                wrong_rejected = True
            check("mismatched_ack_digest_rejected", wrong_rejected, "mismatched referral_digest was accepted")

            # Valid digest succeeds and advances status to ACKNOWLEDGED with hash-chained audit record
            ack = host.acknowledge_referral(ref.referral_id, "EXT_CLEAN", ref.referral_digest, "received")
            dl_after = next(d for d in host.monitor_deadlines() if d.case_id == cut_cid)
            check("valid_ack_recorded", dl_after.acknowledged and ack.referral_digest == ref.referral_digest)
            check("audit_chain_valid_after_ack", verify_audit_chain(host.store.load_audit_chain()) == [])
        finally:
            host.close()


# -- SG05: Immutable suspension clocks & non-bypass ---------------------------------------------------


def sg05a_immutable_suspension_clocks(faults: StageGFaults) -> None:
    """Referral and acknowledgment never reset or extend the original suspension deadline."""
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "host.sqlite3"
        cp = Path(tmp) / "checkpoint.json"
        sib_p = _pv("SBP1", "SBP2")
        host = StageGHost.open(
            lambda: _small_tree()[0],
            db,
            cp,
            authorized_roster=_auth(sib_p),
            external_recipients=("EXT_CLEAN",),
            faults=faults,
        )
        try:
            _, x = _small_tree()
            host_recognize(host, x)
            r1 = host.run_round(1, x, transaction_id="txn-1")
            s_cid = next(c for c in r1.nodes["sib"].open_cases if c.kind in SHORTAGES).case_id
            host.issue_panel_order(
                "ord_sib", s_cid, {("sib", "sx"): F(1, 2), ("sib", "sy"): F(3, 2)},
                "shift", sib_p, _auth(sib_p), 2, 4,
            )
            r2 = host.run_round(2, x, transaction_id="txn-2")
            cut_cid = next(c for c in r2.nodes["sib"].open_cases if c.kind is CaseKind.REALLOCATION_CUT).case_id

            ref = next(r for r in host.store.load_referrals() if r.case_id == cut_cid)
            host.acknowledge_referral(ref.referral_id, "EXT_CLEAN", ref.referral_digest, "received")

            dl_r2 = next(d for d in host.monitor_deadlines() if d.case_id == cut_cid)
            check("clock_unchanged_after_referral_and_ack", dl_r2.due_after_round == 2, dl_r2)

            # Round 3 without completed review: ord_sib MUST pause and automatic division (1, 1) returns!
            r3 = host.run_round(3, x, transaction_id="txn-3")
            check(
                "overdue_order_pauses_despite_ack",
                r3.nodes["sib"].panel_order_applied is None
                and r3.award("sib", "sx").preservation == F(1)
                and r3.award("sib", "sy").preservation == F(1),
                (r3.nodes["sib"].panel_order_applied, r3.award("sib", "sx").preservation),
            )
        finally:
            host.close()


def sg05b_no_local_fallback_on_timeout(faults: StageGFaults) -> None:
    """Timed-out or unacknowledged referral never authorizes barred local self-review."""
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "host.sqlite3"
        cp = Path(tmp) / "checkpoint.json"
        sib_p = _pv("SBP1", "SBP2")
        host = StageGHost.open(
            lambda: _small_tree()[0],
            db,
            cp,
            authorized_roster=_auth(sib_p),
            external_recipients=("EXT_CLEAN",),
            faults=faults,
        )
        try:
            _, x = _small_tree()
            host_recognize(host, x)
            r1 = host.run_round(1, x, transaction_id="txn-1")
            s_cid = next(c for c in r1.nodes["sib"].open_cases if c.kind in SHORTAGES).case_id
            host.issue_panel_order(
                "ord_sib", s_cid, {("sib", "sx"): F(1, 2), ("sib", "sy"): F(3, 2)},
                "shift", sib_p, _auth(sib_p), 2, 4,
            )
            r2 = host.run_round(2, x, transaction_id="txn-2")
            cut_cid = next(c for c in r2.nodes["sib"].open_cases if c.kind is CaseKind.REALLOCATION_CUT).case_id

            # Advance to round 3 with referral unacknowledged -> case is now overdue
            host.run_round(3, x, transaction_id="txn-3")
            dl = next(d for d in host.monitor_deadlines() if d.case_id == cut_cid)
            check("overdue_unacknowledged_monitored", dl.overdue and not dl.acknowledged, dl)

            # Barred local panel MUST STILL be refused!
            refused = False
            try:
                host.complete_review(cut_cid, "local timeout fallback", sib_p, _auth(sib_p))
            except PermissionError:
                refused = True
            check("local_fallback_refused_on_timeout", refused, "barred local panel closed overdue review")

            # Independent outside panel CAN still close it cleanly
            ind_p = _pv("IND1", "IND2")
            done = host.complete_review(cut_cid, "independent closure", ind_p, _auth(ind_p))
            check("independent_panel_closes_case", done.case_id == cut_cid)
        finally:
            host.close()


# -- Non-regression anchor: Stage F v0.24 70@100 ecological boundary ----------------------------------


def sg00_ecological_boundary(_faults: StageGFaults) -> None:
    """Frozen Stage F v0.24 70@100 ecological boundary remains byte-exact."""
    out = run_arm("stage_f", ((100, 70),))
    check("boundary_70_at_100_first_zero", out.first_zero_round == 100, out.first_zero_round)
    check("boundary_70_at_100_short_rounds", out.short_rounds == 496, out.short_rounds)
    check("boundary_70_at_100_unmet", out.unmet_preservation == F(1984), out.unmet_preservation)
    check("boundary_70_at_100_closing", out.closing_stock == F(0) and out.closing_reserve == F(0))



def _sg06_deep_tree() -> HolonTree:
    sub = Holon("sub")
    child = Holon("child", (sub,), commons(100, flow=6))
    sib = Holon("sib", (), commons(100, flow=6))
    branch = Holon("branch", (sib,), commons(100, flow=12))
    root = Holon("root", (child, branch), commons(100, flow=24))
    return HolonTree(root)


def _sg06_deep_inputs() -> dict[str, NodeRoundInput]:
    return {
        "sub": NodeRoundInput((person("a", 2, 0, 0), person("b", 2, 0, 0))),
        "child": NodeRoundInput((person("c", 2, 0, 0),)),
        "sib": NodeRoundInput((person("sx", 2, 0, 0),)),
        "branch": NodeRoundInput((person("br", 2, 0, 0),)),
        "root": NodeRoundInput((person("r0", 2, 0, 0),)),
    }


def sg06a_authorization_and_preservation(faults: StageGFaults) -> None:
    from stage_g.topology import TopologyHandoffError, TopologyHandoffPlan
    from tests.test_stage_g_sg06 import _build_disjoint_approvals

    roster = ("P1", "P2", "P3", "P4", "P5", "P6", "P7", "P8")
    with tempfile.TemporaryDirectory() as tmp:
        db, cp = Path(tmp) / "h.db", Path(tmp) / "c.json"
        host = StageGHost.open(_sg06_deep_tree, db, cp, roster, ("EXT1",), faults=faults)
        try:
            inp = _sg06_deep_inputs()
            host_recognize(host, inp)
            host.run_round(1, inp, transaction_id="r1")
            plan = TopologyHandoffPlan("sub", "child", "sib", {"sub": "unchanged"})

            try:
                host.apply_topology_handoff(plan, _build_disjoint_approvals(host, plan), "h_pres", dry_run_inputs=inp)
                pres_blocked = False
            except TopologyHandoffError:
                pres_blocked = True
            check("preservation_recognition_enforced", pres_blocked, "unrecognized preservation move was accepted")

            from tests.stage_f_fixtures import REVIEWERS, REVIEW_VOTES, evidence
            child_auth = host.tree.topology.nodes["child"].authority
            nxt = (host.tree.state.round_num or 0) + 1
            for dst_id in ("sib", "branch"):
                node = host.tree.topology.nodes[dst_id]
                specs = []
                for _sk, hist in child_auth._by_slot.items():
                    if hist and hist[-1].claimant[0] == "sub":
                        dec = hist[-1]
                        specs.append((
                            dec.claimant, dec.need_class, dec.obligation_id, dec.amount,
                            evidence(dec.amount, floor=dec.floor), REVIEWERS, REVIEW_VOTES, nxt,
                            dec.assignment_id, dec.commitment_id, dec.floor, 10**6,
                        ))
                if dst_id == "sib":
                    for _sk, hist in host.tree.topology.nodes["branch"].authority._by_slot.items():
                        if hist and hist[-1].claimant == ("sib", "sx"):
                            dec = hist[-1]
                            specs.append((
                                dec.claimant, dec.need_class, dec.obligation_id, dec.amount,
                                evidence(dec.amount, floor=dec.floor), REVIEWERS, REVIEW_VOTES, nxt,
                                dec.assignment_id, dec.commitment_id, dec.floor, 10**6,
                            ))
                if node.authority is None:
                    host.ensure_authority(dst_id, initial_reviews=specs)
                else:
                    for sp in specs:
                        host.review_recognition(dst_id, *sp)

            try:
                host.apply_topology_handoff(plan, [], "h_noauth", dry_run_inputs=inp)
                auth_blocked = False
            except TopologyHandoffError:
                auth_blocked = True
            check("handoff_authorization_enforced", auth_blocked, "unauthorized handoff was accepted")

            try:
                host.apply_topology_handoff(plan, _build_disjoint_approvals(host, plan, omit_holon="branch"), "h_noanc", dry_run_inputs=inp)
                anc_blocked = False
            except TopologyHandoffError:
                anc_blocked = True
            check("ancestor_panel_approval_enforced", anc_blocked, "missing ancestor panel was accepted")

            try:
                host.apply_topology_handoff(plan, _build_disjoint_approvals(host, plan, override_digest="0" * 64), "h_stale", dry_run_inputs=inp)
                stale_blocked = False
            except TopologyHandoffError:
                stale_blocked = True
            check("stale_handoff_approval_rejected", stale_blocked, "stale handoff approval was accepted")
        finally:
            host.close()


def sg06b_review_bars_and_orders(faults: StageGFaults) -> None:
    from stage_g.topology import AffectedOrderDisposition, TopologyHandoffPlan
    from tests.test_stage_g_sg06 import _build_disjoint_approvals, _make_tree, _real_inputs, _recognize_at_sib

    roster = ("P1", "P2", "P3", "P4", "P5", "P6")
    with tempfile.TemporaryDirectory() as tmp:
        db, cp = Path(tmp) / "h.db", Path(tmp) / "c.json"
        host = StageGHost.open(lambda: _make_tree((3, 6, 20)), db, cp, roster, ("EXT1",), faults=faults)
        try:
            inp = _real_inputs()
            host_recognize(host, inp)
            host.run_round(1, inp, transaction_id="r1")
            cid = next(c for c in host.tree.state.nodes["child"].open_cases if c.kind in SHORTAGES).case_id
            orig_order = host.issue_panel_order(
                "o1", cid, {("sub", "a"): F(2), ("sub", "b"): F(1), ("child", "c"): F(0)},
                "w", (PanelVote("P1", True), PanelVote("P2", True)), {"P1", "P2"}, 2, 6,
            )
            host.run_round(2, inp, transaction_id="r2")
            due_before = host.tree.state.nodes["child"].open_cases[0].events
            _recognize_at_sib(host, inp)

            host.tree.withdrawals["w_dummy"] = "kept"  # type: ignore[assignment]
            host.persist_recognition("add_dummy_wd")

            from stage_g.topology import compute_projected_settlement
            proj, _ = compute_projected_settlement(host.tree, "sub", "sib", inp, set_aside_orders=[("o1", "dry")])
            plan = TopologyHandoffPlan(
                "sub", "child", "sib", proj,
                affected_orders=(AffectedOrderDisposition("o1", "child", "names_moved_claimant,old_parent_shortage_affected"),),
            )
            host.apply_topology_handoff(plan, _build_disjoint_approvals(host, plan), "h1", dry_run_inputs=inp)

            check("affected_order_not_rewritten", host.tree.orders[0].node_id == orig_order.node_id, "affected order was rewritten")
            check("state_preserved_on_handoff", "w_dummy" in host.tree.withdrawals, "state dropped on handoff")
            check("clock_unchanged_on_handoff", host.tree.state.nodes["child"].open_cases[0].events == due_before, "case clock shifted on handoff")

            bars = host.store.load_review_bars()
            check("review_bar_preserved_on_handoff", cid in bars and "a" in bars[cid], "review bar dropped on handoff")

            try:
                host.issue_panel_order("o2", cid, {("child", "c"): F(1)}, "w", (PanelVote("a", True), PanelVote("b", True)), {"a", "b"}, 3, 4)
                r2_blocked = False
            except ValueError:
                r2_blocked = True
            check("review_bar_enforced_on_both_routes", r2_blocked, "barred mover issued panel order")
        finally:
            host.close()


def sg06c_epochs_outbox_and_retries(faults: StageGFaults) -> None:
    from stage_g.topology import AffectedOrderDisposition, TopologyHandoffPlan
    from tests.test_stage_g_sg06 import _build_disjoint_approvals, _make_tree, _real_inputs, _recognize_at_sib

    roster = ("P1", "P2", "P3", "P4", "P5", "P6")
    with tempfile.TemporaryDirectory() as tmp:
        db, cp = Path(tmp) / "h.db", Path(tmp) / "c.json"
        host = StageGHost.open(lambda: _make_tree((3, 6, 20)), db, cp, ("P1",), ("EXT1",), faults=faults)
        try:
            inp = _real_inputs()
            host_recognize(host, inp)
            host.run_round(1, inp, transaction_id="r1")
            cid = next(c for c in host.tree.state.nodes["child"].open_cases if c.kind in SHORTAGES).case_id
            host.issue_panel_order(
                "o1", cid, {("sub", "a"): F(2), ("sub", "b"): F(1), ("child", "c"): F(0)},
                "w", (PanelVote("P1", True), PanelVote("P2", True)), {"P1", "P2"}, 2, 6,
            )
            host.run_round(2, inp, transaction_id="r2")
            refs_before = {r.referral_id: r.referral_digest for r in host.store.load_referrals()}
            host.authorized_roster = roster
            _recognize_at_sib(host, inp)
            from tests.stage_f_fixtures import REVIEWERS, REVIEW_VOTES, evidence
            for _sk, hist in host.tree.topology.nodes["child"].authority._by_slot.items():
                if hist and hist[-1].claimant[0] == "child":
                    dec = hist[-1]
                    host.review_recognition(
                        "sib", dec.claimant, dec.need_class, dec.obligation_id, dec.amount,
                        evidence(dec.amount, floor=dec.floor), REVIEWERS, REVIEW_VOTES,
                        (host.tree.state.round_num or 0) + 1,
                        dec.assignment_id, dec.commitment_id, dec.floor, valid_through=10**6,
                    )

            from stage_g.topology import compute_projected_settlement
            proj, _ = compute_projected_settlement(host.tree, "child", "sib", inp, set_aside_orders=[("o1", "dry")])
            plan = TopologyHandoffPlan(
                "child", "root", "sib", proj,
                affected_orders=(AffectedOrderDisposition("o1", "child", "names_moved_claimant"),),
            )
            host.apply_topology_handoff(plan, _build_disjoint_approvals(host, plan), "h1", dry_run_inputs=inp)

            refs_after = {r.referral_id: r.referral_digest for r in host.store.load_referrals() if r.referral_id in refs_before}
            check("referral_digest_preserved_on_handoff", refs_before == refs_after, "referral digest mutated on handoff")

            try:
                host.run_round(2, inp, transaction_id="r2_mutated")
                mut_blocked = False
            except ValueError:
                mut_blocked = True
            check("mutated_cross_epoch_retry_rejected", mut_blocked, "mutated cross-epoch retry was accepted")

            host.run_round(3, inp, transaction_id="r3")
            ep1_recs = host.store.load_holon_records(epoch=1)
            ep2_recs = host.store.load_holon_records(epoch=2)
            check(
                "prior_epoch_records_not_overwritten",
                len(ep1_recs.get("root", ())) == 2 and len(ep2_recs.get("root", ())) == 1,
                "epoch 2 overwrote epoch 1 records",
            )
        finally:
            host.close()

        try:
            reopened = StageGHost.open(lambda: _make_tree((3, 6, 20)), db, cp, roster, ("EXT1",), faults=faults)
            reopened.close()
            boot_ok = True
        except RecoveryError:
            boot_ok = False
        check("epoch_seal_link_verified_on_boot", boot_ok, "sealed epoch missing handoff_digest link")



def sg07a_incoming_stakes_overlay_and_participation(faults: StageGFaults) -> None:
    from stage_b.models import AssignmentClaim, EntityRoundInput, NeedClass
    from stage_b.verification import VerifierProfile
    from stage_f.recognition import SharedEvidence
    from stage_g.independence import PanelAppointment

    vp = lambda v: VerifierProfile(v, "indep-org", (), ())
    pv = lambda *n: tuple(PanelVote(i, True) for i in n)
    ev = lambda a, fl=F(0), by="lab": SharedEvidence(f"e-{a}-{fl}-{by}", by, True, a, fl, True, True, True)
    ent = lambda eid, p, op=0, fl=0: EntityRoundInput(eid, eid, F(p), F(0), (AssignmentClaim(f"{eid}_j", f"{eid}_c", F(fl), F(op)),) if op else ())

    def mk():
        return HolonTree(Holon("root", (
            Holon("left", (Holon("sub"), Holon("peer")), commons(100, flow=4)),
            Holon("ctrl", (), commons(100, flow=4)),
        ), commons(100, flow=10)))

    with tempfile.TemporaryDirectory() as tmp:
        h = StageGHost.open(mk, Path(tmp)/"h.db", Path(tmp)/"c.json", ("H1", "H2", "H3", "H4", "H5", "H6"), ("EXT1",), faults=faults)
        try:
            votes = (PanelVote("R_A1", True, alternate_id="ALT_U"), PanelVote("R_A2", True), PanelVote("DISS1", False))
            appts = (
                PanelAppointment("R_A1", "member", True),
                PanelAppointment("R_A2", "member", True),
                PanelAppointment("DISS1", "member", True),
                PanelAppointment("ALT_U", "alternate", False, replaces_member="R_A1"),
            )
            h.review_recognition("left", ("sub", "alice"), NeedClass.OPERATING, "sub/alice:alice_j", F(2), ev(F(2), F(2)), [vp("R_A1"), vp("R_A2"), vp("DISS1"), vp("ALT_U")], votes, 0, assignment_id="alice_j", commitment_id="alice_c", floor=F(2), appointments=appts)
            rec = next(iter(h.independence_status()["records"].values()))
            check("sg07_full_seat_dissenter_tracked", "DISS1" in rec.all_seats, "eligible dissenter dropped")
            check("sg07_unconfirmed_alternate_not_seated", "ALT_U" not in rec.all_seats, "unconfirmed alternate treated as seated")

            h.review_recognition("left", ("sub", "alice"), NeedClass.PRESERVATION, "sub/alice:preservation", F(1), ev(F(1)), [vp("R_P1"), vp("R_P2")], pv("R_P1", "R_P2"), 0)
            h.review_recognition("root", ("sub", "alice"), NeedClass.PRESERVATION, "sub/alice:preservation", F(1), ev(F(1)), [vp("R_P1"), vp("R_P2")], pv("R_P1", "R_P2"), 0)
            h.review_recognition("root", ("sub", "alice"), NeedClass.OPERATING, "sub/alice:alice_j", F(2), ev(F(2), F(2)), [vp("R_A1"), vp("R_A2")], pv("R_A1", "R_A2"), 0, assignment_id="alice_j", commitment_id="alice_c", floor=F(2))
            for cid in ("left", "root"):
                h.review_recognition(cid, ("peer", "bob"), NeedClass.PRESERVATION, "peer/bob:preservation", F(1), ev(F(1)), [vp("R_B1"), vp("R_B2")], pv("R_B1", "R_B2"), 0)
                h.review_recognition(cid, ("peer", "bob"), NeedClass.OPERATING, "peer/bob:bob_j", F(2), ev(F(2), F(2)), [vp("R_B1"), vp("R_B2")], pv("R_B1", "R_B2"), 0, assignment_id="bob_j", commitment_id="bob_c", floor=F(2))

            inp1 = {"sub": NodeRoundInput((ent("alice", 1, 2, 2),)), "peer": NodeRoundInput((ent("bob", 1, 2, 2),))}
            h.run_round(1, inp1, transaction_id="r1", as_of_ts=0)

            inp2 = {"sub": NodeRoundInput((ent("alice", 1, 2, 2),), sponsors={"alice": "R_A1"}), "peer": NodeRoundInput((ent("bob", 1, 2, 2),))}
            r2 = h.run_round(2, inp2, transaction_id="r2", as_of_ts=10)
            op_lapsed = any(r.obligation_id == "sub/alice:alice_j" and r.lapsed_since_round == 2 for r in h.independence_status()["records"].values())
            check("sg07_incoming_stake_lapsed_in_round", op_lapsed, "incoming round sponsor missed")
            check("sg07_effective_overlay_enforced", r2.nodes["sub"].awards["alice"].operating == F(0), "lapsed operating still paid")
        finally:
            h.close()


def sg07b_caps_viability_criteria_and_sanctions(faults: StageGFaults) -> None:
    from stage_b.models import EntityRoundInput, NeedClass
    from stage_b.verification import VerifierProfile
    from stage_d.appeals import EvidenceBundle
    from stage_d.sanctions import SanctionTier
    from stage_f.recognition import SharedEvidence, Viability
    from stage_g.independence import evaluate_sg07_merits_panel

    vp = lambda v: VerifierProfile(v, "indep-org", (), ())
    pv = lambda *n: tuple(PanelVote(i, True) for i in n)
    ev = lambda a, fl=F(0), by="lab": SharedEvidence(f"e-{a}-{fl}-{by}", by, True, a, fl, True, True, True)

    m = evaluate_sg07_merits_panel(
        (PanelVote("P1", True), PanelVote("P2", True), PanelVote("P3", False), PanelVote("P4", False), PanelVote("P5", False)),
        {"P1", "P2", "P3", "P4", "P5"},
        faults=faults,
    )
    check("sg07_strict_majority_enforced", not m.approved, "minority yes passed merits panel")

    def mk_cap():
        return HolonTree(Holon("root", (Holon("sub"),), commons(100, flow=12)))
    with tempfile.TemporaryDirectory() as tmp:
        h = StageGHost.open(mk_cap, Path(tmp)/"h.db", Path(tmp)/"c.json", ("H1", "H2"), ("EXT1",), faults=faults)
        try:
            inp = {"sub": NodeRoundInput((EntityRoundInput("alice", "alice", F(1), F(10)), EntityRoundInput("bob", "bob", F(1), F(10))))}
            h.review_recognition("root", ("sub", "alice"), NeedClass.PRESERVATION, "sub/alice:preservation", F(1), ev(F(1)), [vp("P1"), vp("P2")], pv("P1", "P2"), 0)
            h.review_recognition("root", ("sub", "bob"), NeedClass.PRESERVATION, "sub/bob:preservation", F(1), ev(F(1)), [vp("P3"), vp("P4")], pv("P3", "P4"), 0)
            h.review_recognition("root", ("sub", "bob"), NeedClass.DISCRETIONARY, "sub/bob:request", F(10), ev(F(10)), [vp("B1"), vp("B2")], pv("B1", "B2"), 1, valid_through=10)
            h.review_recognition("root", ("sub", "alice"), NeedClass.DISCRETIONARY, "sub/alice:request", F(8), ev(F(8)), [vp("G1"), vp("G2")], pv("G1", "G2"), 1, valid_through=10)
            h.reassess_recognition("root", "sub/alice:request", ev(F(3)), [vp("C1"), vp("C2")], pv("C1", "C2"), 1)
            r1 = h.run_round(1, inp, transaction_id="r1", as_of_ts=0)
            s1 = r1.nodes["sub"].awards["alice"].surplus
            inp2 = {"sub": NodeRoundInput(inp["sub"].entities, sponsors={"alice": "C1"})}
            r2 = h.run_round(2, inp2, transaction_id="r2", as_of_ts=10)
            check("sg07_lapsed_reassessment_cap_kept", r2.nodes["sub"].awards["alice"].surplus <= s1, "lapsed cap enlarged grant")
        finally:
            h.close()

    def mk_via():
        return HolonTree(Holon("root", (Holon("sub"),), commons(100, flow=20)))
    with tempfile.TemporaryDirectory() as tmp:
        h = StageGHost.open(mk_via, Path(tmp)/"h.db", Path(tmp)/"c.json", ("H1", "H2"), ("EXT1",), faults=faults)
        try:
            inp1 = {"sub": NodeRoundInput((EntityRoundInput("alice", "alice", F(10), F(0), preservation_indivisible=True),))}
            h.review_recognition("root", ("sub", "alice"), NeedClass.PRESERVATION, "sub/alice:preservation", F(6), ev(F(6)), [vp("R1"), vp("R2")], pv("R1", "R2"), 0)
            h.find_viability("root", ("sub", "alice"), F(10), Viability.COVERED, "covered", ev(F(4)), [vp("V1"), vp("V2")], pv("V1", "V2"), 1, complement=F(4))
            h.run_round(1, inp1, transaction_id="r1", as_of_ts=0)
            inp2 = {"sub": NodeRoundInput(inp1["sub"].entities, sponsors={"alice": "V1"})}
            r2 = h.run_round(2, inp2, transaction_id="r2", as_of_ts=10)
            check("sg07_viability_lapse_drops_complement", r2.nodes["sub"].awards["alice"].complement == F(0), "lapsed viability kept complement")
        finally:
            h.close()

    with tempfile.TemporaryDirectory() as tmp:
        def mk_s():
            t = HolonTree(Holon("root", (Holon("sub"),), commons(100, flow=20)))
            t.topology.nodes["sub"].governance.sanctions.restitution.escrow_balances["alice"] = F(2)
            return t
        h = StageGHost.open(mk_s, Path(tmp)/"h.db", Path(tmp)/"c.json", ("H1", "H2"), ("EXT1",), faults=faults)
        try:
            h.adopt_criterion("root", "c1", "rule", 0)
            h.challenge_criterion("root", "c1", "ch", "bad", [vp("CR1"), vp("CR2")], pv("CR1", "CR2"), 1)
            eb = EvidenceBundle("e1", "d1", 1, True)
            h.issue_sanction("sub", "s1", SanctionTier.TIER_2_PRIVILEGE_SUSPENSION, "alice", "sp1", eb, pv("J1", "J2"), {"J1", "J2"}, 1, 5, verified_harm=F(5), restitution_amount=F(5))
            h.overturn_sanction("sub", "s1", pv("A1", "A2"), {"A1", "A2"}, 1)
            inp1 = {"sub": NodeRoundInput((EntityRoundInput("alice", "alice", F(1), F(0)), EntityRoundInput("bob", "bob", F(1), F(0))), sponsors={"alice": "CR1", "bob": "J1"})}
            h.run_round(1, inp1, transaction_id="r1", as_of_ts=10)
            check("sg07_struck_criterion_not_revived", not h.tree.topology.nodes["root"].authority.criteria["c1"].in_force(2), "struck criterion auto-revived")
            debt = h.tree.topology.nodes["sub"].governance.sanctions.restitution.sponsor_restitution_debt.get("sp1", F(0))
            check("sg07_sanction_financials_not_replayed", debt == F(0), f"sanction debt replayed: {debt}")
        finally:
            h.close()


def sg07c_antigriefing_clocks_and_handoff_preview(faults: StageGFaults) -> None:
    from stage_b.models import AssignmentClaim, EntityRoundInput, NeedClass
    from stage_b.verification import VerifierProfile
    from stage_f.coupling import ContinuityException
    from stage_f.recognition import SharedEvidence
    from stage_g.independence import SG07Error, compute_source_payload_digest
    from stage_g.topology import TopologyHandoffPlan
    from tests.stage_g_test_helpers import attest_approve_effect, attest_exception

    vp = lambda v: VerifierProfile(v, "indep-org", (), ())
    pv = lambda *n: tuple(PanelVote(i, True) for i in n)
    ev = lambda a, fl=F(0), by="lab": SharedEvidence(f"e-{a}-{fl}-{by}", by, True, a, fl, True, True, True)

    def mk_ag():
        return HolonTree(Holon("root", (Holon("sub"),), commons(100, flow=3)))
    with tempfile.TemporaryDirectory() as tmp:
        h = StageGHost.open(mk_ag, Path(tmp)/"h.db", Path(tmp)/"c.json", ("H1", "H2", "H3", "H4", "H5", "H6"), ("EXT1",), faults=faults)
        try:
            inp = {"sub": NodeRoundInput((EntityRoundInput("a", "a", F(2), F(0)), EntityRoundInput("b", "b", F(2), F(0))))}
            host_recognize(h, inp)
            r1 = h.run_round(1, inp, transaction_id="r1", as_of_ts=0)
            cid = next(c for c in r1.nodes["root"].open_cases if c.kind in SHORTAGES).case_id

            pd1 = compute_source_payload_digest("register_loss", loss_id="L", jurisdiction="root", evidence_digests=("docL",), ceiling=F(1), units="u", finding="f", first_round=2, last_round=4)
            h.record_source_attestation("src1", "register_loss", "root", "docL", pd1, 1, loss_id="L")
            try:
                h.register_loss("L", F(2), "u", "f", ("docL",), 2, "root", "src1", True, pv("H1", "H2"), {"H1", "H2"}, last_round=4)
                payload_blocked = False
            except SG07Error:
                payload_blocked = True
            check("sg07_source_payload_checked", payload_blocked, "larger ceiling accepted under smaller attestation")

            if "L" not in h.tree.losses:
                h.register_loss("L", F(1), "u", "f", ("docL",), 2, "root", "src1", True, pv("H1", "H2"), {"H1", "H2"}, last_round=4)
            attest_approve_effect(h, "L", "sub", {("sub", "a"): F(1)}, "ok", "src_ap", 2, 4)
            h.approve_effect("L", "sub", {("sub", "a"): F(1)}, "ok", "src_ap", True, pv("AP1", "AP2"), {"AP1", "AP2"}, 2, 4)
            attest_exception(h, cid, "root", "L", "docL", F(1), "exc", "AP1", 2, 4)
            try:
                h.issue_panel_order("o_g", cid, {("sub", "a"): F(1), ("sub", "b"): F(2)}, "w", pv("H3", "H4"), {"H3", "H4"}, 2, 4,
                                    ContinuityException(F(1), "exc", "docL", "AP1", True, True, pv("H5", "H6"), frozenset({"H5", "H6"}), loss_id="L"))
                grief_blocked = False
            except SG07Error:
                grief_blocked = True
            check("sg07_approval_source_griefing_blocked", grief_blocked, "approval panelist accepted as exception source")
        finally:
            h.close()

    def mk_mv():
        return HolonTree(Holon("root", (
            Holon("left", (Holon("sub"), Holon("peer")), commons(100, flow=4)),
            Holon("ctrl", (Holon("mover"),), commons(100, flow=4)),
        ), commons(100, flow=12)))
    ent = lambda eid, p, op=0, fl=0: EntityRoundInput(eid, eid, F(p), F(0), (AssignmentClaim(f"{eid}_j", f"{eid}_c", F(fl), F(op)),) if op else ())
    with tempfile.TemporaryDirectory() as tmp:
        h = StageGHost.open(mk_mv, Path(tmp)/"h.db", Path(tmp)/"c.json", ("H1", "H2", "H3", "H4", "H5", "H6"), ("EXT1", "EXT2"), faults=faults)
        try:
            inp = {"sub": NodeRoundInput((ent("alice", 1, 2, 2),)), "peer": NodeRoundInput((ent("bob", 1, 2, 2),)), "ctrl": NodeRoundInput((ent("carol", 1),)), "mover": NodeRoundInput((ent("rev_m", 0),))}
            h.review_recognition("left", ("sub", "alice"), NeedClass.PRESERVATION, "sub/alice:preservation", F(1), ev(F(1)), [vp("R_A1"), vp("R_A2")], pv("R_A1", "R_A2"), 0)
            h.review_recognition("left", ("sub", "alice"), NeedClass.OPERATING, "sub/alice:alice_j", F(2), ev(F(2), F(2)), [vp("rev_m"), vp("R_A2")], pv("rev_m", "R_A2"), 0, assignment_id="alice_j", commitment_id="alice_c", floor=F(2))
            h.review_recognition("root", ("sub", "alice"), NeedClass.PRESERVATION, "sub/alice:preservation", F(1), ev(F(1)), [vp("R_A1"), vp("R_A2")], pv("R_A1", "R_A2"), 0)
            h.review_recognition("root", ("sub", "alice"), NeedClass.OPERATING, "sub/alice:alice_j", F(2), ev(F(2), F(2)), [vp("R_A1"), vp("R_A2")], pv("R_A1", "R_A2"), 0, assignment_id="alice_j", commitment_id="alice_c", floor=F(2))
            for cid in ("left", "root"):
                h.review_recognition(cid, ("peer", "bob"), NeedClass.PRESERVATION, "peer/bob:preservation", F(1), ev(F(1)), [vp("R_B1"), vp("R_B2")], pv("R_B1", "R_B2"), 0)
                h.review_recognition(cid, ("peer", "bob"), NeedClass.OPERATING, "peer/bob:bob_j", F(2), ev(F(2), F(2)), [vp("R_B1"), vp("R_B2")], pv("R_B1", "R_B2"), 0, assignment_id="bob_j", commitment_id="bob_c", floor=F(2))
            h.review_recognition("ctrl", ("ctrl", "carol"), NeedClass.PRESERVATION, "ctrl/carol:preservation", F(1), ev(F(1)), [vp("R_C1"), vp("R_C2")], pv("R_C1", "R_C2"), 0)
            h.review_recognition("root", ("ctrl", "carol"), NeedClass.PRESERVATION, "ctrl/carol:preservation", F(1), ev(F(1)), [vp("R_C1"), vp("R_C2")], pv("R_C1", "R_C2"), 0)
            h.run_round(1, inp, transaction_id="r1", as_of_ts=0)

            plan = TopologyHandoffPlan("mover", "ctrl", "left", {"sub": "unchanged", "peer": "unchanged", "ctrl": "unchanged", "mover": "unchanged"})
            prev = h.preview_topology_handoff(plan, inp, as_of_ts=15)
            check("sg07_proposed_handoff_sweep_enforced", prev["awards_summary"]["sub"]["alice"] == ("1", "0"), "preview missed proposed-ancestry conflict")

            inp2 = {**inp, "sub": NodeRoundInput(inp["sub"].entities, sponsors={"alice": "R_A1"})}
            h.run_round(2, inp2, transaction_id="r2", as_of_ts=10)
            cid = "sg07_case:recognition:preservation:sub/alice:preservation"
            c0 = h.independence_status()["cases"][cid]
            c_ack = h.acknowledge_sg07_case(cid, "EXT1", as_of_ts=20)
            h.advance_clock(82)
            c_end = h.independence_status()["cases"][cid]
            check("sg07_elapsed_clock_immutable_and_advances", c_ack.deadline_ts == c0.deadline_ts and c_end.status == "hard_stop_withheld", "elapsed clock reset or frozen")
        finally:
            h.close()


def sg07d_direct_persist_migration_tamper_and_conflicted_replacement(faults: StageGFaults) -> None:
    import sqlite3
    from stage_b.models import EntityRoundInput, NeedClass
    from stage_b.verification import VerifierProfile
    from stage_f.recognition import SharedClaim, SharedEvidence
    from stage_g.independence import SG07Error
    from stage_g.storage import HostStore

    vp = lambda v: VerifierProfile(v, "indep-org", (), ())
    pv = lambda *n: tuple(PanelVote(i, True) for i in n)
    ev = lambda a, fl=F(0), by="lab": SharedEvidence(f"e-{a}-{fl}-{by}", by, True, a, fl, True, True, True)

    def mk():
        return HolonTree(Holon("root", (Holon("sub"),), commons(100, flow=10)))

    with tempfile.TemporaryDirectory() as tmp:
        db, cp = Path(tmp)/"h.db", Path(tmp)/"c.json"
        h = StageGHost.open(mk, db, cp, ("H1", "H2"), ("EXT1",), faults=faults)
        try:
            h.review_recognition("root", ("sub", "alice"), NeedClass.PRESERVATION, "duty-1", F(2), ev(F(2)), [vp("R1"), vp("R2")], pv("R1", "R2"), 0)
            h.review_recognition("root", ("sub", "bob"), NeedClass.PRESERVATION, "duty-1", F(3), ev(F(3)), [vp("R3"), vp("R4")], pv("R3", "R4"), 0)
            h.appeal_recognition("root", ("sub", "bob"), NeedClass.PRESERVATION, "duty-1", F(3), ev(F(3)), [vp("T1"), vp("T2")], pv("T1", "T2"), 1)
            inp1 = {"sub": NodeRoundInput(
                (EntityRoundInput("alice", "alice", F(2), F(0)), EntityRoundInput("bob", "bob", F(3), F(0))),
                claims=(SharedClaim("da", "alice", "alice", NeedClass.PRESERVATION, "duty-1", F(2)), SharedClaim("db", "bob", "bob", NeedClass.PRESERVATION, "duty-1", F(3))),
                sponsors={"bob": "T1"},
            )}
            h.run_round(1, inp1, transaction_id="r1", as_of_ts=10)

            try:
                h.appeal_recognition("root", ("sub", "bob"), NeedClass.PRESERVATION, "duty-1", F(2), ev(F(2), by="lab_n"), [vp("T2"), vp("N1"), vp("N2")], pv("T2", "N1", "N2"), 2)
                rep_blocked = False
            except SG07Error:
                rep_blocked = True
            check("sg07_conflicted_replacement_blocked", rep_blocked, "conflicted panel cleared lapse")

            h.tree.topology.nodes["root"].authority.adopt_criterion("sneaky", "bad", 2)
            try:
                h.persist_recognition("sneaky")
                direct_blocked = False
            except ValueError:
                direct_blocked = True
            check("sg07_unexplained_direct_persist_blocked", direct_blocked, "unexplained direct mutation persisted")
        finally:
            h.close()

        conn = sqlite3.connect(str(db))
        conn.execute("DELETE FROM sg07_panel_records")
        conn.commit()
        conn.close()
        try:
            h2 = StageGHost.open(mk, db, cp, ("H1", "H2"), ("EXT1",), faults=faults)
            h2.close()
            tamper_caught = False
        except RecoveryError:
            tamper_caught = True
        check("sg07_table_tamper_caught_on_boot", tamper_caught, "deleted sg07_panel_records booted cleanly")

    with tempfile.TemporaryDirectory() as tmp:
        db2, cp2 = Path(tmp)/"old.db", Path(tmp)/"old.json"
        t_old = mk()
        inp_o = {"sub": NodeRoundInput((EntityRoundInput("alice", "alice", F(2), F(0)),))}
        recognize(t_old, inp_o)
        st = HostStore(db2, cp2)
        st.initialize_tree(t_old)
        st.persist_side_state(t_old, "recognition_updated", {"note": "old"})
        t_old.run_round(1, inp_o, transaction_id="r1")
        st.commit_round(t_old, referrals=())
        st.close()
        conn = sqlite3.connect(str(db2))
        for tbl in ("sg07_panel_records", "sg07_source_attestations", "sg07_review_cases", "sg07_emergency_grants"):
            conn.execute(f"DROP TABLE IF EXISTS {tbl}")
        conn.commit()
        conn.close()

        h_mig = StageGHost.open(mk, db2, cp2, ("H1", "H2"), ("EXT1",), faults=faults)
        try:
            recs = list(h_mig.independence_status()["records"].values())
            check("sg07_legacy_marked_unverified", bool(recs) and all(r.provenance_status == "legacy_unverified" for r in recs), "legacy records marked clean")
        finally:
            h_mig.close()



def sg07e_rc2_multi_authority_emergency_and_round_deadlines(faults: StageGFaults) -> None:
    from stage_b.models import AssignmentClaim, EntityRoundInput, NeedClass
    from stage_b.verification import VerifierProfile
    from stage_f.recognition import SharedEvidence
    from stage_g.independence import SG07Error

    vp = lambda v: VerifierProfile(v, "indep-org", (), ())
    pv = lambda *n: tuple(PanelVote(i, True) for i in n)
    ev = lambda a, fl=F(0), by="lab": SharedEvidence(f"e-{a}-{fl}-{by}", by, True, a, fl, True, True, True)
    ent = lambda eid, p, op=0, fl=0: EntityRoundInput(eid, eid, F(p), F(0), (AssignmentClaim(f"{eid}_j", f"{eid}_c", F(fl), F(op)),) if op else ())

    def mk():
        return HolonTree(Holon("root", (
            Holon("left", (Holon("sub"), Holon("peer")), commons(100, flow=4)),
            Holon("ctrl", (), commons(100, flow=4)),
        ), commons(100, flow=10)))

    def setup(h: StageGHost):
        for nid, eid, clist, revs in [
            ("sub", "alice", ("left", "root"), ("R_A1", "R_A2")),
            ("peer", "bob", ("left", "root"), ("R_B1", "R_B2")),
        ]:
            for cid in clist:
                h.review_recognition(cid, (nid, eid), NeedClass.PRESERVATION, f"{nid}/{eid}:preservation", F(1), ev(F(1)), [vp(revs[0]), vp(revs[1])], pv(*revs), 0)
        inp1 = {"sub": NodeRoundInput((ent("alice", 1),)), "peer": NodeRoundInput((ent("bob", 1),))}
        inp2 = {"sub": NodeRoundInput((ent("alice", 1),), sponsors={"alice": "R_A1"}), "peer": NodeRoundInput((ent("bob", 1),))}
        h.run_round(1, inp1, transaction_id="r1", as_of_ts=0)
        h.run_round(2, inp2, transaction_id="r2", as_of_ts=10)
        return inp1

    pcid = "sg07_case:recognition:preservation:sub/alice:preservation"

    # 1. Single-authority appeal must NOT clear second unresolved authority (Finding 1)
    with tempfile.TemporaryDirectory() as tmp:
        h = StageGHost.open(mk, Path(tmp)/"h.db", Path(tmp)/"c.json", ("H1", "H2"), ("EXT1", "EXT2"), faults=faults)
        try:
            inp1 = setup(h)
            h.advance_clock(82)
            h.appeal_recognition("left", ("sub", "alice"), NeedClass.PRESERVATION, "sub/alice:preservation", F(1), ev(F(1), by="lab_l"), [vp("LN1"), vp("LN2")], pv("LN1", "LN2"), 3)
            r3 = h.run_round(3, inp1, transaction_id="r3", as_of_ts=85)
            check("sg07_per_authority_closure_enforced", r3.nodes["sub"].awards["alice"].preservation == F(0), "single authority appeal cleared root lapse")
        finally:
            h.close()

    # 2. Emergency voter acquiring stake at delivery invalidates grant (Finding 2)
    with tempfile.TemporaryDirectory() as tmp:
        h = StageGHost.open(mk, Path(tmp)/"h.db", Path(tmp)/"c.json", ("H1", "H2"), ("EXT1", "EXT2"), emergency_roster=("EM1", "EM2", "EM3"), emergency_cap_fraction=F(1, 2), faults=faults)
        try:
            inp1 = setup(h)
            # Check premature interval rejection (Finding 4)
            try:
                h.authorize_emergency_preservation(pcid, pv("EM1", "EM2"), interval_round=3, as_of_ts=11)
                early_blocked = False
            except (SG07Error, ValueError):
                early_blocked = True
            check("sg07_invalid_emergency_interval_rejected", early_blocked, "premature emergency grant accepted")

            h.advance_clock(82)
            h.authorize_emergency_preservation(pcid, pv("EM1", "EM2"), interval_round=3, as_of_ts=83)
            inp_em1 = {"sub": NodeRoundInput((ent("alice", 1),), sponsors={"alice": "EM1"}), "peer": NodeRoundInput((ent("bob", 1),))}
            r3 = h.run_round(3, inp_em1, transaction_id="r3", as_of_ts=84)
            check("sg07_emergency_voter_rechecked_at_delivery", r3.nodes["sub"].awards["alice"].preservation == F(0), "conflicted emergency voter still paid")
        finally:
            h.close()

    # 3. Round deadline enforced even without elapsed hours (Finding 3)
    with tempfile.TemporaryDirectory() as tmp:
        h = StageGHost.open(mk, Path(tmp)/"h.db", Path(tmp)/"c.json", ("H1", "H2"), ("EXT1", "EXT2"), faults=faults)
        try:
            inp1 = setup(h)
            h.run_round(3, inp1, transaction_id="r3", as_of_ts=13)
            check("sg07_round_deadline_enforced", h.independence_status()["cases"][pcid].status != "open", "round deadline ignored")
        finally:
            h.close()



def sg07f_rc3_round_caps_preview_clock_order_and_majority(faults: StageGFaults) -> None:
    from stage_b.models import AssignmentClaim, EntityRoundInput, NeedClass
    from stage_b.verification import VerifierProfile
    from stage_f.recognition import SharedEvidence
    from stage_g.topology import TopologyHandoffPlan

    vp = lambda v: VerifierProfile(v, "indep-org", (), ())
    pv = lambda *n: tuple(PanelVote(i, True) for i in n)
    ev = lambda a, fl=F(0), by="lab": SharedEvidence(f"e-{a}-{fl}-{by}", by, True, a, fl, True, True, True)
    ent = lambda eid, p, op=0, fl=0: EntityRoundInput(eid, eid, F(p), F(0), (AssignmentClaim(f"{eid}_j", f"{eid}_c", F(fl), F(op)),) if op else ())
    pcid = "sg07_case:recognition:preservation:sub/alice:preservation"

    def mk():
        return HolonTree(Holon("root", (
            Holon("left", (Holon("sub"), Holon("peer")), commons(100, flow=4)),
            Holon("ctrl", (Holon("mover"),), commons(100, flow=4)),
        ), commons(100, flow=12)))

    def setup(h: StageGHost):
        for nid, eid, clist, revs in [
            ("sub", "alice", ("left", "root"), ("R_A1", "R_A2")),
            ("peer", "bob", ("left", "root"), ("R_B1", "R_B2")),
        ]:
            for cid in clist:
                h.review_recognition(cid, (nid, eid), NeedClass.PRESERVATION, f"{nid}/{eid}:preservation", F(1), ev(F(1)), [vp(revs[0]), vp(revs[1])], pv(*revs), 0)
        inp1 = {"sub": NodeRoundInput((ent("alice", 1),)), "peer": NodeRoundInput((ent("bob", 1),))}
        inp2 = {"sub": NodeRoundInput((ent("alice", 1),), sponsors={"alice": "R_A1"}), "peer": NodeRoundInput((ent("bob", 1),))}
        h.run_round(1, inp1, transaction_id="r1", as_of_ts=0)
        h.run_round(2, inp2, transaction_id="r2", as_of_ts=10)
        return inp1

    # 1. B1: Round-triggered hard stop enforces 1/2 emergency cap (not full 1!)
    with tempfile.TemporaryDirectory() as tmp:
        h = StageGHost.open(mk, Path(tmp)/"h.db", Path(tmp)/"c.json", ("H1", "H2"), ("EXT1", "EXT2", "EXT3"), emergency_roster=("EM1", "EM2", "EM3", "EM4", "EM5"), emergency_cap_fraction=F(1, 2), faults=faults)
        try:
            inp1 = setup(h)
            h.run_round(3, inp1, transaction_id="r3", as_of_ts=13)
            # B2: Preview for round 4 must predict 0 preservation (matches round hard stop!)
            plan = TopologyHandoffPlan("mover", "ctrl", "left", {"sub": {"alice": "1->0"}, "peer": "unchanged", "ctrl": "unchanged", "mover": "unchanged"})
            prev = h.preview_topology_handoff(plan, inp1, as_of_ts=14)
            check("sg07_preview_matches_round_hard_stop", prev["awards_summary"]["sub"]["alice"][0] == "0", f"preview predicted {prev['awards_summary']['sub']['alice']}")

            h.run_round(4, inp1, transaction_id="r4", as_of_ts=14)
            h.authorize_emergency_preservation(pcid, pv("EM1", "EM2"), interval_round=5, as_of_ts=15)
            r5 = h.run_round(5, inp1, transaction_id="r5", as_of_ts=16)
            check("sg07_round_stop_caps_emergency_grant", r5.nodes["sub"].awards["alice"].preservation == F(1, 2), f"round-stop grant paid {r5.nodes['sub'].awards['alice'].preservation}")
        finally:
            h.close()

    # 2. B3 + Clock-order: tick_first=True (advance_clock(58)) before round 3 still arms alt_due_before_round=3 -> round 4 withholds!
    with tempfile.TemporaryDirectory() as tmp:
        h = StageGHost.open(mk, Path(tmp)/"h.db", Path(tmp)/"c.json", ("H1", "H2"), ("EXT1", "EXT2", "EXT3"), faults=faults)
        try:
            inp1 = setup(h)
            h.advance_clock(58)
            h.run_round(3, inp1, transaction_id="r3", as_of_ts=58)
            r4 = h.run_round(4, inp1, transaction_id="r4", as_of_ts=59)
            check("sg07_clock_order_and_unroutable_arm_alt_deadline", r4.nodes["sub"].awards["alice"].preservation == F(0), f"clock-order r4 paid {r4.nodes['sub'].awards['alice'].preservation}")
        finally:
            h.close()

    # 3. P1: Continuing strict majority at emergency delivery (3-2 -> 2-2 tie must pay 0!)
    with tempfile.TemporaryDirectory() as tmp:
        h = StageGHost.open(mk, Path(tmp)/"h.db", Path(tmp)/"c.json", ("H1", "H2"), ("EXT1", "EXT2", "EXT3"), emergency_roster=("EM1", "EM2", "EM3", "EM4", "EM5"), emergency_cap_fraction=F(1, 2), faults=faults)
        try:
            inp1 = setup(h)
            h.advance_clock(82)
            votes_3_2 = pv("EM1", "EM2", "EM3") + (PanelVote("EM4", False), PanelVote("EM5", False))
            h.authorize_emergency_preservation(pcid, votes_3_2, interval_round=3, as_of_ts=83)
            inp_em1 = {"sub": NodeRoundInput((ent("alice", 1),), sponsors={"alice": "EM1"}), "peer": NodeRoundInput((ent("bob", 1),))}
            r3 = h.run_round(3, inp_em1, transaction_id="r3", as_of_ts=84)
            check("sg07_emergency_delivery_enforces_strict_majority", r3.nodes["sub"].awards["alice"].preservation == F(0), f"2-2 tie paid {r3.nodes['sub'].awards['alice'].preservation}")
        finally:
            h.close()



def sg07g_rc4_identifier_independence_and_beneficiary_fidelity(faults: StageGFaults) -> None:
    from stage_b.models import EntityRoundInput, NeedClass
    from stage_b.verification import VerifierProfile
    from stage_f.recognition import SharedClaim, SharedEvidence

    vp = lambda v: VerifierProfile(v, "indep-org", (), ())
    pv = lambda *n: tuple(PanelVote(i, True) for i in n)
    ev = lambda a, fl=F(0), by="lab": SharedEvidence(f"e-{a}-{fl}-{by}", by, True, a, fl, True, True, True)

    def mk_west():
        return HolonTree(Holon("root", (Holon("west", (Holon("sub"),), commons(100, flow=10)),), commons(100, flow=10)))
    with tempfile.TemporaryDirectory() as tmp:
        h = StageGHost.open(mk_west, Path(tmp)/"h.db", Path(tmp)/"c.json", ("J1", "J2"), ("E1", "E2"), emergency_roster=("M1", "M2"), emergency_cap_fraction=F(1, 2), faults=faults)
        try:
            h.review_recognition("west", ("sub", "alice"), NeedClass.PRESERVATION, "sub/alice:preservation", F(2), ev(F(2)), [vp("R1"), vp("R2")], pv("R1", "R2"), 0)
            h.review_recognition("root", ("sub", "alice"), NeedClass.PRESERVATION, "sub/alice:preservation", F(4), ev(F(4)), [vp("R1"), vp("R2")], pv("R1", "R2"), 0)
            inp1 = {"sub": NodeRoundInput((EntityRoundInput("alice", "alice", F(4), F(0)),))}
            inp2 = {"sub": NodeRoundInput((EntityRoundInput("alice", "alice", F(4), F(0)),), sponsors={"alice": "R1"})}
            h.run_round(1, inp1, transaction_id="r1", as_of_ts=0)
            h.run_round(2, inp2, transaction_id="r2", as_of_ts=10)
            h.advance_clock(82)
            h.authorize_emergency_preservation("sg07_case:recognition:preservation:sub/alice:preservation", pv("M1", "M2"), interval_round=3, as_of_ts=83)
            r3 = h.run_round(3, inp1, transaction_id="r3", as_of_ts=84)
            check("sg07_emergency_cap_identifier_independent", r3.nodes["sub"].awards["alice"].preservation == F(1), f"west=2/root=4 paid {r3.nodes['sub'].awards['alice'].preservation}")
        finally:
            h.close()

    def mk_tr():
        return HolonTree(Holon("root", (Holon("sub"),), commons(100, flow=10)))
    with tempfile.TemporaryDirectory() as tmp:
        h = StageGHost.open(mk_tr, Path(tmp)/"h.db", Path(tmp)/"c.json", ("J1", "J2"), ("E1", "E2"), emergency_roster=("M1", "M2"), emergency_cap_fraction=F(1, 2), faults=faults)
        try:
            h.review_recognition("root", ("sub", "alice"), NeedClass.PRESERVATION, "duty-1", F(2), ev(F(2)), [vp("R1"), vp("R2")], pv("R1", "R2"), 0)
            h.review_recognition("root", ("sub", "bob"), NeedClass.PRESERVATION, "duty-1", F(3), ev(F(3)), [vp("R3"), vp("R4")], pv("R3", "R4"), 0)
            h.appeal_recognition("root", ("sub", "bob"), NeedClass.PRESERVATION, "duty-1", F(3), ev(F(3)), [vp("T1"), vp("T2")], pv("T1", "T2"), 1)
            claims = (
                SharedClaim("d_a", "alice", "alice", NeedClass.PRESERVATION, "duty-1", F(2)),
                SharedClaim("d_b", "bob", "bob", NeedClass.PRESERVATION, "duty-1", F(3)),
            )
            inp1 = {"sub": NodeRoundInput((EntityRoundInput("alice", "alice", F(2), F(0)), EntityRoundInput("bob", "bob", F(3), F(0))), claims=claims, sponsors={"bob": "lab"})}
            inp2 = {"sub": NodeRoundInput((EntityRoundInput("alice", "alice", F(2), F(0)), EntityRoundInput("bob", "bob", F(3), F(0))), claims=claims)}
            h.run_round(1, inp1, transaction_id="r1", as_of_ts=10)
            h.advance_clock(82)
            g = h.authorize_emergency_preservation("sg07_case:recognition:preservation:duty-1", pv("M1", "M2"), interval_round=2, as_of_ts=83)
            r2 = h.run_round(2, inp2, transaction_id="r2", as_of_ts=84)
            paid = {k: v.preservation for k, v in r2.nodes["sub"].awards.items()}
            saved = h.independence_status()["grants"][g.grant_id]
            ok_fidelity = all(amt == 0 or eid == saved.claimant[1] for eid, amt in paid.items())
            check("sg07_emergency_beneficiary_matches_paid", ok_fidelity, f"grant={saved.claimant} paid={paid}")
        finally:
            h.close()

    # 3. B6: filing ONLY obligation B when emergency grant covers A must expire A unused (never mark A used!)
    with tempfile.TemporaryDirectory() as tmp:
        h = StageGHost.open(mk_tr, Path(tmp)/"h.db", Path(tmp)/"c.json", ("J1", "J2"), ("E1", "E2"), emergency_roster=("M1", "M2"), emergency_cap_fraction=F(1, 2), faults=faults)
        try:
            for ob, x, y in [("A", "R1", "R2"), ("B", "R3", "R4")]:
                h.review_recognition("root", ("sub", "alice"), NeedClass.PRESERVATION, ob, F(2), ev(F(2), by="lab" + ob), [vp(x), vp(y)], pv(x, y), 0)
            inp1 = {"sub": NodeRoundInput((EntityRoundInput("alice", "alice", F(2), F(0)),), claims=(SharedClaim("fA", "alice", "alice", NeedClass.PRESERVATION, "A", F(2)),), sponsors={"alice": "R1"})}
            h.run_round(1, inp1, transaction_id="r1", as_of_ts=10)
            h.advance_clock(82)
            gA = h.authorize_emergency_preservation("sg07_case:recognition:preservation:A", pv("M1", "M2"), interval_round=2, as_of_ts=83)
            inp2 = {"sub": NodeRoundInput((EntityRoundInput("alice", "alice", F(2), F(0)),), claims=(SharedClaim("fB", "alice", "alice", NeedClass.PRESERVATION, "B", F(2)),))}
            h.run_round(2, inp2, transaction_id="r2", as_of_ts=84)
            savedA = h.independence_status()["grants"][gA.grant_id]
            check("sg07_emergency_use_obligation_specific", savedA.status == "expired_unused" and savedA.used_in_round is None, f"unfiled grant A marked {savedA.status} in round {savedA.used_in_round}")
        finally:
            h.close()

    from stage_g.topology import PanelApproval, TopologyHandoffPlan, compute_handoff_digest, compute_state_digest, required_approval_holons
    def mk_b7():
        return HolonTree(Holon("root", (Holon("left", (Holon("sub"), Holon("peer")), commons(100, flow=8)),), commons(100, flow=10)))
    with tempfile.TemporaryDirectory() as tmp:
        roster = tuple(f"J{i}" for i in range(16))
        h = StageGHost.open(mk_b7, Path(tmp)/"h.db", Path(tmp)/"c.json", roster, ("E1", "E2"), emergency_roster=("M1", "M2"), emergency_cap_fraction=F(1, 2), faults=faults)
        try:
            for node in ("root", "left"):
                h.review_recognition(node, ("sub", "alice"), NeedClass.PRESERVATION, "sub/alice:preservation", F(2), ev(F(2)), [vp(node + "1"), vp(node + "2")], pv(node + "1", node + "2"), 0)
            inp = {"sub": NodeRoundInput((EntityRoundInput("alice", "alice", F(2), F(0)),), sponsors={"alice": "root1"})}
            h.run_round(1, inp, transaction_id="r1", as_of_ts=10)
            h.advance_clock(82)
            g = h.authorize_emergency_preservation("sg07_case:recognition:preservation:sub/alice:preservation", pv("M1", "M2"), interval_round=2, as_of_ts=83)
            plan0 = TopologyHandoffPlan("sub", "left", "root", {})
            prev0 = h.preview_topology_handoff(plan0, inp, as_of_ts=84)
            plan = TopologyHandoffPlan("sub", "left", "root", prev0["projected_settlement"])
            prev = h.preview_topology_handoff(plan, inp, as_of_ts=84)
            cur_ep = h.store.current_epoch()
            la = h.store.last_audit_entry()
            hd = compute_handoff_digest(plan, cur_ep, h.tree.checkpoint().head_hash, la.entry_hash if la else "0" * 64, compute_state_digest(h.tree))
            apprs = []
            for idx, hid in enumerate(required_approval_holons(h.tree, "sub", "left", "root")):
                vs = (roster[2 * idx], roster[2 * idx + 1])
                apprs.append(PanelApproval(hid, vs, hd, tuple(PanelVote(v, True) for v in vs)))
            h.apply_topology_handoff(plan, apprs, "h_b7", dry_run_inputs=inp, as_of_ts=84, expected_preview_digest=prev["preview_digest"])
            r2 = h.run_round(2, inp, transaction_id="r2", as_of_ts=84)
            paid = r2.nodes["sub"].awards["alice"].preservation
            saved = h.independence_status()["grants"][g.grant_id]
            check(
                "sg07_emergency_scope_validated_at_delivery",
                paid == F(0) and saved.status == "invalidated_scope_change" and F(saved.attributed_amount) == F(0),
                f"scope-changed grant paid={paid} status={saved.status} attributed={saved.attributed_amount}",
            )
        finally:
            h.close()



def sg07h_rc7_ballot_history_and_latest_panel_governance(faults: StageGFaults) -> None:
    from stage_b.models import EntityRoundInput, NeedClass
    from stage_b.verification import VerifierProfile
    from stage_f.recognition import SharedEvidence
    from stage_g.topology import PanelApproval, TopologyHandoffPlan, compute_handoff_digest, compute_state_digest, required_approval_holons

    vp = lambda v: VerifierProfile(v, "indep-org", (), ())
    pv = lambda *n: tuple(PanelVote(i, True) for i in n)
    ev = lambda a, fl=F(0), by="lab": SharedEvidence(f"e-{a}-{fl}-{by}", by, True, a, fl, True, True, True)
    roster = tuple(f"J{i}" for i in range(16))

    def mk():
        return HolonTree(Holon("root", (Holon("left", (Holon("sub"), Holon("peer")), commons(100, flow=8)),), commons(100, flow=10)))

    with tempfile.TemporaryDirectory() as tmp:
        h = StageGHost.open(mk, Path(tmp)/"h.db", Path(tmp)/"c.json", roster, ("E1", "E2"), emergency_roster=("M1", "M2", "M3", "M4", "M5"), emergency_cap_fraction=F(1, 2), faults=faults)
        try:
            for node in ("root", "left"):
                h.review_recognition(node, ("sub", "alice"), NeedClass.PRESERVATION, "sub/alice:preservation", F(2), ev(F(2)), [vp(node + "1"), vp(node + "2")], pv(node + "1", node + "2"), 0)
            inp1 = {"sub": NodeRoundInput((EntityRoundInput("alice", "alice", F(2), F(0)),), sponsors={"alice": "root1"})}
            h.run_round(1, inp1, transaction_id="r1", as_of_ts=10)
            h.advance_clock(82)
            g = h.authorize_emergency_preservation("sg07_case:recognition:preservation:sub/alice:preservation", pv("M1", "M2") + (PanelVote("M3", False),), interval_round=2, as_of_ts=83)
            plan0 = TopologyHandoffPlan("sub", "left", "root", {})
            prev0 = h.preview_topology_handoff(plan0, inp1, as_of_ts=84)
            plan = TopologyHandoffPlan("sub", "left", "root", prev0["projected_settlement"])
            prev = h.preview_topology_handoff(plan, inp1, as_of_ts=84)
            cur_ep = h.store.current_epoch()
            la = h.store.last_audit_entry()
            hd = compute_handoff_digest(plan, cur_ep, h.tree.checkpoint().head_hash, la.entry_hash if la else "0" * 64, compute_state_digest(h.tree))
            apprs = []
            for idx, hid in enumerate(required_approval_holons(h.tree, "sub", "left", "root")):
                vs = (roster[2 * idx], roster[2 * idx + 1])
                apprs.append(PanelApproval(hid, vs, hd, tuple(PanelVote(v, True) for v in vs)))
            h.apply_topology_handoff(plan, apprs, "h_b8", dry_run_inputs=inp1, as_of_ts=84, expected_preview_digest=prev["preview_digest"])
            g_rev = h.revalidate_emergency_preservation(g.grant_id, pv("M4", "M5"), as_of_ts=84)

            check(
                "sg07_original_ballot_preserved_on_revalidation",
                g_rev.original_yes_voters == ("M1", "M2") and g_rev.original_no_voters == ("M3",) and len(g_rev.ballot_history) == 2,
                f"orig=({g_rev.original_yes_voters}, {g_rev.original_no_voters}) hist_len={len(g_rev.ballot_history)}",
            )

            # Former voter M1 acquires a stake in round 2 -> latest panel (M4, M5) still pays 1!
            inp2 = {"sub": NodeRoundInput((EntityRoundInput("alice", "alice", F(2), F(0)),), sponsors={"alice": "M1"})}
            r2 = h.run_round(2, inp2, transaction_id="r2", as_of_ts=84)
            check(
                "sg07_latest_revalidation_ballot_governs_delivery",
                r2.nodes["sub"].awards["alice"].preservation == F(1),
                f"former voter conflict blocked latest panel: paid={r2.nodes['sub'].awards['alice'].preservation}",
            )
        finally:
            h.close()



def sg08a_envelope_floor_and_isolation(faults: StageGFaults) -> None:
    from stage_b.models import EntityRoundInput
    from stage_e.ecology import EcosystemState
    from stage_f.holon import Commons
    from stage_f.supply import CommonsPolicy, Source
    from stage_g.ecology import (
        RegrowthEnvelope,
        floor_viability_diagnostic,
        plan_supply_under_envelope,
        sustains_under_envelope,
    )

    policy = CommonsPolicy(F(60), F(15, 2))
    eco25 = EcosystemState(F(25), F(0), F(120), F(20), F(16))
    eco60 = EcosystemState(F(60), F(0), F(120), F(20), F(16))
    env_viable = RegrowthEnvelope("phys:a", "a", 1, alpha="3/5", configured=True)
    env_low_floor = RegrowthEnvelope("phys:a", "a", 1, alpha="2/5", configured=True)

    # Isolated Step 3 check (alpha=3/5 has floor_viable=True so sg08_global_floor_stop does not interfere)
    p_step3 = plan_supply_under_envelope(eco25, policy, F(3), env_viable, faults=faults)
    check(
        "sg08_step3_uses_envelope",
        (not sustains_under_envelope(eco25, policy, F(3), F(3, 5), faults=faults))
        and p_step3.source is not Source.FULL_EXCEPTION,
        (p_step3.source, p_step3.exception),
    )

    # Isolated Rule A check (alpha=3/5, demand 4 -> exact conservative ceiling 145/89 vs nominal 59/19)
    p_rule_a = plan_supply_under_envelope(eco25, policy, F(4), env_viable, faults=faults)
    check("sg08_rule_a_uses_envelope", p_rule_a.exception == F(145, 89), p_rule_a.exception)

    fv, _fg, _th = floor_viability_diagnostic(eco25, policy, F(2, 5), faults=faults)
    check("sg08_floor_threshold_reported", fv is False, fv)

    p_high = plan_supply_under_envelope(eco60, policy, F(2), env_low_floor, faults=faults)
    check("sg08_local_floor_allows_viable_high_stock", p_high.exception == F(2), p_high.exception)

    shared = Commons(eco25, policy)
    def mk_shared():
        return HolonTree(Holon("root", (Holon("a", (), shared), Holon("b", (), shared)), Commons(EcosystemState(F(100), F(0), F(120), F(20), F(16)), policy)))
    with tempfile.TemporaryDirectory() as tmp:
        h = StageGHost.open(mk_shared, Path(tmp)/"db", Path(tmp)/"cp", tuple(f"J{i}" for i in range(8)), faults=faults)
        try:
            inp = {k: NodeRoundInput((EntityRoundInput(k + "e", k + "e", F(4), F(0)),)) for k in ("a", "b")}
            host_recognize(h, inp)
            h.set_regrowth_envelope("a", F(0), "ev0")
            h.set_regrowth_envelope("b", F(1), "ev1")
            rep = h.run_round(1, inp, transaction_id="r1")
            got = (rep.nodes["a"].awards["ae"].preservation, rep.nodes["b"].awards["be"].preservation)
            check("sg08_equal_commons_isolated", got == (F(0), F(59, 19)), got)
        finally:
            h.close()


def sg08b_live_aid_clipping_replay_and_scope(faults: StageGFaults) -> None:
    from stage_e.ecology import EcosystemState
    from stage_f.holon import Commons
    from stage_f.supply import CommonsPolicy
    from stage_g.ecology import compute_scope_for_commons, compute_sg08_payload_digest
    from stage_g.topology import TopologyHandoffPlan

    policy = CommonsPolicy(F(60), F(15, 2))
    roster = tuple(f"J{i}" for i in range(16))

    def _auth_aid(h: StageGHost, cid: str, rid: str, amt: F, rnum: int) -> None:
        purpose = "sg08_authorize_replenishment"
        dig = compute_sg08_payload_digest(purpose, {
            "replenishment_id": rid, "physical_id": f"phys:{cid}", "target_pool": "live_stock",
            "amount": str(amt), "target_round": rnum,
            "scope_digest": compute_scope_for_commons(h.tree, cid)[2], "evidence_digest": "ev",
        })
        h.record_sg08_attestation("donor", purpose, f"phys:{cid}", "ev", dig, rnum - 1)
        h.authorize_live_replenishment(rid, cid, amt, rnum, "donor", "ev", (PanelVote("J0", True), PanelVote("J1", True)))

    with tempfile.TemporaryDirectory() as tmp:
        def mk_clip():
            low = EcosystemState(F(80, 19), F(0), F(120), F(2), F(16))
            return HolonTree(Holon("a", (), Commons(low, policy)))
        h = StageGHost.open(mk_clip, Path(tmp)/"db", Path(tmp)/"cp", roster, faults=faults)
        try:
            _auth_aid(h, "a", "aid", F(3), 1)
            step = h.run_round(1, {"a": NodeRoundInput((), shock=F(-10))}, transaction_id="r1").nodes["a"].flow.step
            check("sg08_clip_weather_before_aid", step.closing_stock == F(3), step.closing_stock)
        finally:
            h.close()

    def mk_two():
        eco25 = EcosystemState(F(25), F(0), F(120), F(20), F(16))
        shared = Commons(eco25, policy)
        return HolonTree(Holon("root", (Holon("a", (), shared), Holon("b", (), shared)), Commons(EcosystemState(F(100), F(0), F(120), F(20), F(16)), policy)))

    with tempfile.TemporaryDirectory() as tmp:
        h = StageGHost.open(mk_two, Path(tmp)/"db", Path(tmp)/"cp", roster, faults=faults)
        try:
            _auth_aid(h, "a", "aid", F(3), 1)
            plan = TopologyHandoffPlan("b", "root", "a", {})
            inv = tuple(h.preview_topology_handoff(plan, {})["sg08_invalidated_replenishments"])
            check("sg08_scope_change_invalidates_aid", inv == ("aid",), inv)

            step1 = h.run_round(1, {}, transaction_id="r1").nodes["a"].flow.step
            purpose = "sg08_observe_stock"
            dig = compute_sg08_payload_digest(purpose, {
                "physical_id": "phys:a", "round_num": 1,
                "observed_close": str(step1.closing_stock), "evidence_digest": "sensor1",
            })
            h.record_sg08_attestation("sensor", purpose, "phys:a", "sensor1", dig, 1)
            inferred, _br = h.record_stock_observation("a", 1, step1.closing_stock, "sensor", "sensor1")
            check("sg08_aid_excluded_from_growth", inferred == step1.growth, (inferred, step1.growth))

            h.run_round(2, {}, transaction_id="r2")
            cred2 = F(h.ecology_status()["accounting"]["r2:a"].credited_live_aid)
            check("sg08_receipt_not_credited_twice", cred2 == F(0), cred2)
        finally:
            h.close()


def sg08c_governance_digest_and_transactional_anchor(faults: StageGFaults) -> None:
    import sqlite3
    from stage_b.models import EntityRoundInput
    from stage_e.ecology import EcosystemState
    from stage_f.holon import Commons
    from stage_f.supply import CommonsPolicy
    from stage_g.ecology import SG08Error, compute_scope_for_commons, compute_sg08_payload_digest
    from stage_g.recovery import RecoveryError
    from stage_g.storage import StorageError

    policy = CommonsPolicy(F(60), F(15, 2))
    roster = tuple(f"J{i}" for i in range(16))

    def mk_two():
        eco25 = EcosystemState(F(25), F(0), F(120), F(20), F(16))
        shared = Commons(eco25, policy)
        return HolonTree(Holon("root", (Holon("a", (), shared), Holon("b", (), shared)), Commons(EcosystemState(F(100), F(0), F(120), F(20), F(16)), policy)))

    with tempfile.TemporaryDirectory() as tmp:
        h = StageGHost.open(mk_two, Path(tmp)/"db", Path(tmp)/"cp", roster, faults=faults)
        try:
            h.set_regrowth_envelope("a", F(0), "ev0")
            try:
                h.set_regrowth_envelope("a", F(1), "ev1", principal_id="source", votes=(PanelVote("J0", True), PanelVote("J1", True)))
            except SG08Error:
                pass
            check("sg08_unattested_relaxation_rejected", h.ecology_status()["envelopes"]["phys:a"].alpha_frac == F(0))
        finally:
            h.close()

    with tempfile.TemporaryDirectory() as tmp:
        h = StageGHost.open(mk_two, Path(tmp)/"db", Path(tmp)/"cp", roster, faults=faults)
        try:
            inp = {"a": NodeRoundInput((EntityRoundInput("J0", "J0", F(1), F(0)),))}
            host_recognize(h, inp)
            purpose = "sg08_authorize_replenishment"
            dig = compute_sg08_payload_digest(purpose, {
                "replenishment_id": "aid", "physical_id": "phys:a", "target_pool": "live_stock",
                "amount": "3", "target_round": 1,
                "scope_digest": compute_scope_for_commons(h.tree, "a")[2], "evidence_digest": "ev",
            })
            h.record_sg08_attestation("donor", purpose, "phys:a", "ev", dig, 0)
            h.authorize_live_replenishment("aid", "a", F(3), 1, "donor", "ev", (PanelVote("J0", True), PanelVote("J1", True)))
            h.run_round(1, inp, transaction_id="r1")
            st = h.ecology_status()["replenishments"]["aid"].status
            check("sg08_conflicted_voter_invalidated", st == "invalidated_conflict", st)
        finally:
            h.close()

    with tempfile.TemporaryDirectory() as tmp:
        db, cp = Path(tmp)/"db", Path(tmp)/"cp"
        h = StageGHost.open(mk_two, db, cp, roster, faults=faults)
        h.run_round(1, {}, transaction_id="r1")
        h.set_regrowth_envelope("a", F(0), "ev0")
        h.close()
        conn = sqlite3.connect(db)
        with conn:
            conn.execute("DELETE FROM sg08_envelopes")
        conn.close()
        tamper_caught = False
        try:
            h2 = StageGHost.open(mk_two, db, cp, roster, faults=faults)
            h2.close()
        except (RecoveryError, StorageError, SG08Error):
            tamper_caught = True
        check("sg08_ecology_digest_verified", tamper_caught, "deleted sg08_envelopes row survived boot")

    with tempfile.TemporaryDirectory() as tmp:
        db, cp = Path(tmp)/"db", Path(tmp)/"cp"
        h1 = StageGHost.open(mk_two, db, cp, roster, faults=faults)
        h1.run_round(1, {}, transaction_id="r1")
        h2 = StageGHost.open(mk_two, db, cp, roster, faults=faults)
        try:
            raced = {"done": False}
            def race_hook(pt: str) -> None:
                if pt == "before_publish" and not raced["done"]:
                    raced["done"] = True
                    h1.set_regrowth_envelope("a", F(0), "race_tighten")
            race_rejected = False
            try:
                h2.run_round(2, {}, transaction_id="r2", crash_hook=race_hook)
            except (SG08Error, RecoveryError, StorageError):
                race_rejected = True
            check(
                "sg08_transactional_anchor_enforced",
                race_rejected and h1.store.last_committed_round() == 1,
                f"rejected={race_rejected} r={h1.store.last_committed_round()}",
            )
        finally:
            h2.close()
            h1.close()



def sg08d_failed_initial_ballot_and_physical_id_map(faults: StageGFaults) -> None:
    import sqlite3
    from stage_e.ecology import EcosystemState
    from stage_f.holon import Commons
    from stage_f.supply import CommonsPolicy
    from stage_g.ecology import SG08Error, compute_scope_for_commons, compute_sg08_payload_digest
    from stage_g.recovery import RecoveryError
    from stage_g.storage import StorageError

    policy = CommonsPolicy(F(60), F(15, 2))
    roster = tuple(f"J{i}" for i in range(16))

    def mk():
        eco25 = EcosystemState(F(25), F(0), F(120), F(20), F(16))
        return HolonTree(Holon("root", (Holon("c1"),), Commons(eco25, policy)))

    # 1. B9 targeted fault: failed initial replenishment ballot must persist durably & survive restart
    with tempfile.TemporaryDirectory() as tmp:
        db, cp = Path(tmp)/"db", Path(tmp)/"cp"
        op = lambda: StageGHost.open(mk, db, cp, roster, faults=faults)
        h = op()
        h.run_round(1, {}, transaction_id="r1")
        purpose = "sg08_authorize_replenishment"
        dig = compute_sg08_payload_digest(purpose, {
            "replenishment_id": "aid", "physical_id": "phys:root", "target_pool": "live_stock",
            "amount": "3", "target_round": 2,
            "scope_digest": compute_scope_for_commons(h.tree, "root")[2], "evidence_digest": "ev",
        })
        h.record_sg08_attestation("donor", purpose, "phys:root", "ev", dig, 1)
        try:
            h.authorize_live_replenishment("aid", "root", F(3), 2, "donor", "ev",
                                           (PanelVote("J1", True), PanelVote("J2", False), PanelVote("J3", False)))
        except SG08Error:
            pass
        h.close()
        h = op()
        rec = h.ecology_status()["replenishments"].get("aid")
        check(
            "sg08_failed_initial_ballot_persisted",
            rec is not None
            and rec.status == "authorization_failed"
            and len(rec.ballot_history) == 1
            and rec.ballot_history[0].no_voters == ("J2", "J3"),
            rec,
        )
        h.close()

    # 2. B10 targeted fault: deleting sg08_physical_ids_json from an initialized store must fail closed on boot
    with tempfile.TemporaryDirectory() as tmp:
        db, cp = Path(tmp)/"db", Path(tmp)/"cp"
        op = lambda: StageGHost.open(mk, db, cp, roster, faults=faults)
        h = op()
        h.run_round(1, {}, transaction_id="r1")
        h.close()
        conn = sqlite3.connect(db)
        with conn:
            conn.execute("DELETE FROM meta WHERE key='sg08_physical_ids_json'")
        conn.close()
        missing_caught = False
        try:
            h2 = op()
            h2.close()
        except (RecoveryError, StorageError, SG08Error):
            missing_caught = True
        check("sg08_missing_physical_ids_rejected", missing_caught, "deleted sg08_physical_ids_json survived boot")


CASES: Tuple[GateCase, ...] = (
    GateCase(
        "SG01a",
        "Crash-point atomicity and sidecar reconciliation",
        sg01a_crash_atomicity,
        {
            "publish_child_before_root": "no_partial_child_writes_on_crash",
            "advance_checkpoint_before_commit": "checkpoint_never_advances_before_commit",
        },
    ),
    GateCase(
        "SG01b",
        "Durable sync survives simulated power loss",
        sg01b_durable_sync,
        {"skip_durable_sync": "committed_round_survives_power_loss"},
    ),
    GateCase(
        "SG02a",
        "Cold-boot idempotent replay rejects mutated retry",
        sg02a_idempotent_replay,
        {"accept_mutated_retry": "mutated_retry_rejected"},
    ),
    GateCase(
        "SG02b",
        "Cold-boot chain verification rejects ledger tampering",
        sg02b_boot_chain_verification,
        {"skip_boot_chain_verification": "boot_verifies_ledger_against_anchor"},
    ),
    GateCase(
        "SG03a",
        "Immediate exhaustion referral dispatch before overdue",
        sg03a_immediate_exhaustion_dispatch,
        {"delay_exhaustion_referral_until_overdue": "exhaustion_referral_dispatched_immediately"},
    ),
    GateCase(
        "SG03b",
        "Immediate computational-overflow referral dispatch (>12 orders)",
        sg03b_overflow_referral_dispatch,
        {"drop_overflow_referral": "overflow_referral_dispatched"},
    ),
    GateCase(
        "SG04a",
        "Dual recipient independence (exclusions + current stakes)",
        sg04a_recipient_independence,
        {
            "route_to_barred_recipient": "barred_panelist_never_selected",
            "skip_current_stake_check": "current_stakeholder_never_selected",
        },
    ),
    GateCase(
        "SG04b",
        "Digest-bound acknowledgment and dispatch separation",
        sg04b_ack_digest_and_separation,
        {
            "treat_dispatch_as_acknowledged": "dispatch_not_counted_as_acknowledged",
            "accept_mismatched_ack_digest": "mismatched_ack_digest_rejected",
        },
    ),
    GateCase(
        "SG05a",
        "Immutable suspension clocks across referral and acknowledgment",
        sg05a_immutable_suspension_clocks,
        {"reset_clock_on_referral_or_ack": "clock_unchanged_after_referral_and_ack"},
    ),
    GateCase(
        "SG05b",
        "No local self-review fallback on referral timeout",
        sg05b_no_local_fallback_on_timeout,
        {"allow_local_fallback_on_timeout": "local_fallback_refused_on_timeout"},
    ),
    GateCase(
        "SG06a",
        "SG06 disjoint authorization, ancestor panel, stale approval & preservation recognition",
        sg06a_authorization_and_preservation,
        {
            "skip_preservation_recognition_check": "preservation_recognition_enforced",
            "skip_handoff_authorization": "handoff_authorization_enforced",
            "skip_ancestor_panel_approval": "ancestor_panel_approval_enforced",
            "accept_stale_handoff_approval": "stale_handoff_approval_rejected",
        },
    ),
    GateCase(
        "SG06b",
        "SG06 two-route monotone review bars, affected orders, state & clock preservation",
        sg06b_review_bars_and_orders,
        {
            "rewrite_affected_panel_order": "affected_order_not_rewritten",
            "drop_state_on_handoff": "state_preserved_on_handoff",
            "reset_clock_on_handoff": "clock_unchanged_on_handoff",
            "drop_review_bar_on_handoff": "review_bar_preserved_on_handoff",
            "enforce_bar_on_single_route_only": "review_bar_enforced_on_both_routes",
        },
    ),
    GateCase(
        "SG06c",
        "SG06 epoch-keyed storage, seal link, outbox digest preservation & cross-epoch retry",
        sg06c_epochs_outbox_and_retries,
        {
            "rewrite_referral_digest_on_handoff": "referral_digest_preserved_on_handoff",
            "accept_mutated_cross_epoch_retry": "mutated_cross_epoch_retry_rejected",
            "overwrite_prior_epoch_records": "prior_epoch_records_not_overwritten",
            "skip_epoch_seal_link": "epoch_seal_link_verified_on_boot",
        },
    ),
    GateCase(
        "SG07a",
        "SG07 incoming-round stake sweep, effective overlay & accepted full-seat tracking",
        sg07a_incoming_stakes_overlay_and_participation,
        {
            "sg07_track_approving_voters_only": "sg07_full_seat_dissenter_tracked",
            "sg07_treat_unconfirmed_alternate_as_seated": "sg07_unconfirmed_alternate_not_seated",
            "sg07_read_previous_participants_only": "sg07_incoming_stake_lapsed_in_round",
            "sg07_skip_effective_overlay": "sg07_effective_overlay_enforced",
        },
    ),
    GateCase(
        "SG07b",
        "SG07 strict-majority merits, reassessment caps, viability, criteria & Stage D financials",
        sg07b_caps_viability_criteria_and_sanctions,
        {
            "sg07_count_yes_votes_only_on_merits": "sg07_strict_majority_enforced",
            "sg07_drop_lapsed_reassessment_cap": "sg07_lapsed_reassessment_cap_kept",
            "sg07_keep_lapsed_viability_complement": "sg07_viability_lapse_drops_complement",
            "sg07_auto_revive_struck_criterion": "sg07_struck_criterion_not_revived",
            "sg07_replay_sanction_financials_on_lapse": "sg07_sanction_financials_not_replayed",
        },
    ),
    GateCase(
        "SG07c",
        "SG07 source attestations, approval anti-griefing, elapsed clocks & proposed handoff sweep",
        sg07c_antigriefing_clocks_and_handoff_preview,
        {
            "sg07_skip_source_attestation_payload_check": "sg07_source_payload_checked",
            "sg07_allow_source_griefing_on_approval": "sg07_approval_source_griefing_blocked",
            "sg07_skip_proposed_handoff_sweep": "sg07_proposed_handoff_sweep_enforced",
            "sg07_reset_clock_on_delivery_or_skip_elapsed": "sg07_elapsed_clock_immutable_and_advances",
        },
    ),
    GateCase(
        "SG07d",
        "SG07 direct-persist guard, conflicted replacement bar, table tamper & legacy migration",
        sg07d_direct_persist_migration_tamper_and_conflicted_replacement,
        {
            "sg07_clear_lapse_on_conflicted_replacement": "sg07_conflicted_replacement_blocked",
            "sg07_allow_unexplained_direct_persist": "sg07_unexplained_direct_persist_blocked",
            "sg07_skip_audit_table_digest_check": "sg07_table_tamper_caught_on_boot",
            "sg07_treat_legacy_unknown_as_clean": "sg07_legacy_marked_unverified",
        },
    ),
    GateCase(
        "SG07e",
        "SG07 RC2 per-authority closure, emergency delivery independence, round deadlines & valid intervals",
        sg07e_rc2_multi_authority_emergency_and_round_deadlines,
        {
            "sg07_single_authority_clears_all_authorities": "sg07_per_authority_closure_enforced",
            "sg07_allow_invalid_emergency_interval": "sg07_invalid_emergency_interval_rejected",
            "sg07_skip_emergency_delivery_recheck": "sg07_emergency_voter_rechecked_at_delivery",
            "sg07_ignore_round_deadline": "sg07_round_deadline_enforced",
        },
    ),
    GateCase(
        "SG07f",
        "SG07 RC3 persistent round-stop cap, shared preview step, clock-order invariance & continuing majority",
        sg07f_rc3_round_caps_preview_clock_order_and_majority,
        {
            "sg07_ignore_round_stop_during_grant_delivery": "sg07_round_stop_caps_emergency_grant",
            "sg07_skip_clock_in_handoff_preview": "sg07_preview_matches_round_hard_stop",
            "sg07_gate_alt_round_deadline_on_open_only": "sg07_clock_order_and_unroutable_arm_alt_deadline",
            "sg07_skip_emergency_majority_delivery_recheck": "sg07_emergency_delivery_enforces_strict_majority",
        },
    ),
    GateCase(
        "SG07g",
        "SG07 RC4 identifier-independent emergency cap sizing & beneficiary fidelity",
        sg07g_rc4_identifier_independence_and_beneficiary_fidelity,
        {
            "sg07_size_emergency_from_first_record": "sg07_emergency_cap_identifier_independent",
            "sg07_ignore_emergency_beneficiary_binding": "sg07_emergency_beneficiary_matches_paid",
            "sg07_attribute_emergency_use_to_beneficiary_total": "sg07_emergency_use_obligation_specific",
            "sg07_skip_emergency_scope_check_at_delivery": "sg07_emergency_scope_validated_at_delivery",
        },
    ),
    GateCase(
        "SG07h",
        "SG07 RC7 append-only emergency ballot history & latest-panel delivery governance",
        sg07h_rc7_ballot_history_and_latest_panel_governance,
        {
            "sg07_overwrite_original_ballot_on_revalidation": "sg07_original_ballot_preserved_on_revalidation",
            "sg07_evaluate_superseded_ballot_at_delivery": "sg07_latest_revalidation_ballot_governs_delivery",
        },
    ),
    GateCase(
        "SG08a",
        "SG08 bounded-uncertainty regrowth envelope, local floor telemetry & equal-commons isolation",
        sg08a_envelope_floor_and_isolation,
        {
            "sg08_nominal_step3": "sg08_step3_uses_envelope",
            "sg08_nominal_rule_a": "sg08_rule_a_uses_envelope",
            "sg08_skip_floor_threshold": "sg08_floor_threshold_reported",
            "sg08_global_floor_stop": "sg08_local_floor_allows_viable_high_stock",
            "sg08_swap_equal_commons": "sg08_equal_commons_isolated",
        },
    ),
    GateCase(
        "SG08b",
        "SG08 live-stock replenishment clipping, growth exclusion, single-credit & scope invalidation",
        sg08b_live_aid_clipping_replay_and_scope,
        {
            "sg08_net_before_clipping": "sg08_clip_weather_before_aid",
            "sg08_count_aid_as_growth": "sg08_aid_excluded_from_growth",
            "sg08_credit_receipt_twice": "sg08_receipt_not_credited_twice",
            "sg08_ignore_scope_change": "sg08_scope_change_invalidates_aid",
        },
    ),
    GateCase(
        "SG08c",
        "SG08 governance attestation, continuing voter independence, ecology digest & lock-held anchor",
        sg08c_governance_digest_and_transactional_anchor,
        {
            "sg08_unattested_relaxation": "sg08_unattested_relaxation_rejected",
            "sg08_keep_conflicted_vote": "sg08_conflicted_voter_invalidated",
            "sg08_skip_ecology_digest": "sg08_ecology_digest_verified",
            "sg08_skip_transactional_anchor_check": "sg08_transactional_anchor_enforced",
        },
    ),
    GateCase(
        "SG08d",
        "SG08 durable failed initial replenishment ballots & fail-closed physical-ID map verification",
        sg08d_failed_initial_ballot_and_physical_id_map,
        {
            "sg08_drop_failed_initial_ballot": "sg08_failed_initial_ballot_persisted",
            "sg08_reconstruct_missing_physical_ids": "sg08_missing_physical_ids_rejected",
        },
    ),
    GateCase(
        "SG00",
        "Stage F v0.24 70@100 ecological boundary non-regression",
        sg00_ecological_boundary,
        {},
    ),
)


class StageGAcceptanceTests(unittest.TestCase):
    def test_all_stage_g_gate_cases_and_faults(self):
        for case in CASES:
            with self.subTest(case=case.case_id, mode="clean"):
                case.run(faults_for())
            for switch, expected in case.catches.items():
                with self.subTest(case=case.case_id, switch=switch):
                    with self.assertRaises(GateFailure) as ctx:
                        case.run(faults_for(switch))
                    self.assertEqual(ctx.exception.check, expected)


def main() -> int:
    passed = caught = total = 0
    for case in CASES:
        case.run(faults_for())
        passed += 1
        for switch, expected in case.catches.items():
            total += 1
            try:
                case.run(faults_for(switch))
            except GateFailure as exc:
                ok = exc.check == expected
                note = exc.check if ok else f"WRONG CHECK {exc.check}, expected {expected}"
            except Exception as exc:
                ok, note = False, f"INCONCLUSIVE {type(exc).__name__}: {exc}"
            else:
                ok, note = False, "NOT CAUGHT"
            caught += ok
            print(f"  [{'caught' if ok else 'FAILED'}] {switch} -> {note}")
        print(f"[PASS] {case.case_id:6} {case.title}")
    print(
        f"\nStage G gate v1 (v0.1): {passed}/{len(CASES)} cases pass clean, "
        f"{caught}/{total} planted faults caught by the intended check"
    )
    return 0 if passed == len(CASES) and caught == total else 1


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run with assertions enabled")
    sys.exit(main())
