"""Lossless canonical JSON codec and immutable host records for Stage G v0.1.

Preserves exact Fraction arithmetic, Enum identities, MappingProxyType/tuple/
frozenset/set/non-string-key dict distinctions, and an explicit allowlist of
Stage B-G dataclasses without pickle or arbitrary class instantiation.
"""
from __future__ import annotations

from dataclasses import dataclass, fields, is_dataclass
from enum import Enum
from fractions import Fraction
import hashlib
import hmac
import json
from types import MappingProxyType
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Type

from stage_b.models import (
    AdmissionRecord,
    AssignmentClaim,
    AssignmentGap,
    EntityRoundInput,
    FaultConfig,
    NeedClass,
    RoundAllocationResult,
    StandingRecord,
)
from stage_b.verification import (
    NeedSubmission,
    PanelFindings,
    PanelVote,
    RenewalClockState,
    RenewalTimelineInput,
    VerificationFaultConfig,
    VerifierProfile,
)
from stage_c.drift_detector import DriftFaultConfig, DriftSignal
from stage_c.evidence_vault import (
    ChainCheckpoint,
    ChainedRecord,
    FrictionReceipt,
    GateStatus,
    ReviewAction,
    SealedProbe,
    VaultFaultConfig,
)
from stage_c.meta_auditor import MetaAuditFaultConfig, VerifierAction
from stage_c.stage_b_bridge import BridgedRoundReport
from stage_d.appeals import AppealFaultConfig, EvidenceBundle, PanelDecision
from stage_d.restitution import RestitutionFaultConfig, RestitutionRecord
from stage_d.sanctions import (
    SanctionChainRecord,
    SanctionFaultConfig,
    SanctionOrder,
    SanctionTier,
)
from stage_d.stage_bcd_bridge import StageBCDRoundReport
from stage_e.ecology import EcologicalStepResult, EcologyFaultConfig, EcosystemState
from stage_f.attribution import Transfer
from stage_f.causation import Finding, Witness
from stage_f.coupling import (
    Award,
    CompletedReview,
    Continuity,
    ContinuityException,
    EffectApproval,
    Evidence,
    HolonTree,
    LossAmendment,
    LossRecord,
    NodeReport,
    PanelOrder,
    RoundReport,
    TreeState,
    Withdrawal,
)
from stage_f.faults import StageFFaults
from stage_f.holon import (
    Ask,
    Breach,
    BreachCounters,
    BreachReport,
    Case,
    CaseKind,
    NodeRoundInput,
    NodeState,
)
from stage_f.ledger import LedgerRecord, RootCheckpoint
from stage_f.recognition import (
    Criterion,
    CriterionRuling,
    RecognitionDecision,
    RecognitionStatus,
    SharedAuthority,
    SharedClaim,
    SharedEvidence,
    Viability,
    ViabilityFinding,
)
from stage_f.supply import CommonsFlow, CommonsPolicy, Source, SupplyPlan, SupplyRule
from stage_g.faults import StageGFaults

HOST_MODEL_VERSION = "stage_g_v0.1"
GENESIS = "0" * 64
SNAPSHOT_FORMAT = "stage_g_tree_snapshot_v1"
CHECKPOINT_FORMAT = "stage_g_root_checkpoint_v1"
_TAG = "__g__"

__all__ = [
    "HOST_MODEL_VERSION",
    "GENESIS",
    "SNAPSHOT_FORMAT",
    "CHECKPOINT_FORMAT",
    "CodecError",
    "ReferralTrigger",
    "ReferralStatus",
    "ReferralRecord",
    "AckRecord",
    "HostAuditEntry",
    "canonical_digest_g",
    "make_audit_entry",
    "verify_audit_chain",
    "encode_value",
    "decode_value",
    "dumps",
    "loads",
    "snapshot_tree",
    "restore_tree",
]


class CodecError(ValueError):
    """Raised when an unsupported, unregistered, or malformed object is encoded or decoded."""


class ReferralTrigger(str, Enum):
    PANEL_EXHAUSTED = "panel_exhausted"
    COMPUTATIONAL_OVERFLOW = "computational_overflow"
    ORDER_SET_ASIDE_REVIEW = "order_set_aside_review"
    INDEPENDENCE_LAPSED_REVIEW = "independence_lapsed_review"


