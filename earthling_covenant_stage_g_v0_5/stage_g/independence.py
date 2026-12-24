"""SG07: Continuing independence, anti-griefing source attestations, and deterministic runtime views."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, replace
from fractions import Fraction
import hmac
from typing import Any, Collection, Dict, Iterator, List, Mapping, Optional, Sequence, Set, Tuple

from stage_b.models import NeedClass
from stage_b.verification import PanelVote
from stage_f.coupling import HolonTree, _panel_seats
from stage_f.holon import NodeRoundInput
from stage_f.recognition import (
    RecognitionDecision,
    RecognitionStatus,
    SharedAuthority,
    Viability,
    qualified,
    recognized_by_all,
)
from stage_g.codec import canonical_digest_g
from stage_g.faults import StageGFaults

__all__ = [
    "SG07_SCHEMA_VERSION",
    "INTERIM_PRIMARY_HOURS",
    "INTERIM_ALTERNATE_HOURS",
    "EMERGENCY_DEFAULT_CAP_FRACTION",
    "VALID_ATTESTATION_PURPOSES",
    "SG07Error",
    "PanelAppointment",
    "SG07MeritsDecision",
    "SG07PanelRecord",
    "SourceAttestation",
    "SG07ReviewCase",
    "EmergencyBallotRecord",
    "EmergencyPreservationGrant",
    "extract_incoming_stakes",
    "stakeholders_for_node",
    "resolve_seated_participation",
    "evaluate_sg07_merits_panel",
    "compute_source_payload_digest",
    "validate_source_attestation",
    "check_reciprocal_source_and_panel_conflicts",
    "compute_governance_inventory",
    "compute_sg07_digests",
    "sweep_continuing_independence",
    "advance_sg07_clocks",
    "apply_prospective_sg07_step",
    "resolve_effective_preservation_target",
    "emergency_grant_scope_valid",
    "authorize_emergency_preservation",
    "revalidate_emergency_preservation",
    "compute_emergency_grant_attributions",
    "sg07_effective_context",
    "migrate_legacy_inventory",
]

SG07_SCHEMA_VERSION = "sg07_v1"
INTERIM_PRIMARY_HOURS = 48
INTERIM_ALTERNATE_HOURS = 24
EMERGENCY_DEFAULT_CAP_FRACTION = Fraction(1, 1)

VALID_ATTESTATION_PURPOSES = frozenset({
    "register_loss",
    "attach_loss_evidence",
    "approve_effect",
    "panel_order_exception",
})


class SG07Error(RuntimeError):
    """Fail-closed error raised on SG07 continuing-independence or anti-griefing violations."""


@dataclass(frozen=True)
class PanelAppointment:
    member_id: str
    role: str = "member"
    accepted: bool = True
    replaces_member: Optional[str] = None


@dataclass(frozen=True)
class SG07MeritsDecision:
    approved: bool
    unresolved: bool
    reason: str
    yes_voters: Tuple[str, ...]
    no_voters: Tuple[str, ...]
    recused_voters: Tuple[str, ...]
    missing_seats: Tuple[str, ...]
    seated_members: Tuple[str, ...]


@dataclass(frozen=True)
class SG07PanelRecord:
    record_id: str
    decision_kind: str
    decision_id: str
    authority_id: str
    claimant_or_target: Tuple[str, ...]
    need_class: Optional[str]
    obligation_id: str
    all_seats: Tuple[str, ...]
    approving_voters: Tuple[str, ...]
    dissenting_voters: Tuple[str, ...]
    recused_voters: Tuple[str, ...]
    attested_by: str
    evidence_digest: str
    decision_round: int
    effective_from_round: int
    valid_through: Optional[int]
    pre_lapse_amount: Optional[str]
    pre_lapse_floor: Optional[str]
    pre_lapse_viability: Optional[str]
    criterion_id: Optional[str]
    pre_lapse_struck_from: Optional[int]
    lineage_key: str
    supersedes_record_id: Optional[str] = None
    superseded_by_record_id: Optional[str] = None
    provenance_status: str = "verified"
    lapsed_since_round: Optional[int] = None
    lapsed_at_ts: Optional[int] = None
    conflict_reason: Optional[str] = None
    case_id: Optional[str] = None
    deadline_ts: Optional[int] = None
    alt_deadline_ts: Optional[int] = None
    due_before_round: Optional[int] = None


@dataclass(frozen=True)
class SourceAttestation:
    attestation_id: str
    principal_id: str
    purpose: str
    loss_id: Optional[str]
    jurisdiction: str
    evidence_digest: str
    payload_digest: str
    attested_round: int
    recorded_at_ts: int
    expires_at_ts: Optional[int] = None
    delegated_by: Optional[str] = None
    threat_key: Optional[str] = None


@dataclass(frozen=True)
class SG07ReviewCase:
    case_id: str
    lineage_key: str
    decision_kind: str
    authority_id: str
    obligation_id: str
    claimant_or_target: Tuple[str, ...]
    record_ids: Tuple[str, ...]
    opened_round: int
    opened_at_ts: int
    deadline_ts: int
    alt_deadline_ts: int
    due_before_round: int
    barred_actors: Tuple[str, ...]
    recipient_id: Optional[str]
    alternate_recipient_id: Optional[str]
    status: str
    acknowledged_by: Tuple[str, ...] = ()
    emergency_grant_used: bool = False
    closed_by_record_id: Optional[str] = None
    closed_round: Optional[int] = None
    note: str = ""
    alt_due_before_round: Optional[int] = None
    provisional_ended: bool = False
    frozen_pre_lapse_amount: Optional[str] = None
    frozen_beneficiary: Optional[Tuple[str, ...]] = None


@dataclass(frozen=True)
class EmergencyBallotRecord:
    """Immutable record of an emergency authorization or revalidation ballot (B8)."""
    kind: str                            # "initial" | "revalidation"
    seq: int                             # 1 for initial issuance, 2+ for revalidations
    yes_voters: Tuple[str, ...]
    no_voters: Tuple[str, ...]
    recused_voters: Tuple[str, ...]
    authority_scope: Tuple[str, ...]
    authorized_decision_ids: Tuple[str, ...]
    cap_amount: str
    interval_round: int
    voted_at_ts: int


@dataclass(frozen=True)
class EmergencyPreservationGrant:
    grant_id: str
    case_id: str
    lineage_key: str
    commons_id: str
    obligation_id: str
    claimant: Tuple[str, str]
    cap_amount: str
    authorized_voters: Tuple[str, ...]
    interval_round: int
    granted_at_ts: int
    used_in_round: Optional[int] = None
    expired: bool = False
    status: str = "active"               # active | used | expired_unused | invalidated_conflict | invalidated_scope_change
    invalidation_reason: Optional[str] = None
    original_yes_voters: Tuple[str, ...] = ()
    original_no_voters: Tuple[str, ...] = ()
    eligible_no_voters: Tuple[str, ...] = ()
    authorized_decision_ids: Tuple[str, ...] = ()
    authority_scope: Tuple[str, ...] = ()
    attributed_amount: str = "0"
    ballot_history: Tuple[EmergencyBallotRecord, ...] = ()


def _frac(val: Optional[str]) -> Fraction:
    return Fraction(val) if val is not None else Fraction(0)


def extract_incoming_stakes(
    tree: HolonTree,
    inputs: Mapping[str, NodeRoundInput],
) -> Dict[str, Set[str]]:
    stakes: Dict[str, Set[str]] = {}
    for nid in tree.topology.order:
        x = inputs.get(nid, NodeRoundInput())
        s: Set[str] = set()
        for e in x.entities:
            for name in (e.entity_id, e.account_id, qualified((nid, e.entity_id)), x.sponsors.get(e.entity_id)):
                if name is not None and str(name).strip():
                    s.add(str(name).strip())
        stakes[nid] = s
    return stakes


def stakeholders_for_node(
    tree: HolonTree,
    node_id: str,
    stakes: Mapping[str, Collection[str]],
) -> Set[str]:
    if node_id not in tree.topology.subtree:
        return {node_id}
    inside = tree.topology.subtree[node_id]
    return set(inside) | {n for i in inside for n in stakes.get(i, ())}


def resolve_seated_participation(
    votes: Sequence[PanelVote],
    *,
    eligible_ids: Optional[Collection[str]] = None,
    appointments: Optional[Sequence[PanelAppointment]] = None,
    faults: StageGFaults = StageGFaults(),
) -> Tuple[Tuple[str, ...], Tuple[str, ...], Tuple[str, ...], Tuple[str, ...]]:
    if faults.sg07_track_approving_voters_only:
        yes = tuple(sorted({
            v.member_id.strip() for v in votes
            if v.approve and not v.conflicted and v.member_id and v.member_id.strip()
            and (eligible_ids is None or v.member_id.strip() in eligible_ids)
        }))
        return yes, yes, (), ()

    if faults.sg07_treat_unconfirmed_alternate_as_seated:
        all_s = _panel_seats(votes)
        yes = tuple(sorted({v.member_id.strip() for v in votes if v.approve and not v.conflicted and v.member_id.strip()}))
        no = tuple(sorted({v.member_id.strip() for v in votes if not v.approve and not v.conflicted and v.member_id.strip()}))
        rec = tuple(sorted({v.member_id.strip() for v in votes if v.conflicted and v.member_id.strip()}))
        return all_s, yes, no, rec

    accepted_members: Optional[Set[str]] = None
    accepted_alternates: Optional[Dict[str, Set[str]]] = None
    if appointments is not None:
        accepted_members = {
            a.member_id.strip() for a in appointments
            if a.accepted and a.role == "member" and a.member_id.strip()
        }
        accepted_alternates = {}
        for a in appointments:
            if a.accepted and a.role == "alternate" and a.member_id.strip():
                key = (a.replaces_member or "*").strip()
                accepted_alternates.setdefault(key, set()).add(a.member_id.strip())

    seated: Set[str] = set()
    approving: Set[str] = set()
    dissenting: Set[str] = set()
    recused: Set[str] = set()
    elig = None if eligible_ids is None else {e.strip() for e in eligible_ids if e and e.strip()}

    for v in votes:
        mid = (v.member_id or "").strip()
        if not mid:
            continue
        if accepted_members is not None and mid not in accepted_members:
            continue
        if elig is not None and mid not in elig and not v.conflicted:
            continue
        seated.add(mid)
        if v.conflicted:
            recused.add(mid)
            alt = (v.alternate_id or "").strip() if v.alternate_id else ""
            if alt:
                alt_accepted = True
                if accepted_alternates is not None:
                    alt_accepted = (
                        alt in accepted_alternates.get(mid, set())
                        or alt in accepted_alternates.get("*", set())
                    )
                if alt_accepted and (elig is None or alt in elig):
                    seated.add(alt)
                    if v.alternate_approve:
                        approving.add(alt)
                    else:
                        dissenting.add(alt)
        else:
            if v.approve:
                approving.add(mid)
            else:
                dissenting.add(mid)

    if accepted_members is not None:
        seated |= accepted_members

    return (
        tuple(sorted(seated)),
        tuple(sorted(approving)),
        tuple(sorted(dissenting)),
        tuple(sorted(recused)),
    )


def evaluate_sg07_merits_panel(
    votes: Sequence[PanelVote],
    authorized_roster: Collection[str],
    *,
    barred: Collection[str] = (),
    appointments: Optional[Sequence[PanelAppointment]] = None,
    quorum: int = 2,
    faults: StageGFaults = StageGFaults(),
) -> SG07MeritsDecision:
    roster = {m.strip() for m in authorized_roster if isinstance(m, str) and m.strip()}
    if not roster:
        return SG07MeritsDecision(False, True, "empty_authorized_roster", (), (), (), (), ())

    barred_set = {b.strip() for b in barred if isinstance(b, str) and b.strip()}

    accepted_members: Optional[Set[str]] = None
    accepted_alts: Optional[Dict[str, Set[str]]] = None
    if appointments is not None:
        accepted_members = {
            a.member_id.strip() for a in appointments
            if a.accepted and a.role == "member" and a.member_id.strip()
        }
        accepted_alts = {}
        for a in appointments:
            if a.accepted and a.role == "alternate" and a.member_id.strip():
                key = (a.replaces_member or "*").strip()
                accepted_alts.setdefault(key, set()).add(a.member_id.strip())
        if accepted_members & barred_set:
            return SG07MeritsDecision(
                False, False, "barred_member_appointed", (), (), (), (), tuple(sorted(accepted_members))
            )

    forbidden = set(barred_set)
    for v in votes:
        if v.conflicted and v.member_id and v.member_id.strip():
            forbidden.add(v.member_id.strip())

    seen_seats: Set[str] = set()
    seen_individuals: Set[str] = set()
    yes_voters: List[str] = []
    no_voters: List[str] = []
    recused_voters: List[str] = []
    seated_all: Set[str] = set()

    for v in votes:
        mid = (v.member_id or "").strip()
        if not mid or mid in seen_seats:
            continue
        if accepted_members is not None and mid not in accepted_members:
            continue
        seen_seats.add(mid)
        seated_all.add(mid)

        if v.conflicted or mid in forbidden:
            if mid in barred_set and not v.conflicted:
                return SG07MeritsDecision(
                    False, False, "barred_member_seated", (), (), (), (), tuple(sorted(seated_all))
                )
            recused_voters.append(mid)
            alt = (v.alternate_id or "").strip() if v.alternate_id else ""
            if alt:
                if alt in barred_set:
                    return SG07MeritsDecision(
                        False, False, "barred_alternate_seated", (), (), (), (), tuple(sorted(seated_all | {alt}))
                    )
                alt_ok = True
                if accepted_alts is not None:
                    alt_ok = alt in accepted_alts.get(mid, set()) or alt in accepted_alts.get("*", set())
                if not alt_ok or alt not in roster:
                    if faults.sg07_treat_unconfirmed_alternate_as_seated:
                        seated_all.add(alt)
                    continue
                if alt in forbidden or alt in seen_individuals:
                    continue
                seated_all.add(alt)
                seen_individuals.add(alt)
                if v.alternate_approve:
                    yes_voters.append(alt)
                else:
                    no_voters.append(alt)
        else:
            if mid not in roster or mid in seen_individuals:
                continue
            seen_individuals.add(mid)
            if v.approve:
                yes_voters.append(mid)
            else:
                no_voters.append(mid)

    missing_seats: Tuple[str, ...] = ()
    if accepted_members is not None:
        missing_seats = tuple(sorted(accepted_members - seen_seats))
        seated_all |= accepted_members

    yes_t = tuple(sorted(yes_voters))
    no_t = tuple(sorted(no_voters))
    rec_t = tuple(sorted(recused_voters))
    seated_t = tuple(sorted(seated_all))

    if faults.sg07_count_yes_votes_only_on_merits:
        if len(yes_t) >= quorum:
            return SG07MeritsDecision(True, False, "fault_yes_only_quorum", yes_t, no_t, rec_t, missing_seats, seated_t)
        return SG07MeritsDecision(False, True, "insufficient_yes_votes", yes_t, no_t, rec_t, missing_seats, seated_t)

    if missing_seats:
        return SG07MeritsDecision(
            False, True, f"missing_ballots:{','.join(missing_seats)}", yes_t, no_t, rec_t, missing_seats, seated_t
        )
    if len(yes_t) < max(2, quorum):
        return SG07MeritsDecision(
            False, True, f"below_quorum:{len(yes_t)}<{max(2, quorum)}", yes_t, no_t, rec_t, missing_seats, seated_t
        )
    if len(yes_t) <= len(no_t):
        return SG07MeritsDecision(
            False, True, f"no_strict_majority:{len(yes_t)}_vs_{len(no_t)}", yes_t, no_t, rec_t, missing_seats, seated_t
        )
    return SG07MeritsDecision(True, False, "strict_majority_approved", yes_t, no_t, rec_t, missing_seats, seated_t)


def compute_source_payload_digest(
    purpose: str,
    *,
    loss_id: Optional[str] = None,
    jurisdiction: str = "",
    evidence_digests: Sequence[str] = (),
    ceiling: Optional[Fraction] = None,
    units: str = "",
    finding: str = "",
    first_round: Optional[int] = None,
    last_round: Optional[int] = None,
    most: Optional[Mapping[Tuple[str, str], Fraction]] = None,
    case_id: Optional[str] = None,
) -> str:
    if purpose not in VALID_ATTESTATION_PURPOSES:
        raise ValueError(f"invalid attestation purpose: {purpose!r}")
    payload: Dict[str, Any] = {
        "sg07_source_payload_v1": True,
        "purpose": purpose,
        "loss_id": loss_id,
        "jurisdiction": jurisdiction,
        "evidence_digests": sorted(d.strip() for d in evidence_digests if d and d.strip()),
        "ceiling": None if ceiling is None else str(Fraction(ceiling)),
        "units": units.strip(),
        "finding": finding.strip(),
        "first_round": first_round,
        "last_round": last_round,
        "most": None if most is None else sorted(
            ([k[0], k[1], str(Fraction(v))] for k, v in most.items()),
            key=lambda row: (row[0], row[1]),
        ),
        "case_id": case_id,
    }
    return canonical_digest_g(payload)


def validate_source_attestation(
    attestations: Sequence[SourceAttestation],
    *,
    principal_id: str,
    purpose: str,
    jurisdiction: str,
    evidence_digest: str,
    payload_digest: str,
    loss_id: Optional[str],
    as_of_ts: int,
    faults: StageGFaults = StageGFaults(),
) -> SourceAttestation:
    principal = (principal_id or "").strip()
    if not principal:
        raise SG07Error("source principal_id must be non-empty")

    if faults.sg07_skip_source_attestation_payload_check:
        for att in reversed(attestations):
            if att.principal_id == principal and att.evidence_digest == evidence_digest:
                return att
        raise SG07Error(
            f"missing source attestation for principal {principal!r} and digest {evidence_digest!r}"
        )

    for att in reversed(attestations):
        if att.principal_id != principal:
            continue
        if att.purpose != purpose:
            continue
        if att.jurisdiction != jurisdiction:
            continue
        if att.evidence_digest != evidence_digest:
            continue
        if att.loss_id is not None and loss_id is not None and att.loss_id != loss_id:
            continue
        if att.expires_at_ts is not None and as_of_ts > att.expires_at_ts:
            continue
        if hmac.compare_digest(att.payload_digest, payload_digest):
            return att

    raise SG07Error(
        f"no matching SourceAttestation for principal {principal!r}, purpose {purpose!r}, "
        f"jurisdiction {jurisdiction!r}, loss_id {loss_id!r} (payload/term/amount mismatch or missing)"
    )


def check_reciprocal_source_and_panel_conflicts(
    tree: HolonTree,
    *,
    purpose: str,
    source_id: str,
    loss_id: Optional[str],
    evidence_digest: Optional[str],
    panel_seats: Collection[str],
    jurisdiction: str,
    faults: StageGFaults = StageGFaults(),
) -> None:
    if faults.sg07_allow_source_griefing_on_approval:
        return

    src = (source_id or "").strip()
    seats = {s.strip() for s in panel_seats if isinstance(s, str) and s.strip()}

    resolved_loss_id = loss_id
    if evidence_digest:
        inferred = tree._loss_for_digest(evidence_digest.strip())
        if inferred is not None:
            if resolved_loss_id is not None and resolved_loss_id != inferred.loss_id:
                raise SG07Error(
                    f"evidence digest {evidence_digest!r} belongs to loss {inferred.loss_id!r}, not {resolved_loss_id!r}"
                )
            resolved_loss_id = inferred.loss_id

    next_r = (tree.state.round_num or 0) + 1
    lapsed = tree._lapsed()

    if resolved_loss_id is not None:
        rec = tree.losses.get(resolved_loss_id)
        for app in tree.approvals:
            if app.loss_id != resolved_loss_id:
                continue
            if app.last_round < next_r or ("approval", app.approval_id, 0) in lapsed:
                continue
            app_seats = set(app.seats)
            if src and (src in app_seats or src == app.attested_by):
                raise SG07Error(
                    f"source {src!r} sits on or attested active/scheduled EffectApproval {app.approval_id!r} "
                    f"for loss {resolved_loss_id!r}; naming them as source would grief the approval"
                )
            if purpose in ("register_loss", "attach_loss_evidence") and (seats & (app_seats | {app.attested_by})):
                raise SG07Error(
                    f"panel seats {sorted(seats & (app_seats | {app.attested_by}))} conflict with "
                    f"active/scheduled EffectApproval {app.approval_id!r} for loss {resolved_loss_id!r}"
                )

        for order in tree.orders:
            if order.order_id in tree.withdrawals or order.last_round < next_r:
                continue
            if order.loss_id != resolved_loss_id:
                continue
            ord_panels = set(order.seats) | set(order.exception_seats)
            if src and src in ord_panels:
                raise SG07Error(
                    f"source {src!r} sits on active/scheduled PanelOrder {order.order_id!r} for loss {resolved_loss_id!r}"
                )
            if purpose == "approve_effect" and (seats & ord_panels):
                raise SG07Error(
                    f"approval seats {sorted(seats & ord_panels)} conflict with active/scheduled "
                    f"PanelOrder {order.order_id!r} for loss {resolved_loss_id!r}"
                )

        if rec is not None:
            existing_sources = set(rec.attested_sources)
            if purpose == "approve_effect":
                if seats & existing_sources:
                    raise SG07Error(
                        f"approval panel seats {sorted(seats & existing_sources)} already attested loss {resolved_loss_id!r}"
                    )
                if src and src in set(rec.seats):
                    raise SG07Error(
                        f"approval source {src!r} already judged loss {resolved_loss_id!r}"
                    )
            if purpose == "panel_order_exception":
                if src and src in set(rec.seats):
                    raise SG07Error(
                        f"exception source {src!r} already judged loss {resolved_loss_id!r}"
                    )


def compute_governance_inventory(tree: HolonTree) -> Dict[str, Any]:
    auths: Dict[str, Any] = {}
    for nid in sorted(tree.topology.nodes):
        h = tree.topology.nodes[nid]
        if h.authority is not None:
            a = h.authority
            auths[nid] = {
                "decisions": [d.decision_id for d in a.log],
                "findings": [g.finding_id for g in a.findings],
                "rulings": [u.ruling_id for u in a.rulings],
                "criteria": sorted((cid, c.adopted_round, c.struck_from) for cid, c in a.criteria.items()),
                "record_terms_digest": canonical_digest_g(a.record_terms()),
            }
    sanctions: Dict[str, Any] = {}
    for nid in sorted(tree.topology.nodes):
        sanc = tree.topology.nodes[nid].governance.sanctions
        if sanc.orders or sanc.chain:
            sanctions[nid] = {
                "orders": sorted(
                    (oid, o.overturned, o.overturned_round, o.issued_round, o.ttl_rounds)
                    for oid, o in sanc.orders.items()
                ),
                "chain_len": len(sanc.chain),
                "chain_head": sanc.chain[-1].entry_hash if sanc.chain else "",
            }
    return {"authorities": auths, "sanctions": sanctions}


def compute_sg07_digests(
    records: Mapping[str, SG07PanelRecord],
    cases: Mapping[str, SG07ReviewCase],
    grants: Mapping[str, EmergencyPreservationGrant],
    attestations: Mapping[str, SourceAttestation],
    last_ts: int,
) -> Tuple[str, str]:
    indep_digest = canonical_digest_g({
        "sg07_schema_version": SG07_SCHEMA_VERSION,
        "records": {
            k: {
                **v.__dict__,
                "claimant_or_target": list(v.claimant_or_target),
                "all_seats": list(v.all_seats),
                "approving_voters": list(v.approving_voters),
                "dissenting_voters": list(v.dissenting_voters),
                "recused_voters": list(v.recused_voters),
            }
            for k, v in sorted(records.items())
        },
        "cases": {
            k: {
                **v.__dict__,
                "claimant_or_target": list(v.claimant_or_target),
                "record_ids": list(v.record_ids),
                "barred_actors": list(v.barred_actors),
                "acknowledged_by": list(v.acknowledged_by),
                "frozen_beneficiary": None if v.frozen_beneficiary is None else list(v.frozen_beneficiary),
            }
            for k, v in sorted(cases.items())
        },
        "grants": {
            k: {
                **v.__dict__,
                "claimant": list(v.claimant),
                "authorized_voters": list(v.authorized_voters),
                "original_yes_voters": list(v.original_yes_voters),
                "original_no_voters": list(v.original_no_voters),
                "eligible_no_voters": list(v.eligible_no_voters),
                "authorized_decision_ids": list(v.authorized_decision_ids),
                "authority_scope": list(v.authority_scope),
                "ballot_history": [
                    {
                        "kind": b.kind,
                        "seq": b.seq,
                        "yes_voters": list(b.yes_voters),
                        "no_voters": list(b.no_voters),
                        "recused_voters": list(b.recused_voters),
                        "authority_scope": list(b.authority_scope),
                        "authorized_decision_ids": list(b.authorized_decision_ids),
                        "cap_amount": b.cap_amount,
                        "interval_round": b.interval_round,
                        "voted_at_ts": b.voted_at_ts,
                    }
                    for b in v.ballot_history
                ],
            }
            for k, v in sorted(grants.items())
        },
        "last_ts": last_ts,
    })
    att_digest = canonical_digest_g({
        "sg07_schema_version": SG07_SCHEMA_VERSION,
        "attestations": {k: dict(v.__dict__) for k, v in sorted(attestations.items())},
    })
    return indep_digest, att_digest


def _select_recipients(
    external_recipients: Sequence[str],
    barred: Collection[str],
    *,
    exclude: Optional[str] = None,
) -> Tuple[Optional[str], Optional[str]]:
    barred_set = set(barred)
    if exclude:
        barred_set.add(exclude)
    elig: List[str] = []
    seen: Set[str] = set()
    for raw in external_recipients:
        cand = raw.strip()
        if not cand or cand in seen or cand in barred_set:
            continue
        seen.add(cand)
        elig.append(cand)
    primary = elig[0] if len(elig) >= 1 else None
    alt = elig[1] if len(elig) >= 2 else None
    return primary, alt


def resolve_effective_preservation_target(
    tree: HolonTree,
    obligation_id: str,
    round_num: int,
    *,
    beneficiary: Optional[Tuple[str, str]] = None,
) -> Tuple[Tuple[str, str], Fraction, Tuple[str, ...], Tuple[str, ...]]:
    """Resolve `(claimant, effective_amount, decision_ids, authority_scope)` for a preservation obligation.

    Identifier-independent (B4) and beneficiary-bound (B5):
    - Excludes REFUSED decisions, obsolete/superseded decisions, and unrelated holders.
    - Computes the effective entitlement as the minimum across ALL required shared authorities
      on the beneficiary's path (matching Stage F's `recognized_by_all`), invariant to node naming
      and registration order.
    """
    slot = (NeedClass.PRESERVATION, obligation_id)

    if beneficiary is None:
        top_claimants: Set[Tuple[str, str]] = set()
        for nid in sorted(tree.topology.nodes):
            auth = tree.topology.nodes[nid].authority
            if auth is None:
                continue
            top_dec = next(
                (
                    d for d in reversed(auth._by_slot.get(slot, ()))
                    if d.status is RecognitionStatus.RECOGNIZED and d.round_num <= round_num
                ),
                None,
            )
            if top_dec is not None:
                top_claimants.add(top_dec.claimant)
        if not top_claimants:
            raise SG07Error(f"no active recognized preservation decision found for obligation {obligation_id!r}")
        if len(top_claimants) > 1:
            raise SG07Error(
                f"unresolved ownership conflict across authorities for {obligation_id!r}: "
                f"{sorted(top_claimants)}; specify explicit beneficiary"
            )
        resolved_claimant = next(iter(top_claimants))
    else:
        resolved_claimant = (str(beneficiary[0]), str(beneficiary[1]))

    if resolved_claimant[0] not in tree.topology.nodes:
        raise SG07Error(f"beneficiary holon {resolved_claimant[0]!r} does not exist in topology")

    req_auths = list(tree._shared_authorities(resolved_claimant[0]))
    if not req_auths:
        req_auths = [
            tree.topology.nodes[nid].authority
            for nid in sorted(tree.topology.nodes)
            if tree.topology.nodes[nid].authority is not None
            and any(
                d.status is RecognitionStatus.RECOGNIZED and d.claimant == resolved_claimant and d.round_num <= round_num
                for d in tree.topology.nodes[nid].authority._by_slot.get(slot, ())
            )
        ]
    if not req_auths:
        raise SG07Error(
            f"no authority holds a recognized preservation decision for {resolved_claimant!r} on {obligation_id!r}"
        )

    matched_decs: List[RecognitionDecision] = []
    auth_ids: List[str] = []
    for auth in req_auths:
        if beneficiary is None:
            dec = next(
                (
                    d for d in reversed(auth._by_slot.get(slot, ()))
                    if d.status is RecognitionStatus.RECOGNIZED and d.round_num <= round_num
                ),
                None,
            )
            if dec is None or dec.claimant != resolved_claimant:
                raise SG07Error(
                    f"required authority {auth.commons_id!r} does not recognize {resolved_claimant!r} "
                    f"for preservation obligation {obligation_id!r}"
                )
        else:
            dec = next(
                (
                    d for d in reversed(auth._by_slot.get(slot, ()))
                    if d.status is RecognitionStatus.RECOGNIZED
                    and d.claimant == resolved_claimant
                    and d.round_num <= round_num
                ),
                None,
            )
            if dec is None:
                raise SG07Error(
                    f"required authority {auth.commons_id!r} has no recognized preservation decision "
                    f"for explicit beneficiary {resolved_claimant!r} on {obligation_id!r}"
                )
        matched_decs.append(dec)
        auth_ids.append(auth.commons_id)

    effective_amt = min(d.amount for d in matched_decs)
    return (
        resolved_claimant,
        effective_amt,
        tuple(sorted(d.decision_id for d in matched_decs)),
        tuple(sorted(auth_ids)),
    )




def emergency_grant_scope_valid(
    tree: HolonTree,
    grant: EmergencyPreservationGrant,
) -> Tuple[bool, Tuple[str, ...]]:
    """Single unified B7 rule determining whether `grant.authority_scope` matches the beneficiary's current path."""
    nid = grant.claimant[0]
    if nid not in tree.topology.nodes:
        return False, ()
    auths = tree._shared_authorities(nid)
    if auths:
        actual_scope = tuple(sorted(a.commons_id for a in auths))
    else:
        slot = (NeedClass.PRESERVATION, grant.obligation_id)
        actual_scope = tuple(sorted(
            node_id for node_id in tree.topology.nodes
            if tree.topology.nodes[node_id].authority is not None
            and any(
                d.status is RecognitionStatus.RECOGNIZED and d.claimant == grant.claimant
                for d in tree.topology.nodes[node_id].authority._by_slot.get(slot, ())
            )
        ))
    if not grant.authority_scope:
        return bool(actual_scope), actual_scope
    expected_scope = tuple(sorted(grant.authority_scope))
    return (actual_scope == expected_scope), actual_scope


