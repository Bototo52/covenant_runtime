"""Shared-commons coupling: allocation across a tree of holons, emergencies, and the atomic round.

Round protocol
    1. Freeze inputs, topology, shocks and active restrictions. Nothing is written yet.
    2. Each commons works out, children first, how much recognized preservation it can supply.
    3. Work out the automatic division of preservation across the whole tree. Apply panel orders only
       where, taken together, they can be carried out as written, and hand on whatever supply they leave
       unless an independently reviewed exception keeps it back. Then refill reserves, pay operating
       claims, then surplus, by verified size wherever surplus is scarce.
    4. Settle each holon's own share through the real Stage B-C-D gate and compare.
    5. Build every ledger record, then publish the whole round with one assignment.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum
from fractions import Fraction
from types import MappingProxyType
from typing import Any, Callable, Collection, Dict, FrozenSet, List, Mapping, Optional, Sequence, Tuple

from stage_b.allocation import allocate_round
from stage_b.models import EntityRoundInput
from stage_b.verification import PanelVote
from stage_d.appeals import evaluate_sanction_panel
from stage_e.capacity_controller import (
    CapacityBudget,
    ControllerPolicy,
    resolve_ecological_emergency,
)
from stage_f.faults import StageFFaults
from stage_f.holon import (
    SHORTAGES,
    Ask,
    BreachReport,
    CaseKind,
    Case,
    Holon,
    NodeRoundInput,
    NodeState,
    Topology,
    asks_after_restrictions,
    update_cases,
)
from stage_f.ledger import LedgerRecord, RootCheckpoint, canonical_digest, make_record, verify_records
from stage_f import causation
from stage_f.orders import Division, Orders, Standing
from stage_f.recognition import (
    EntityKey,
    SharedAuthority,
    SharedClaim,
    Viability,
    apply_recognition,
    by_assignment,
    default_claims,
    qualified,
    recognized_by_all,
    surplus_bounds,
    surplus_waiting_by_obligation,
    vote_terms,
)
from stage_f.routes import equal_obligation_fill
from stage_f.supply import CommonsFlow, Source, SupplyPlan, plan_supply, refill_amount, settle

ZERO, ONE = Fraction(0), Fraction(1)
Stakes = Mapping[str, Collection[str]]              # holon -> everyone named with a claimant there
Decision = Tuple[str, str, int]                     # what was decided, for which loss, approval or order, and which of several
CUTS = (CaseKind.WITHHELD, CaseKind.REALLOCATION_CUT)  # cases that record a cut, which someone independent must review


def _panel_seats(votes: Sequence[PanelVote]) -> Tuple[str, ...]:
    """Every member and alternate seated on a panel, whether approving, dissenting, or conflicted."""
    return tuple(sorted({n.strip() for v in votes for n in (v.member_id, v.alternate_id) if n and n.strip()}))


class InvariantError(RuntimeError):
    """The engine caught itself breaking a rule. Never raised for bad input."""


# -- allocation under nested limits ----------------------------------------------------------------


def proportional_fill(
    asks: Mapping[EntityKey, Fraction],
    groups: Sequence[Tuple[Collection[EntityKey], Fraction]],
) -> Dict[EntityKey, Fraction]:
    """Raise everyone's paid share of their ask together. Stop a group when its limit binds; the rest go on.

    With one limit this is exactly Stage B's proportional rule. Capacity one group cannot use stays
    available to the others, and a group whose limit never binds has no effect.
    """
    award = {k: ZERO for k in asks}
    active = {k for k, v in asks.items() if v > 0}
    slack = [limit for _, limit in groups]
    share = ZERO
    while active:
        weights = [sum((asks[k] for k in keys if k in active), ZERO) for keys, _ in groups]
        rise = ONE - share
        for w, left in zip(weights, slack):
            if w > 0:
                rise = min(rise, left / w)
        for k in active:
            award[k] += asks[k] * rise
        slack = [left - w * rise for left, w in zip(slack, weights)]
        share += rise
        if share == ONE:
            break
        for (keys, _), w, left in zip(groups, weights, slack):
            if w > 0 and left == 0:
                active -= set(keys)
    return award


def equal_fill(
    asks: Mapping[EntityKey, Fraction],
    groups: Sequence[Tuple[Collection[EntityKey], Fraction]],
) -> Dict[EntityKey, Fraction]:
    """Raise everyone by the same amount, not the same share, so that asking for more gains nothing."""
    award = {k: ZERO for k in asks}
    active = {k for k, v in asks.items() if v > 0}
    slack = [limit for _, limit in groups]
    while active:
        sizes = [sum(1 for k in keys if k in active) for keys, _ in groups]
        rise = min(asks[k] - award[k] for k in active)
        for size, left in zip(sizes, slack):
            if size:
                rise = min(rise, left / size)
        for k in active:
            award[k] += rise
        slack = [left - size * rise for left, size in zip(slack, sizes)]
        active = {k for k in active if award[k] < asks[k]}
        for (keys, _), size, left in zip(groups, sizes, slack):
            if size and left == 0:
                active -= set(keys)
    return award


def preservation_fill(
    asks: Mapping[EntityKey, Fraction],
    indivisible: Collection[EntityKey],
    groups: Sequence[Tuple[Collection[EntityKey], Fraction]],
    stated_minimum: Mapping[EntityKey, Fraction] = MappingProxyType({}),
) -> Dict[EntityKey, Fraction]:
    """Stage B step 1 when everything fits; Stage E's preauthorized triage when it does not.

    Where preservation resources are insufficient, demonstrated continuity takes precedence over
    uncertain continuity: verified viable preservation (smallest whole first, then divisible) is
    served before unconfirmed preservation (smallest stated whole first, then divisible).
    """
    if all(sum((asks[k] for k in keys), ZERO) <= limit for keys, limit in groups):
        return dict(asks)
    slack = [limit for _, limit in groups]
    award = {k: ZERO for k in asks}

    def fill_tier(tier_keys: Collection[EntityKey]) -> None:
        whole = sorted((k for k in tier_keys if k in indivisible and asks[k] > 0),
                       key=lambda k: (stated_minimum.get(k, asks[k]), k[1], k[0]))
        for k in whole:
            mine = [i for i, (keys, _) in enumerate(groups) if k in keys]
            if all(asks[k] <= slack[i] for i in mine):
                award[k] = asks[k]
                for i in mine:
                    slack[i] -= asks[k]
        parts = {k: asks[k] for k in tier_keys if k not in indivisible}
        if parts:
            got_parts = proportional_fill(parts, [([k for k in keys if k in parts], left)
                                                  for (keys, _), left in zip(groups, slack)])
            for k, v in got_parts.items():
                award[k] = v
                if v > 0:
                    for i, (keys, _) in enumerate(groups):
                        if k in keys:
                            slack[i] -= v

    verified_keys = {k for k in asks if k not in stated_minimum}
    unconfirmed_keys = {k for k in asks if k in stated_minimum}
    fill_tier(verified_keys)
    if unconfirmed_keys:
        fill_tier(unconfirmed_keys)
    return award


# -- records of one round ----------------------------------------------------------------------------


class Continuity(str, Enum):
    """Whether what was delivered actually preserves the claimant, as far as anyone has established."""
    NOT_NEEDED = "not_needed"
    MET = "met"
    PARTLY_MET = "partly_met"                   # a divisible need, part of it delivered
    UNCONFIRMED = "unconfirmed"                 # delivered, but nobody knows yet whether it is enough to matter
    UNMET = "unmet"


@dataclass(frozen=True)
class Award:
    """One entity's round. Recognition, entitlement, delivery and preservation are kept apart on purpose."""
    preservation: Fraction                      # delivery
    operating: Fraction
    surplus: Fraction
    preservation_gap: Fraction                  # recognized on every commons above, not delivered
    unrecognized_preservation: Fraction         # claimed locally, not recognized on a shared commons
    withheld: Fraction                          # paused by this holon's own restriction
    recognized: Fraction = ZERO                 # recognition: counted on this round's filing
    entitlement: Fraction = ZERO                # entitlement: on record, whatever was filed or delivered
    continuity: Continuity = Continuity.MET     # preservation
    viability: Optional[Viability] = None       # only for an all-or-nothing need that is partly recognized
    complement: Fraction = ZERO                 # verified supply from elsewhere, counted toward preservation
    redirected: Fraction = ZERO                 # recognized, but shown useless alone, so left for others
    unverified_surplus: Fraction = ZERO         # part of `surplus` paid without a verified size
    standing_intact: bool = True

    @property
    def minimum_unconfirmed(self) -> bool:
        return self.viability is Viability.UNCERTAIN

    @property
    def total(self) -> Fraction:
        return self.preservation + self.operating + self.surplus


@dataclass(frozen=True)
class NodeReport:
    node_id: str
    awards: Mapping[str, Award]
    delivered_total: Fraction                   # everything served in this holon and below
    direct_use: Fraction
    transfers: Mapping[str, Fraction]
    flow: Optional[CommonsFlow]
    breach: Optional[BreachReport]
    stalled: bool
    opened_cases: Tuple[Case, ...]
    open_cases: Tuple[Case, ...]
    deposit_requested: Fraction
    deposit_made: Fraction
    deposit_deferred_reason: Optional[str]
    needs_retrospective_review: bool
    panel_order_applied: Optional[str]
    panel_order_set_aside: Optional[str]
    kept_back: Fraction                         # viable supply withheld under an approved exception
    exception_cost: Fraction                    # viable preservation it cost: kept back, or displaced by an unconfirmed need
    exception_affected: Tuple[Tuple[EntityKey, Fraction], ...]  # who was asked to go short for it, and by how much
    surplus_is_scarce: bool
    record: LedgerRecord
    reallocation_cuts: Tuple[Tuple[str, Fraction, Tuple[str, ...]], ...] = ()


@dataclass(frozen=True)
class RoundReport:
    round_num: int
    transaction_id: str
    nodes: Mapping[str, NodeReport]

    def award(self, node_id: str, entity_id: str) -> Award:
        return self.nodes[node_id].awards[entity_id]


@dataclass(frozen=True)
class TreeState:
    """Immutable. The engine holds one reference to it, so a round is visible entirely or not at all."""
    round_num: Optional[int]
    nodes: Mapping[str, NodeState]
    records: Mapping[str, Tuple[LedgerRecord, ...]]
    input_digest: Optional[str] = None
    transaction_id: Optional[str] = None
    report: Optional[RoundReport] = None
    participants: Mapping[str, frozenset] = MappingProxyType({})    # who had a stake, holon by holon
    lapsed: FrozenSet[Decision] = frozenset()                       # every decision that has ever lost its independence

    def digest(self) -> str:
        return canonical_digest({
            "round": self.round_num,
            "transaction": self.transaction_id,
            "lapsed": [list(d) for d in sorted(self.lapsed)],
            "nodes": {i: [
                None if s.commons is None else [s.commons.stock, s.commons.reserve],
                [s.breaches.rounds_below_after_harvest, s.breaches.rounds_below_at_close,
                 s.breaches.rounds_with_any_breach, s.breaches.consecutive_low_closes],
                [[c.case_id, c.rounds_open, c.unmet_preservation, list(c.causes), list(c.events), [list(a) for a in c.acts]]
                 for c in s.open_cases],
                [c.case_id for c in s.closed_cases],
                [list(w) for w in s.withheld_under],
                [list(w) for w in s.withheld_for_loss],
                s.shortage_episode,
            ] for i, s in self.nodes.items()},
            "heads": {i: [len(r), r[-1].entry_hash if r else None] for i, r in self.records.items()},
        })