class ReferralStatus(str, Enum):
    PENDING_DISPATCH = "pending_dispatch"
    DISPATCHED = "dispatched"
    ACKNOWLEDGED = "acknowledged"
    ESCALATION_UNROUTABLE = "escalation_unroutable"


@dataclass(frozen=True)
class ReferralRecord:
    """Durable host referral record created atomically on panel exhaustion or >12 overflow."""
    referral_id: str
    case_id: str
    node_id: str
    trigger: ReferralTrigger
    as_of_round: int
    due_after_round: int
    barred_snapshot: Tuple[str, ...]
    recipient_id: Optional[str]
    status: ReferralStatus
    referral_digest: str


@dataclass(frozen=True)
class AckRecord:
    """Digest-bound receipt acknowledgment from an independent external recipient."""
    ack_id: str
    referral_id: str
    referral_digest: str
    recipient_id: str
    acknowledged_round: int
    note: str
    ack_digest: str


@dataclass(frozen=True)
class HostAuditEntry:
    """Hash-chained Stage G host audit record covering commits, referrals, acks, and recovery."""
    seq: int
    prev_hash: str
    kind: str
    round_num: Optional[int]
    payload: Mapping[str, Any]
    entry_hash: str


_ENUM_CLASSES: Tuple[Type[Enum], ...] = (
    NeedClass,
    GateStatus,
    ReviewAction,
    SanctionTier,
    SupplyRule,
    Source,
    RecognitionStatus,
    Viability,
    Breach,
    CaseKind,
    Continuity,
    ReferralTrigger,
    ReferralStatus,
)

_DATACLASS_TYPES: Tuple[Type[Any], ...] = (
    # Stage B
    FaultConfig,
    StandingRecord,
    AdmissionRecord,
    AssignmentClaim,
    EntityRoundInput,
    AssignmentGap,
    RoundAllocationResult,
    VerificationFaultConfig,
    NeedSubmission,
    VerifierProfile,
    RenewalTimelineInput,
    RenewalClockState,
    PanelFindings,
    PanelVote,
    # Stage C
    VaultFaultConfig,
    SealedProbe,
    FrictionReceipt,
    ChainedRecord,
    ChainCheckpoint,
    MetaAuditFaultConfig,
    VerifierAction,
    DriftFaultConfig,
    DriftSignal,
    BridgedRoundReport,
    # Stage D
    AppealFaultConfig,
    EvidenceBundle,
    PanelDecision,
    RestitutionFaultConfig,
    RestitutionRecord,
    SanctionFaultConfig,
    SanctionOrder,
    SanctionChainRecord,
    StageBCDRoundReport,
    # Stage E
    EcologyFaultConfig,
    EcosystemState,
    EcologicalStepResult,
    # Stage F
    StageFFaults,
    CommonsPolicy,
    SupplyPlan,
    CommonsFlow,
    SharedClaim,
    SharedEvidence,
    RecognitionDecision,
    Criterion,
    CriterionRuling,
    ViabilityFinding,
    NodeRoundInput,
    Ask,
    BreachReport,
    BreachCounters,
    Case,
    NodeState,
    LedgerRecord,
    RootCheckpoint,
    Transfer,
    Witness,
    Finding,
    Award,
    NodeReport,
    RoundReport,
    TreeState,
    ContinuityException,
    LossAmendment,
    Evidence,
    LossRecord,
    EffectApproval,
    Withdrawal,
    PanelOrder,
    CompletedReview,
    # Stage G
    StageGFaults,
    ReferralRecord,
    AckRecord,
    HostAuditEntry,
)


def _qualname(cls: Type[Any]) -> str:
    return f"{cls.__module__}.{cls.__name__}"


ENUM_REGISTRY: Mapping[str, Type[Enum]] = MappingProxyType({_qualname(c): c for c in _ENUM_CLASSES})
TYPE_REGISTRY: Mapping[str, Type[Any]] = MappingProxyType({_qualname(c): c for c in _DATACLASS_TYPES})


def _sort_key(encoded_item: Any) -> str:
    return json.dumps(encoded_item, sort_keys=True, separators=(",", ":"))


