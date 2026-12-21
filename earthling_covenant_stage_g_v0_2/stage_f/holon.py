"""A holon: entities, their Stage B-D governance, an optional commons, and child holons.

The same class serves a leaf, a middle tier and a root. Nothing here knows which tier it is in.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum
from fractions import Fraction
from types import MappingProxyType
from typing import Dict, Iterator, List, Mapping, Optional, Sequence, Tuple

from stage_b.models import AssignmentClaim, EntityRoundInput
from stage_c.drift_detector import DriftDetector
from stage_c.evidence_vault import CommitRevealEvidenceVault
from stage_c.meta_auditor import MetaAuditor
from stage_c.stage_b_bridge import StageBCBridge
from stage_d.sanctions import SanctionEngine
from stage_d.stage_bcd_bridge import StageBCDBridge
from stage_e.capacity_controller import ControllerPolicy
from stage_e.ecology import EcologicalStepResult, EcosystemState
from stage_f.faults import StageFFaults
from stage_f.ledger import canonical_digest
from stage_f.recognition import SharedAuthority, SharedClaim
from stage_f.supply import CommonsPolicy

ZERO = Fraction(0)


def new_governance(config: str = "stage-f") -> StageBCDBridge:
    """A fresh, separate Stage C vault and Stage D sanction engine for one holon."""
    return StageBCDBridge(
        StageBCBridge(CommitRevealEvidenceVault(), MetaAuditor(config), DriftDetector()),
        SanctionEngine(),
    )


@dataclass(frozen=True)
class Commons:
    opening: EcosystemState
    policy: CommonsPolicy


@dataclass(frozen=True)
class Holon:
    """Every unit served inside a holon also consumes one unit of each commons above it.

    A holon without a commons is transparent: it groups its children and changes no award.
    """
    node_id: str
    children: Tuple["Holon", ...] = ()
    commons: Optional[Commons] = None
    governance: StageBCDBridge = field(default_factory=new_governance, compare=False)
    authority: Optional[SharedAuthority] = None

    def __post_init__(self) -> None:
        if not self.node_id or "/" in self.node_id:
            raise ValueError("node_id must be non-empty and contain no '/'")
        if self.commons is not None and self.children and self.authority is None:
            object.__setattr__(self, "authority", SharedAuthority(self.node_id))

    def walk(self) -> Iterator["Holon"]:
        """Children before parents, siblings in canonical order."""
        for child in sorted(self.children, key=lambda c: c.node_id):
            yield from child.walk()
        yield self


@dataclass(frozen=True)
class Topology:
    root_id: str
    order: Tuple[str, ...]                                # children before parents
    nodes: Mapping[str, Holon]
    children: Mapping[str, Tuple[str, ...]]
    paths: Mapping[str, str]
    ancestors: Mapping[str, Tuple[str, ...]]              # self first, root last
    subtree: Mapping[str, frozenset]
    version: str

    @staticmethod
    def of(root: Holon) -> "Topology":
        order = tuple(h.node_id for h in root.walk())
        if len(set(order)) != len(order):
            raise ValueError("node_id must be unique across the whole tree")
        nodes = {h.node_id: h for h in root.walk()}
        children = {i: tuple(sorted(c.node_id for c in h.children)) for i, h in nodes.items()}
        parent = {c: i for i, kids in children.items() for c in kids}
        ancestors: Dict[str, Tuple[str, ...]] = {}
        for i in order:
            chain, at = [i], i
            while at in parent:
                at = parent[at]
                chain.append(at)
            ancestors[i] = tuple(chain)
        subtree = {i: frozenset(j for j in order if i in ancestors[j]) for i in order}
        version = canonical_digest({
            "nodes": [[i, list(children[i]), _commons_terms(nodes[i].commons)] for i in sorted(order)],
            "root": root.node_id,
        })
        return Topology(root.node_id, order, nodes, children,
                        {i: "/" + "/".join(reversed(ancestors[i])) for i in order},
                        ancestors, subtree, version)


def _commons_terms(c: Optional[Commons]) -> Optional[list]:
    if c is None:
        return None
    p, e = c.policy, c.opening
    return [e.carrying_capacity, e.floor, e.reserve_cap, p.conservation_target, p.max_flow,
            p.refill_per_round, p.rise_share, p.partial_exception, p.rule.value, p.fixed_cap]


@dataclass(frozen=True)
class NodeRoundInput:
    entities: Tuple[EntityRoundInput, ...] = ()
    claims: Optional[Tuple[SharedClaim, ...]] = None      # None: one claim per need and assignment
    sponsors: Mapping[str, str] = field(default_factory=dict)
    shock: Fraction = ZERO
    requested_deposit: Fraction = ZERO                    # voluntary, from unused ordinary harvest


# -- demand after this holon's own Stage C and D restrictions -----------------------------------


@dataclass(frozen=True)
class Ask:
    """What one entity can be paid this round, by Stage B class."""
    preservation: Fraction
    operating: Fraction
    extra_operating: Fraction                             # verified operating need above its floor
    discretionary: Fraction
    withheld: Fraction                                    # removed by an active restriction
    indivisible: bool

    @property
    def surplus(self) -> Fraction:
        return self.extra_operating + self.discretionary


def asks_after_restrictions(
    governance: Sequence[StageBCDBridge], round_num: int, entities: Sequence[EntityRoundInput]
) -> Dict[str, Ask]:
    """Mirrors the Stage C/D gating so demand is known before supply is. Settlement reruns the real gate."""
    quarantined, scopes = set(), set()
    for g in governance:
        quarantined |= g.bc_bridge.active_quarantined_assignments(round_num)
        scopes |= g.bc_bridge.active_quarantined_scopes(round_num)
    out: Dict[str, Ask] = {}
    for e in entities:
        paused = any(g.sanctions.is_discretionary_suspended(e.entity_id, round_num) for g in governance)
        operating = extra = withheld = ZERO
        for a in e.assignments:
            if a.assignment_id in quarantined:
                withheld += a.verified_need
                paused = paused or (e.entity_id, a.assignment_id) in scopes
                continue
            operating += min(a.operating_floor, a.verified_need)
            extra += max(ZERO, a.verified_need - a.operating_floor)
        if paused:
            withheld += e.discretionary_need
        out[e.entity_id] = Ask(Fraction(e.preservation_cost), operating, extra,
                               ZERO if paused else Fraction(e.discretionary_need), withheld, e.preservation_indivisible)
    return out


# -- telemetry kept at every level --------------------------------------------------------------


class Breach(str, Enum):
    NONE = "none"
    RECOVERED_DIP = "recovered_dip"                       # below after harvest, back above at close
    SUSTAINED = "sustained"                               # below at both points
    CLOSING_ONLY = "closing_only"                         # an outside shock took it below


@dataclass(frozen=True)
class BreachReport:
    after_harvest: bool
    at_close: bool
    caused_by_harvest: bool

    @property
    def kind(self) -> Breach:
        return {(False, False): Breach.NONE, (True, False): Breach.RECOVERED_DIP,
                (True, True): Breach.SUSTAINED, (False, True): Breach.CLOSING_ONLY}[
                    (self.after_harvest, self.at_close)]

    @staticmethod
    def of(step: EcologicalStepResult, floor: Fraction, faults: StageFFaults = StageFFaults()) -> "BreachReport":
        x, close = step.post_extraction_stock, step.closing_stock
        return BreachReport(
            x < floor and not faults.sample_closing_stock_only,
            close < floor,
            x < min(step.opening_stock, floor),
        )


@dataclass(frozen=True)
class BreachCounters:
    rounds_below_after_harvest: int = 0
    rounds_below_at_close: int = 0
    rounds_with_any_breach: int = 0
    consecutive_low_closes: int = 0

    def plus(self, b: BreachReport) -> "BreachCounters":
        return BreachCounters(
            self.rounds_below_after_harvest + b.after_harvest,
            self.rounds_below_at_close + b.at_close,
            self.rounds_with_any_breach + (b.after_harvest or b.at_close),
            self.consecutive_low_closes + 1 if b.at_close else 0,
        )


class CaseKind(str, Enum):
    TEMPORARY_SHORTAGE = "temporary_shortage"             # preservation short, need within maximum flow
    STANDING_SHORTAGE = "standing_shortage"               # recognized need exceeds maximum flow
    STALL = "stall"                                       # below target and not rising
    ORDER_SET_ASIDE = "order_set_aside"                   # a panel order could not be carried out as written
    WITHHELD = "withheld"                                 # an approved exception cost someone viable preservation
    UNCONFIRMED_MINIMUM = "unconfirmed_minimum"           # is the recognized part of an all-or-nothing need any use?
    REALLOCATION_CUT = "reallocation_cut"                 # an ancestor order cut claimants without an approved exception


SHORTAGES = (CaseKind.TEMPORARY_SHORTAGE, CaseKind.STANDING_SHORTAGE)
REVIEW_DUE_AFTER = ControllerPolicy(ZERO, ZERO).panel_deadline_rounds   # Stage E's own default


@dataclass(frozen=True)
class Case:
    """Opened automatically, reviewed afterwards. An open case never holds up supply or the clock.

    Cases are the single review queue. A case stays in it until a panel completes a review, even if the
    cause has gone away in the meantime. A review covers what had happened when it was completed. If an
    exception is used again afterwards, or a new claim or order comes under an open case, the same case
    goes back in the queue.
    """
    case_id: str
    node_id: str
    kind: CaseKind
    opened_round: int
    last_round: int
    rounds_open: int = 1
    unmet_preservation: Fraction = ZERO
    causes: Tuple[str, ...] = ()                          # the claims or orders it turns on, where those can change
    events: Tuple[int, ...] = ()                          # rounds in which something new came up for review
    acts: Tuple[Tuple[int, str, str], ...] = ()           # round, kind, name: what was decided, and who had a stake in it

    @property
    def due_round(self) -> int:
        """An unconfirmed minimum is expedited: it is due before the next round."""
        return self.due_after(self.opened_round)

    def due_after(self, event_round: int) -> int:
        return event_round + (0 if self.kind in (CaseKind.UNCONFIRMED_MINIMUM, CaseKind.REALLOCATION_CUT) else REVIEW_DUE_AFTER)

    def first_event_after(self, reviewed_through: Optional[int]) -> Optional[int]:
        return next((r for r in self.events if reviewed_through is None or r > reviewed_through), None)

    def continued(self, round_num: int, gap: Fraction, causes: Tuple[str, ...] = (),
                  acts: Tuple[Tuple[str, str], ...] = ()) -> "Case":
        # Each actual cut needs its own review event, even if the same order continues.
        new = self.kind in (CaseKind.WITHHELD, CaseKind.REALLOCATION_CUT) or not set(causes) <= set(self.causes)
        if new:
            events = self.events + (round_num,)
            all_acts = self.acts + tuple((round_num, *a) for a in acts)
        elif self.kind is CaseKind.ORDER_SET_ASIDE and acts and self.events:
            # Keep the single review event and deadline, while retaining stakeholders from every round of the referral.
            events = self.events
            event_round = self.events[-1]
            added = tuple((event_round, *a) for a in acts if (event_round, *a) not in self.acts)
            all_acts = self.acts + added
        else:
            events = self.events
            all_acts = self.acts
        return replace(self, last_round=round_num, rounds_open=self.rounds_open + 1,
                       unmet_preservation=self.unmet_preservation + gap, causes=causes,
                       events=events, acts=all_acts)


def update_cases(
    open_cases: Tuple[Case, ...],
    node_id: str,
    round_num: int,
    seen: Mapping[CaseKind, Fraction],
    faults: StageFFaults = StageFFaults(),
    causes: Mapping[CaseKind, Tuple[str, ...]] = MappingProxyType({}),
    acts: Mapping[CaseKind, Tuple[Tuple[str, str], ...]] = MappingProxyType({}),
) -> Tuple[Tuple[Case, ...], Tuple[Case, ...], Tuple[Case, ...]]:
    """Return (still open, newly opened, closed). One case per kind stays open while its cause lasts."""
    held = {c.kind: c for c in open_cases}
    now: List[Case] = []
    opened: List[Case] = []
    closed: List[Case] = []
    for kind in CaseKind:
        case = held.get(kind)
        if kind not in seen:
            if case is not None:
                closed.append(case)
            continue
        if case is not None and not faults.reopen_shortage_each_round:
            now.append(case.continued(round_num, seen[kind], causes.get(kind, ()), acts.get(kind, ())))
            continue
        if case is not None:
            closed.append(case)
        case = Case(f"{node_id}:{kind.value}:r{round_num}", node_id, kind, round_num, round_num,
                    unmet_preservation=seen[kind], causes=causes.get(kind, ()), events=(round_num,),
                    acts=tuple((round_num, *a) for a in acts.get(kind, ())))
        now.append(case)
        opened.append(case)
    return tuple(now), tuple(opened), tuple(closed)


@dataclass(frozen=True)
class NodeState:
    commons: Optional[EcosystemState]
    breaches: BreachCounters = BreachCounters()
    open_cases: Tuple[Case, ...] = ()
    closed_cases: Tuple[Case, ...] = ()
    rounds_without_full_preservation: int = 0
    withheld_under: Tuple[Tuple[str, Fraction], ...] = ()     # order_id -> what it has cost this holon
    withheld_for_loss: Tuple[Tuple[str, Fraction], ...] = ()  # loss -> cost counted here, not again if counted further in
    shortage_episode: int = 0                                 # increments only after a shortage-free round