@dataclass(frozen=True)
class ContinuityException:
    """The only ground for delivering less preservation than could be delivered.

    An outside source substantiates a loss of continuity, in preservation units, that only holding supply
    back would prevent. A second panel, sharing nobody with the first, reviews it. It has no effect unless
    it cites one loss in the shared register, by `loss_id` or by a document already registered there.
    """
    loss_prevented: Fraction
    finding: str                                # what would be lost, by whom, and why nothing less will do
    evidence_digest: str
    attested_by: str
    independent: bool
    necessary: bool
    review_votes: Tuple[PanelVote, ...]
    review_panel: frozenset
    loss_id: Optional[str] = None

    def terms(self) -> list:
        base = [self.loss_prevented, self.finding, self.evidence_digest, self.attested_by, self.independent,
                self.necessary, vote_terms(self.review_votes), sorted(self.review_panel)]
        if self.loss_id is not None:
            base.append(self.loss_id)
        return base


@dataclass(frozen=True)
class LossAmendment:
    """A separately authorized change to a registered loss. Never restores spent capacity."""
    round_num: int                              # takes effect from this round
    previous_ceiling: Fraction
    new_ceiling: Fraction
    reason: str
    voters: Tuple[str, ...]
    digest: str
    last_round: Optional[int] = None
    seats: Tuple[str, ...] = ()


@dataclass(frozen=True)
class Evidence:
    """One source's word for one document, and everyone who sat on the panel that accepted it."""
    document: str
    source: str
    seats: Tuple[str, ...]


@dataclass(frozen=True)
class LossRecord:
    """One threatened loss in the shared register (Gate v1.3). `ceiling` and `last_round` are the latest filed.

    Settlement never reads those two. It asks `at` for the terms in force in the round being settled.
    """
    loss_id: str
    ceiling: Fraction
    units: str
    finding: str
    evidence: Tuple[Evidence, ...]              # every pairing of a document with a source, in the order filed
    first_round: int
    last_round: Optional[int]
    jurisdiction: str
    voters: Tuple[str, ...]
    registrars: Tuple[str, ...]                 # everyone seated on the registration panel
    digest: str                                 # binds the registration and, in order, every later change
    registered: Tuple[Fraction, Optional[int]]  # the ceiling and last round first approved
    amendments: Tuple[LossAmendment, ...] = ()

    @property
    def evidence_digests(self) -> Tuple[str, ...]:
        return tuple(dict.fromkeys(e.document for e in self.evidence))

    @property
    def attested_by(self) -> str:
        return self.evidence[0].source

    @property
    def attested_sources(self) -> Tuple[str, ...]:
        return tuple(dict.fromkeys(e.source for e in self.evidence))

    @property
    def decisions(self) -> Tuple[Tuple[str, ...], ...]:
        """Who sat on each panel that set terms: the registration first, then each amendment."""
        return (self.registrars, *(a.seats for a in self.amendments))

    @property
    def seats(self) -> Tuple[str, ...]:
        """Everyone who has ever judged this loss: its registration, its evidence or its ceiling."""
        return tuple(sorted(set().union(*self.decisions, *(e.seats for e in self.evidence))))

    def at(self, round_num: int, lapsed: Collection[int] = ()) -> Optional[Tuple[Fraction, Optional[int]]]:
        """The ceiling and last round in force in a given round, or None if there is no authority then.

        The latest decision that has taken effect governs. `lapsed` numbers the `decisions` that have lost
        their independence. They no longer permit anything, but they still limit: a lapsed amendment can
        lower the ceiling or end the loss sooner, never the reverse.
        """
        terms = None if 0 in lapsed else self.registered
        for i, a in enumerate(self.amendments, 1):
            if a.round_num > round_num:
                continue
            if i not in lapsed:
                terms = (a.new_ceiling, a.last_round)
            elif terms is not None:
                ends = [r for r in (terms[1], a.last_round) if r is not None]
                terms = (min(terms[0], a.new_ceiling), min(ends, default=None))
        if terms is None or round_num < self.first_round or (terms[1] is not None and round_num > terms[1]):
            return None
        return terms

    def covers(self, first: int, last: int, lapsed: Collection[int] = ()) -> bool:
        """Whether there is authority in every round from first to last, counting changes already on file."""
        starts = [a.round_num for a in self.amendments if first < a.round_num <= last]
        # Between changes, authority can only run out. So each stretch is covered if its final round is.
        return all(self.at(r, lapsed) is not None for r in (first, *(s - 1 for s in starts), last))

    def widens(self, before: "LossRecord", first: int, last: int, lapsed: Collection[int] = ()) -> bool:
        """Whether this record permits more than `before` did in any round from first to last."""
        turns = {r for a in self.amendments for r in (a.round_num, a.last_round)} | {self.registered[1], self.first_round}
        rounds = {first, last, *(r + d for r in turns if r is not None for d in (0, 1))}
        pairs = [(self.at(r, lapsed), before.at(r, lapsed)) for r in rounds if first <= r <= last]
        return any(new is not None and (old is None or new[0] > old[0]) for new, old in pairs)


@dataclass(frozen=True)
class EffectApproval:
    """One holon's separate approval of what an exception may cost its own claimants (Gate v1.3, Decision 4).

    `most` is how far below the automatic division each named claimant may be taken in a round. Anyone not
    named may lose nothing. The latest approval to have started governs, so a later one with zeros withdraws it.
    """
    approval_id: str
    loss_id: str
    jurisdiction: str
    most: Mapping[EntityKey, Fraction]
    finding: str
    attested_by: str
    first_round: int
    last_round: int
    voters: Tuple[str, ...]
    digest: str
    seats: Tuple[str, ...]                      # everyone seated on the panel, however they voted


@dataclass(frozen=True)
class Withdrawal:
    """A panel takes back an order from `round_num` on. Cuts already made are still reviewed."""
    round_num: int
    reason: str
    voters: Tuple[str, ...]
    digest: str


@dataclass(frozen=True)
class PanelOrder:
    """A panel's written division of one continuing shortage.

    It governs only rounds still to come, only while that same case stays open, and only inside the
    holon whose shortage it is. Supply it leaves goes to unmet needs there by the automatic division,
    unless it carries an exception. If that exception lacks authority in a round, the whole order waits. `digest` binds every term, the reasons and every vote.
    """
    order_id: str
    node_id: str
    case_id: str
    first_round: int
    last_round: int
    allocations: Mapping[EntityKey, Fraction]
    reason: str
    voters: Tuple[str, ...]
    digest: str
    exception: Optional[ContinuityException] = None
    loss_id: Optional[str] = None               # the registered loss its exception draws on, settled when filed
    seats: Tuple[str, ...] = ()                 # all seats on the order panel (including dissenting/conflicted)
    exception_seats: Tuple[str, ...] = ()       # all seats on the exception's second panel
    shortage_episode: int = 0                   # uninterrupted shortage episode for node_id when filed


@dataclass(frozen=True)
class CompletedReview:
    """The record that takes a case out of the review queue."""
    case_id: str
    node_id: str
    completed_after_round: int
    outcome: str
    voters: Tuple[str, ...]
    digest: str


# -- the engine ----------------------------------------------------------------------------------------