def encode_value(value: Any) -> Any:
    """Convert a supported Python / Stage B-G value into a lossless JSON-serializable structure."""
    if isinstance(value, Enum):
        qname = _qualname(type(value))
        if qname not in ENUM_REGISTRY:
            raise CodecError(f"unregistered enum type: {qname}")
        return {_TAG: "enum", "cls": qname, "v": encode_value(value.value)}
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        raise CodecError(f"floating-point values are forbidden in exact Stage G persistence: {value!r}")
    if isinstance(value, Fraction):
        return {_TAG: "frac", "n": value.numerator, "d": value.denominator}
    if is_dataclass(value) and not isinstance(value, type):
        qname = _qualname(type(value))
        if qname not in TYPE_REGISTRY:
            raise CodecError(f"unregistered dataclass type: {qname}")
        return {
            _TAG: "dc",
            "cls": qname,
            "f": {f.name: encode_value(getattr(value, f.name)) for f in fields(value)},
        }
    if isinstance(value, tuple):
        return {_TAG: "tuple", "items": [encode_value(v) for v in value]}
    if isinstance(value, list):
        return [encode_value(v) for v in value]
    if isinstance(value, frozenset):
        items = [encode_value(v) for v in value]
        items.sort(key=_sort_key)
        return {_TAG: "frozenset", "items": items}
    if isinstance(value, set):
        items = [encode_value(v) for v in value]
        items.sort(key=_sort_key)
        return {_TAG: "set", "items": items}
    if isinstance(value, MappingProxyType):
        items = [[encode_value(k), encode_value(v)] for k, v in value.items()]
        items.sort(key=lambda pair: _sort_key(pair[0]))
        return {_TAG: "proxy", "items": items}
    if isinstance(value, dict):
        if all(isinstance(k, str) and k != _TAG for k in value):
            return {k: encode_value(value[k]) for k in sorted(value)}
        items = [[encode_value(k), encode_value(v)] for k, v in value.items()]
        items.sort(key=lambda pair: _sort_key(pair[0]))
        return {_TAG: "dict", "items": items}
    raise CodecError(f"unsupported value type for Stage G codec: {type(value)!r}")


def decode_value(data: Any) -> Any:
    """Reconstruct exact Python / Stage B-G values from an encoded JSON structure."""
    if data is None or isinstance(data, (bool, int, str)):
        return data
    if isinstance(data, float):
        raise CodecError(f"unexpected float in persisted JSON: {data!r}")
    if isinstance(data, list):
        return [decode_value(v) for v in data]
    if not isinstance(data, dict):
        raise CodecError(f"unexpected JSON container type: {type(data)!r}")

    if _TAG not in data:
        return {k: decode_value(v) for k, v in data.items()}

    tag = data[_TAG]
    if tag == "frac":
        n, d = data.get("n"), data.get("d")
        if isinstance(n, bool) or isinstance(d, bool) or not isinstance(n, int) or not isinstance(d, int) or d <= 0:
            raise CodecError(f"malformed Fraction payload: {data!r}")
        return Fraction(n, d)
    if tag == "enum":
        qname = data.get("cls")
        if qname not in ENUM_REGISTRY:
            raise CodecError(f"unknown enum class: {qname!r}")
        try:
            return ENUM_REGISTRY[qname](decode_value(data.get("v")))
        except ValueError as exc:
            raise CodecError(f"invalid enum value for {qname}: {data.get('v')!r}") from exc
    if tag == "dc":
        qname = data.get("cls")
        if qname not in TYPE_REGISTRY:
            raise CodecError(f"unknown dataclass type: {qname!r}")
        raw_fields = data.get("f")
        if not isinstance(raw_fields, dict):
            raise CodecError(f"malformed dataclass fields for {qname}")
        cls = TYPE_REGISTRY[qname]
        expected = {f.name for f in fields(cls)}
        if set(raw_fields) != expected:
            raise CodecError(f"field mismatch for {qname}: got {sorted(raw_fields)}, expected {sorted(expected)}")
        kwargs = {name: decode_value(val) for name, val in raw_fields.items()}
        return cls(**kwargs)
    if tag == "tuple":
        items = data.get("items")
        if not isinstance(items, list):
            raise CodecError("malformed tuple payload")
        return tuple(decode_value(v) for v in items)
    if tag == "frozenset":
        items = data.get("items")
        if not isinstance(items, list):
            raise CodecError("malformed frozenset payload")
        return frozenset(decode_value(v) for v in items)
    if tag == "set":
        items = data.get("items")
        if not isinstance(items, list):
            raise CodecError("malformed set payload")
        return {decode_value(v) for v in items}
    if tag == "proxy":
        items = data.get("items")
        if not isinstance(items, list):
            raise CodecError("malformed MappingProxyType payload")
        return MappingProxyType({decode_value(k): decode_value(v) for k, v in items})
    if tag == "dict":
        items = data.get("items")
        if not isinstance(items, list):
            raise CodecError("malformed dict payload")
        return {decode_value(k): decode_value(v) for k, v in items}
    raise CodecError(f"unknown codec tag: {tag!r}")


