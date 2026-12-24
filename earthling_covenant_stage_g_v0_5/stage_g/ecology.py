"""Stage G v0.5 (SG08): Bounded-uncertainty regrowth envelope & live-stock external replenishment.

Host-only enforcement over frozen Stage A-F v0.25 (all 947 manifest files untouched):
- P1: Exact-Fraction conservative regrowth envelope G_min(x) = alpha * G(x; K) (0 <= alpha <= 1, fixed K)
      applied consistently to both Step 3 (sustains) and Step 4 (Rule A), leaving Stage E ordinary H intact.
- P2: Local Rule A evaluation plus floor_viable = (G_min(floor) >= rise_share * max_flow) telemetry
      (equality passes; no global floor shutoff).
- P3: First-class live-stock external replenishment applied post-weather inside the atomic round close
      via composite effective shock q_eff = q_weather_realized + a, with exact proportional headroom
      allocation and explicit overflow separation. Direct physical reserve aid is deferred fail-closed.
- P4/P5: Audit-anchored sg08_ecology_digest, SG07-parity strict-majority governance with append-only
      ballot history (including failed attempts), original-source continuity on revalidation, implicit
      and explicit unresolved breach quarantine, and unified transactional writer anchor continuity.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, replace
from fractions import Fraction
import hashlib
import hmac
import inspect
from pathlib import Path
import types
from types import MappingProxyType
from typing import Any, Collection, Dict, Iterator, List, Mapping, Optional, Sequence, Set, Tuple

import stage_f.coupling as _sf_coupling
from stage_e.ecology import EcosystemState, piecewise_logistic_growth
from stage_f.coupling import HolonTree
from stage_f.faults import StageFFaults
from stage_f.holon import NodeRoundInput
from stage_f.supply import (
    CommonsFlow,
    CommonsPolicy,
    Source,
    SupplyPlan,
    _ordinary_and_draw,
    plan_supply as _frozen_plan_supply,
    settle as _frozen_settle,
)
from stage_g.codec import canonical_digest_g
from stage_g.faults import StageGFaults
from stage_g.independence import stakeholders_for_node

__all__ = [
    "SG08_SCHEMA_VERSION",
    "SG08_TABLES",
    "PINNED_COUPLING_SHA256",
    "SG08_ATTESTATION_PURPOSES",
    "SG08Error",
    "SG08Attestation",
    "SG08BallotEntry",
    "RegrowthEnvelope",
    "ExternalReplenishment",
    "SG08RoundAccounting",
    "SG08EnvelopeBreach",
    "SG08Anchor",
    "g_min",
    "floor_viability_diagnostic",
    "sustains_under_envelope",
    "largest_harvest_with_rise_under_envelope",
    "plan_supply_under_envelope",
    "compute_rule_a_telemetry",
    "allocate_live_aid_proportionally",
    "compute_sg08_payload_digest",
    "verify_pinned_stage_f_coupling",
    "compute_scope_for_commons",
    "compute_sg08_ecology_digest",
    "sweep_pending_replenishments",
    "sg08_isolated_round_context",
    "ballot_to_dict",
    "dict_to_ballot",
]

ZERO = Fraction(0)
ONE = Fraction(1)
SG08_SCHEMA_VERSION = "sg08_v1"

SG08_TABLES = (
    "sg08_envelopes",
    "sg08_replenishments",
    "sg08_accounting",
    "sg08_breaches",
    "sg08_attestations",
)

PINNED_COUPLING_SHA256 = "77b99cb96c56ff696d700422ee3bfd6c1e06bf0846bc9479d9efd6b5e07a8468"

SG08_ATTESTATION_PURPOSES = frozenset({
    "sg08_relax_envelope",
    "sg08_authorize_replenishment",
    "sg08_revalidate_replenishment",
    "sg08_observe_stock",
    "sg08_resolve_breach",
})


class SG08Error(RuntimeError):
    """Fail-closed SG08 ecology, replenishment, or transactional anchor error."""


@dataclass(frozen=True)
class SG08Attestation:
    attestation_id: str
    principal_id: str
    purpose: str
    physical_id: str
    evidence_digest: str
    payload_digest: str
    attested_round: int
    recorded_at_ts: int
    expires_at_ts: Optional[int] = None


@dataclass(frozen=True)
class SG08BallotEntry:
    kind: str
    seq: int
    yes_voters: Tuple[str, ...]
    no_voters: Tuple[str, ...]
    recused_voters: Tuple[str, ...]
    approved: bool
    reason: str
    scope_digest: str
    cap_or_alpha: str
    voted_at_ts: int


@dataclass(frozen=True)
class RegrowthEnvelope:
    physical_id: str
    node_id: str
    epoch: int
    alpha: str = "1"
    configured: bool = False
    evidence_digest: str = ""
    effective_from_round: int = 0
    revision: int = 0
    quarantined: bool = False
    floor_viable: bool = True
    floor_growth_min: str = "0"
    floor_threshold: str = "0"
    ballot_history: Tuple[SG08BallotEntry, ...] = ()

    @property
    def alpha_frac(self) -> Fraction:
        return Fraction(self.alpha)


@dataclass(frozen=True)
class ExternalReplenishment:
    replenishment_id: str
    physical_id: str
    commons_id: str
    target_pool: str
    source_id: str
    evidence_digest: str
    requested_amount: str
    target_round: int
    scope_digest: str
    authority_scope: Tuple[str, ...]
    subtree_snapshot: Tuple[str, ...]
    authorized_voters: Tuple[str, ...]
    original_yes_voters: Tuple[str, ...]
    original_no_voters: Tuple[str, ...]
    eligible_no_voters: Tuple[str, ...]
    ballot_history: Tuple[SG08BallotEntry, ...]
    status: str = "confirmed"
    credited_amount: str = "0"
    overflow_amount: str = "0"
    executed_round: Optional[int] = None
    invalidation_reason: Optional[str] = None
    authorized_at_ts: int = 0


@dataclass(frozen=True)
class SG08RoundAccounting:
    round_num: int
    commons_id: str
    physical_id: str
    opening_stock: str
    opening_reserve: str
    extraction: str
    post_extraction_stock: str
    nominal_growth: str
    lower_growth_min: str
    envelope_alpha: str
    floor_viable: bool
    floor_growth_min: str
    floor_threshold: str
    ordinary_h: str
    reserve_draw: str
    exception_auth: str
    shortfall: str
    requested_weather: str
    realized_weather: str
    weather_overflow: str
    weather_unavailable_loss: str
    pre_aid_close: str
    pre_aid_breach: bool
    credited_live_aid: str
    aid_overflow: str
    post_aid_close: str
    closing_reserve: str
    composite_shock: str
    aid_receipt_ids: Tuple[str, ...] = ()
    supply_source: str = ""
    rule_a_applicable: bool = False
    rule_a_rise_target: Optional[str] = None
    rule_a_local_margin: Optional[str] = None
    inferred_growth: Optional[str] = None
    observed_close: Optional[str] = None
    breach_recorded: bool = False


@dataclass(frozen=True)
class SG08EnvelopeBreach:
    breach_id: str
    physical_id: str
    commons_id: str
    round_num: int
    observed_close: str
    post_extraction_stock: str
    realized_weather: str
    credited_live_aid: str
    inferred_growth: str
    expected_min_growth: str
    evidence_digest: str
    principal_id: str
    recorded_at_ts: int
    resolved: bool = False


@dataclass(frozen=True)
class SG08Anchor:
    audit_seq: Optional[int]
    audit_hash: Optional[str]
    sg08_audit_seq: Optional[int]
    sg08_audit_hash: Optional[str]
    ecology_digest: Optional[str]
    sg07_ind_digest: Optional[str]
    sg07_att_digest: Optional[str]
    review_bars_digest: Optional[str]
    known_inventory_digest: Optional[str]
    state_digest: Optional[str]
    epoch: int
    round_num: int
    stage_f_head: str


def ballot_to_dict(b: SG08BallotEntry) -> Dict[str, Any]:
    return {
        "kind": b.kind,
        "seq": b.seq,
        "yes_voters": list(b.yes_voters),
        "no_voters": list(b.no_voters),
        "recused_voters": list(b.recused_voters),
        "approved": b.approved,
        "reason": b.reason,
        "scope_digest": b.scope_digest,
        "cap_or_alpha": b.cap_or_alpha,
        "voted_at_ts": b.voted_at_ts,
    }


def dict_to_ballot(d: Mapping[str, Any]) -> SG08BallotEntry:
    return SG08BallotEntry(
        kind=str(d["kind"]),
        seq=int(d["seq"]),
        yes_voters=tuple(d["yes_voters"]),
        no_voters=tuple(d["no_voters"]),
        recused_voters=tuple(d["recused_voters"]),
        approved=bool(d["approved"]),
        reason=str(d["reason"]),
        scope_digest=str(d["scope_digest"]),
        cap_or_alpha=str(d["cap_or_alpha"]),
        voted_at_ts=int(d["voted_at_ts"]),
    )


def g_min(stock: Fraction, carrying_capacity: Fraction, alpha: Fraction) -> Fraction:
    if alpha < ZERO or alpha > ONE:
        raise ValueError(f"alpha must lie in [0, 1], got {alpha}")
    return alpha * piecewise_logistic_growth(stock, carrying_capacity)


def floor_viability_diagnostic(
    eco: EcosystemState,
    policy: CommonsPolicy,
    alpha: Fraction,
    faults: StageGFaults = StageGFaults(),
) -> Tuple[bool, Fraction, Fraction]:
    fg = g_min(eco.floor, eco.carrying_capacity, alpha)
    thresh = policy.rise_share * policy.max_flow
    if faults.sg08_skip_floor_threshold:
        return True, fg, thresh
    return (fg >= thresh), fg, thresh


def sustains_under_envelope(
    eco: EcosystemState,
    policy: CommonsPolicy,
    harvest: Fraction,
    alpha: Fraction,
    faults: StageGFaults = StageGFaults(),
) -> bool:
    left = eco.stock - harvest
    if harvest > policy.max_flow or left < eco.floor:
        return False
    curve_alpha = ONE if faults.sg08_nominal_step3 else alpha
    return g_min(left, eco.carrying_capacity, curve_alpha) >= harvest


def largest_harvest_with_rise_under_envelope(
    eco: EcosystemState,
    policy: CommonsPolicy,
    need: Fraction,
    rise: Fraction,
    alpha: Fraction,
    faults: StageGFaults = StageGFaults(),
) -> Fraction:
    if eco.stock <= eco.floor or need <= 0:
        return ZERO
    s, k = eco.stock, eco.carrying_capacity
    top = min(need, policy.max_flow, s - eco.floor)
    curve_alpha = ONE if faults.sg08_nominal_rule_a else alpha

    def margin(h: Fraction) -> Fraction:
        return g_min(s - h, k, curve_alpha) - h - rise

    if margin(top) >= 0:
        return top
    knots = sorted({ZERO, top} | {s - q for q in (k / 4, k / 2, 3 * k / 4) if 0 < s - q < top})
    for low, high in reversed(list(zip(knots, knots[1:]))):
        at_low, at_high = margin(low), margin(high)
        if at_low >= 0 > at_high:
            return low + (high - low) * at_low / (at_low - at_high)
    return ZERO


def plan_supply_under_envelope(
    eco: EcosystemState,
    policy: CommonsPolicy,
    demand: Fraction,
    envelope: Optional[RegrowthEnvelope],
    stage_f_faults: StageFFaults = StageFFaults(),
    deposit_requested: bool = False,
    faults: StageGFaults = StageGFaults(),
    has_unresolved_breach: bool = False,
) -> SupplyPlan:
    is_quarantined = has_unresolved_breach or (envelope is not None and envelope.quarantined)
    if not is_quarantined and (envelope is None or not envelope.configured):
        return _frozen_plan_supply(eco, policy, demand, stage_f_faults, deposit_requested)

    alpha = envelope.alpha_frac if (envelope is not None and envelope.configured) else ONE
    ordinary, draw = _ordinary_and_draw(eco, policy, demand)
    if stage_f_faults.deposit_blocks_draw and deposit_requested:
        draw = ZERO
    if demand <= ordinary:
        return SupplyPlan(demand, ordinary, ZERO, ZERO, Source.ORDINARY)

    # Preserve the frozen reserve-last comparison before drawing reserve.
    if (
        policy.rule is policy.rule.RESERVE_LAST
        and not is_quarantined
        and sustains_under_envelope(eco, policy, demand, alpha, faults)
    ):
        return SupplyPlan(demand, ordinary, ZERO, demand - ordinary, Source.FULL_EXCEPTION, False)

    if ordinary + draw >= demand:
        return SupplyPlan(demand, ordinary, draw, ZERO, Source.RESERVE)
    if policy.rule not in (policy.rule.STAGE_F, policy.rule.RESERVE_LAST):
        return SupplyPlan(demand, ordinary, draw, ZERO, Source.SHORT)

    if is_quarantined:
        return SupplyPlan(demand, ordinary, draw, ZERO, Source.SHORT)

    if faults.sg08_global_floor_stop:
        viable, _, _ = floor_viability_diagnostic(eco, policy, alpha)
        if not viable:
            return SupplyPlan(demand, ordinary, draw, ZERO, Source.SHORT)

    rest = demand - draw
    if sustains_under_envelope(eco, policy, rest, alpha, faults) and not stage_f_faults.deliver_zero_when_not_full:
        return SupplyPlan(demand, ordinary, draw, rest - ordinary, Source.FULL_EXCEPTION)

    if stage_f_faults.deliver_zero_when_not_full or not policy.partial_exception:
        partial = ZERO
    elif stage_f_faults.harvest_all_that_replaces_itself:
        partial = largest_harvest_with_rise_under_envelope(eco, policy, rest, ZERO, alpha, faults)
    else:
        basis = rest if stage_f_faults.rise_ignores_maximum_flow else min(rest, policy.max_flow)
        partial = largest_harvest_with_rise_under_envelope(
            eco, policy, rest, policy.rise_share * basis, alpha, faults
        )
    if partial > ordinary:
        return SupplyPlan(demand, ordinary, draw, partial - ordinary, Source.PARTIAL_EXCEPTION)
    return SupplyPlan(demand, ordinary, draw, ZERO, Source.SHORT)



def compute_rule_a_telemetry(
    eco: EcosystemState,
    policy: CommonsPolicy,
    demand: Fraction,
    envelope: Optional[RegrowthEnvelope],
    stage_f_faults: StageFFaults = StageFFaults(),
    deposit_requested: bool = False,
    faults: StageGFaults = StageGFaults(),
    has_unresolved_breach: bool = False,
) -> Tuple[bool, Optional[Fraction], Optional[Fraction]]:
    """Return `(rule_a_applicable, rise_target, local_margin)` for P2 audit telemetry.

    When supply planning enters Rule A (Step 3 failed under STAGE_F/RESERVE_LAST and unquarantined),
    evaluates `local_margin = G_min(s - h) - h - rise` at the selected Rule A harvest `h`
    (`partial` when `partial > ordinary`, else `0` on local Rule A collapse).
    Returns `(False, None, None)` whenever Rule A is inapplicable.
    """
    is_quarantined = has_unresolved_breach or (envelope is not None and envelope.quarantined)
    alpha = envelope.alpha_frac if (envelope is not None and envelope.configured) else ONE
    ordinary, draw = _ordinary_and_draw(eco, policy, demand)
    if stage_f_faults.deposit_blocks_draw and deposit_requested:
        draw = ZERO
    if demand <= ordinary or ordinary + draw >= demand:
        return False, None, None
    if policy.rule not in (policy.rule.STAGE_F, policy.rule.RESERVE_LAST):
        return False, None, None
    if policy.rule is policy.rule.RESERVE_LAST and sustains_under_envelope(eco, policy, demand, alpha, faults):
        return False, None, None
    if is_quarantined:
        return False, None, None
    if faults.sg08_global_floor_stop:
        viable, _, _ = floor_viability_diagnostic(eco, policy, alpha)
        if not viable:
            return False, None, None

    rest = demand - draw
    if sustains_under_envelope(eco, policy, rest, alpha, faults) and not stage_f_faults.deliver_zero_when_not_full:
        return False, None, None
    if stage_f_faults.deliver_zero_when_not_full or not policy.partial_exception:
        return False, None, None

    if stage_f_faults.harvest_all_that_replaces_itself:
        rise = ZERO
    else:
        basis = rest if stage_f_faults.rise_ignores_maximum_flow else min(rest, policy.max_flow)
        rise = policy.rise_share * basis
    partial = largest_harvest_with_rise_under_envelope(eco, policy, rest, rise, alpha, faults)
    h_selected = partial if partial > ordinary else ZERO
    curve_alpha = ONE if faults.sg08_nominal_rule_a else alpha
    local_margin = g_min(eco.stock - h_selected, eco.carrying_capacity, curve_alpha) - h_selected - rise
    return True, rise, local_margin


def allocate_live_aid_proportionally(
    eligible_receipts: Sequence[ExternalReplenishment],
    headroom: Fraction,
) -> Dict[str, Tuple[Fraction, Fraction]]:
    if not eligible_receipts:
        return {}
    total_req = sum((Fraction(r.requested_amount) for r in eligible_receipts), ZERO)
    if total_req <= 0 or headroom <= 0:
        return {r.replenishment_id: (ZERO, Fraction(r.requested_amount)) for r in eligible_receipts}
    total_credit = min(total_req, headroom)
    out: Dict[str, Tuple[Fraction, Fraction]] = {}
    for r in eligible_receipts:
        req = Fraction(r.requested_amount)
        cred = total_credit * req / total_req
        out[r.replenishment_id] = (cred, req - cred)
    return out


def compute_sg08_payload_digest(purpose: str, payload: Mapping[str, Any]) -> str:
    if purpose not in SG08_ATTESTATION_PURPOSES:
        raise ValueError(f"invalid SG08 attestation purpose: {purpose!r}")
    return canonical_digest_g({"sg08_payload_v1": True, "purpose": purpose, **dict(payload)})


def verify_pinned_stage_f_coupling() -> None:
    src_path = Path(inspect.getsourcefile(_sf_coupling) or "")
    if not src_path.is_file():
        raise SG08Error("cannot locate stage_f/coupling.py to verify pinned version")
    actual = hashlib.sha256(src_path.read_bytes()).hexdigest()
    if not hmac.compare_digest(actual, PINNED_COUPLING_SHA256):
        raise SG08Error(
            f"stage_f/coupling.py SHA-256 mismatch: expected {PINNED_COUPLING_SHA256}, got {actual}"
        )


def compute_scope_for_commons(tree: HolonTree, commons_id: str) -> Tuple[Tuple[str, ...], Tuple[str, ...], str]:
    if commons_id not in tree.topology.nodes:
        raise SG08Error(f"unknown commons_id: {commons_id!r}")
    subtree = tuple(sorted(tree.topology.subtree[commons_id]))
    auths = tuple(sorted(a.commons_id for a in tree._shared_authorities(commons_id)))
    if not auths and tree.topology.nodes[commons_id].commons is not None:
        auths = (commons_id,)
    sdig = canonical_digest_g({
        "commons_id": commons_id,
        "authority_scope": list(auths),
        "subtree": list(subtree),
    })
    return auths, subtree, sdig


def compute_sg08_ecology_digest(
    envelopes: Mapping[str, RegrowthEnvelope],
    replenishments: Mapping[str, ExternalReplenishment],
    accounting: Mapping[str, SG08RoundAccounting],
    breaches: Mapping[str, SG08EnvelopeBreach],
    attestations: Mapping[str, SG08Attestation],
    physical_ids: Mapping[str, str],
    epoch: int,
    round_num: int,
    stage_f_head: str,
) -> str:
    return canonical_digest_g({
        "sg08_schema_version": SG08_SCHEMA_VERSION,
        "epoch": epoch,
        "round_num": round_num,
        "stage_f_head": stage_f_head,
        "physical_ids": {k: physical_ids[k] for k in sorted(physical_ids)},
        "envelopes": {
            k: {**v.__dict__, "ballot_history": [ballot_to_dict(b) for b in v.ballot_history]}
            for k, v in sorted(envelopes.items())
        },
        "replenishments": {
            k: {
                **v.__dict__,
                "authority_scope": list(v.authority_scope),
                "subtree_snapshot": list(v.subtree_snapshot),
                "authorized_voters": list(v.authorized_voters),
                "original_yes_voters": list(v.original_yes_voters),
                "original_no_voters": list(v.original_no_voters),
                "eligible_no_voters": list(v.eligible_no_voters),
                "ballot_history": [ballot_to_dict(b) for b in v.ballot_history],
            }
            for k, v in sorted(replenishments.items())
        },
        "accounting": {
            k: {**v.__dict__, "aid_receipt_ids": list(v.aid_receipt_ids)}
            for k, v in sorted(accounting.items())
        },
        "breaches": {k: dict(v.__dict__) for k, v in sorted(breaches.items())},
        "attestations": {k: dict(v.__dict__) for k, v in sorted(attestations.items())},
    })


def sweep_pending_replenishments(
    tree: HolonTree,
    stakes: Mapping[str, Collection[str]],
    round_num: int,
    replenishments: Dict[str, ExternalReplenishment],
    *,
    quorum: int = 2,
    faults: StageGFaults = StageGFaults(),
) -> Dict[str, List[ExternalReplenishment]]:
    eligible_by_commons: Dict[str, List[ExternalReplenishment]] = {}
    min_q = max(2, quorum)
    for rid in sorted(replenishments):
        r = replenishments[rid]
        if r.status != "confirmed":
            if faults.sg08_credit_receipt_twice and r.status == "credited":
                eligible_by_commons.setdefault(r.commons_id, []).append(r)
            continue
        if not faults.sg08_ignore_scope_change:
            if r.commons_id not in tree.topology.nodes:
                replenishments[rid] = replace(r, status="invalidated_scope_change", invalidation_reason="commons_missing")
                continue
            _a, _s, cur_sdig = compute_scope_for_commons(tree, r.commons_id)
            if cur_sdig != r.scope_digest:
                replenishments[rid] = replace(
                    r, status="invalidated_scope_change", invalidation_reason="topology_scope_changed"
                )
                continue
        if not faults.sg08_keep_conflicted_vote:
            sh = stakeholders_for_node(tree, r.commons_id, stakes) | {r.source_id}
            latest = next((b for b in reversed(r.ballot_history) if b.approved), None)
            yes_v = latest.yes_voters if latest is not None else r.authorized_voters
            no_v = latest.no_voters if latest is not None else r.eligible_no_voters
            rem_yes = tuple(v for v in yes_v if v not in sh)
            rem_no = tuple(v for v in no_v if v not in sh)
            if len(rem_yes) < min_q or len(rem_yes) <= len(rem_no):
                replenishments[rid] = replace(
                    r,
                    authorized_voters=rem_yes,
                    eligible_no_voters=rem_no,
                    status="invalidated_conflict",
                    invalidation_reason=f"voter_conflict:{len(rem_yes)}_vs_{len(rem_no)}",
                )
                continue
            elif rem_yes != r.authorized_voters or rem_no != r.eligible_no_voters:
                replenishments[rid] = replace(r, authorized_voters=rem_yes, eligible_no_voters=rem_no)

        if r.target_round == round_num:
            eligible_by_commons.setdefault(r.commons_id, []).append(replenishments[rid])
    return eligible_by_commons


@contextmanager
def sg08_isolated_round_context(
    tree: HolonTree,
    *,
    round_num: int,
    epoch: int,
    envelopes: Mapping[str, RegrowthEnvelope],
    physical_ids: Mapping[str, str],
    eligible_aid_by_commons: Mapping[str, Sequence[ExternalReplenishment]],
    accounting_out: Dict[str, SG08RoundAccounting],
    aid_allocations_out: Dict[str, Tuple[Fraction, Fraction]],
    unresolved_breach_phys_ids: Collection[str] = (),
    faults: StageGFaults = StageGFaults(),
) -> Iterator[None]:
    verify_pinned_stage_f_coupling()

    orig_state = tree._state
    commons_nodes = [n for n in tree.topology.order if tree.topology.nodes[n].commons is not None]
    breached_set = set(unresolved_breach_phys_ids)

    id_to_meta: Dict[int, Tuple[str, str, int]] = {}
    new_node_states = dict(orig_state.nodes)
    for n in commons_nodes:
        eco_orig = orig_state.nodes[n].commons
        assert eco_orig is not None
        eco_copy = replace(eco_orig)
        assert id(eco_copy) not in id_to_meta
        phys_id = physical_ids.get(n, f"phys:{n}")
        id_to_meta[id(eco_copy)] = (n, phys_id, epoch)
        new_node_states[n] = replace(orig_state.nodes[n], commons=eco_copy)

    effective_envelopes = dict(envelopes)
    if faults.sg08_swap_equal_commons and len(commons_nodes) >= 2:
        by_val: Dict[EcosystemState, List[str]] = {}
        for n in commons_nodes:
            by_val.setdefault(orig_state.nodes[n].commons, []).append(n)  # type: ignore[arg-type]
        for grp in by_val.values():
            if len(grp) >= 2:
                a_n, b_n = grp[0], grp[1]
                pa, pb = physical_ids.get(a_n, f"phys:{a_n}"), physical_ids.get(b_n, f"phys:{b_n}")
                ea, eb = effective_envelopes.get(pa), effective_envelopes.get(pb)
                if ea is not None:
                    effective_envelopes[pb] = ea
                elif pb in effective_envelopes:
                    effective_envelopes.pop(pb, None)
                if eb is not None:
                    effective_envelopes[pa] = eb
                elif pa in effective_envelopes:
                    effective_envelopes.pop(pa, None)
                break

    planned_seen: Set[int] = set()
    settled_seen: Set[int] = set()
    policies_by_node: Dict[str, CommonsPolicy] = {}
    rule_a_tel_by_node: Dict[str, Tuple[bool, Optional[Fraction], Optional[Fraction]]] = {}

    def _lookup_node(eco_obj: EcosystemState, seen: Set[int], phase: str) -> Tuple[str, str, int]:
        oid = id(eco_obj)
        if oid not in id_to_meta:
            raise SG08Error(f"missing per-invocation eco binding during {phase} (id={oid})")
        if oid in seen:
            raise SG08Error(f"duplicate per-invocation eco binding during {phase} for node {id_to_meta[oid][0]!r}")
        seen.add(oid)
        return id_to_meta[oid]

    def _private_plan_supply(
        eco_obj: EcosystemState,
        policy: CommonsPolicy,
        demand: Fraction,
        sf_faults: StageFFaults = StageFFaults(),
        deposit_requested: bool = False,
    ) -> SupplyPlan:
        nid, phys_id, _ep = _lookup_node(eco_obj, planned_seen, "plan_supply")
        env = effective_envelopes.get(phys_id)
        plan = plan_supply_under_envelope(
            eco_obj,
            policy,
            demand,
            env,
            sf_faults,
            deposit_requested,
            faults,
            has_unresolved_breach=(phys_id in breached_set),
        )
        policies_by_node[nid] = policy
        rule_a_tel_by_node[nid] = compute_rule_a_telemetry(
            eco_obj,
            policy,
            demand,
            env,
            sf_faults,
            deposit_requested,
            faults,
            has_unresolved_breach=(phys_id in breached_set),
        )
        return plan

    def _private_settle(
        eco_obj: EcosystemState,
        plan: SupplyPlan,
        preservation_paid: Fraction,
        other_paid: Fraction,
        deposit: Fraction,
        refill: Fraction,
        shock: Fraction,
        extra_charge: Fraction = ZERO,
        sf_faults: StageFFaults = StageFFaults(),
    ) -> CommonsFlow:
        nid, phys_id, _ep = _lookup_node(eco_obj, settled_seen, "settle")
        env = effective_envelopes.get(phys_id)
        alpha = env.alpha_frac if (env is not None and env.configured) else ONE
        pol = policies_by_node[nid]
        f_viable, f_gmin, f_thresh = floor_viability_diagnostic(eco_obj, pol, alpha, faults)
        ra_app, ra_rise, ra_margin = rule_a_tel_by_node.get(nid, (False, None, None))

        receipts = list(eligible_aid_by_commons.get(nid, ()))
        if not receipts:
            flow = _frozen_settle(
                eco_obj, plan, preservation_paid, other_paid, deposit, refill, shock, extra_charge, sf_faults
            )
            step = flow.step
            accounting_out[nid] = SG08RoundAccounting(
                round_num=round_num,
                commons_id=nid,
                physical_id=phys_id,
                opening_stock=str(step.opening_stock),
                opening_reserve=str(step.opening_reserve),
                extraction=str(step.extraction),
                post_extraction_stock=str(step.post_extraction_stock),
                nominal_growth=str(step.growth),
                lower_growth_min=str(g_min(step.post_extraction_stock, eco_obj.carrying_capacity, alpha)),
                envelope_alpha=str(alpha),
                floor_viable=f_viable,
                floor_growth_min=str(f_gmin),
                floor_threshold=str(f_thresh),
                ordinary_h=str(plan.ordinary),
                reserve_draw=str(step.reserve_draw),
                exception_auth=str(plan.exception),
                shortfall=str(plan.shortfall),
                requested_weather=str(shock),
                realized_weather=str(step.realized_shock),
                weather_overflow=str(step.overflow),
                weather_unavailable_loss=str(step.unavailable_loss),
                pre_aid_close=str(step.closing_stock),
                pre_aid_breach=step.external_floor_breach,
                credited_live_aid="0",
                aid_overflow="0",
                post_aid_close=str(step.closing_stock),
                closing_reserve=str(step.closing_reserve),
                composite_shock=str(step.realized_shock),
                aid_receipt_ids=(),
                supply_source=plan.source.value,
                rule_a_applicable=ra_app,
                rule_a_rise_target=None if ra_rise is None else str(ra_rise),
                rule_a_local_margin=None if ra_margin is None else str(ra_margin),
            )
            return flow

        beyond = max(ZERO, preservation_paid - plan.ordinary)
        if plan.reserve_before_exception:
            draw = min(plan.reserve_draw, beyond)
        else:
            draw = max(ZERO, beyond - plan.exception)
        used = preservation_paid + other_paid + extra_charge
        if sf_faults.count_draw_twice:
            used += draw
        j = deposit + refill
        extraction = used - draw + j
        x_post = eco_obj.stock - extraction
        k = eco_obj.carrying_capacity
        g_nom = piecewise_logistic_growth(x_post, k)
        y_pre_weather = x_post + g_nom

        if faults.sg08_net_before_clipping:
            total_req = sum((Fraction(r.requested_amount) for r in receipts), ZERO)
            q_eff = shock + total_req
            flow = _frozen_settle(
                eco_obj, plan, preservation_paid, other_paid, deposit, refill, q_eff, extra_charge, sf_faults
            )
            w_raw = y_pre_weather + shock
            w = max(ZERO, min(k, w_raw))
            q_weather_realized = w - y_pre_weather
            a_total = max(ZERO, flow.closing.stock - w)
            allocs = allocate_live_aid_proportionally(receipts, a_total)
            w_overflow = max(ZERO, w_raw - k)
            w_unavail = max(ZERO, -w_raw)
            a_overflow = sum((ov for _cred, ov in allocs.values()), ZERO)
        else:
            w_raw = y_pre_weather + shock
            if w_raw < ZERO:
                w = ZERO
                w_unavail = -w_raw
                w_overflow = ZERO
            elif w_raw > k:
                w = k
                w_unavail = ZERO
                w_overflow = w_raw - k
            else:
                w = w_raw
                w_unavail = ZERO
                w_overflow = ZERO
            q_weather_realized = w - y_pre_weather
            headroom = k - w
            allocs = allocate_live_aid_proportionally(receipts, headroom)
            a_total = sum((cred for cred, _ov in allocs.values()), ZERO)
            a_overflow = sum((ov for _cred, ov in allocs.values()), ZERO)
            q_eff = q_weather_realized + a_total
            flow = _frozen_settle(
                eco_obj, plan, preservation_paid, other_paid, deposit, refill, q_eff, extra_charge, sf_faults
            )
            assert flow.closing.stock == w + a_total, f"composite close mismatch: {flow.closing.stock} != {w + a_total}"
            assert flow.step.conservation_holds(), "Stage E conservation failed on composite step!"

        for rid, pair in allocs.items():
            aid_allocations_out[rid] = pair

        step = flow.step
        accounting_out[nid] = SG08RoundAccounting(
            round_num=round_num,
            commons_id=nid,
            physical_id=phys_id,
            opening_stock=str(step.opening_stock),
            opening_reserve=str(step.opening_reserve),
            extraction=str(step.extraction),
            post_extraction_stock=str(step.post_extraction_stock),
            nominal_growth=str(step.growth),
            lower_growth_min=str(g_min(step.post_extraction_stock, k, alpha)),
            envelope_alpha=str(alpha),
            floor_viable=f_viable,
            floor_growth_min=str(f_gmin),
            floor_threshold=str(f_thresh),
            ordinary_h=str(plan.ordinary),
            reserve_draw=str(step.reserve_draw),
            exception_auth=str(plan.exception),
            shortfall=str(plan.shortfall),
            requested_weather=str(shock),
            realized_weather=str(q_weather_realized),
            weather_overflow=str(w_overflow),
            weather_unavailable_loss=str(w_unavail),
            pre_aid_close=str(w),
            pre_aid_breach=(w < eco_obj.floor),
            credited_live_aid=str(a_total),
            aid_overflow=str(a_overflow),
            post_aid_close=str(step.closing_stock),
            closing_reserve=str(step.closing_reserve),
            composite_shock=str(step.realized_shock),
            aid_receipt_ids=tuple(sorted(r.replenishment_id for r in receipts)),
            supply_source=plan.source.value,
            rule_a_applicable=ra_app,
            rule_a_rise_target=None if ra_rise is None else str(ra_rise),
            rule_a_local_margin=None if ra_margin is None else str(ra_margin),
        )
        return flow

    priv_globals = dict(HolonTree._prepare.__globals__)
    priv_globals["plan_supply"] = _private_plan_supply
    priv_globals["settle"] = _private_settle
    priv_prepare_fn = types.FunctionType(
        HolonTree._prepare.__code__,
        priv_globals,
        HolonTree._prepare.__name__,
        HolonTree._prepare.__defaults__,
        HolonTree._prepare.__closure__,
    )

    def _bound_prepare(r_num: int, inps: Mapping[str, NodeRoundInput], txn: str, digest: str):
        res = priv_prepare_fn(tree, r_num, inps, txn, digest)
        expected_ids = set(id_to_meta)
        if planned_seen != expected_ids:
            raise SG08Error(
                f"unused/mismatched plan_supply bindings: expected={len(expected_ids)}, seen={len(planned_seen)}"
            )
        if settled_seen != expected_ids:
            raise SG08Error(
                f"unused/mismatched settle bindings: expected={len(expected_ids)}, seen={len(settled_seen)}"
            )
        return res

    tree._state = replace(orig_state, nodes=MappingProxyType(new_node_states))
    tree.__dict__["_prepare"] = _bound_prepare
    succeeded = False
    try:
        yield
        succeeded = True
    finally:
        tree.__dict__.pop("_prepare", None)
        if not succeeded:
            tree._state = orig_state
