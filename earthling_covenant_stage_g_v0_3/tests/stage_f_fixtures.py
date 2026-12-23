"""Shared builders for the Stage F suites. Pilot commons: capacity 120, floor 20, target 60, flow 7.5."""
from __future__ import annotations

from fractions import Fraction as F
from typing import Iterable, Mapping, Optional

from stage_b.models import AssignmentClaim, EntityRoundInput
from stage_b.verification import PanelVote, VerifierProfile
from stage_e.ecology import EcosystemState
from stage_f.coupling import HolonTree
from stage_f.faults import StageFFaults
from stage_f.holon import CaseKind, Commons, Holon, NodeRoundInput
from stage_f.recognition import SharedEvidence, default_claims
from stage_f.supply import CommonsPolicy, SupplyRule

PANEL = frozenset({"P1", "P2", "P3", "P4", "P5", "P6", "P9", "P10", "J1", "J2"})
VOTES = (PanelVote("P1", True), PanelVote("P2", True))
APPEAL_VOTES = (PanelVote("P3", True), PanelVote("P4", True))
FRESH_VOTES = (PanelVote("P9", True), PanelVote("P10", True))      # sits on no order, approval or loss in these tests
REGISTRAR_VOTES = (PanelVote("J1", True), PanelVote("J2", True))  # register losses, and sit on nothing else
APPROVAL_VOTES = (PanelVote("P5", True), PanelVote("P6", True))
REVIEWERS = (VerifierProfile("R1"), VerifierProfile("R2"))
REVIEW_VOTES = (PanelVote("R1", True), PanelVote("R2", True))
REVIEW_PANEL = frozenset(v.member_id for v in REVIEW_VOTES)   # people with no part in any order, approval or loss


def review_cuts(tree: HolonTree) -> None:
    """Have a panel with no part in them review every cut still waiting, so that orders may keep acting.

    For tests about something else. An order waits while the review of one of its cuts is overdue.
    """
    for case, _ in tree.review_queue():
        if case.kind in (CaseKind.WITHHELD, CaseKind.REALLOCATION_CUT):
            tree.complete_review(case.case_id, "reviewed on time", REVIEW_VOTES, REVIEW_PANEL)


def policy(rule=SupplyRule.STAGE_F, flow=F(15, 2), target=60, refill=1, **kw) -> CommonsPolicy:
    return CommonsPolicy(F(target), F(flow), F(refill), rule=rule, **kw)


def commons(stock=100, reserve=0, cap=0, k=120, floor=20, **kw) -> Commons:
    return Commons(EcosystemState(F(stock), F(reserve), F(k), F(floor), F(max(cap, reserve))), policy(**kw))


def person(name, p=2, o=2, w=2, indivisible=False) -> EntityRoundInput:
    claims = (AssignmentClaim(f"{name}-job", "work", F(o), F(o), F(o)),) if o else ()
    return EntityRoundInput(name, name, F(p), F(w), claims, indivisible)


def evidence(amount, independent=True, by="lab", digest="evidence", floor=0) -> SharedEvidence:
    return SharedEvidence(digest, by, independent, F(amount), F(floor))


def recognize(tree: HolonTree, inputs: Mapping[str, NodeRoundInput], only: Optional[Iterable[str]] = None) -> None:
    """Take every filed claim through the real shared review, with two independent reviewers."""
    t = tree.topology
    for n in t.order:
        authority = t.nodes[n].authority
        if authority is None or t.nodes[n].commons is None:
            continue
        for i, x in inputs.items():
            if i not in t.subtree[n]:
                continue
            for c in default_claims(i, x.entities) if x.claims is None else x.claims:
                if only is not None and c.obligation_id not in only:
                    continue
                if authority.latest_for((i, c.entity_id), c.need_class, c.obligation_id) is not None:
                    continue
                authority.review((i, c.entity_id), c.need_class, c.obligation_id, c.amount,
                                 evidence(c.amount, floor=c.floor), REVIEWERS, REVIEW_VOTES, 0,
                                 c.assignment_id, c.commitment_id, c.floor, valid_through=10**6)


def family(root: Commons, people: Mapping[str, tuple], local: Optional[Mapping[str, Commons]] = None,
           direct: tuple = (), faults: StageFFaults = StageFFaults(), interrupt=None):
    """One root commons, one child per key of `people`, each child with its own ample local commons."""
    local = local or {}
    kids = tuple(Holon(c, commons=local.get(c, commons(stock=100))) for c in sorted(people))
    tree = HolonTree(Holon("root", kids, root), faults, interrupt)
    inputs = {c: NodeRoundInput(tuple(es)) for c, es in people.items()}
    if direct:
        inputs["root"] = NodeRoundInput(tuple(direct))
    recognize(tree, inputs)
    return tree, inputs


def backed(tree: HolonTree, x, node: str, last: int = 10**6, most=F(10**6)):
    """Give an exception the authority Gate v1.3 asks for, for tests about something else, and return it.

    Registers the loss it cites under the document's own name, unless that is already done, and has each
    holon below `node` approve what its claimants may lose.
    """
    first, name = (tree.state.round_num or 0) + 1, x.loss_id or x.evidence_digest
    if name not in tree.losses:
        tree.register_loss(name, x.loss_prevented, "preservation units", x.finding, (x.evidence_digest,), first, node,
                           "lab", True, REGISTRAR_VOTES, PANEL)
    for n in tree.topology.subtree[node]:
        owed = {(n, e): F(most) for e in tree.state.report.nodes[n].awards}
        if n != node and owed:
            tree.approve_effect(name, n, owed, "they can wait, and the loss cannot", "lab", True, APPROVAL_VOTES, PANEL,
                                first, last)
    return x


def with_shock(inputs: Mapping[str, NodeRoundInput], node: str, amount) -> dict:
    old = inputs.get(node, NodeRoundInput())
    return {**inputs, node: NodeRoundInput(old.entities, old.claims, old.sponsors, F(amount), old.requested_deposit)}


def got(report, *children) -> tuple:
    return tuple(report.nodes[c].delivered_total for c in children)