def dumps(value: Any) -> str:
    """Serialize any supported object to deterministic canonical JSON."""
    return json.dumps(encode_value(value), sort_keys=True, separators=(",", ":"))


def loads(text: str) -> Any:
    """Deserialize canonical JSON back into exact typed Python / Stage B-G values."""
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise CodecError(f"invalid JSON: {exc}") from exc
    return decode_value(raw)


def canonical_digest_g(value: Any) -> str:
    """SHA-256 hex digest of the canonical Stage G encoding of `value`."""
    return hashlib.sha256(dumps(value).encode("utf-8")).hexdigest()


def _audit_hash(
    seq: int,
    prev_hash: str,
    kind: str,
    round_num: Optional[int],
    payload: Mapping[str, Any],
) -> str:
    body = dumps([HOST_MODEL_VERSION, seq, prev_hash, kind, round_num, payload])
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def make_audit_entry(
    prev: Optional[HostAuditEntry],
    kind: str,
    round_num: Optional[int],
    payload: Mapping[str, Any],
) -> HostAuditEntry:
    """Append a tamper-evident hash-chained Stage G host audit record."""
    if not kind or not kind.strip():
        raise ValueError("audit entry kind must be non-empty")
    seq = prev.seq + 1 if prev is not None else 1
    prev_hash = prev.entry_hash if prev is not None else GENESIS
    frozen = MappingProxyType(dict(payload))
    entry_hash = _audit_hash(seq, prev_hash, kind, round_num, frozen)
    return HostAuditEntry(seq, prev_hash, kind, round_num, frozen, entry_hash)


def verify_audit_chain(entries: Sequence[HostAuditEntry]) -> List[str]:
    """Recompute every entry hash in the host audit chain; empty list means valid."""
    problems: List[str] = []
    prev_hash = GENESIS
    for idx, entry in enumerate(entries, start=1):
        here = f"host audit entry {idx}"
        if entry.seq != idx or entry.prev_hash != prev_hash:
            problems.append(f"{here}: broken sequence or prev_hash")
        digest = _audit_hash(entry.seq, entry.prev_hash, entry.kind, entry.round_num, entry.payload)
        if not hmac.compare_digest(digest, entry.entry_hash):
            problems.append(f"{here}: entry_hash mismatch")
        prev_hash = digest
    return problems


def _snapshot_authority(auth: SharedAuthority) -> Dict[str, Any]:
    return {
        "commons_id": auth.commons_id,
        "quorum": auth.quorum,
        "log": list(auth.log),
        "sealed_through": auth._sealed_through,
        "findings": list(auth.findings),
        "rulings": list(auth.rulings),
        "criteria": dict(auth.criteria),
        "faults": auth.faults,
    }


def _restore_authority(auth: SharedAuthority, data: Mapping[str, Any]) -> None:
    if auth.commons_id != data["commons_id"] or auth.quorum != data["quorum"]:
        raise CodecError(
            f"SharedAuthority identity mismatch: expected ({auth.commons_id!r}, {auth.quorum}), "
            f"got ({data['commons_id']!r}, {data['quorum']})"
        )
    auth.log = list(data["log"])
    auth._by_slot = {}
    auth._slots_of = {}
    for dec in auth.log:
        slot = (dec.need_class, dec.obligation_id)
        auth._by_slot.setdefault(slot, []).append(dec)
        auth._slots_of.setdefault(dec.claimant, {})[slot] = None
    auth._sealed_through = data["sealed_through"]
    auth.findings = list(data["findings"])
    auth.rulings = list(data["rulings"])
    auth.criteria = dict(data["criteria"])
    auth.faults = data["faults"]