class HolonTree:
    """Runs rounds over a fixed topology. Changing membership means starting a new topology version."""

    def __init__(
        self,
        root: Holon,
        faults: StageFFaults = StageFFaults(),
        interrupt: Optional[Callable[[str], None]] = None,
    ) -> None:
        if root.commons is None:
            raise ValueError("the root holon must own a commons")
        self.topology = Topology.of(root)
        self.faults = faults
        self.interrupt = interrupt
        self.orders: List[PanelOrder] = []
        self.reviews: List[CompletedReview] = []
        self.losses: Dict[str, LossRecord] = {}
        self.approvals: List[EffectApproval] = []
        self.withdrawals: Dict[str, Withdrawal] = {}            # order -> when and why it was withdrawn
        nodes = self.topology.nodes
        for h in nodes.values():
            if h.authority is not None:
                h.authority.faults = faults
        self._state = TreeState(
            None,
            MappingProxyType({i: NodeState(h.commons.opening if h.commons else None) for i, h in nodes.items()}),
            MappingProxyType({i: () for i in nodes}),
        )

    # -- public surface --------------------------------------------------------------------------------

    @property
    def state(self) -> TreeState:
        return self._state

    def checkpoint(self) -> RootCheckpoint:
        chain = self._state.records[self.topology.root_id]
        return RootCheckpoint(chain[-1].seq, chain[-1].entry_hash) if chain else RootCheckpoint(0, "0" * 64)

    def problems(self, anchor: RootCheckpoint,
                 records: Optional[Mapping[str, Sequence[LedgerRecord]]] = None) -> List[str]:
        t = self.topology
        return verify_records(records if records is not None else self._state.records, t.children, t.paths,
                              t.root_id, t.version, anchor, self.faults)

    def _find_case(self, case_id: str, open_only: bool) -> Optional[Case]:
        for s in self._state.nodes.values():
            for c in s.open_cases + (() if open_only else s.closed_cases):
                if c.case_id == case_id:
                    return c
        return None

    def _stakeholders(self, node_id: str, stakes: Optional[Stakes] = None) -> set:
        """Everyone with a stake in a holon: by default as of the last round, or as `stakes` says."""
        stakes = self._state.participants if stakes is None else stakes
        inside = self.topology.subtree[node_id]
        return set(inside) | {n for i in inside for n in stakes.get(i, ())}

    # -- continuing independence (Gate v1.3, Amendment 3) ------------------------------------------------
    #
    # Filing and settlement ask the same questions about who may decide. A decision whose makers would fail
    # them in any settled round has lapsed. It stays lapsed after the conflict ends: only a fresh decision
    # by an independent panel can authorize a reduction again.

    def _loss_bar(self, rec: LossRecord, stakes: Optional[Stakes] = None) -> set:
        """Who may not judge this loss: anyone with a stake in its holon, and anyone who has vouched for it."""
        return self._stakeholders(rec.jurisdiction, stakes) | set(rec.attested_sources)

    def _conflicts_in(self, rec: LossRecord, stakes: Optional[Stakes] = None) -> FrozenSet[Decision]:
        """Which decisions about a loss are not independent: those that set its terms, and those that took evidence."""
        bar, stake = self._loss_bar(rec, stakes), self._stakeholders(rec.jurisdiction, stakes)
        terms = {("terms", rec.loss_id, i) for i, seats in enumerate(rec.decisions) if bar.intersection(seats)}
        return frozenset(terms | {("evidence", rec.loss_id, i) for i, e in enumerate(rec.evidence)
                                  if e.source in stake or bar.intersection(e.seats)})

    def _approval_conflicted(self, a: EffectApproval, stakes: Optional[Stakes] = None) -> bool:
        rec = self.losses[a.loss_id]
        bar = self._stakeholders(a.jurisdiction, stakes) | self._stakeholders(rec.jurisdiction, stakes) | set(rec.seats)
        return a.attested_by in bar or bool((bar | set(rec.attested_sources)).intersection(a.seats))

    def _order_conflicted(self, o: PanelOrder, stakes: Optional[Stakes] = None) -> bool:
        rec, stake = self.losses.get(o.loss_id or ""), self._stakeholders(o.node_id, stakes)
        panels = {*o.seats, *(() if self.faults.exception_skips_second_panel else o.exception_seats)}
        if rec is not None:
            stake |= self._stakeholders(rec.jurisdiction, stakes)
            if panels.intersection(rec.attested_sources) or panels.intersection(rec.decisions[0]):
                return True
        return bool(stake.intersection(panels)) or (o.exception is not None and o.exception.attested_by in stake)

    def _lapsed(self, stakes: Optional[Stakes] = None) -> FrozenSet[Decision]:
        """Every decision on file that has ever lost its independence, up to and including the round in hand."""
        return self._state.lapsed.union(
            *(self._conflicts_in(rec, stakes) for rec in self.losses.values()),
            (("approval", a.approval_id, 0) for a in self.approvals if self._approval_conflicted(a, stakes)),
            (("order", o.order_id, 0) for o in self.orders if self._order_conflicted(o, stakes)))

    @staticmethod
    def _without(rec: LossRecord, lapsed: Collection[Decision], own: Collection[str] = ()) -> FrozenSet[int]:
        """Which of a loss's `decisions` may only limit. For an order, that includes any its own panels made."""
        return frozenset(i for i, seats in enumerate(rec.decisions)
                         if ("terms", rec.loss_id, i) in lapsed or not set(own).isdisjoint(seats))

    @staticmethod
    def _vouched(rec: LossRecord, lapsed: Collection[Decision], own: Collection[str] = ()) -> bool:
        """Whether some accepted evidence still stands. Evidence an order's own panels accepted does not count for it."""
        return any(("evidence", rec.loss_id, i) not in lapsed and set(own).isdisjoint(e.seats)
                   for i, e in enumerate(rec.evidence))

    def _terms(self, rec: LossRecord, round_num: int, lapsed: Collection[Decision],
               own: Collection[str] = ()) -> Optional[Tuple[Fraction, Optional[int]]]:
        """The loss's ceiling and last round, counting only decisions that may still permit a reduction."""
        return rec.at(round_num, self._without(rec, lapsed, own)) if self._vouched(rec, lapsed, own) else None

    def _authorize_node(self, node_id: str, votes: Sequence[PanelVote], authorized: Collection[str],
                        also_barred: Collection[str] = ()) -> Tuple[str, ...]:
        """Nobody with a stake in the affected holon may sit, as a member or as anyone's alternate."""
        barred = self._stakeholders(node_id) | set(also_barred)
        # A quorum of eligible voters cannot cure a prohibited seat.
        if barred.intersection(_panel_seats(votes)):
            raise PermissionError("a prohibited member or alternate is seated on the panel")
        panel = evaluate_sanction_panel(node_id, None, votes, authorized)
        if not panel.approved:
            raise PermissionError(f"panel authorization failed: {panel.reason}")
        return panel.approving_voters

    def _authorize(self, case: Case, votes: Sequence[PanelVote], authorized: Collection[str],
                   also_barred: Collection[str] = ()) -> Tuple[str, ...]:
        return self._authorize_node(case.node_id, votes, authorized, also_barred)

    # -- the shared loss register ----------------------------------------------------------------------

    def _next_round(self) -> int:
        return (self._state.round_num or 0) + 1

    def _check_source(self, attested_by: str, independent: bool, holons: Collection[str],
                      *panels: Sequence[PanelVote]) -> str:
        """Whoever substantiates a loss has no stake in any affected holon and no seat on any panel judging it."""
        source = attested_by.strip()
        seats = {n.strip() for votes in panels for v in votes for n in (v.member_id, v.alternate_id) if n}
        if not independent or not source or source in seats.union(*(self._stakeholders(h) for h in holons)):
            raise PermissionError("the loss must be substantiated by someone independent of the case and the panel")
        return source

    @staticmethod
    def _document(digest: str) -> str:
        if not digest or not digest.strip():
            raise ValueError("evidence needs an identified document")
        return digest.strip()

    def _loss_for_digest(self, evidence_digest: str) -> Optional[LossRecord]:
        return next((r for r in self.losses.values() if evidence_digest in r.evidence_digests), None)

    def loss_usage(self, loss_id: str) -> Fraction:
        """Cumulative tree-wide debit already counted against `loss_id`."""
        return sum((dict(s.withheld_for_loss).get(loss_id, ZERO) for s in self._state.nodes.values()), ZERO)

    def register_loss(
        self,
        loss_id: str,
        ceiling: Fraction,
        units: str,
        finding: str,
        evidence_digests: Sequence[str],
        first_round: int,
        jurisdiction: str,
        attested_by: str,
        independent: bool,
        votes: Sequence[PanelVote],
        authorized: Collection[str],
        last_round: Optional[int] = None,
    ) -> LossRecord:
        """Register one canonical threatened loss in the shared register (Gate v1.3)."""
        loss_id = (loss_id or "").strip()
        if not loss_id:
            raise ValueError("loss_id must be non-empty")
        if loss_id in self.losses:
            raise ValueError(f"loss_id {loss_id!r} is already registered; attach evidence or amend it instead")
        ceiling = Fraction(ceiling)
        if ceiling <= 0 or not finding.strip() or not units.strip():
            raise ValueError("a loss record needs positive ceiling, units, and written finding")
        if jurisdiction not in self.topology.nodes:
            raise ValueError(f"unknown jurisdiction {jurisdiction!r}")
        if first_round < self._next_round() or (last_round is not None and last_round < first_round):
            raise ValueError("a loss record can only cover rounds still to come")
        digests = tuple(dict.fromkeys(self._document(d) for d in evidence_digests))
        if not digests:
            raise ValueError("a loss record needs at least one evidence digest")
        for d in digests:
            existing = self._loss_for_digest(d)
            if existing is not None:
                raise ValueError(f"evidence digest {d!r} is already registered under loss_id {existing.loss_id!r}")
        source = self._check_source(attested_by, independent, [jurisdiction], votes)
        voters = self._authorize_node(jurisdiction, votes, authorized, also_barred={source})
        digest = canonical_digest({
            "loss_register": [loss_id, ceiling, units.strip(), finding.strip(), list(digests),
                              first_round, last_round, jurisdiction, source],
            "votes": vote_terms(votes), "authorized": sorted(authorized), "counted": list(voters),
        })
        seats = _panel_seats(votes)
        self.losses[loss_id] = LossRecord(loss_id, ceiling, units.strip(), finding.strip(),
                                          tuple(Evidence(d, source, seats) for d in digests), first_round, last_round,
                                          jurisdiction, voters, seats, digest, (ceiling, last_round))
        return self.losses[loss_id]

    def attach_loss_evidence(
        self,
        loss_id: str,
        evidence_digest: str,
        attested_by: str,
        independent: bool,
        votes: Sequence[PanelVote],
        authorized: Collection[str],
    ) -> LossRecord:
        """Attach a renewed or supplemental evidence digest to an existing loss_id without resetting debits."""
        if loss_id not in self.losses:
            raise ValueError(f"unknown loss_id {loss_id!r}")
        self.losses[loss_id] = self._with_evidence(self.losses[loss_id], evidence_digest, attested_by, independent,
                                                   votes, authorized)
        return self.losses[loss_id]

    def _with_evidence(self, rec: LossRecord, document: str, attested_by: str, independent: bool,
                       votes: Sequence[PanelVote], authorized: Collection[str],
                       also_affected: Collection[str] = (), first_panel: Sequence[PanelVote] = ()) -> LossRecord:
        """The one way a document joins a loss, whether attached directly or with an order. Records nothing."""
        document = self._document(document)
        other = self._loss_for_digest(document)
        if other is not None and other.loss_id != rec.loss_id:
            raise ValueError(f"evidence digest {document!r} is registered under loss_id {other.loss_id!r}")
        source = self._check_source(attested_by, independent, {rec.jurisdiction, *also_affected}, votes, first_panel)
        if source in rec.seats:
            raise PermissionError("nobody who has judged this loss may also vouch for it")
        voters = self._authorize_node(rec.jurisdiction, votes, authorized, also_barred={source, *rec.attested_sources})
        lapsed = self._lapsed()
        if any((e.document, e.source) == (document, source) and ("evidence", rec.loss_id, i) not in lapsed
               for i, e in enumerate(rec.evidence)):
            return rec                                         # the same word for the same document adds nothing
        return replace(rec, evidence=(*rec.evidence, Evidence(document, source, _panel_seats(votes))),
                       digest=canonical_digest({
                           "attach_evidence": [rec.loss_id, document, source, rec.digest],
                           "votes": vote_terms(votes), "authorized": sorted(authorized), "counted": list(voters)}))

    def amend_loss_ceiling(
        self,
        loss_id: str,
        new_ceiling: Fraction,
        reason: str,
        votes: Sequence[PanelVote],
        authorized: Collection[str],
        round_num: Optional[int] = None,
        last_round: Any = ...,
    ) -> LossRecord:
        """Record a separate conflict-free decision changing a loss from `round_num` on, the next round by default.

        Until then the terms already in force stay in force. Cumulative debits are untouched: amending a
        ceiling never restores spent capacity. Nobody who vouched for the loss, or decided what it may cost
        another holon, may also decide how much it may cost in all. Nobody on either panel of an order may
        raise the ceiling it relies on or extend its loss. They may ask an independent panel to.
        """
        if loss_id not in self.losses:
            raise ValueError(f"unknown loss_id {loss_id!r}")
        new_ceiling = Fraction(new_ceiling)
        if new_ceiling <= 0 or not reason.strip():
            raise ValueError("a ceiling amendment needs positive new_ceiling and written reason")
        rec = self.losses[loss_id]
        start = self._next_round() if round_num is None else round_num
        if start < self._next_round():
            raise ValueError("an amendment can only change rounds still to come")
        last = rec.last_round if last_round is ... else last_round
        if last is not None and last < start - 1:
            raise ValueError("an amendment cannot end a loss before the amendment takes effect")
        approvers = {n for a in self.approvals if a.loss_id == loss_id for n in (*a.seats, a.attested_by)}
        voters = self._authorize_node(rec.jurisdiction, votes, authorized, self._loss_bar(rec) | approvers)
        digest = canonical_digest({
            "amend_loss_ceiling": [loss_id, start, rec.ceiling, new_ceiling, last, reason.strip(), rec.digest],
            "votes": vote_terms(votes), "authorized": sorted(authorized), "counted": list(voters),
        })
        amendment = LossAmendment(start, rec.ceiling, new_ceiling, reason.strip(), voters, digest, last,
                                  _panel_seats(votes))
        changed = replace(rec, ceiling=new_ceiling, last_round=last, digest=digest,
                          amendments=(*rec.amendments, amendment))
        lapsed = self._lapsed()
        without = self._without(rec, lapsed)
        for o in self.orders:
            if (o.loss_id == loss_id and ("order", o.order_id, 0) not in lapsed
                    and not {*o.seats, *o.exception_seats}.isdisjoint(amendment.seats)
                    and changed.widens(rec, o.first_round, self._ends(o), without)):
                raise PermissionError(f"nobody on a panel of order {o.order_id!r} may raise the ceiling it relies on or "
                                      "extend its loss; an independent panel must decide")
        self.losses[loss_id] = changed
        return changed

    def approve_effect(
        self,
        loss_id: str,
        jurisdiction: str,
        most: Mapping[EntityKey, Fraction],
        finding: str,
        attested_by: str,
        independent: bool,
        votes: Sequence[PanelVote],
        authorized: Collection[str],
        first_round: int,
        last_round: int,
    ) -> EffectApproval:
        """Record one holon's approval, in advance, of what exceptions for this loss may cost its claimants.

        The panel sits for the affected holon. Nobody from the holon that registered the loss may sit on it,
        nor anyone who has vouched for the loss or judged it.
        """
        if loss_id not in self.losses:
            raise ValueError(f"unknown loss_id {loss_id!r}")
        if jurisdiction not in self.topology.nodes:
            raise ValueError(f"unknown jurisdiction {jurisdiction!r}")
        most = {k: Fraction(v) for k, v in most.items()}
        if not most or any(k[0] != jurisdiction or v < 0 for k, v in most.items()):
            raise ValueError("an approval names claimants of its own holon and how much each may lose")
        if not finding.strip():
            raise ValueError("an approval needs a written finding that this consequence is necessary")
        if first_round < self._next_round() or last_round < first_round:
            raise ValueError("an approval can only cover rounds still to come")
        rec = self.losses[loss_id]
        source = self._check_source(attested_by, independent, {jurisdiction, rec.jurisdiction}, votes)
        if source in rec.seats:
            raise PermissionError("nobody who sat on the loss panel may substantiate an affected holon's approval")
        voters = self._authorize_node(jurisdiction, votes, authorized, self._loss_bar(rec) | {source, *rec.seats})
        name = f"{jurisdiction}:approval{len(self.approvals) + 1}"
        digest = canonical_digest({
            "approve_effect": [name, loss_id, jurisdiction, finding.strip(), source, first_round, last_round],
            "most": [[*k, v] for k, v in sorted(most.items())],
            "votes": vote_terms(votes), "authorized": sorted(authorized), "counted": list(voters),
        })
        self.approvals.append(EffectApproval(name, loss_id, jurisdiction, MappingProxyType(most), finding.strip(),
                                             source, first_round, last_round, voters, digest, _panel_seats(votes)))
        return self.approvals[-1]

    def _approval_for(self, order: PanelOrder, claimant: EntityKey, round_num: int) -> Optional[EffectApproval]:
        """The latest approval to have started. It replaces those before it even after it has ended or lapsed."""
        return next((a for a in reversed(self.approvals) if a.loss_id == order.loss_id and claimant in a.most
                     and a.first_round <= round_num), None)

    def _may_lose(self, order: PanelOrder, claimant: EntityKey, round_num: int, lapsed: Collection[Decision]) -> Fraction:
        """How much the claimant's own holon lets this order's exception cost it in this round."""
        a = self._approval_for(order, claimant, round_num)
        if a is None or round_num > a.last_round or ("approval", a.approval_id, 0) in lapsed:
            return ZERO
        panels = {*order.seats, *order.exception_seats}
        return a.most[claimant] if panels.isdisjoint((*a.seats, a.attested_by)) else ZERO

    # -- panel orders ------------------------------------------------------------------------------------

    def issue_panel_order(
        self,
        order_id: str,
        case_id: str,
        allocations: Mapping[EntityKey, Fraction],
        reason: str,
        votes: Sequence[PanelVote],
        authorized: Collection[str],
        first_round: int,
        last_round: int,
        exception: Optional[ContinuityException] = None,
    ) -> PanelOrder:
        """Record a review of an open shortage. The round that opened it has already been paid."""
        case = self._find_case(case_id, open_only=True)
        if case is None or case.kind not in SHORTAGES:
            raise ValueError("a panel order needs an open shortage case")
        if not reason.strip():
            raise ValueError("a panel order needs written reasons")
        if first_round <= (self._state.round_num or 0) or last_round < first_round:
            raise ValueError("a panel order can only cover rounds still to come")
        if any(o.order_id == order_id for o in self.orders):
            raise ValueError("duplicate order_id")
        inside = self.topology.subtree[case.node_id]
        if any(k[0] not in inside or v < 0 for k, v in allocations.items()):
            raise ValueError("allocations must be non-negative and stay inside the affected holon")
        terms = MappingProxyType({k: Fraction(v) for k, v in allocations.items()})
        voters = self._authorize(case, votes, authorized)
        record = None
        if exception is not None:
            exception, record = self._check_exception(case, exception, votes, voters, first_round, last_round)
        loss_id = None if record is None else record.loss_id
        digest = canonical_digest({
            "order": [order_id, case.node_id, case_id, first_round, last_round, reason.strip()],
            "allocations": [[*k, v] for k, v in sorted(terms.items())],
            "votes": vote_terms(votes), "authorized": sorted(authorized), "counted": list(voters),
            "exception": None if exception is None else exception.terms(), "loss": loss_id})
        exc_seats = _panel_seats(exception.review_votes) if exception is not None else ()
        episode = self._state.nodes[case.node_id].shortage_episode
        order = PanelOrder(order_id, case.node_id, case_id, first_round, last_round, terms, reason.strip(),
                           voters, digest, exception, loss_id, _panel_seats(votes), exc_seats, episode)
        # Everything has been checked. Only now do the register and the orders change.
        if record is not None:
            self.losses[record.loss_id] = record
        self.orders.append(order)
        if self._waiting_since(case) is not None:
            self._complete(case, f"panel order {order_id}", voters, digest)
        return order

    def _check_exception(
        self, case: Case, x: ContinuityException, votes: Sequence[PanelVote], voters: Collection[str],
        first_round: int, last_round: int,
    ) -> Tuple[ContinuityException, Optional[LossRecord]]:
        """Return the exception tied to its loss, and the loss as it stands with this exception's evidence.

        An improper exception is refused here. One that is proper but cites no registered loss is recorded
        without effect: ordinary preservation goes on and the order is referred for review.
        """
        skip = self.faults.exception_skips_second_panel
        if x.loss_id is not None and not x.loss_id.strip():
            raise ValueError("exception loss_id must be non-empty when supplied")
        x = replace(x, evidence_digest=self._document(x.evidence_digest), attested_by=x.attested_by.strip(),
                    loss_id=None if x.loss_id is None else x.loss_id.strip())
        if not skip:
            if x.loss_prevented <= 0 or not x.finding.strip():
                raise ValueError("an exception needs a substantiated loss and a written finding")
            self._check_source(x.attested_by, x.independent, [case.node_id], votes, x.review_votes)
            if not x.necessary:
                raise PermissionError("an exception must be necessary: no lesser measure prevents the loss")
            self._authorize(case, x.review_votes, x.review_panel, {*voters, *_panel_seats(votes), x.attested_by})
        rec = self._loss_for_digest(x.evidence_digest)
        if rec is not None and x.loss_id not in (None, rec.loss_id):
            raise ValueError(f"evidence digest {x.evidence_digest!r} is registered under loss_id {rec.loss_id!r}")
        rec = rec or self.losses.get(x.loss_id or "")
        if rec is None:
            return x, None
        panels = () if skip else _panel_seats((*votes, *x.review_votes))
        if self._loss_bar(rec).intersection(panels):
            raise PermissionError("nobody with a stake in this loss, or who vouched for it, may decide an order under it")
        if set(rec.decisions[0]).intersection(panels):
            raise PermissionError("nobody who registered a loss may sit on either panel of an order relying on it")
        if not skip:
            rec = self._with_evidence(rec, x.evidence_digest, x.attested_by, x.independent, x.review_votes,
                                      x.review_panel, [case.node_id], votes)
        lapsed = self._lapsed() | self._conflicts_in(rec)
        without, own = self._without(rec, lapsed), self._without(rec, lapsed, panels)
        if not self._vouched(rec, lapsed) or not rec.covers(first_round, last_round, without):
            raise ValueError("panel order dates fall outside registered loss effective dates")
        ceiling, _ = rec.at(first_round, without)
        if (not self._vouched(rec, lapsed, panels) or not rec.covers(first_round, last_round, own)
                or rec.at(first_round, own)[0] < ceiling):
            raise PermissionError("an order cannot rely on a ceiling, a term or evidence that its own panels settled")
        if Fraction(x.loss_prevented) != ceiling:
            raise ValueError(f"exception ceiling {x.loss_prevented} disagrees with registered ceiling {ceiling} "
                             f"for loss {rec.loss_id!r}; amend the loss record separately")
        return replace(x, loss_id=rec.loss_id), rec

    def withdraw_order(self, order_id: str, reason: str, votes: Sequence[PanelVote],
                       authorized: Collection[str]) -> Withdrawal:
        """Take an order back from the next round on. Ordinary preservation returns, not an older order.

        The panel that wrote it may do this, or any other panel entitled to sit for the holon. It settles
        nothing about cuts already made: those stay in the queue for an independent panel.
        """
        order = next((o for o in self.orders if o.order_id == order_id), None)
        if order is None or order_id in self.withdrawals or order.last_round < self._next_round():
            raise ValueError("no such order left to withdraw")
        if not reason.strip():
            raise ValueError("a withdrawal needs written reasons")
        voters = self._authorize_node(order.node_id, votes, authorized)
        self.withdrawals[order_id] = Withdrawal(self._next_round(), reason.strip(), voters, canonical_digest({
            "withdraw_order": [order_id, self._next_round(), reason.strip(), order.digest],
            "votes": vote_terms(votes), "authorized": sorted(authorized), "counted": list(voters)}))
        return self.withdrawals[order_id]

    def _ends(self, o: PanelOrder) -> int:
        """The last round an order can act in."""
        return o.last_round if o.order_id not in self.withdrawals else self.withdrawals[o.order_id].round_num - 1

    def _took_part(self, kind: str, name: str, stakes: Optional[Stakes] = None) -> set:
        """Everyone with a hand in a decision, or a stake in the holon it was made for, then or now."""
        if kind == "stake":
            return {name}
        if kind in ("cut", "path"):
            return set()
        if kind == "order":
            o = next(o for o in self.orders if o.order_id == name)
            source = () if o.exception is None else (o.exception.attested_by,)
            loss_stake = self._stakeholders(self.losses[o.loss_id].jurisdiction, stakes) if o.loss_id in self.losses else set()
            return {*o.seats, *o.exception_seats, *source} | self._stakeholders(o.node_id, stakes) | loss_stake
        if kind == "approval":
            a = next(a for a in self.approvals if a.approval_id == name)
            return {*a.seats, a.attested_by}
        return self._loss_bar(self.losses[name], stakes) | set(self.losses[name].seats)

    def complete_review(self, case_id: str, outcome: str, votes: Sequence[PanelVote],
                        authorized: Collection[str]) -> CompletedReview:
        """Close out a review without an order. Open or already closed cases both qualify.

        Nobody may close the review of a decision they had a hand in, or a stake in when it took effect. That
        covers every order behind the case and, where an exception was used, the approvals and the loss it
        relied on.
        """
        case = self._find_case(case_id, open_only=False)
        if case is None:
            raise ValueError("no such case")
        if self._waiting_since(case) is None:
            raise ValueError("this case has already been reviewed, and nothing new has happened in it")
        if not outcome.strip():
            raise ValueError("a review needs a written outcome")
        voters = self._authorize(case, votes, authorized, self._review_bar(case))
        return self._complete(case, outcome.strip(), voters, canonical_digest({
            "review": [case_id, outcome.strip(), self._state.round_num],
            "votes": vote_terms(votes), "authorized": sorted(authorized), "counted": list(voters)}))

    def _review_bar(self, case: Case) -> set:
        """Everyone with a hand in a decision behind what this case still has waiting for review."""
        since = self._waiting_since(case)
        return set().union(*(self._took_part(kind, name) for r, kind, name in case.acts
                             if since is not None and r >= since))

    def review_eligibility(self, case_id: str, authorized: Collection[str], quorum: int = 2) -> Mapping[str, Any]:
        """Who on a roster may review a case now, and whether too few are left to form a panel.

        Exhaustion authorizes nobody. The review stays open, and once it is overdue every order behind the
        case waits, so the automatic division returns until a panel with no part in them completes it.
        """
        case = self._find_case(case_id, open_only=False)
        if case is None:
            raise ValueError("no such case")
        barred = self._review_bar(case) | self._stakeholders(case.node_id)
        eligible = sorted(set(authorized) - barred)
        if isinstance(quorum, bool) or not isinstance(quorum, int) or quorum < 2:
            raise ValueError("a panel needs at least two independent voters")
        exhausted = len(eligible) < quorum
        since = self._waiting_since(case)
        # A roster is supplied by the host. Return a referral immediately on
        # assessment, without changing settled state or the suspension clock.
        referral = None
        if exhausted and since is not None:
            referral = MappingProxyType({"case_id": case_id, "reason": "panel_exhausted",
                                         "as_of_round": self._state.round_num,
                                         "due_after_round": case.due_after(since)})
        return MappingProxyType({"barred": tuple(sorted(barred)), "eligible": tuple(eligible),
                                 "exhausted": exhausted, "escalate_now": referral is not None,
                                 "referral": referral})

    def _complete(self, case: Case, outcome: str, voters: Tuple[str, ...], digest: str) -> CompletedReview:
        done = CompletedReview(case.case_id, case.node_id, self._state.round_num or 0, outcome, voters, digest)
        self.reviews.append(done)
        return done

    def _waiting_since(self, case: Case) -> Optional[int]:
        """The first round of this case that no completed review covers, or None if all of it is covered."""
        return case.first_event_after(max((v.completed_after_round for v in self.reviews
                                           if v.case_id == case.case_id), default=None))

    def review_queue(self) -> List[Tuple[Case, bool]]:
        """Every case still waiting for a panel, soonest due first, each with whether it is overdue.

        A review covers what had happened by then. An exception used again afterwards, or a new claim or
        order under the same case, puts the case back in the queue.
        """
        since = {c: self._waiting_since(c) for s in self._state.nodes.values() for c in s.open_cases + s.closed_cases}
        due = {c: c.due_after(r) for c, r in since.items() if r is not None}
        return [(c, (self._state.round_num or 0) > due[c])
                for c in sorted(due, key=lambda c: (due[c], c.opened_round, c.case_id))]

    def run_round(
        self,
        round_num: int,
        inputs: Mapping[str, NodeRoundInput],
        transaction_id: Optional[str] = None,
    ) -> RoundReport:
        """Prepare, then publish once. An exact retry of the last round returns its stored report."""
        txn = transaction_id or f"round-{round_num}"
        digest = self._validate(round_num, inputs, txn)
        last = self._state.round_num
        if last is not None:
            self._seal(last)                                       # in case an interruption came in between
        if last is not None and round_num == last:
            if digest == self._state.input_digest and txn == self._state.transaction_id:
                return self._state.report  # type: ignore[return-value]
            raise ValueError(f"round {round_num} is already committed with different contents")
        expected = 1 if last is None else last + 1
        if round_num != expected:
            raise ValueError(f"expected round {expected}, got {round_num}")
        if self.faults.pending_case_freezes_tree and any(
                c.kind is not CaseKind.STALL for s in self._state.nodes.values() for c in s.open_cases):
            return self._state.report  # type: ignore[return-value]

        prepared = self._prepare(round_num, inputs, txn, digest)
        self._signal("before_publish")
        self._state = prepared
        self._signal("after_publish")
        self._seal(round_num)
        return prepared.report  # type: ignore[return-value]

    # -- step 1 ------------------------------------------------------------------------------------------

    def _seal(self, round_num: int) -> None:
        for h in self.topology.nodes.values():
            if h.authority is not None:
                h.authority.seal(round_num)

    def _signal(self, point: str) -> None:
        if self.interrupt is not None:
            self.interrupt(point)

    def _validate(self, round_num: int, inputs: Mapping[str, NodeRoundInput], txn: str) -> str:
        unknown = set(inputs) - set(self.topology.nodes)
        if unknown:
            raise ValueError(f"inputs for unknown holons: {sorted(unknown)}")
        body: Dict[str, Any] = {}
        for i in sorted(inputs):
            x, has_commons = inputs[i], self.topology.nodes[i].commons is not None
            allocate_round(ZERO, x.entities)                       # Stage B's own input validation
            if not has_commons and (x.shock != 0 or x.requested_deposit != 0):
                raise ValueError(f"{i} has no commons to shock or deposit into")
            if x.requested_deposit < 0:
                raise ValueError("requested_deposit must be non-negative")
            known = {e.entity_id for e in x.entities}
            if x.claims is not None:
                if any(c.entity_id not in known for c in x.claims):
                    raise ValueError(f"shared claim for an entity that is not in {i}")
                if len({c.document_id for c in x.claims}) != len(x.claims):
                    raise ValueError(f"duplicate document_id in {i}")
            body[i] = [
                [[e.entity_id, e.account_id, e.preservation_cost, e.discretionary_need, e.preservation_indivisible,
                  [[a.assignment_id, a.commitment_id, a.operating_floor, a.verified_need, a.requested_amount]
                   for a in sorted(e.assignments, key=lambda a: a.assignment_id)]]
                 for e in sorted(x.entities, key=lambda e: e.entity_id)],
                None if x.claims is None else
                [[c.document_id, c.account_id, c.entity_id, c.need_class.value, c.obligation_id, c.amount,
                  c.assignment_id, c.commitment_id, c.floor]
                 for c in sorted(x.claims, key=lambda c: c.document_id)],
                dict(x.sponsors), Fraction(x.shock), Fraction(x.requested_deposit),
            ]
        return canonical_digest({"round": round_num, "transaction": txn,
                                 "topology": self.topology.version, "inputs": body})

    # -- steps 2 to 5 -------------------------------------------------------------------------------------

    def _filed_claims(self, node_id: str, x: NodeRoundInput) -> List[SharedClaim]:
        claims = default_claims(node_id, x.entities) if x.claims is None else x.claims
        # A document speaks for the assignment it names only if that assignment still serves that commitment.
        serves = {(e.entity_id, a.assignment_id): a.commitment_id for e in x.entities for a in e.assignments}
        return [c for c in claims if self.faults.recognition_follows_document
                or serves.get((c.entity_id, c.assignment_id)) == c.commitment_id]

    def _shared_authorities(self, node_id: str) -> List[SharedAuthority]:
        """Every authority whose commons this holon shares with others. A private commons needs none."""
        nodes = (self.topology.nodes[a] for a in self.topology.ancestors[node_id])
        return [h.authority for h in nodes if h.commons is not None and h.authority is not None]

    def _recognized_entities(self, node_id: str, x: NodeRoundInput, round_num: int) -> Tuple[EntityRoundInput, ...]:
        """Count what every shared authority on the path up recognizes."""
        entities = tuple(sorted(x.entities, key=lambda e: e.entity_id))
        claims = self._filed_claims(node_id, x)
        tables = [a.counted(node_id, claims, round_num, self.faults) for a in self._shared_authorities(node_id)]
        return apply_recognition(entities, by_assignment(recognized_by_all(tables))) if tables else entities

    def _entitlement(self, key: EntityKey, claimed: Fraction, round_num: int) -> Fraction:
        return min((a.entitlement(key, round_num) for a in self._shared_authorities(key[0])), default=claimed)

    def _viability(self, key: EntityKey, stated: Fraction, round_num: int) -> Tuple[Viability, Fraction]:
        """The least favorable finding on the path counts. A missing one leaves the question open."""
        found = [a.viability(key, stated, round_num) for a in self._shared_authorities(key[0])]
        for v in (Viability.NOT_ALONE, Viability.UNCERTAIN):
            if any(f[0] is v for f in found):
                return v, ZERO
        return found[0][0], min(f[1] for f in found)

    def _groups(
        self,
        commons: Sequence[str],
        limit: Mapping[str, Fraction],
        asks: Mapping[EntityKey, Any],
    ) -> List[Tuple[List[EntityKey], Fraction]]:
        t, f, out = self.topology, self.faults, []
        for n in commons:
            shared = bool(t.children[n])
            if shared and (f.each_child_gets_full_cap or f.siblings_get_own_stock_copy):
                for child in t.children[n]:
                    out.append(([k for k in asks if k[0] in t.subtree[child]], limit[n]))
                out.append(([k for k in asks if k[0] == n], limit[n]))
                continue
            if shared and f.split_by_child_before_ranking:
                part = limit[n] / len(t.children[n])
                for child in t.children[n]:
                    out.append(([k for k in asks if k[0] in t.subtree[child]], part))
                continue
            members = [k for k in asks if k[0] in t.subtree[n]]
            if f.omit_direct_use and shared:
                members = [k for k in members if k[0] != n]
            out.append((members, limit[n]))
        return out

    def _active_order(self, node_id: str, round_num: int) -> Optional[PanelOrder]:
        """The newest order for a case that is still open that has taken effect by `round_num`.

        Once a replacement order takes effect, it supersedes earlier orders for that case permanently:
        when it expires, is withdrawn, or lapses, ordinary preservation returns rather than resurrecting
        a predecessor. Future-dated orders remain inactive until their `first_round`.
        """
        still_open = {c.case_id for c in self._state.nodes[node_id].open_cases}
        started = [o for o in self.orders if o.node_id == node_id
                   and (o.case_id in still_open or self.faults.order_outlives_its_case)
                   and o.first_round <= round_num]
        # A newer order that has taken effect replaces older ones for good, even after its term ends.
        return started[-1] if started and round_num <= min(started[-1].last_round, self._ends(started[-1])) else None

    def _path_tokens(self, node_id: str, active_episodes: Mapping[str, int]) -> Tuple[str, ...]:
        """Uninterrupted constrained-commons tokens along `node_id`'s ancestor supply path in the current round."""
        return tuple(f"{a}#{active_episodes[a]}" for a in self.topology.ancestors[node_id] if a in active_episodes)

    def _pay_preservation(
        self,
        round_num: int,
        commons: Sequence[str],
        plans: Mapping[str, SupplyPlan],
        limit: Mapping[str, Fraction],
        need: Mapping[EntityKey, Fraction],
        whole: Collection[EntityKey],
        stated: Mapping[EntityKey, Fraction],
        lapsed: Collection[Decision],
        active_episodes: Mapping[str, int],
    ) -> Division:
        """The automatic division, changed only where panel orders, taken together, may change it.

          - What an order assigns is paid first. Supply it leaves goes to unmet needs by the automatic
            division, unless an approved exception keeps it back.
          - An order is set aside if some other limit in the tree stops it being carried out as written.
          - Orders above and below each other are all set aside if together they assign less than any one
            would alone. Neither panel outranks the other.
          - An order whose exception lacks authority in this round is set aside whole.
        `stage_f/orders.py` holds the rules for exceptions. Orders, reasons and the automatic result all
        stay on record for review.
        """
        t, f = self.topology, self.faults
        groups = self._groups(commons, limit, need)
        auto = preservation_fill(need, whole, groups, stated)
        inside = {n: [k for k in need if k[0] in t.subtree[n]] for n in commons}

        def divide(asks: Mapping[EntityKey, Fraction], spent: Mapping[EntityKey, Fraction],
                   kept: Mapping[str, Fraction]) -> Dict[EntityKey, Fraction]:
            """Share out, among `asks`, what `spent` and the supply kept in some holons leave in the tree."""
            rest = []
            for keys, room in groups:
                if any(k in asks for k in keys):
                    held = sum((v for n, v in kept.items() if set(inside[n]) <= set(keys)), ZERO)
                    rest.append(([k for k in keys if k in asks],
                                 max(ZERO, room - held - sum((spent.get(k, ZERO) for k in keys), ZERO))))
            return preservation_fill(asks, whole, rest, stated)

        standing: Dict[str, Standing] = {}
        aside: Dict[str, str] = {}
        for n in commons:
            order = self._active_order(n, round_num) if plans[n].shortfall > 0 else None
            if order is None:
                continue
            problem = self._authority_problem(order, round_num, lapsed) or self._order_problem(
                order, plans[n], need, whole, t.subtree[n])
            if problem is None:
                asks = {k: min(need[k], order.allocations.get(k, ZERO)) for k in inside[n]}
                result = divide(asks, {k: v for k, v in auto.items() if k not in asks}, {})
                least = min(sum(asks.values(), ZERO), sum((auto[k] for k in asks), ZERO))
                if sum(result.values(), ZERO) < least and not f.orders_can_cancel:
                    problem = "another limit in the tree would strand supply"
                else:
                    standing[n] = Standing(order, asks, result)
            if problem is not None:
                aside[n] = f"{order.order_id}: {problem}"

        def overdue_cuts(active_orders: Mapping[str, PanelOrder], proposed: Mapping[EntityKey, Fraction]) -> Dict[str, str]:
            out: Dict[str, str] = {}
            for k, amt in proposed.items():
                if amt >= auto[k]:
                    continue
                contributors = [a for a in t.ancestors[k[0]] if a in active_orders]
                if not contributors:
                    continue
                if any(self._review_overdue(active_orders[a], round_num, (k,), active_episodes) for a in contributors):
                    reason = "the review of a cut it continues is overdue; it waits until an independent panel completes it"
                    for a in contributors:
                        out[a] = reason
            return out

        loss_so_far: Dict[str, Fraction] = {}
        for state in self._state.nodes.values():
            for loss, v in state.withheld_for_loss:
                loss_so_far[loss] = loss_so_far.get(loss, ZERO) + v
        ceilings = {s.order.order_id: self._order_terms(s.order, round_num, lapsed)[0]
                    for s in standing.values() if s.order.exception is not None}
        names = {frozenset(keys): n for n, keys in inside.items()}
        shared = [(names.get(frozenset(keys), "a shared commons"), keys, room) for keys, room in groups]
        def solver() -> Orders:
            return Orders(t.ancestors, inside, need, stated, auto, divide, loss_so_far, ceilings,
                          lambda order, k: self._may_lose(order, k, round_num, lapsed), f, overdue_cuts, shared)

        main = solver()
        division = main.settle(standing, aside)
        standing = main.admissible
        if not standing:
            return division
        # Amendment 5 section 5. The same solver, automatic division and opening balances, with fewer orders in force.
        inquiry = causation.Inquiry(
            {n: s.order for n, s in standing.items()},
            main.replay, division)
        return replace(division, inquiry=inquiry)

    def _prepare(self, round_num: int, inputs: Mapping[str, NodeRoundInput], txn: str, digest: str) -> TreeState:
        t, f, old = self.topology, self.faults, self._state
        strict = not f.any()
        x = {i: inputs.get(i, NodeRoundInput()) for i in t.order}
        commons = [i for i in t.order if t.nodes[i].commons is not None]
        policy = {n: t.nodes[n].commons.policy for n in commons}           # type: ignore[union-attr]
        eco = {n: old.nodes[n].commons for n in commons}

        # Who has a stake where, and which decisions that leaves without independence, now or ever before.
        stake = {i: frozenset(name for e in x[i].entities for name in
                              (e.entity_id, e.account_id, qualified((i, e.entity_id)), x[i].sponsors.get(e.entity_id))
                              if name is not None) for i in t.order}
        lapsed = self._lapsed(stake)

        def behind(orders: Sequence[PanelOrder]) -> Tuple[Tuple[str, str], ...]:
            """The orders behind an event, and everyone who had a stake in what they decided at the time."""
            holons = {h for o in orders for h in (o.node_id, o.loss_id and self.losses[o.loss_id].jurisdiction) if h}
            had = {name for h in holons for name in self._stakeholders(h, stake)}
            return (*(("order", o.order_id) for o in orders), *(("stake", name) for name in sorted(had)))

        # Demand: shared recognition first, then each holon's own restrictions.
        counted = {i: self._recognized_entities(i, x[i], round_num) for i in t.order}
        claimed = {(i, e.entity_id): e for i in t.order for e in x[i].entities}
        recognized = {(i, e.entity_id): Fraction(e.preservation_cost) for i in t.order for e in counted[i]}
        viability: Dict[EntityKey, Tuple[Viability, Fraction]] = {}
        stated: Dict[EntityKey, Fraction] = {}                     # stated minimum, while its use is unsettled
        for k, e in claimed.items():
            if e.preservation_indivisible and 0 < recognized[k] < e.preservation_cost:
                viability[k] = self._viability(k, Fraction(e.preservation_cost), round_num)
                if viability[k][0] is Viability.UNCERTAIN and not f.rank_uncertain_as_verified:
                    stated[k] = Fraction(e.preservation_cost)
        useless = {k for k, (v, _) in viability.items() if v is Viability.NOT_ALONE and not f.deliver_useless_minimum}
        counted = {i: tuple(replace(e, preservation_cost=ZERO) if (i, e.entity_id) in useless else e
                            for e in counted[i]) for i in t.order}
        everyone = [t.nodes[i].governance for i in t.order]
        asks: Dict[EntityKey, Ask] = {}
        for i in t.order:
            gates = everyone if f.restriction_leaks_to_siblings else [t.nodes[i].governance]
            for entity_id, ask in asks_after_restrictions(gates, round_num, counted[i]).items():
                asks[(i, entity_id)] = ask
        need = {k: a.preservation for k, a in asks.items()}
        whole = {k for k, a in asks.items() if a.indivisible}

        # Supply, children first: a commons is asked only for what the holons below it can actually use.
        plans: Dict[str, SupplyPlan] = {}
        limit: Dict[str, Fraction] = {}
        for n in commons:
            inside = {k: v for k, v in need.items() if k[0] in t.subtree[n]}
            below = [m for m in plans if m in t.subtree[n]]
            usable = preservation_fill(inside, whole, self._groups(below, limit, inside), stated)
            demand = sum((v for k, v in usable.items() if not (f.omit_direct_use and t.children[n] and k[0] == n)),
                         ZERO)
            plans[n] = plan_supply(eco[n], policy[n], demand, f, x[n].requested_deposit > 0)
            limit[n] = plans[n].preservation_capacity

        # Identify active uninterrupted shortage episodes on every constrained commons before settlement.
        active_episodes: Dict[str, int] = {}
        for n in commons:
            wanted_n = sum((need[k] for k in need if k[0] in t.subtree[n]), ZERO)
            has_short_n = (wanted_n > policy[n].max_flow and not f.hide_standing_shortage) or plans[n].shortfall > 0
            if has_short_n:
                had_short_n = any(c.kind in SHORTAGES for c in old.nodes[n].open_cases)
                active_episodes[n] = old.nodes[n].shortage_episode + (0 if had_short_n else 1)

        # Preservation, following panel orders where they can be carried out as written.
        division = self._pay_preservation(round_num, commons, plans, limit, need, whole, stated, lapsed, active_episodes)
        paid_p, applied, aside, uses, rcuts_by_node = (
            division.paid, division.applied, division.aside, division.uses, division.reallocation_cuts
        )
        # Amendment 5: every applied order that contributed to a claimant's actual preservation reduction this round.
        order_book = {o.order_id: o for o in self.orders}
        cut_contributors: Dict[EntityKey, set] = {}
        for k, got_k in paid_p.items():
            if got_k >= division.auto.get(k, ZERO):
                continue
            contribs = {oid for e_id, _, ords in rcuts_by_node.get(k[0], ()) if e_id == k[1] for oid in ords}
            for anc in t.ancestors[k[0]]:
                if anc not in applied:
                    continue
                oid = applied[anc]
                o = order_book[oid]
                if o.allocations.get(k, ZERO) < division.auto[k]:
                    contribs.add(oid)
                elif anc in uses and any(ek == k for ek, _ in uses[anc].reviewed):
                    contribs.add(oid)
            if contribs:
                cut_contributors[k] = contribs

        def total(table: Mapping[EntityKey, Fraction], n: str) -> Fraction:
            return sum((v for k, v in table.items() if k[0] in t.subtree[n]), ZERO)

        def contributed(deprivations: Sequence[Tuple[EntityKey, str]]) -> Tuple[causation.Finding, ...]:
            """Amendment 5 section 5: which orders in force materially contributed to each deprivation under review."""
            if division.inquiry is None:
                return ()
            return tuple(division.inquiry.find(k, kind) for k, kind in deprivations)

        def excluded(node_id: str, case_acts: Sequence[Tuple[str, str]]) -> List[str]:
            """Everyone barred from this round's review of a case, as known at settlement."""
            return sorted(self._stakeholders(node_id, stake).union(*(self._took_part(kind, name, stake)
                                                                      for kind, name in case_acts)))

        # Gate v1.3 Amendment 4 section 2: an independent check, whatever the orders decided. No commons pays more
        # preservation than its plan authorized. Refused before Rule B, so nothing is ever computed from an overdraft.
        if strict:
            for n in commons:
                spent = total(paid_p, n)
                if spent > plans[n].preservation_capacity:
                    raise InvariantError(f"{n}: preservation {spent} exceeds the {plans[n].preservation_capacity} "
                                         "its plan authorized")

        # Rule B, then operating claims, then surplus, all from what the ordinary allowance has left.
        refill, left = {}, {}
        for n in commons:
            used = total(paid_p, n)
            if f.omit_direct_use and t.children[n]:
                used -= sum((v for k, v in paid_p.items() if k[0] == n), ZERO)
            refill[n] = refill_amount(eco[n], policy[n], plans[n], used, f)
            if f.each_child_gets_full_cap or f.siblings_get_own_stock_copy or f.split_by_child_before_ranking:
                used = max((total(paid_p, c) for c in t.children[n]), default=used)
            # While preservation is short here, nothing is left for lower classes, even if a remainder
            # is too small for an indivisible claim or a panel chose to deliver less. Same as Stage E.
            left[n] = ZERO if plans[n].shortfall > 0 else max(ZERO, plans[n].ordinary - used - refill[n])
        if f.split_by_child_before_ranking:
            for n in commons:
                if t.children[n]:
                    left[n] = max(ZERO, plans[n].ordinary - total(paid_p, n) - refill[n])
        paid_o = proportional_fill({k: a.operating for k, a in asks.items()}, self._groups(commons, left, asks))
        if f.split_by_child_before_ranking:
            paid_o, left2 = self._fault_split_operating(asks, paid_p, plans, refill)
        else:
            left2 = {}
            for n in commons:
                if (f.each_child_gets_full_cap or f.siblings_get_own_stock_copy) and t.children[n]:
                    left2[n] = left[n] - max(total(paid_o, c) for c in t.children[n])
                elif f.omit_direct_use and t.children[n]:
                    left2[n] = left[n] - sum((total(paid_o, c) for c in t.children[n]), ZERO)
                else:
                    left2[n] = left[n] - total(paid_o, n)
        paid_s, unverified, scarce, sized = self._pay_surplus(round_num, commons, left2, asks, x)
        counted = {i: tuple(replace(e, discretionary_need=sized.get((i, e.entity_id), e.discretionary_need))
                            for e in counted[i]) for i in t.order}

        # Settle physically, children first, and build the records the parents will bind.
        delivered = {i: total(paid_p, i) + total(paid_o, i) + total(paid_s, i) for i in t.order}
        reports: Dict[str, NodeReport] = {}
        states: Dict[str, NodeState] = {}
        records: Dict[str, Tuple[LedgerRecord, ...]] = {}
        for i in t.order:
            mine = {k[1]: k for k in asks if k[0] == i}
            awards = {}
            for e in sorted(x[i].entities, key=lambda e: e.entity_id):
                k = mine[e.entity_id]
                owed = recognized[k]
                gap = ZERO if f.erase_preservation_gap else owed - paid_p[k]
                state_of, complement = viability.get(k, (None, ZERO))
                if e.preservation_cost == 0:
                    outcome = Continuity.NOT_NEEDED
                elif paid_p[k] == 0 or k in useless:
                    outcome = Continuity.UNMET
                elif state_of is Viability.UNCERTAIN:
                    outcome = Continuity.UNCONFIRMED
                else:
                    outcome = Continuity.MET if paid_p[k] == owed else Continuity.PARTLY_MET
                awards[e.entity_id] = Award(
                    paid_p[k], paid_o[k], paid_s[k], gap, Fraction(e.preservation_cost) - owed, asks[k].withheld,
                    owed, self._entitlement(k, Fraction(e.preservation_cost), round_num), outcome, state_of,
                    complement, owed if k in useless else ZERO, unverified[k])
            direct = sum((a.total for a in awards.values()), ZERO)
            ordered = any(a in applied for a in t.ancestors[i])
            by_hand = ordered or any(k[0] == i for k in stated)      # not Stage E's plain smallest-first order
            review = self._settle_through_stage_bcd(i, round_num, counted[i], x[i], awards, by_hand, strict)
            transfers = {c: delivered[c] for c in t.children[i]}
            flow = breach = None
            stalled, made, reason = False, ZERO, None
            state = old.nodes[i]
            seen: Dict[CaseKind, Fraction] = {}
            causes: Dict[CaseKind, Tuple[str, ...]] = {}
            acts: Dict[CaseKind, Tuple[Tuple[str, str], ...]] = {}
            findings: Dict[CaseKind, Tuple[causation.Finding, ...]] = {}
            accounting: Dict[CaseKind, Dict[str, Any]] = {}
            barred_orders: Dict[CaseKind, Tuple[str, ...]] = {}
            if i in plans:
                p_used, other = total(paid_p, i), total(paid_o, i) + total(paid_s, i)
                extra = ZERO
                if f.omit_direct_use and t.children[i]:
                    p_used -= sum((a.preservation for a in awards.values()), ZERO)
                    other -= sum((a.operating + a.surplus for a in awards.values()), ZERO)
                if f.siblings_get_own_stock_copy and t.children[i]:
                    busiest = max(t.children[i], key=lambda c: delivered[c])
                    p_used, other = total(paid_p, busiest), total(paid_o, busiest) + total(paid_s, busiest)
                if f.count_transfer_twice and transfers:
                    extra += next(iter(transfers.values()))
                if f.charge_intermediate_totals:
                    extra += sum((delivered[g] for c in t.children[i] for g in t.children[c]), ZERO)
                requested = Fraction(x[i].requested_deposit)
                if requested > 0:
                    if plans[i].source is not Source.ORDINARY or p_used < plans[i].preservation_demand:
                        reason = "preservation_priority_over_storage"
                    else:
                        unused = max(ZERO, plans[i].ordinary - p_used - other - refill[i])
                        room = eco[i].reserve_cap - eco[i].reserve - refill[i]
                        made = min(requested, unused, room)
                        if made < requested:
                            reason = "only_unused_ordinary_harvest_and_free_space_can_be_stored"
                if strict:
                    ordinary_left = max(ZERO, plans[i].ordinary - p_used - refill[i] - made)
                    if plans[i].shortfall > 0 and other > 0:
                        raise InvariantError(f"{i}: non-preservation service {other} during preservation shortfall")
                    if other > ordinary_left:
                        raise InvariantError(f"{i}: non-preservation service {other} exceeds ordinary allowance "
                                             f"{ordinary_left}")
                if strict and refill[i] < 0:
                    raise InvariantError(f"{i}: Rule B refill {refill[i]} is negative")
                flow = settle(eco[i], plans[i], p_used, other, made, refill[i], Fraction(x[i].shock), extra, f)
                if strict and not flow.step.conservation_holds():
                    raise InvariantError(f"{i}: conservation fails")
                if strict and flow.step.reserve_draw > plans[i].reserve_draw:
                    raise InvariantError(f"{i}: reserve draw {flow.step.reserve_draw} exceeds the "
                                         f"{plans[i].reserve_draw} authorized")
                if strict and max(ZERO, p_used - plans[i].ordinary - flow.step.reserve_draw) > plans[i].exception:
                    raise InvariantError(f"{i}: exception harvest exceeds the {plans[i].exception} authorized")
                if strict and flow.step.extraction > plans[i].ordinary + plans[i].exception:
                    raise InvariantError(f"{i}: live harvest {flow.step.extraction} exceeds the "
                                         f"{plans[i].ordinary + plans[i].exception} authorized")
                breach = BreachReport.of(flow.step, eco[i].floor, f)
                if strict and breach.caused_by_harvest and policy[i].rule.value in ("stage_f", "reserve_last", "stage_e"):
                    raise InvariantError(f"{i}: harvest crossed the ecological floor")
                self._signal(f"reserve_moved:{i}")
                before_shock = flow.step.post_extraction_stock + flow.step.growth
                stalled = (flow.step.opening_stock < policy[i].conservation_target
                           and before_shock <= flow.step.opening_stock and not f.report_stall_as_recovery)
                wanted = sum((need[k] for k in need if k[0] in t.subtree[i]), ZERO)
                gap = max(ZERO, plans[i].preservation_demand - p_used)
                if wanted > policy[i].max_flow:
                    if not f.hide_standing_shortage:
                        seen[CaseKind.STANDING_SHORTAGE] = gap
                elif plans[i].shortfall > 0:
                    seen[CaseKind.TEMPORARY_SHORTAGE] = gap
                if stalled:
                    seen[CaseKind.STALL] = ZERO
                if i in aside:
                    acts[CaseKind.ORDER_SET_ASIDE] = behind([self._active_order(i, round_num)])
                    seen[CaseKind.ORDER_SET_ASIDE] = ZERO
                    causes[CaseKind.ORDER_SET_ASIDE] = (aside[i],)
                if i in uses:
                    use = uses[i]
                    seen[CaseKind.WITHHELD] = use.cost
                    order = self._active_order(i, round_num)
                    consent = {self._approval_for(order, k, round_num).approval_id for k, _ in use.reviewed if k[0] != i}
                    overlapping = {order.order_id}.union(*(cut_contributors.get(k, set()) for k, _ in use.reviewed))
                    found = contributed(review_dispositions(use, division.transfers))
                    overlapping |= causation.contributors(found)
                    findings[CaseKind.WITHHELD] = found
                    accounting[CaseKind.WITHHELD] = {"holon": i, "order": use.order_id, "loss": use.loss,
                                                     "kept_back": use.kept_back, "debit": use.counted}
                    barred_orders[CaseKind.WITHHELD] = tuple(sorted(overlapping))
                    acts[CaseKind.WITHHELD] = (
                        *behind([order_book[oid] for oid in sorted(overlapping)]), ("loss", use.loss),
                        *(("approval", a) for a in sorted(consent)),
                        *(("cut", qualified(k)) for k, _ in use.reviewed),
                        *(("path", f"{qualified(k)}@{tok}")
                          for k, _ in use.reviewed for tok in self._path_tokens(k[0], active_episodes)),
                    )
                    by_order, by_loss = dict(state.withheld_under), dict(state.withheld_for_loss)
                    by_order[use.order_id] = by_order.get(use.order_id, ZERO) + use.cost
                    by_loss[use.loss] = by_loss.get(use.loss, ZERO) + use.counted
                    state = replace(state, withheld_under=tuple(sorted(by_order.items())),
                                    withheld_for_loss=tuple(sorted(by_loss.items())))
                episode = active_episodes.get(i, state.shortage_episode)
                state = replace(state, commons=flow.closing, breaches=state.breaches.plus(breach),
                                shortage_episode=episode)
            open_questions = tuple(f"{e}: {a.recognized} of {claimed[(i, e)].preservation_cost}"
                                   for e, a in sorted(awards.items()) if a.minimum_unconfirmed)
            if open_questions:
                seen[CaseKind.UNCONFIRMED_MINIMUM] = ZERO
                causes[CaseKind.UNCONFIRMED_MINIMUM] = open_questions
            rcuts = rcuts_by_node.get(i, ())
            if rcuts:
                seen[CaseKind.REALLOCATION_CUT] = sum((amt for _, amt, _ in rcuts), ZERO)
                named = {o for *_, ords in rcuts for o in ords}.union(
                    *(cut_contributors.get((i, e), set()) for e, _, _ in rcuts)
                )
                found = contributed([((i, e), causation.TRANSFERRED) for e, _, _ in rcuts])
                named |= causation.contributors(found)
                findings[CaseKind.REALLOCATION_CUT] = found
                accounting[CaseKind.REALLOCATION_CUT] = {"transfers": [
                    [m.jurisdiction, m.order_id, list(m.donor), list(m.recipient), m.amount]
                    for m in division.transfers if m.donor[0] == i and any(m.donor[1] == e for e, _, _ in rcuts)]}
                barred_orders[CaseKind.REALLOCATION_CUT] = tuple(sorted(named))
                acts[CaseKind.REALLOCATION_CUT] = (
                    *behind([order_book[oid] for oid in sorted(named)]),
                    *(("cut", qualified((i, e))) for e, _, _ in rcuts),
                    *(("path", f"{qualified((i, e))}@{tok}")
                      for e, _, _ in rcuts for tok in self._path_tokens(i, active_episodes)),
                )
                causes[CaseKind.REALLOCATION_CUT] = tuple(
                    f"{'/'.join(ords)}:{e}:{amt}" for e, amt, ords in rcuts
                )
            still, opened, closed = update_cases(state.open_cases, i, round_num, seen, f, causes, acts)
            state = replace(state, open_cases=still, closed_cases=state.closed_cases + closed)
            review = review or any(self._waiting_since(c) is not None for c in still)
            short = any(a.continuity not in (Continuity.MET, Continuity.NOT_NEEDED) for a in awards.values())
            state = replace(state, rounds_without_full_preservation=state.rounds_without_full_preservation + short)

            payload = self._payload(i, round_num, txn, digest, awards, delivered[i], direct, transfers, flow, breach,
                                    stalled, state, made, x[i], reason, applied.get(i), aside.get(i), counted[i],
                                    records, uses.get(i), i in scarce, rcuts, lapsed)
            payload["preservation_transfers"] = tuple(
                (m.order_id, m.donor, m.recipient, m.amount) for m in division.transfers if m.jurisdiction == i
            )
            payload["preservation_from_slack"] = tuple(
                (k, v) for k,v in sorted(division.additional.items()) if k[0] == i
            )
            payload["displaced"] = uses[i].displaced if i in uses else ()
            # Amendment 5 section 5: three separate records for each deprivation under review. Where it was
            # accounted for, which orders materially contributed to it, and who may therefore not review it.
            payload["causal_review"] = tuple({
                "case": kind.value,
                "accounting_jurisdiction": accounting[kind],
                **causation.review_categories(findings[kind], barred_orders[kind]),
                "review_exclusions": excluded(i, acts[kind]),
                "escalated": any(f.escalated for f in findings[kind]),
                "determination": [f.terms() for f in findings[kind]],
            } for kind in (CaseKind.WITHHELD, CaseKind.REALLOCATION_CUT) if kind in barred_orders)
            chain = old.records[i]
            record = make_record(chain[-1] if chain else None, round_num, i, payload)
            records[i] = chain + (record,)
            states[i] = state
            reports[i] = NodeReport(i, MappingProxyType(awards), delivered[i], direct, MappingProxyType(transfers),
                                    flow, breach, stalled, opened, state.open_cases,
                                    Fraction(x[i].requested_deposit), made, reason, review,
                                    applied.get(i), aside.get(i), uses[i].kept_back if i in uses else ZERO,
                                    uses[i].cost if i in uses else ZERO, uses[i].affected if i in uses else (),
                                    i in scarce, record, rcuts)
            if f.publish_children_before_commit and i != t.root_id:
                self._state = replace(self._state, nodes=MappingProxyType({**self._state.nodes, i: state}),
                                      records=MappingProxyType({**self._state.records, i: records[i]}))
            self._signal(f"prepared:{i}")

        report = RoundReport(round_num, txn, MappingProxyType(reports))
        return TreeState(round_num, MappingProxyType(states), MappingProxyType(records), digest, txn, report,
                         MappingProxyType(stake), lapsed)

    def _pay_surplus(self, round_num, commons, left, asks, x):
        """Return (paid, part of it unverified, commons where surplus is scarce, sizes used).

        Where a shared commons can pay every request in full, sizes need no checking. Where it cannot,
        requests drawing on it count only up to their verified size. Whatever is then left is shared
        equally, not by size, among requests filed but not yet settled.
        """
        t, f = self.topology, self.faults
        groups = self._groups(commons, left, asks)
        raw = {k: a.surplus for k, a in asks.items()}
        paid = proportional_fill(raw, groups)
        none = {k: ZERO for k in asks}
        scarce = set()
        for n in commons:
            keys = [k for k in asks if k[0] in t.subtree[n]]
            if t.children[n] and left[n] == sum((paid[k] for k in keys), ZERO) and any(paid[k] < raw[k] for k in keys):
                scarce.add(n)
        if f.surplus_by_request_size or not scarce:
            return paid, none, scarce, {}
        sized, open_to = {}, {}                                    # what each may draw: verified, and beyond that
        waiting: Dict[str, Dict[EntityKey, Fraction]] = {}         # request -> everyone who filed it
        for i in t.order:
            if not any(a in scarce for a in t.ancestors[i]):
                continue
            auths = self._shared_authorities(i)
            filed = self._filed_claims(i, x[i])
            bounds = surplus_bounds(auths, i, filed, round_num)
            pending = surplus_waiting_by_obligation(auths, i, filed, round_num)
            for k in (k for k in asks if k[0] == i):
                size, _ = bounds.get(k[1], (ZERO, ZERO))
                sized[k] = min(asks[k].discretionary, size)
                open_to[k] = asks[k].discretionary - sized[k]
                for obligation, amount in pending.get(k[1], {}).items():
                    waiting.setdefault(obligation, {})[k] = amount
        first = proportional_fill({k: a.extra_operating + sized.get(k, a.discretionary) for k, a in asks.items()}, groups)
        rest = [(keys, room - sum((first[k] for k in keys), ZERO)) for keys, room in groups]
        then = {**none, **equal_obligation_fill(waiting, open_to, rest)}
        return {k: first[k] + then[k] for k in asks}, then, scarce, sized

    # -- helpers --------------------------------------------------------------------------------------------

    def _fault_split_operating(self, asks, paid_p, plans, refill):
        """Only for the SF04a planted fault: each child gets an equal slice of the parent's allowance."""
        t = self.topology
        paid: Dict[EntityKey, Fraction] = {k: ZERO for k in asks}
        left = {}
        for n, plan in plans.items():
            kids = t.children[n]
            if not kids:
                left[n] = plan.ordinary
                continue
            part, spent = plan.ordinary / len(kids), ZERO
            for c in kids:
                keys = [k for k in asks if k[0] in t.subtree[c]]
                room = max(ZERO, part - sum((paid_p[k] for k in keys), ZERO))
                paid.update(proportional_fill({k: asks[k].operating for k in keys}, [(keys, room)]))
                spent += sum((paid_p[k] + paid[k] for k in keys), ZERO)
            left[n] = max(ZERO, plan.ordinary - spent - refill[n])
        return paid, left

    @staticmethod
    def _budget(available: Fraction, need: Fraction) -> CapacityBudget:
        return CapacityBudget(available, ZERO, available, need, max(ZERO, need - available), need > available, False)

    def _order_terms(self, order: PanelOrder, round_num: int,
                     lapsed: Collection[Decision]) -> Optional[Tuple[Fraction, Optional[int]]]:
        """The terms of the loss an order draws on, leaving out anything its own panels did to widen them."""
        return self._terms(self.losses[order.loss_id], round_num, lapsed, (*order.seats, *order.exception_seats))

    def _review_overdue(
        self,
        order: PanelOrder,
        round_num: int,
        cuts: Collection[EntityKey] = (),
        active_episodes: Mapping[str, int] = MappingProxyType({}),
    ) -> bool:
        """Whether a cut this order made, or continues along the same constrained supply path, is overdue for review."""
        cut_paths = {
            f"{qualified(k)}@{tok}"
            for k in cuts
            for tok in self._path_tokens(k[0], active_episodes)
        }
        for state in self._state.nodes.values():
            for case in state.open_cases + state.closed_cases:
                since = self._waiting_since(case) if case.kind in CUTS else None
                if since is None:
                    continue
                made = [r for r, kind, name in case.acts if r >= since and (kind, name) == ("order", order.order_id)]
                if made and round_num > case.due_after(made[0]):
                    return True
                if not cut_paths:
                    continue
                continued = [r for r, kind, name in case.acts if r >= since and kind == "path" and name in cut_paths]
                if continued and round_num > case.due_after(continued[0]):
                    return True
        return False

    def _authority_problem(self, order: PanelOrder, round_num: int, lapsed: Collection[Decision]) -> Optional[str]:
        """Why an order may not act this round. The wording stays the same while the cause does."""
        if ("order", order.order_id, 0) in lapsed:
            return "it lost its independence and needs a fresh decision; referred for review"
        if self._review_overdue(order, round_num):
            return "the review of a cut it made is overdue; it waits until an independent panel completes it"
        if order.exception is None:
            return None
        if order.loss_id is None:
            return "its exception cites no registered loss; referred for review"
        if self._order_terms(order, round_num, lapsed) is None:
            return f"the authority for loss {order.loss_id!r} is not in force; referred for review"
        return None

    def _order_problem(self, order: PanelOrder, plan: SupplyPlan, need: Mapping[EntityKey, Fraction],
                       whole: Collection[EntityKey], inside: Collection[str]) -> Optional[str]:
        """Ask Stage E's own emergency rules whether the panel's division is lawful this round."""
        keys = sorted(k for k in need if k[0] in inside)
        entities = [EntityRoundInput(qualified(k), qualified(k), need[k], ZERO, (), k in whole) for k in keys]
        try:
            resolve_ecological_emergency(
                order.case_id, order.first_round, self._budget(plan.preservation_capacity, plan.preservation_demand),
                entities, ControllerPolicy(ZERO, ZERO),
                panel_allocations={qualified(k): v for k, v in order.allocations.items()}, panel_reason=order.reason)
        except ValueError as e:
            return str(e)
        return None

    def _settle_through_stage_bcd(self, node_id, round_num, entities, x, awards, by_hand, strict) -> bool:
        """Pay this holon's entities with the real Stage B-C-D gate and insist it agrees, entity by entity.

        Unverified leftovers are Stage F's own step after Stage B's three, so they are compared without.
        """
        if not entities:
            return False
        due = {i: a.total - a.unverified_surplus for i, a in awards.items()}
        direct = sum(due.values(), ZERO)
        need = sum((e.preservation_cost for e in entities), ZERO)
        short = need > direct
        if short and (by_hand or any(e.preservation_indivisible and e.preservation_cost > 0 for e in entities)):
            kwargs = ({"panel_allocations": {i: a.preservation for i, a in awards.items()},
                       "panel_reason": "division fixed across the tree"} if by_hand else {"deadline_expired": True})
            if by_hand and direct == 0:
                return True
            got = resolve_ecological_emergency(f"{node_id}-r{round_num}", round_num, self._budget(direct, need),
                                               entities, ControllerPolicy(ZERO, ZERO), **kwargs)
            allocations, review = got.allocations, got.requires_retrospective_review
        else:
            got = self.topology.nodes[node_id].governance.run_round(round_num, direct, entities, dict(x.sponsors))
            allocations, review = got.allocation.allocations, False
        if strict and due != dict(allocations):
            raise InvariantError(f"{node_id}: tree allocation and Stage B-D settlement disagree")
        return review

    def _payload(self, i, round_num, txn, digest, awards, delivered, direct, transfers, flow, breach, stalled, state,
                 made, x, reason, applied, aside, counted, records, use, scarce, rcuts, lapsed) -> Dict[str, Any]:
        t, h = self.topology, self.topology.nodes[i]
        gate = h.governance
        commons = None
        if flow is not None:
            s, p = flow.step, flow.plan
            commons = {
                "opening_stock": s.opening_stock, "opening_reserve": s.opening_reserve,
                "preservation_demand": p.preservation_demand, "ordinary_allowance": p.ordinary,
                "authorized_reserve_draw": p.reserve_draw, "authorized_exception": p.exception,
                "source": p.source.value, "extraction": s.extraction, "reserve_draw": s.reserve_draw,
                "reserve_deposit": s.reserve_deposit, "refill": flow.refill, "voluntary_deposit": made,
                "deposit_requested": Fraction(x.requested_deposit), "deposit_deferred_reason": reason,
                "post_harvest_stock": s.post_extraction_stock, "growth": s.growth,
                "requested_shock": s.requested_shock, "realized_shock": s.realized_shock,
                "closing_stock": s.closing_stock, "closing_reserve": s.closing_reserve,
                "breach": breach.kind.value, "harvest_breach": breach.caused_by_harvest, "stalled": stalled,
                "open_cases": [[c.case_id, c.rounds_open, c.unmet_preservation, list(c.causes), list(c.events),
                                [list(a) for a in c.acts]] for c in state.open_cases],
                "panel_order_applied": applied, "panel_order_set_aside": aside,
                "exception_used": None if use is None else
                [use.order_id, use.loss, use.kept_back, use.cost, use.counted,
                 [[*k, v] for k, v in use.affected]],
                "surplus_is_scarce": scarce,
            }
        return {
            "path": t.paths[i], "topology_version": t.version, "round_num": round_num, "transaction_id": txn,
            "input_digest": digest,
            "awards": tuple((e, a.preservation, a.operating, a.surplus) for e, a in sorted(awards.items())),
            "gaps": tuple((e, a.preservation_gap, a.unrecognized_preservation, a.withheld)
                          for e, a in sorted(awards.items())),
            # Recognition, entitlement, delivery and preservation, side by side.
            "continuity": tuple((e, a.recognized, a.entitlement, a.preservation, a.continuity.value,
                                 None if a.viability is None else a.viability.value, a.complement, a.redirected)
                                for e, a in sorted(awards.items())),
            "unverified_surplus": tuple((e, a.unverified_surplus) for e, a in sorted(awards.items())),
            "reallocation_cuts": tuple((e, amt, list(ords)) for e, amt, ords in rcuts),
            "delivered_total": delivered, "direct_use": direct,
            "transfers": tuple(sorted(transfers.items())), "commons": commons,
            "child_digests": tuple((c, records[c][-1].entry_hash) for c in t.children[i]),
            "restrictions": {
                "quarantined": sorted(gate.bc_bridge.active_quarantined_assignments(round_num)),
                "suspended": sorted(e.entity_id for e in counted
                                    if gate.sanctions.is_discretionary_suspended(e.entity_id, round_num)),
            },
            # Decisions bind in full, whether or not they changed an award this round.
            "decisions": None if self.faults.leave_decisions_out_of_ledger else {
                "recognition": None if h.authority is None else canonical_digest(h.authority.record_terms()),
                "panel_orders": [[o.order_id, o.digest] for o in self.orders if o.node_id == i],
                "withdrawals": [[o.order_id, self.withdrawals[o.order_id].digest] for o in self.orders
                                if o.node_id == i and o.order_id in self.withdrawals],
                "losses": [[lid, rec.digest] for lid, rec in sorted(self.losses.items())
                           if i == t.root_id or rec.jurisdiction == i],
                "loss_terms": [[lid, self._terms(rec, round_num, lapsed)]
                               for lid, rec in sorted(self.losses.items()) if i == t.root_id or rec.jurisdiction == i],
                "approvals": [[a.approval_id, a.digest] for a in self.approvals
                              if i == t.root_id or a.jurisdiction == i],
                "lapsed": [list(d) for d in sorted(lapsed)] if i == t.root_id else None,
                "reviews": [[v.case_id, v.digest] for v in self.reviews if v.node_id == i],
                "sanctions": [len(gate.sanctions.chain), gate.sanctions.chain[-1].entry_hash]
                if gate.sanctions.chain else None,
                "evidence_holds": [len(gate.bc_bridge.vault.chain), gate.bc_bridge.vault.chain[-1].entry_hash]
                if gate.bc_bridge.vault.chain else None,
            },
        }


def review_dispositions(use, transfers):
    """Keep both findings when the same order's transfer joins a withholding review."""
    requests = [(k, causation.WITHHELD) for k, _ in use.affected]
    donors = dict.fromkeys(k for k, _ in use.displaced)
    reviewed = {k for k, _ in use.reviewed}
    for move in transfers:
        if move.amount > ZERO and move.order_id == use.order_id and move.donor in reviewed:
            donors[move.donor] = None
    # Inquiry.find reads the whole donor journal, independently of the debit allowance.
    return requests + [(k, causation.TRANSFERRED) for k in donors]