def sweep_continuing_independence(
    tree: HolonTree,
    stakes: Mapping[str, Collection[str]],
    round_num: int,
    as_of_ts: int,
    *,
    records: Dict[str, SG07PanelRecord],
    cases: Dict[str, SG07ReviewCase],
    external_recipients: Sequence[str],
    grants: Optional[Dict[str, EmergencyPreservationGrant]] = None,
    quorum: int = 2,
    faults: StageGFaults = StageGFaults(),
) -> List[SG07PanelRecord]:
    newly_lapsed: List[SG07PanelRecord] = []

    for rec_id in sorted(records):
        rec = records[rec_id]
        if rec.lapsed_since_round is not None:
            continue
        if rec.superseded_by_record_id is not None:
            continue

        conflict_pool: Set[str] = stakeholders_for_node(tree, rec.authority_id, stakes)
        for p in rec.claimant_or_target:
            if p:
                conflict_pool.add(p)

        makers = set(rec.all_seats) | ({rec.attested_by} if rec.attested_by else set())
        hits = sorted(makers & conflict_pool)
        if not hits:
            continue

        case_id = f"sg07_case:{rec.decision_kind}:{rec.lineage_key}"
        existing_case = cases.get(case_id)
        if existing_case is not None and existing_case.status != "closed":
            deadline_ts = existing_case.deadline_ts
            alt_deadline_ts = existing_case.alt_deadline_ts
            due_before_round = existing_case.due_before_round
        else:
            deadline_ts = as_of_ts + INTERIM_PRIMARY_HOURS
            alt_deadline_ts = as_of_ts + INTERIM_PRIMARY_HOURS + INTERIM_ALTERNATE_HOURS
            due_before_round = round_num

        updated = replace(
            rec,
            lapsed_since_round=round_num,
            lapsed_at_ts=as_of_ts,
            conflict_reason=f"retroactive_stake:{','.join(hits)}",
            case_id=case_id,
            deadline_ts=deadline_ts,
            alt_deadline_ts=alt_deadline_ts,
            due_before_round=due_before_round,
        )
        records[rec_id] = updated
        newly_lapsed.append(updated)

        barred_union = (
            (set(existing_case.barred_actors) if existing_case is not None else set())
            | conflict_pool
            | makers
        )
        primary, alt = _select_recipients(external_recipients, barred_union)
        if existing_case is None or existing_case.status == "closed":
            status = "open" if primary is not None else "escalation_unroutable"
            frozen_amt: Optional[str] = None
            frozen_ben: Optional[Tuple[str, ...]] = None
            case_claimant = rec.claimant_or_target
            if rec.decision_kind == "recognition" and rec.need_class == NeedClass.PRESERVATION.value:
                try:
                    r_cl, r_amt, _r_dids, _r_aids = resolve_effective_preservation_target(
                        tree, rec.obligation_id, round_num
                    )
                    frozen_amt = str(r_amt)
                    frozen_ben = r_cl
                    case_claimant = r_cl
                except SG07Error:
                    pass
            cases[case_id] = SG07ReviewCase(
                case_id=case_id,
                lineage_key=rec.lineage_key,
                decision_kind=rec.decision_kind,
                authority_id=rec.authority_id,
                obligation_id=rec.obligation_id,
                claimant_or_target=case_claimant,
                record_ids=(rec_id,),
                opened_round=round_num,
                opened_at_ts=as_of_ts,
                deadline_ts=deadline_ts,
                alt_deadline_ts=alt_deadline_ts,
                due_before_round=due_before_round,
                barred_actors=tuple(sorted(barred_union)),
                recipient_id=primary,
                alternate_recipient_id=alt,
                status=status,
                note=updated.conflict_reason or "",
                frozen_pre_lapse_amount=frozen_amt,
                frozen_beneficiary=frozen_ben,
            )
        else:
            new_rec_ids = tuple(sorted(set(existing_case.record_ids) | {rec_id}))
            cur_recip = existing_case.recipient_id
            cur_alt = existing_case.alternate_recipient_id
            new_status = existing_case.status
            if cur_recip is None or cur_recip in barred_union:
                cur_recip, cur_alt = primary, alt
                if cur_recip is None:
                    new_status = "escalation_unroutable"
            elif cur_alt is None or cur_alt in barred_union or cur_alt == cur_recip:
                cur_alt, _ = _select_recipients(external_recipients, barred_union, exclude=cur_recip)
            cases[case_id] = replace(
                existing_case,
                record_ids=new_rec_ids,
                barred_actors=tuple(sorted(barred_union)),
                recipient_id=cur_recip,
                alternate_recipient_id=cur_alt,
                status=new_status,
            )

    # Finding 2: Refresh FULL conflict set on EVERY open case unconditionally (across all authorities in record_ids),
    # and recheck active emergency preservation grants against incoming stakes before settlement/handoff!
    for cid in sorted(cases):
        c = cases[cid]
        if c.status == "closed":
            continue
        auth_ids = {c.authority_id} | {
            records[rid].authority_id for rid in c.record_ids if rid in records
        }
        cur_sh: Set[str] = set()
        for aid in auth_ids:
            cur_sh |= stakeholders_for_node(tree, aid, stakes)
        for p in c.claimant_or_target:
            if p:
                cur_sh.add(p)
        barred_now = set(c.barred_actors) | cur_sh
        if not faults.sg07_skip_emergency_delivery_recheck:
            barred_tuple = tuple(sorted(barred_now))
        else:
            barred_tuple = c.barred_actors

        if c.recipient_id is not None and c.recipient_id in barred_now:
            new_primary, new_alt = _select_recipients(external_recipients, barred_now)
            new_deadline = c.deadline_ts
            new_alt_deadline = c.alt_deadline_ts
            if faults.sg07_reset_clock_on_delivery_or_skip_elapsed:
                new_deadline = as_of_ts + INTERIM_PRIMARY_HOURS
                new_alt_deadline = as_of_ts + INTERIM_PRIMARY_HOURS + INTERIM_ALTERNATE_HOURS
            cases[cid] = replace(
                c,
                barred_actors=tuple(sorted(barred_now)),
                recipient_id=new_primary,
                alternate_recipient_id=new_alt,
                deadline_ts=new_deadline,
                alt_deadline_ts=new_alt_deadline,
                status=c.status if new_primary is not None else "escalation_unroutable",
            )
        elif barred_tuple != c.barred_actors:
            cases[cid] = replace(c, barred_actors=barred_tuple)

    if grants is not None:
        min_q = max(2, quorum)
        for gid in sorted(grants):
            g = grants[gid]
            if g.expired or g.status != "active":
                continue
            c = cases.get(g.case_id)
            if not faults.sg07_skip_emergency_scope_check_at_delivery:
                scope_ok, actual_scope = emergency_grant_scope_valid(tree, g)
                if not scope_ok:
                    reason = (
                        f"emergency_grant_scope_changed:"
                        f"expected={list(sorted(g.authority_scope))},actual={list(actual_scope)}"
                    )
                    grants[gid] = replace(
                        g,
                        expired=True,
                        status="invalidated_scope_change",
                        invalidation_reason=reason,
                        attributed_amount="0",
                    )
                    if c is not None and c.status == "emergency_active":
                        cases[g.case_id] = replace(
                            c, status="hard_stop_withheld", provisional_ended=True, note=reason
                        )
                    continue
            if faults.sg07_skip_emergency_delivery_recheck:
                continue
            auth_ids = {g.commons_id}
            if c is not None:
                auth_ids.add(c.authority_id)
                auth_ids |= {records[rid].authority_id for rid in c.record_ids if rid in records}
            cur_sh_g: Set[str] = set(c.barred_actors) if c is not None else set()
            for aid in auth_ids:
                cur_sh_g |= stakeholders_for_node(tree, aid, stakes)
            for p in g.claimant:
                if p:
                    cur_sh_g.add(p)
            if g.ballot_history and not faults.sg07_evaluate_superseded_ballot_at_delivery:
                latest_ballot = g.ballot_history[-1]
                orig_yes = latest_ballot.yes_voters
                orig_no = latest_ballot.no_voters
            else:
                orig_yes = g.original_yes_voters if g.original_yes_voters else g.authorized_voters
                orig_no = g.original_no_voters if g.original_no_voters else g.eligible_no_voters
            conflicted_yes = sorted(set(orig_yes) & cur_sh_g)
            remaining_yes = tuple(v for v in orig_yes if v not in cur_sh_g)
            remaining_no = tuple(v for v in orig_no if v not in cur_sh_g)
            quorum_ok = len(remaining_yes) >= min_q
            majority_ok = (
                True
                if faults.sg07_skip_emergency_majority_delivery_recheck
                else (len(remaining_yes) > len(remaining_no))
            )
            if (conflicted_yes or len(remaining_yes) < min_q) and (not quorum_ok or not majority_ok):
                if not quorum_ok:
                    reason = f"emergency_voter_conflict_at_delivery:below_quorum:{len(remaining_yes)}<{min_q}:{','.join(conflicted_yes)}"
                else:
                    reason = f"emergency_voter_conflict_at_delivery:lost_strict_majority:{len(remaining_yes)}_vs_{len(remaining_no)}:{','.join(conflicted_yes)}"
                grants[gid] = replace(
                    g,
                    authorized_voters=remaining_yes,
                    eligible_no_voters=remaining_no,
                    expired=True,
                    status="invalidated_conflict",
                    invalidation_reason=reason,
                )
                if c is not None and c.status == "emergency_active":
                    cases[g.case_id] = replace(
                        c, status="hard_stop_withheld", provisional_ended=True, note=reason
                    )
            elif remaining_yes != g.authorized_voters or remaining_no != g.eligible_no_voters:
                grants[gid] = replace(
                    g,
                    authorized_voters=remaining_yes,
                    eligible_no_voters=remaining_no,
                )

    return newly_lapsed