def _snapshot_governance(gov: Any) -> Dict[str, Any]:
    bc = gov.bc_bridge
    vault = bc.vault
    aud = bc.auditor
    det = bc.detector
    sanc = gov.sanctions
    rest = sanc.restitution
    return {
        "vault": {
            "faults": vault.faults,
            "probes": dict(vault._probes),
            "receipts": dict(vault.receipts),
            "chain": list(vault.chain),
        },
        "auditor": {
            "active_config_hash": aud.active_config_hash,
            "max_timeout_rate": aud.max_timeout_rate,
            "max_overturn_rate": aud.max_overturn_rate,
            "min_samples": aud.min_samples,
            "min_appealed_samples": aud.min_appealed_samples,
            "faults": aud.faults,
            "actions": list(aud.actions),
            "seen_action_ids": set(aud._seen_action_ids),
            "frozen_verifiers": dict(aud.frozen_verifiers),
        },
        "detector": {
            "tau_mad": det.tau_mad,
            "cusum_slack": det.cusum_slack,
            "epsilon_inv": det.epsilon_inv,
            "max_sync_ratio": det.max_sync_ratio,
            "min_collusion_steps": det.min_collusion_steps,
            "faults": det.faults,
            "cusum": dict(det._cusum),
        },
        "bc_bridge": {
            "observed_event_ids": set(bc._observed_event_ids),
            "observed_drift_rounds": dict(bc._observed_drift_rounds),
        },
        "sanctions": {
            "sanction_faults": sanc.sanction_faults,
            "appeal_faults": sanc.appeal_faults,
            "orders": dict(sanc.orders),
            "chain": list(sanc.chain),
            "incident_orders": dict(sanc._incident_orders),
            "digest_orders": dict(sanc._digest_orders),
            "incident_restitution_assessed": dict(sanc._incident_restitution_assessed),
            "digest_restitution_assessed": dict(sanc._digest_restitution_assessed),
            "restitution": {
                "max_penalty_multiplier": rest.max_penalty_multiplier,
                "faults": rest.faults,
                "escrow_balances": dict(rest.escrow_balances),
                "sponsor_restitution_debt": dict(rest.sponsor_restitution_debt),
                "records": dict(rest.records),
            },
        },
    }


def _restore_governance(gov: Any, data: Mapping[str, Any]) -> None:
    bc = gov.bc_bridge
    vdata = data["vault"]
    bc.vault.faults = vdata["faults"]
    bc.vault._probes = dict(vdata["probes"])
    bc.vault.receipts = dict(vdata["receipts"])
    bc.vault.chain = list(vdata["chain"])

    adata = data["auditor"]
    bc.auditor.active_config_hash = adata["active_config_hash"]
    bc.auditor.max_timeout_rate = adata["max_timeout_rate"]
    bc.auditor.max_overturn_rate = adata["max_overturn_rate"]
    bc.auditor.min_samples = adata["min_samples"]
    bc.auditor.min_appealed_samples = adata["min_appealed_samples"]
    bc.auditor.faults = adata["faults"]
    bc.auditor.actions = list(adata["actions"])
    bc.auditor._seen_action_ids = set(adata["seen_action_ids"])
    bc.auditor.frozen_verifiers = dict(adata["frozen_verifiers"])

    ddata = data["detector"]
    bc.detector.tau_mad = ddata["tau_mad"]
    bc.detector.cusum_slack = ddata["cusum_slack"]
    bc.detector.epsilon_inv = ddata["epsilon_inv"]
    bc.detector.max_sync_ratio = ddata["max_sync_ratio"]
    bc.detector.min_collusion_steps = ddata["min_collusion_steps"]
    bc.detector.faults = ddata["faults"]
    bc.detector._cusum = dict(ddata["cusum"])

    bdata = data["bc_bridge"]
    bc._observed_event_ids = set(bdata["observed_event_ids"])
    bc._observed_drift_rounds = dict(bdata["observed_drift_rounds"])

    sdata = data["sanctions"]
    sanc = gov.sanctions
    sanc.sanction_faults = sdata["sanction_faults"]
    sanc.appeal_faults = sdata["appeal_faults"]
    sanc.orders = dict(sdata["orders"])
    sanc.chain = list(sdata["chain"])
    sanc._incident_orders = dict(sdata["incident_orders"])
    sanc._digest_orders = dict(sdata["digest_orders"])
    sanc._incident_restitution_assessed = dict(sdata["incident_restitution_assessed"])
    sanc._digest_restitution_assessed = dict(sdata["digest_restitution_assessed"])

    rdata = sdata["restitution"]
    sanc.restitution.max_penalty_multiplier = rdata["max_penalty_multiplier"]
    sanc.restitution.faults = rdata["faults"]
    sanc.restitution.escrow_balances = dict(rdata["escrow_balances"])
    sanc.restitution.sponsor_restitution_debt = dict(rdata["sponsor_restitution_debt"])
    sanc.restitution.records = dict(rdata["records"])


