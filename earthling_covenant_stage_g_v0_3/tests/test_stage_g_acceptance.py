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
                recognize(host.tree, x)
                host.persist_recognition()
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
            recognize(host.tree, x)
            host.persist_recognition()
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
            recognize(host.tree, x)
            host.persist_recognition()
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
            recognize(host.tree, x)
            host.persist_recognition()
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
            recognize(host.tree, x)
            host.persist_recognition()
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
            recognize(host.tree, x)
            host.persist_recognition()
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
            recognize(host.tree, x)
            host.persist_recognition()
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
            recognize(host.tree, x)
            host.persist_recognition()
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
            recognize(host.tree, x)
            host.persist_recognition()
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
            recognize(host.tree, inp)
            host.persist_recognition()
            host.run_round(1, inp, transaction_id="r1")
            plan = TopologyHandoffPlan("sub", "child", "sib", {"sub": "unchanged"})

            try:
                host.apply_topology_handoff(plan, _build_disjoint_approvals(host, plan), "h_pres", dry_run_inputs=inp)
                pres_blocked = False
            except TopologyHandoffError:
                pres_blocked = True
            check("preservation_recognition_enforced", pres_blocked, "unrecognized preservation move was accepted")

            from stage_f.recognition import SharedAuthority
            from tests.stage_f_fixtures import REVIEWERS, REVIEW_VOTES, evidence
            child_auth = host.tree.topology.nodes["child"].authority
            for dst_id in ("sib", "branch"):
                node = host.tree.topology.nodes[dst_id]
                if node.authority is None:
                    object.__setattr__(node, "authority", SharedAuthority(dst_id))
                for _sk, hist in child_auth._by_slot.items():
                    if hist and hist[-1].claimant[0] == "sub":
                        dec = hist[-1]
                        node.authority.review(
                            dec.claimant, dec.need_class, dec.obligation_id, dec.amount,
                            evidence(dec.amount, floor=dec.floor), REVIEWERS, REVIEW_VOTES,
                            (host.tree.state.round_num or 0) + 1,
                            dec.assignment_id, dec.commitment_id, dec.floor, valid_through=10**6,
                        )
                if dst_id == "sib":
                    for _sk, hist in host.tree.topology.nodes["branch"].authority._by_slot.items():
                        if hist and hist[-1].claimant == ("sib", "sx"):
                            dec = hist[-1]
                            node.authority.review(
                                dec.claimant, dec.need_class, dec.obligation_id, dec.amount,
                                evidence(dec.amount, floor=dec.floor), REVIEWERS, REVIEW_VOTES,
                                (host.tree.state.round_num or 0) + 1,
                                dec.assignment_id, dec.commitment_id, dec.floor, valid_through=10**6,
                            )
            host.persist_recognition("dst_recognized")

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
            recognize(host.tree, inp)
            host.persist_recognition()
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
            recognize(host.tree, inp)
            host.persist_recognition()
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
            sib_auth = host.tree.topology.nodes["sib"].authority
            for _sk, hist in host.tree.topology.nodes["child"].authority._by_slot.items():
                if hist and hist[-1].claimant[0] == "child":
                    dec = hist[-1]
                    sib_auth.review(
                        dec.claimant, dec.need_class, dec.obligation_id, dec.amount,
                        evidence(dec.amount, floor=dec.floor), REVIEWERS, REVIEW_VOTES,
                        (host.tree.state.round_num or 0) + 1,
                        dec.assignment_id, dec.commitment_id, dec.floor, valid_through=10**6,
                    )
            host.persist_recognition("sib_recognized_child")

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