def advance_sg07_clocks(
    cases: Dict[str, SG07ReviewCase],
    grants: Dict[str, EmergencyPreservationGrant],
    *,
    as_of_ts: int,
    external_recipients: Sequence[str],
    current_round: Optional[int] = None,
    faults: StageGFaults = StageGFaults(),
) -> List[str]:
    """Advance SG07 interim deadlines using BOTH elapsed hours (48h/+24h) AND round triggers.

    Clock-order & B3 invariants:
    - Arm `alt_due_before_round = current_round` on the FIRST missed settlement (`current_round > due_before_round`)
      regardless of routing (`escalation_unroutable`) or prior elapsed-time transfer (`transferred_to_alternate`).
    - Once established, `alt_due_before_round` never moves later on any subsequent tick or settlement.
    - Once a hard stop (time OR round) is reached, `provisional_ended = True` is persisted monotonically
      independent of routing or grant status.
    """
    if faults.sg07_reset_clock_on_delivery_or_skip_elapsed:
        return []

    enforce_rounds = (current_round is not None) and (not faults.sg07_ignore_round_deadline)
    changed: List[str] = []
    for cid in sorted(cases):
        c = cases[cid]
        if c.status == "closed":
            continue

        primary_time = as_of_ts >= c.deadline_ts
        primary_round = enforce_rounds and current_round > c.due_before_round

        # Arm alternate round deadline on first missed settlement independently of routing or prior transfer!
        alt_due_r = c.alt_due_before_round
        if primary_round and alt_due_r is None:
            if not faults.sg07_gate_alt_round_deadline_on_open_only or c.status == "open":
                alt_due_r = current_round

        hard_stop_time = as_of_ts >= c.alt_deadline_ts
        hard_stop_round = (
            enforce_rounds
            and alt_due_r is not None
            and current_round > alt_due_r
        )
        hard_stopped = c.provisional_ended or hard_stop_time or hard_stop_round

        if hard_stopped:
            has_active_grant = any(
                g.case_id == cid and not g.expired and g.status == "active"
                for g in grants.values()
            )
            target_status = "emergency_active" if has_active_grant else "hard_stop_withheld"
            if c.status != target_status or not c.provisional_ended or alt_due_r != c.alt_due_before_round:
                cases[cid] = replace(
                    c,
                    status=target_status,
                    alt_due_before_round=alt_due_r,
                    provisional_ended=True,
                )
                changed.append(cid)
        elif (primary_time or primary_round) and c.status == "open":
            alt = c.alternate_recipient_id
            if alt is None or alt in set(c.barred_actors):
                alt, _ = _select_recipients(external_recipients, set(c.barred_actors), exclude=c.recipient_id)
            new_status = "transferred_to_alternate" if alt is not None else "escalation_unroutable"
            cases[cid] = replace(
                c,
                recipient_id=alt,
                alternate_recipient_id=None,
                status=new_status,
                alt_due_before_round=alt_due_r,
            )
            changed.append(cid)
        elif alt_due_r != c.alt_due_before_round:
            cases[cid] = replace(c, alt_due_before_round=alt_due_r)
            changed.append(cid)
    return changed