def snapshot_tree(tree: HolonTree) -> Dict[str, Any]:
    """Capture complete HolonTree state, RoundReport, decision journals, and node side-state."""
    authorities: Dict[str, Any] = {}
    governance: Dict[str, Any] = {}
    for node_id in sorted(tree.topology.nodes):
        holon = tree.topology.nodes[node_id]
        if holon.authority is not None:
            authorities[node_id] = _snapshot_authority(holon.authority)
        governance[node_id] = _snapshot_governance(holon.governance)
    return {
        "format": SNAPSHOT_FORMAT,
        "topology_version": tree.topology.version,
        "root_id": tree.topology.root_id,
        "faults": tree.faults,
        "state": tree.state,
        "orders": list(tree.orders),
        "reviews": list(tree.reviews),
        "losses": dict(tree.losses),
        "approvals": list(tree.approvals),
        "withdrawals": dict(tree.withdrawals),
        "authorities": authorities,
        "governance": governance,
    }


def restore_tree(tree: HolonTree, snapshot: Mapping[str, Any]) -> None:
    """Restore a freshly constructed HolonTree of identical topology from a decoded snapshot."""
    if snapshot.get("format") != SNAPSHOT_FORMAT:
        raise CodecError(f"unsupported snapshot format: {snapshot.get('format')!r}")
    if snapshot.get("topology_version") != tree.topology.version:
        raise CodecError(
            f"topology_version mismatch: snapshot has {snapshot.get('topology_version')!r}, "
            f"tree has {tree.topology.version!r}"
        )
    if snapshot.get("root_id") != tree.topology.root_id:
        raise CodecError(f"root_id mismatch: {snapshot.get('root_id')!r} != {tree.topology.root_id!r}")

    node_ids = set(tree.topology.nodes)
    if set(snapshot["governance"]) != node_ids:
        raise CodecError("snapshot governance nodes do not match tree topology")
    expected_auths = {nid for nid, h in tree.topology.nodes.items() if h.authority is not None}
    snap_auths = set(snapshot["authorities"])
    if not snap_auths.issubset(node_ids):
        raise CodecError("snapshot authority nodes do not match tree topology")
    for nid in snap_auths - expected_auths:
        from stage_f.recognition import SharedAuthority
        q = int(snapshot["authorities"][nid].get("quorum", 2))
        object.__setattr__(tree.topology.nodes[nid], "authority", SharedAuthority(nid, quorum=q))

    tree.faults = snapshot["faults"]
    tree.orders = list(snapshot["orders"])
    tree.reviews = list(snapshot["reviews"])
    tree.losses = dict(snapshot["losses"])
    tree.approvals = list(snapshot["approvals"])
    tree.withdrawals = dict(snapshot["withdrawals"])
    for nid, adata in snapshot["authorities"].items():
        _restore_authority(tree.topology.nodes[nid].authority, adata)  # type: ignore[arg-type]
    for nid, gdata in snapshot["governance"].items():
        _restore_governance(tree.topology.nodes[nid].governance, gdata)
    tree._state = snapshot["state"]