def apply_prospective_sg07_step(
    tree: HolonTree,
    inputs: Mapping[str, NodeRoundInput],
    round_num: int,
    as_of_ts: int,
    *,
    records: Dict[str, SG07PanelRecord],
    cases: Dict[str, SG07ReviewCase],
    grants: Dict[str, EmergencyPreservationGrant],
    external_recipients: Sequence[str],
    quorum: int = 2,
    faults: StageGFaults = StageGFaults(),
    skip_sweep: bool = False,
    skip_clocks: bool = False,
) -> List[SG07PanelRecord]:
    """Single shared SG07 prospective transition (sweep + clocks) for live settlement AND handoff previews (B2)."""
    newly_lapsed: List[SG07PanelRecord] = []
    if not skip_sweep:
        stakes = (
            {k: set(v) for k, v in tree.state.participants.items()}
            if faults.sg07_read_previous_participants_only
            else extract_incoming_stakes(tree, inputs)
        )
        newly_lapsed = sweep_continuing_independence(
            tree,
            stakes,
            round_num,
            as_of_ts,
            records=records,
            cases=cases,
            external_recipients=external_recipients,
            grants=grants,
            quorum=quorum,
            faults=faults,
        )
    if not skip_clocks:
        advance_sg07_clocks(
            cases,
            grants,
            as_of_ts=as_of_ts,
            external_recipients=external_recipients,
            current_round=round_num,
            faults=faults,
        )
    return newly_lapsed


def authorize_emergency_preservation(
    *,
    case: SG07ReviewCase,
    record: SG07PanelRecord,
    emergency_roster: Sequence[str],
    emergency_cap_fraction: Fraction,
    votes: Sequence[PanelVote],
    interval_round: int,
    as_of_ts: int,
    last_committed_round: int = 0,
    live_stakeholders: Collection[str] = (),
    requested_cap: Optional[Fraction] = None,
    appointments: Optional[Sequence[PanelAppointment]] = None,
    quorum: int = 2,
    existing_grants: Mapping[str, EmergencyPreservationGrant] = {},
    effective_pre_lapse_amount: Optional[Fraction] = None,
    resolved_beneficiary: Optional[Tuple[str, str]] = None,
    authorized_decision_ids: Sequence[str] = (),
    authority_scope: Sequence[str] = (),
    all_case_records: Sequence[SG07PanelRecord] = (),
    faults: StageGFaults = StageGFaults(),
) -> EmergencyPreservationGrant:
    ordered_roster = tuple(dict.fromkeys(m.strip() for m in emergency_roster if isinstance(m, str) and m.strip()))
    if not ordered_roster:
        raise SG07Error("emergency_roster is empty; fail closed with no ad-hoc emergency authority")
    if case.status == "closed":
        raise SG07Error(f"SG07 case {case.case_id!r} is already closed")
    if case.emergency_grant_used or any(g.case_id == case.case_id for g in existing_grants.values()):
        raise SG07Error(f"emergency preservation grant for case {case.case_id!r} is single-use and non-renewable")
    if record.decision_kind != "recognition" or record.need_class != NeedClass.PRESERVATION.value:
        raise SG07Error("emergency preservation authority applies only to preservation recognitions")
    if emergency_cap_fraction <= 0 or emergency_cap_fraction > 1:
        raise ValueError("emergency_cap_fraction must be in (0, 1]")

    if not faults.sg07_allow_invalid_emergency_interval:
        at_hard_stop = case.provisional_ended or (case.status == "hard_stop_withheld") or (as_of_ts >= case.alt_deadline_ts)
        if not at_hard_stop:
            raise SG07Error(
                f"emergency preservation for {case.case_id!r} cannot be authorized before hard stop "
                f"(status={case.status!r}, as_of_ts={as_of_ts} < alt_deadline_ts={case.alt_deadline_ts})"
            )
        next_unsettled = last_committed_round + 1
        if interval_round <= last_committed_round:
            raise ValueError(
                f"emergency grant interval_round {interval_round} is already settled "
                f"(last_committed_round={last_committed_round})"
            )
        if interval_round != next_unsettled:
            raise ValueError(
                f"emergency grant interval_round {interval_round} must equal next unsettled round {next_unsettled}"
            )

    case_makers: Set[str] = set()
    for r in (all_case_records if all_case_records else (record,)):
        case_makers |= set(r.all_seats)
        if r.attested_by:
            case_makers.add(r.attested_by)
    barred = (
        set(case.barred_actors)
        | case_makers
        | (set() if faults.sg07_skip_emergency_delivery_recheck else set(live_stakeholders))
    )
    eligible_ordered = tuple(m for m in ordered_roster if m not in barred)
    if len(eligible_ordered) < max(2, quorum):
        raise SG07Error(
            f"fewer than {max(2, quorum)} independent members available in emergency_roster for {case.case_id!r}"
        )

    merits = evaluate_sg07_merits_panel(
        votes, eligible_ordered, barred=barred, appointments=appointments, quorum=quorum, faults=faults
    )
    if not merits.approved:
        raise SG07Error(f"emergency preservation authorization failed: {merits.reason}")

    # B4: Identifier-independent effective pre-lapse entitlement across all required authorities
    if faults.sg07_size_emergency_from_first_record or effective_pre_lapse_amount is None:
        pre_lapse = _frac(record.pre_lapse_amount)
    else:
        pre_lapse = Fraction(effective_pre_lapse_amount)
        if (
            case.frozen_pre_lapse_amount is not None
            and (
                resolved_beneficiary is None
                or case.frozen_beneficiary is None
                or tuple(case.frozen_beneficiary) == tuple(resolved_beneficiary)
            )
        ):
            pre_lapse = min(pre_lapse, _frac(case.frozen_pre_lapse_amount))

    max_cap = pre_lapse * Fraction(emergency_cap_fraction)
    cap = max_cap if requested_cap is None else min(Fraction(requested_cap), max_cap)
    if cap <= 0:
        raise SG07Error("emergency preservation cap must be positive")

    # B5: Bind explicit resolved beneficiary & decision scope before persisting
    if faults.sg07_ignore_emergency_beneficiary_binding or resolved_beneficiary is None:
        grant_claimant = (record.claimant_or_target[0], record.claimant_or_target[1])
        bound_decs: Tuple[str, ...] = ()
        bound_scope: Tuple[str, ...] = tuple(sorted(set(authority_scope))) if authority_scope else (record.authority_id,)
    else:
        grant_claimant = (resolved_beneficiary[0], resolved_beneficiary[1])
        bound_decs = tuple(sorted(set(authorized_decision_ids)))
        bound_scope = tuple(sorted(set(authority_scope))) if authority_scope else (record.authority_id,)

    yes_set = set(merits.yes_voters)
    no_set = set(merits.no_voters)
    ordered_yes = tuple(m for m in eligible_ordered if m in yes_set)
    ordered_no = tuple(m for m in eligible_ordered if m in no_set)

    init_ballot = EmergencyBallotRecord(
        kind="initial",
        seq=1,
        yes_voters=ordered_yes,
        no_voters=ordered_no,
        recused_voters=merits.recused_voters,
        authority_scope=bound_scope,
        authorized_decision_ids=bound_decs,
        cap_amount=str(cap),
        interval_round=interval_round,
        voted_at_ts=as_of_ts,
    )
    grant_id = f"sg07_emg:{case.case_id}:r{interval_round}"
    return EmergencyPreservationGrant(
        grant_id=grant_id,
        case_id=case.case_id,
        lineage_key=case.lineage_key,
        commons_id=case.authority_id,
        obligation_id=record.obligation_id,
        claimant=grant_claimant,
        cap_amount=str(cap),
        authorized_voters=ordered_yes,
        interval_round=interval_round,
        granted_at_ts=as_of_ts,
        used_in_round=None,
        expired=False,
        status="active",
        invalidation_reason=None,
        original_yes_voters=ordered_yes,
        original_no_voters=ordered_no,
        eligible_no_voters=ordered_no,
        authorized_decision_ids=bound_decs,
        authority_scope=bound_scope,
        attributed_amount="0",
        ballot_history=(init_ballot,),
    )




def revalidate_emergency_preservation(
    *,
    case: SG07ReviewCase,
    grant: EmergencyPreservationGrant,
    emergency_roster: Sequence[str],
    emergency_cap_fraction: Fraction,
    votes: Sequence[PanelVote],
    as_of_ts: int,
    last_committed_round: int,
    live_stakeholders: Collection[str],
    effective_pre_lapse_amount: Fraction,
    authorized_decision_ids: Sequence[str],
    authority_scope: Sequence[str],
    all_case_records: Sequence[SG07PanelRecord] = (),
    requested_cap: Optional[Fraction] = None,
    appointments: Optional[Sequence[PanelAppointment]] = None,
    quorum: int = 2,
    faults: StageGFaults = StageGFaults(),
) -> EmergencyPreservationGrant:
    if case.status == "closed":
        raise SG07Error(f"SG07 case {case.case_id!r} is already closed")
    if grant.status != "invalidated_scope_change" or grant.used_in_round is not None:
        raise SG07Error(
            f"only an unused scope-invalidated grant may be revalidated (status={grant.status!r}, used_in_round={grant.used_in_round!r})"
        )
    if grant.interval_round != last_committed_round + 1:
        raise ValueError(
            f"grant interval_round {grant.interval_round} is no longer the next unsettled round ({last_committed_round + 1})"
        )
    ordered_roster = tuple(dict.fromkeys(m.strip() for m in emergency_roster if isinstance(m, str) and m.strip()))
    if not ordered_roster:
        raise SG07Error("emergency_roster is empty; fail closed with no ad-hoc emergency authority")

    case_makers: Set[str] = set()
    for r in all_case_records:
        case_makers |= set(r.all_seats)
        if r.attested_by:
            case_makers.add(r.attested_by)
    barred = set(case.barred_actors) | case_makers | set(live_stakeholders)
    eligible_ordered = tuple(m for m in ordered_roster if m not in barred)
    if len(eligible_ordered) < max(2, quorum):
        raise SG07Error(
            f"fewer than {max(2, quorum)} independent members available in emergency_roster for {case.case_id!r}"
        )
    merits = evaluate_sg07_merits_panel(
        votes, eligible_ordered, barred=barred, appointments=appointments, quorum=quorum, faults=faults
    )
    if not merits.approved:
        raise SG07Error(f"emergency preservation revalidation failed: {merits.reason}")

    new_max = min(_frac(grant.cap_amount), Fraction(effective_pre_lapse_amount) * Fraction(emergency_cap_fraction))
    if case.frozen_pre_lapse_amount is not None:
        new_max = min(new_max, _frac(case.frozen_pre_lapse_amount) * Fraction(emergency_cap_fraction))
    cap = new_max if requested_cap is None else min(Fraction(requested_cap), new_max)
    if cap <= 0:
        raise SG07Error("revalidated emergency preservation cap must be positive")

    yes_set = set(merits.yes_voters)
    no_set = set(merits.no_voters)
    ordered_yes = tuple(m for m in eligible_ordered if m in yes_set)
    ordered_no = tuple(m for m in eligible_ordered if m in no_set)
    new_decs = tuple(sorted(set(authorized_decision_ids)))
    new_scope = tuple(sorted(set(authority_scope)))

    if faults.sg07_overwrite_original_ballot_on_revalidation:
        return replace(
            grant,
            cap_amount=str(cap),
            authorized_voters=ordered_yes,
            granted_at_ts=as_of_ts,
            expired=False,
            status="active",
            invalidation_reason=None,
            original_yes_voters=ordered_yes,
            original_no_voters=ordered_no,
            eligible_no_voters=ordered_no,
            authorized_decision_ids=new_decs,
            authority_scope=new_scope,
            attributed_amount="0",
            ballot_history=(
                EmergencyBallotRecord(
                    kind="revalidation",
                    seq=1,
                    yes_voters=ordered_yes,
                    no_voters=ordered_no,
                    recused_voters=merits.recused_voters,
                    authority_scope=new_scope,
                    authorized_decision_ids=new_decs,
                    cap_amount=str(cap),
                    interval_round=grant.interval_round,
                    voted_at_ts=as_of_ts,
                ),
            ),
        )

    # Seed ballot_history from original issuance fields if upgrading a pre-RC7 grant row
    prior_history = grant.ballot_history
    if not prior_history:
        prior_history = (
            EmergencyBallotRecord(
                kind="initial",
                seq=1,
                yes_voters=grant.original_yes_voters if grant.original_yes_voters else grant.authorized_voters,
                no_voters=grant.original_no_voters if grant.original_no_voters else grant.eligible_no_voters,
                recused_voters=(),
                authority_scope=grant.authority_scope,
                authorized_decision_ids=grant.authorized_decision_ids,
                cap_amount=grant.cap_amount,
                interval_round=grant.interval_round,
                voted_at_ts=grant.granted_at_ts,
            ),
        )
    new_ballot = EmergencyBallotRecord(
        kind="revalidation",
        seq=len(prior_history) + 1,
        yes_voters=ordered_yes,
        no_voters=ordered_no,
        recused_voters=merits.recused_voters,
        authority_scope=new_scope,
        authorized_decision_ids=new_decs,
        cap_amount=str(cap),
        interval_round=grant.interval_round,
        voted_at_ts=as_of_ts,
    )
    return replace(
        grant,
        cap_amount=str(cap),
        authorized_voters=ordered_yes,
        granted_at_ts=as_of_ts,
        expired=False,
        status="active",
        invalidation_reason=None,
        # original_yes_voters and original_no_voters remain strictly immutable!
        eligible_no_voters=ordered_no,
        authorized_decision_ids=new_decs,
        authority_scope=new_scope,
        attributed_amount="0",
        ballot_history=prior_history + (new_ballot,),
    )


def _build_authority_overlays(
    tree: HolonTree,
    auth: SharedAuthority,
    records: Mapping[str, SG07PanelRecord],
    cases: Mapping[str, SG07ReviewCase],
    grants: Mapping[str, EmergencyPreservationGrant],
    as_of_ts: int,
    faults: StageGFaults,
):
    orig_effective = auth.effective
    orig_viability = auth.viability

    if faults.sg07_skip_effective_overlay:
        return orig_effective, orig_viability

    lapsed_rec_by_id: Dict[str, SG07PanelRecord] = {
        r.decision_id: r for r in records.values()
        if r.decision_kind == "recognition" and r.authority_id == auth.commons_id and r.lapsed_since_round is not None
    }
    lapsed_via_by_id: Dict[str, SG07PanelRecord] = {
        r.decision_id: r for r in records.values()
        if r.decision_kind == "viability" and r.authority_id == auth.commons_id and r.lapsed_since_round is not None
    }

    def overlaid_effective(need_class: NeedClass, obligation_id: str, round_num: int) -> Optional[RecognitionDecision]:
        made = [
            d for d in reversed(auth._by_slot.get((need_class, obligation_id), ()))
            if d.status is RecognitionStatus.RECOGNIZED and d.round_num <= round_num
        ]
        if not made:
            return None

        if need_class is NeedClass.PRESERVATION:
            top = made[0]
            lrec = lapsed_rec_by_id.get(top.decision_id)
            if lrec is None:
                return top
            case = cases.get(lrec.case_id or "")
            if faults.sg07_ignore_round_stop_during_grant_delivery:
                hard_stopped = (
                    case is not None
                    and case.status != "closed"
                    and (case.status == "hard_stop_withheld" or as_of_ts >= case.alt_deadline_ts)
                )
            else:
                hard_stopped = (
                    case is not None
                    and case.status != "closed"
                    and (
                        case.provisional_ended
                        or case.status in ("hard_stop_withheld", "emergency_active")
                        or as_of_ts >= case.alt_deadline_ts
                    )
                )
            if hard_stopped:
                grant = next(
                    (
                        g for g in grants.values()
                        if g.case_id == case.case_id
                        and g.obligation_id == obligation_id
                        and not g.expired
                        and g.status == "active"
                        and g.interval_round == round_num
                    ),
                    None,
                )
                if grant is not None:
                    if not faults.sg07_skip_emergency_scope_check_at_delivery:
                        scope_ok, _actual_scope = emergency_grant_scope_valid(tree, grant)
                        if not scope_ok:
                            return None
                    cap = _frac(grant.cap_amount)
                    if faults.sg07_ignore_emergency_beneficiary_binding:
                        return replace(top, amount=min(top.amount, cap), floor=min(top.floor, cap))
                    if grant.authorized_decision_ids:
                        bound_dec = next(
                            (
                                d for d in made
                                if d.decision_id in grant.authorized_decision_ids
                                and d.claimant == grant.claimant
                            ),
                            None,
                        )
                        if bound_dec is not None:
                            return replace(bound_dec, amount=min(bound_dec.amount, cap), floor=min(bound_dec.floor, cap))
                        return None
                    if top.claimant == grant.claimant:
                        return replace(top, amount=min(top.amount, cap), floor=min(top.floor, cap))
                    return None
                return None

            cap_amt = _frac(lrec.pre_lapse_amount) if lrec.pre_lapse_amount is not None else top.amount
            cap_flr = _frac(lrec.pre_lapse_floor) if lrec.pre_lapse_floor is not None else top.floor
            prior_indep = next((d for d in made[1:] if d.decision_id not in lapsed_rec_by_id), None)
            if prior_indep is not None and prior_indep.claimant != top.claimant:
                single_cap = min(cap_amt, prior_indep.amount)
                if faults.sg07_clear_lapse_on_conflicted_replacement:
                    return top
                return replace(prior_indep, amount=single_cap, floor=min(prior_indep.floor, single_cap))
            return replace(top, amount=min(top.amount, cap_amt), floor=min(top.floor, cap_flr))

        if need_class is NeedClass.OPERATING:
            top = made[0]
            if top.decision_id in lapsed_rec_by_id:
                return None
            return top

        best: Optional[RecognitionDecision] = None
        cap: Optional[Fraction] = None
        for d in made:
            if d.claimant != made[0].claimant:
                break
            if d.reassessment:
                if d.decision_id in lapsed_rec_by_id and faults.sg07_drop_lapsed_reassessment_cap:
                    continue
                cap = d.amount if cap is None else min(cap, d.amount)
            elif not d.lapsed(round_num):
                if d.decision_id in lapsed_rec_by_id:
                    continue
                amount = d.amount if cap is None else min(cap, d.amount)
                if best is None or amount > best.amount:
                    best = replace(d, amount=amount)
        return best

    def overlaid_viability(
        claimant: Tuple[str, str], stated_minimum: Fraction, round_num: int
    ) -> Tuple[Viability, Fraction]:
        if faults.sg07_keep_lapsed_viability_complement or not lapsed_via_by_id:
            return orig_viability(claimant, stated_minimum, round_num)
        recognized = auth.entitlement(claimant, round_num)
        for g in reversed(auth.findings):
            if (g.claimant, g.stated_minimum, g.recognized) == (claimant, stated_minimum, recognized) and g.round_num <= round_num:
                if g.finding_id in lapsed_via_by_id:
                    return Viability.UNCERTAIN, Fraction(0)
                return g.viability, g.complement
        return Viability.UNCERTAIN, Fraction(0)

    return overlaid_effective, overlaid_viability


def _build_sanction_overlay(
    sanc_engine: Any,
    node_id: str,
    records: Mapping[str, SG07PanelRecord],
    faults: StageGFaults,
):
    orig_active = sanc_engine.is_sanction_active
    if faults.sg07_skip_effective_overlay:
        return orig_active

    lapsed_issue_ids = {
        r.decision_id for r in records.values()
        if r.decision_kind == "sanction"
        and r.authority_id == node_id
        and r.lapsed_since_round is not None
        and r.superseded_by_record_id is None
    }
    if not lapsed_issue_ids:
        return orig_active

    def overlaid_is_sanction_active(sanction_id: str, current_round: int) -> bool:
        if sanction_id in lapsed_issue_ids:
            return False
        return orig_active(sanction_id, current_round)

    return overlaid_is_sanction_active


@contextmanager
def sg07_effective_context(
    tree: HolonTree,
    records: Mapping[str, SG07PanelRecord],
    cases: Mapping[str, SG07ReviewCase],
    grants: Mapping[str, EmergencyPreservationGrant],
    as_of_ts: int,
    faults: StageGFaults = StageGFaults(),
) -> Iterator[None]:
    patched_auths: List[SharedAuthority] = []
    patched_sancs: List[Any] = []
    try:
        for nid, node in tree.topology.nodes.items():
            if node.authority is not None:
                eff_fn, via_fn = _build_authority_overlays(
                    tree, node.authority, records, cases, grants, as_of_ts, faults
                )
                node.authority.effective = eff_fn  # type: ignore[method-assign]
                node.authority.viability = via_fn  # type: ignore[method-assign]
                patched_auths.append(node.authority)
            sanc = node.governance.sanctions
            s_fn = _build_sanction_overlay(sanc, nid, records, faults)
            if s_fn is not sanc.is_sanction_active:
                sanc.is_sanction_active = s_fn  # type: ignore[method-assign]
                patched_sancs.append(sanc)
        yield
    finally:
        for auth in patched_auths:
            auth.__dict__.pop("effective", None)
            auth.__dict__.pop("viability", None)
        for sanc in patched_sancs:
            sanc.__dict__.pop("is_sanction_active", None)




def compute_emergency_grant_attributions(
    tree: HolonTree,
    inputs: Mapping[str, NodeRoundInput],
    report: Any,
    round_num: int,
    as_of_ts: int,
    *,
    records: Mapping[str, SG07PanelRecord],
    cases: Mapping[str, SG07ReviewCase],
    grants: Mapping[str, EmergencyPreservationGrant],
    faults: StageGFaults = StageGFaults(),
) -> Dict[str, Fraction]:
    """Deterministically attribute paid preservation to each active emergency grant (B6).

    Ordinary-first, proportional-emergency-marginal rule:
    - A grant receives a positive attribution ONLY if:
      (1) it is active, unexpired, and bound to `interval_round == round_num`,
      (2) all authorities in `g.authority_scope` sit on the beneficiary's current path,
      (3) the beneficiary filed a claim for `g.obligation_id` that yielded a strictly positive
          marginal counted preservation (`delta = ob_with_grants - ob_without_grants > 0`), and
      (4) the beneficiary's actual paid preservation exceeds ordinary (non-emergency) counted
          preservation (`excess = max(0, paid - ordinary_total) > 0`).
    - When multiple emergency grants for the same beneficiary contribute in a partially funded
      round, `excess` is split proportionally to each grant's positive `delta` (identifier-
      independent and deterministic).
    """
    active_for_round = [
        g for g in grants.values()
        if not g.expired and g.status == "active" and g.interval_round == round_num
    ]
    out: Dict[str, Fraction] = {gid: Fraction(0) for gid in grants}
    if not active_for_round:
        return out

    if faults.sg07_ignore_emergency_beneficiary_binding:
        for g in active_for_round:
            out[g.grant_id] = _frac(g.cap_amount)
        return out

    if faults.sg07_attribute_emergency_use_to_beneficiary_total:
        for g in active_for_round:
            nrep = report.nodes.get(g.claimant[0])
            aw = nrep.awards.get(g.claimant[1]) if nrep is not None else None
            out[g.grant_id] = aw.preservation if aw is not None else Fraction(0)
        return out

    # Group active grants by beneficiary (node_id, entity_id)
    by_beneficiary: Dict[Tuple[str, str], List[EmergencyPreservationGrant]] = {}
    for g in active_for_round:
        by_beneficiary.setdefault(g.claimant, []).append(g)

    for (nid, eid), glist in by_beneficiary.items():
        nrep = report.nodes.get(nid)
        aw = nrep.awards.get(eid) if nrep is not None else None
        paid = aw.preservation if aw is not None else Fraction(0)
        if paid <= 0 or nid not in tree.topology.nodes:
            continue

        x = inputs.get(nid, NodeRoundInput())
        ent = next((e for e in x.entities if e.entity_id == eid), None)
        if ent is None:
            continue

        claims = tree._filed_claims(nid, x)
        auths = tree._shared_authorities(nid)
        if not auths:
            continue
        path_auth_ids = {a.commons_id for a in auths}

        with sg07_effective_context(tree, records, cases, grants, as_of_ts, faults=faults):
            tables_with = [a.counted(nid, claims, round_num, tree.faults) for a in auths]
            counted_with = recognized_by_all(tables_with)

        with sg07_effective_context(tree, records, cases, {}, as_of_ts, faults=faults):
            tables_ord = [a.counted(nid, claims, round_num, tree.faults) for a in auths]
            counted_ord = recognized_by_all(tables_ord)

        ordinary_sum = sum(
            (
                amt for (nc, _oid, e_id, _aid), (amt, _flr) in counted_ord.items()
                if nc is NeedClass.PRESERVATION and e_id == eid
            ),
            Fraction(0),
        )
        ordinary_total = min(Fraction(ent.preservation_cost), ordinary_sum)
        excess = max(Fraction(0), paid - ordinary_total)
        if excess <= 0:
            continue

        deltas: Dict[str, Fraction] = {}
        for g in glist:
            scope_ok, _actual_scope = emergency_grant_scope_valid(tree, g)
            if not scope_ok:
                deltas[g.grant_id] = Fraction(0)
                continue
            key = (NeedClass.PRESERVATION, g.obligation_id, eid, None)
            ob_with = counted_with.get(key, (Fraction(0), Fraction(0)))[0]
            ob_ord = counted_ord.get(key, (Fraction(0), Fraction(0)))[0]
            deltas[g.grant_id] = max(Fraction(0), ob_with - ob_ord)

        total_delta = sum(deltas.values(), Fraction(0))
        if total_delta <= 0:
            continue
        for g in glist:
            dk = deltas[g.grant_id]
            if dk > 0:
                out[g.grant_id] = excess * dk / total_delta

    return out


def migrate_legacy_inventory(
    tree: HolonTree,
    *,
    current_round: int,
    as_of_ts: int,
    external_recipients: Sequence[str],
    records: Dict[str, SG07PanelRecord],
    cases: Dict[str, SG07ReviewCase],
    faults: StageGFaults = StageGFaults(),
) -> Tuple[int, int]:
    added_recs = 0
    opened_cases = 0
    next_r = current_round + 1

    for nid in sorted(tree.topology.nodes):
        node = tree.topology.nodes[nid]
        if node.authority is not None:
            auth = node.authority
            for dec in auth.log:
                rec_id = f"sg07:recognition:{nid}:{dec.decision_id}"
                if rec_id in records:
                    continue
                is_active = dec.status is RecognitionStatus.RECOGNIZED and not dec.lapsed(next_r)
                prov = "verified" if faults.sg07_treat_legacy_unknown_as_clean else "legacy_unverified"
                lineage = f"{dec.need_class.value}:{dec.obligation_id}"
                case_id = None
                dl_ts = alt_ts = due_r = None
                if is_active and not faults.sg07_treat_legacy_unknown_as_clean:
                    case_id = f"sg07_legacy:recognition:{lineage}"
                    dl_ts = as_of_ts + INTERIM_PRIMARY_HOURS
                    alt_ts = as_of_ts + INTERIM_PRIMARY_HOURS + INTERIM_ALTERNATE_HOURS
                    due_r = next_r
                    if case_id not in cases:
                        barred = set(dec.reviewers) | set(tree._stakeholders(nid))
                        primary, alt = _select_recipients(external_recipients, barred)
                        cases[case_id] = SG07ReviewCase(
                            case_id=case_id,
                            lineage_key=lineage,
                            decision_kind="recognition",
                            authority_id=nid,
                            obligation_id=dec.obligation_id,
                            claimant_or_target=dec.claimant,
                            record_ids=(rec_id,),
                            opened_round=current_round,
                            opened_at_ts=as_of_ts,
                            deadline_ts=dl_ts,
                            alt_deadline_ts=alt_ts,
                            due_before_round=due_r,
                            barred_actors=tuple(sorted(barred)),
                            recipient_id=primary,
                            alternate_recipient_id=alt,
                            status="open" if primary is not None else "escalation_unroutable",
                            note="legacy_unverified_migration",
                        )
                        opened_cases += 1
                    else:
                        ec = cases[case_id]
                        cases[case_id] = replace(
                            ec,
                            record_ids=tuple(sorted(set(ec.record_ids) | {rec_id})),
                            barred_actors=tuple(sorted(set(ec.barred_actors) | set(dec.reviewers))),
                        )
                records[rec_id] = SG07PanelRecord(
                    record_id=rec_id,
                    decision_kind="recognition",
                    decision_id=dec.decision_id,
                    authority_id=nid,
                    claimant_or_target=dec.claimant,
                    need_class=dec.need_class.value,
                    obligation_id=dec.obligation_id,
                    all_seats=tuple(dec.reviewers),
                    approving_voters=tuple(dec.reviewers),
                    dissenting_voters=(),
                    recused_voters=(),
                    attested_by="",
                    evidence_digest=dec.evidence_digest,
                    decision_round=dec.round_num,
                    effective_from_round=dec.round_num,
                    valid_through=dec.valid_through,
                    pre_lapse_amount=str(dec.amount),
                    pre_lapse_floor=str(dec.floor),
                    pre_lapse_viability=None,
                    criterion_id=dec.criterion_id,
                    pre_lapse_struck_from=None,
                    lineage_key=lineage,
                    provenance_status=prov,
                    case_id=case_id,
                    deadline_ts=dl_ts,
                    alt_deadline_ts=alt_ts,
                    due_before_round=due_r,
                )
                added_recs += 1

            for g in auth.findings:
                rec_id = f"sg07:viability:{nid}:{g.finding_id}"
                if rec_id in records:
                    continue
                prov = "verified" if faults.sg07_treat_legacy_unknown_as_clean else "legacy_unverified"
                lineage = f"viability:{g.claimant[0]}/{g.claimant[1]}:{g.stated_minimum}"
                case_id = None
                dl_ts = alt_ts = due_r = None
                if not faults.sg07_treat_legacy_unknown_as_clean:
                    case_id = f"sg07_legacy:viability:{lineage}"
                    dl_ts = as_of_ts + INTERIM_PRIMARY_HOURS
                    alt_ts = as_of_ts + INTERIM_PRIMARY_HOURS + INTERIM_ALTERNATE_HOURS
                    due_r = next_r
                    if case_id not in cases:
                        barred = set(g.reviewers) | set(tree._stakeholders(nid))
                        primary, alt = _select_recipients(external_recipients, barred)
                        cases[case_id] = SG07ReviewCase(
                            case_id=case_id,
                            lineage_key=lineage,
                            decision_kind="viability",
                            authority_id=nid,
                            obligation_id=lineage,
                            claimant_or_target=g.claimant,
                            record_ids=(rec_id,),
                            opened_round=current_round,
                            opened_at_ts=as_of_ts,
                            deadline_ts=dl_ts,
                            alt_deadline_ts=alt_ts,
                            due_before_round=due_r,
                            barred_actors=tuple(sorted(barred)),
                            recipient_id=primary,
                            alternate_recipient_id=alt,
                            status="open" if primary is not None else "escalation_unroutable",
                            note="legacy_unverified_migration",
                        )
                        opened_cases += 1
                records[rec_id] = SG07PanelRecord(
                    record_id=rec_id,
                    decision_kind="viability",
                    decision_id=g.finding_id,
                    authority_id=nid,
                    claimant_or_target=g.claimant,
                    need_class=NeedClass.PRESERVATION.value,
                    obligation_id=lineage,
                    all_seats=tuple(g.reviewers),
                    approving_voters=tuple(g.reviewers),
                    dissenting_voters=(),
                    recused_voters=(),
                    attested_by="",
                    evidence_digest=g.basis_digest,
                    decision_round=g.round_num,
                    effective_from_round=g.round_num,
                    valid_through=None,
                    pre_lapse_amount=str(g.recognized),
                    pre_lapse_floor=None,
                    pre_lapse_viability=g.viability.value,
                    criterion_id=None,
                    pre_lapse_struck_from=None,
                    lineage_key=lineage,
                    provenance_status=prov,
                    case_id=case_id,
                    deadline_ts=dl_ts,
                    alt_deadline_ts=alt_ts,
                    due_before_round=due_r,
                )
                added_recs += 1

            for u in auth.rulings:
                rec_id = f"sg07:criterion_ruling:{nid}:{u.ruling_id}"
                if rec_id in records:
                    continue
                prov = "verified" if faults.sg07_treat_legacy_unknown_as_clean else "legacy_unverified"
                lineage = f"criterion:{u.criterion_id}"
                records[rec_id] = SG07PanelRecord(
                    record_id=rec_id,
                    decision_kind="criterion_ruling",
                    decision_id=u.ruling_id,
                    authority_id=nid,
                    claimant_or_target=(u.challenger,),
                    need_class=None,
                    obligation_id=u.criterion_id,
                    all_seats=tuple(u.reviewers),
                    approving_voters=tuple(u.reviewers),
                    dissenting_voters=(),
                    recused_voters=(),
                    attested_by="",
                    evidence_digest=u.basis_digest,
                    decision_round=u.round_num,
                    effective_from_round=u.round_num,
                    valid_through=None,
                    pre_lapse_amount=None,
                    pre_lapse_floor=None,
                    pre_lapse_viability=None,
                    criterion_id=u.criterion_id,
                    pre_lapse_struck_from=auth.criteria[u.criterion_id].struck_from if u.criterion_id in auth.criteria else None,
                    lineage_key=lineage,
                    provenance_status=prov,
                )
                added_recs += 1

        sanc = node.governance.sanctions
        for oid, order in sorted(sanc.orders.items()):
            rec_id = f"sg07:sanction:{nid}:{oid}"
            if rec_id in records:
                continue
            prov = "verified" if faults.sg07_treat_legacy_unknown_as_clean else "legacy_unverified"
            lineage = f"sanction:{nid}:{oid}"
            voters = ()
            for entry in sanc.chain:
                if entry.kind == "sanction_issued" and entry.payload.get("sanction_id") == oid:
                    raw_v = str(entry.payload.get("approving_voters", ""))
                    voters = tuple(v.strip() for v in raw_v.split(",") if v.strip())
                    break
            is_active = order.is_active(next_r)
            case_id = None
            dl_ts = alt_ts = due_r = None
            if is_active and not faults.sg07_treat_legacy_unknown_as_clean:
                case_id = f"sg07_legacy:sanction:{lineage}"
                dl_ts = as_of_ts + INTERIM_PRIMARY_HOURS
                alt_ts = as_of_ts + INTERIM_PRIMARY_HOURS + INTERIM_ALTERNATE_HOURS
                due_r = next_r
                if case_id not in cases:
                    barred = set(voters) | {order.target_id, order.sponsor_id} | set(tree._stakeholders(nid))
                    primary, alt = _select_recipients(external_recipients, barred)
                    cases[case_id] = SG07ReviewCase(
                        case_id=case_id,
                        lineage_key=lineage,
                        decision_kind="sanction",
                        authority_id=nid,
                        obligation_id=oid,
                        claimant_or_target=(order.target_id, order.sponsor_id),
                        record_ids=(rec_id,),
                        opened_round=current_round,
                        opened_at_ts=as_of_ts,
                        deadline_ts=dl_ts,
                        alt_deadline_ts=alt_ts,
                        due_before_round=due_r,
                        barred_actors=tuple(sorted(barred)),
                        recipient_id=primary,
                        alternate_recipient_id=alt,
                        status="open" if primary is not None else "escalation_unroutable",
                        note="legacy_unverified_migration",
                    )
                    opened_cases += 1
            records[rec_id] = SG07PanelRecord(
                record_id=rec_id,
                decision_kind="sanction",
                decision_id=oid,
                authority_id=nid,
                claimant_or_target=(order.target_id, order.sponsor_id),
                need_class=None,
                obligation_id=oid,
                all_seats=voters,
                approving_voters=voters,
                dissenting_voters=(),
                recused_voters=(),
                attested_by="",
                evidence_digest=order.evidence_digest,
                decision_round=order.issued_round,
                effective_from_round=order.issued_round,
                valid_through=order.issued_round + order.ttl_rounds - 1,
                pre_lapse_amount=None,
                pre_lapse_floor=None,
                pre_lapse_viability=None,
                criterion_id=None,
                pre_lapse_struck_from=None,
                lineage_key=lineage,
                provenance_status=prov,
                case_id=case_id,
                deadline_ts=dl_ts,
                alt_deadline_ts=alt_ts,
                due_before_round=due_r,
            )
            added_recs += 1

    return added_recs, opened_cases
