"""Stage F gate v1.2: every blocking case, clean and with each planted fault.

A fault counts as caught only if the named check fails. Any other exception is a suite error.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from fractions import Fraction as F
import sys
from typing import Callable, Dict, Tuple

from stage_b.models import AssignmentClaim, EntityRoundInput, NeedClass
from stage_b.verification import VerifierProfile
from stage_c.evidence_vault import CommitRevealEvidenceVault, GateStatus
from stage_d.appeals import EvidenceBundle
from stage_d.sanctions import SanctionTier
from stage_f.coupling import Continuity, ContinuityException, HolonTree
from stage_f.experiments import ARMS, matched_extraction_delta, matched_run, review_schedules, spaced_schedules
from stage_f.faults import StageFFaults
from stage_f.holon import Breach, CaseKind, Holon, NodeRoundInput
from stage_f.ledger import LedgerRecord, _hash
from stage_f.recognition import SIZE_CRITERION, RecognitionStatus, SharedClaim, Viability, default_claims
from stage_f.supply import Source, SupplyRule
from tests.stage_f_fixtures import (
    APPEAL_VOTES, PANEL, REVIEW_VOTES, REVIEWERS, VOTES, backed, commons, evidence, family, got, person, recognize,
    with_shock,
)
from stage_b.verification import PanelVote


class GateFailure(AssertionError):
    def __init__(self, check: str, detail: object = "") -> None:
        super().__init__(f"{check}: {detail}")
        self.check = check


def check(name: str, ok: bool, detail: object = "") -> None:
    if not ok:
        raise GateFailure(name, detail)


def faults_for(name: str = "") -> StageFFaults:
    return StageFFaults(**{name: True}) if name else StageFFaults()


@dataclass(frozen=True)
class GateCase:
    case_id: str
    title: str
    run: Callable[[StageFFaults], None]
    catches: Dict[str, str]                                   # fault switch -> check that must fail


def stock(tree, node="root"):
    return tree.state.nodes[node].commons.stock


def reserve(tree, node="root"):
    return tree.state.nodes[node].commons.reserve


# -- SF01 --------------------------------------------------------------------------------------------------


def sf01(f: StageFFaults) -> None:
    open_root = lambda: commons(rule=SupplyRule.OPEN_ACCESS)
    alone, x = family(open_root(), {"A": (person("a"),)}, faults=f)
    for r in range(1, 601):
        rep = alone.run_round(r, x)
        check("one_child_survives", rep.award("A", "a").total == 6 and stock(alone) > 60, r)
    pair, x = family(open_root(), {"A": (person("a"),), "B": (person("b"),)}, faults=f)
    emptied = None
    for r in range(1, 41):
        rep = pair.run_round(r, x)
        if emptied is not None:
            check("no_service_after_exhaustion", got(rep, "A", "B", "root") == (0, 0, 0), r)
        elif stock(pair) == 0:
            emptied = r
        check("each_child_locally_compliant",
              all(rep.nodes[c].flow.step.post_extraction_stock >= 60 and not rep.nodes[c].breach.at_close
                  and rep.nodes[c].flow.step.extraction <= rep.nodes[c].flow.plan.ordinary for c in "AB"), r)
    check("shared_stock_empties_in_round_16", emptied == 16, emptied)


# -- SF02 --------------------------------------------------------------------------------------------------


def sf02(f: StageFFaults) -> None:
    people = {"A": (person("a"),), "B": (person("b"),)}
    tree, x = family(commons(), people, direct=(person("d"),), faults=f)
    for r in range(1, 41):
        rep = tree.run_round(r, with_shock(x, "root", {6: -52, 20: -45}.get(r, 0)))
        flow, n = rep.nodes["root"].flow, rep.nodes["root"]
        s, e, left = flow.step.opening_stock, flow.step.extraction, flow.step.post_extraction_stock
        served = sum(got(rep, "A", "B")) + n.direct_use
        check("direct_use_is_charged", e + flow.step.reserve_draw - flow.step.reserve_deposit == served, (r, e, served))
        allowance = min(F(15, 2), max(F(0), s - 60))          # recomputed here, not read from the engine
        if e > allowance:
            others = sum(a.operating + a.surplus for m in rep.nodes.values() for a in m.awards.values())
            replaces = flow.step.growth >= e
            rises = left + flow.step.growth >= s + F(6) / 4
            check("aggregate_within_shared_limit",
                  e <= F(15, 2) and left >= 20 and others == 0 and (replaces or rises), (r, s, e))
        check("harvest_never_crosses_floor", left >= min(s, 20), r)
    first, x = family(commons(), people, direct=(person("d"),), faults=f)
    check("round_one_total", sum(got(first.run_round(1, x), "A", "B")) + first.state.report.nodes["root"].direct_use
          == F(15, 2))
    hit, x = family(commons(), people, faults=f)
    rep = hit.run_round(1, with_shock(x, "root", -90))
    check("shock_breach_reported_separately", rep.nodes["root"].breach.kind is Breach.CLOSING_ONLY
          and not rep.nodes["root"].breach.caused_by_harvest)


# -- SF03 --------------------------------------------------------------------------------------------------


def sf03(f: StageFFaults) -> None:
    people = {"A": (person("a", 2, 0, 0),), "B": (person("b", 3, 0, 0),)}
    cases = ((commons(64, 4, 16), 4, 2, 0), (commons(100, 0, 16), 7, 0, 1))
    for start, live, draw, deposit in cases:
        tree, x = family(start, people, direct=(person("d", 1, 0, 0),), faults=f)
        rep = tree.run_round(1, with_shock(x, "root", -3))
        n, st = rep.nodes["root"], rep.nodes["root"].flow.step
        check("live_harvest_matches_hand_count", st.extraction == live, (live, st.extraction))
        check("reserve_moves_match_hand_count", (st.reserve_draw, st.reserve_deposit) == (draw, deposit))
        check("transfers_are_what_children_received",
              dict(n.transfers) == {"A": 2, "B": 3} and n.direct_use == 1 and got(rep, "A", "B") == (2, 3))
        # Consolidated: across all three stocks, only service, growth and shocks change the total.
        before = sum(h.commons.opening.stock + h.commons.opening.reserve for h in tree.topology.nodes.values())
        after = sum(s.commons.stock + s.commons.reserve for s in tree.state.nodes.values())
        grown = sum(m.flow.step.growth + m.flow.step.realized_shock for m in rep.nodes.values())
        check("consolidated_balance", after == before - (6 + 2 + 3) + grown)


# -- SF04 --------------------------------------------------------------------------------------------------


def sf04a(f: StageFFaults) -> None:
    supply_8 = lambda: commons(68, flow=F(8))
    a = person("a", 2, 0, 8)
    tree, x = family(supply_8(), {"A": (a,), "B": (person("b", 2, 6, 0),)}, faults=f)
    check("classes_ranked_before_children", got(tree.run_round(1, x), "A", "B") == (2, 6))
    tree, x = family(supply_8(), {"A": (a,), "B": (person("b", 2, 1, 0),)}, faults=f)
    check("unused_supply_is_returned", got(tree.run_round(1, x), "A", "B") == (5, 3))
    # The same result when B wants 6 but its own commons can only spare 3.
    tree, x = family(supply_8(), {"A": (a,), "B": (person("b", 2, 6, 0),)}, {"B": commons(63)}, faults=f)
    check("unused_supply_is_returned", got(tree.run_round(1, x), "A", "B") == (5, 3))


def _claims(*rows) -> Tuple[SharedClaim, ...]:
    return tuple(SharedClaim(doc, acct, "a", NeedClass.PRESERVATION, duty, F(2)) for doc, acct, duty in rows)


def sf04b(f: StageFFaults) -> None:
    supply_3 = lambda: commons(20, 3, 16)
    own = ("doc1", "acct1", "duty-1")

    def award(rows, recognized, say=None):
        tree, _ = family(supply_3(), {"A": (), "B": (person("b", 2, 0, 0),)}, faults=f)
        x = {"A": NodeRoundInput((person("a", 2 * len(rows), 0, 0),), _claims(*rows)),
             "B": NodeRoundInput((person("b", 2, 0, 0),))}
        recognize(tree, x, only=recognized)
        if say:
            say(tree)
        return tree, x, got(tree.run_round(1, x), "A", "B")

    equal = (F(3, 2), F(3, 2))
    check("one_claim_each", award([own], {"duty-1"})[2] == equal)
    aliases = [own, ("doc2", "acct2", "duty-1"), ("doc3", "acct3", "duty-1")]
    check("aliases_and_unsupported_claims_not_counted", award(aliases, {"duty-1"})[2] == equal)

    fresh = [own, ("doc2", "acct1", "duty-2"), ("doc3", "acct1", "duty-3")]

    def child_vouches_for_itself(tree):
        authority = tree.topology.nodes["root"].authority
        for duty in ("duty-2", "duty-3"):
            d = authority.review(("A", "a"), NeedClass.PRESERVATION, duty, F(2),
                                 evidence(2, independent=False, by="A"), REVIEWERS, REVIEW_VOTES, 0)
            check("refusal_is_reasoned_and_open_to_appeal",
                  d.status is RecognitionStatus.REFUSED and d.reason != "" and d.appeal_open_to_claimant)

    tree, x, split = award(fresh, {"duty-1"}, child_vouches_for_itself)
    check("aliases_and_unsupported_claims_not_counted", split == equal, split)
    held = tree.state.report.award("A", "a")
    check("refusal_leaves_local_claim_and_standing", held.standing_intact and held.unrecognized_preservation == 4
          and x["A"].entities[0].preservation_cost == 6
          and not tree.topology.nodes["A"].governance.sanctions.orders)

    # On appeal, with independent evidence and reviewers who have not judged the claim before.
    authority = tree.topology.nodes["root"].authority
    same = authority.appeal(("A", "a"), NeedClass.PRESERVATION, "duty-2", F(2), evidence(2), REVIEWERS, REVIEW_VOTES, 2)
    check("same_reviewers_cannot_hear_appeal", same.status is RecognitionStatus.REFUSED)
    fresh_panel = (VerifierProfile("R3"), VerifierProfile("R4"))
    won = authority.appeal(("A", "a"), NeedClass.PRESERVATION, "duty-2", F(2), evidence(2), fresh_panel,
                           (PanelVote("R3", True), PanelVote("R4", True)), 2)
    check("appeal_can_succeed", won.status is RecognitionStatus.RECOGNIZED)
    check("genuine_obligations_counted", award(fresh, {"duty-1", "duty-2", "duty-3"})[2] == (F(9, 4), F(3, 4)))


W = NeedClass.DISCRETIONARY
FRESH = tuple(VerifierProfile(n) for n in ("R3", "R4"))
FRESH_VOTES = tuple(PanelVote(n, True) for n in ("R3", "R4"))


def sf04c(f: StageFFaults) -> None:
    """Preservation takes 4 of the 6 on offer, so 2 units of surplus are left for two requests."""
    def tree_for(a, b, stock=66):
        tree, _ = family(commons(stock), {"A": (), "B": ()}, faults=f)
        x = {i: NodeRoundInput((person(i.lower(), 2, 0, w),)) for i, w in (("A", a), ("B", b))}
        recognize(tree, x, only={"A/a:preservation", "B/b:preservation"})
        return tree, x, tree.topology.nodes["root"].authority

    def verify(authority, who, duty, amount, through=99, reviewers=REVIEWERS, votes=REVIEW_VOTES, at=0, how="review"):
        return getattr(authority, how)((who, who.lower()), W, duty, F(amount), evidence(amount), reviewers, votes, at,
                                       valid_through=through)

    surplus = lambda rep: tuple(rep.award(i, i.lower()).surplus for i in "AB")
    for verified in (True, False):
        for a_asks in (2, 200):
            tree, x, authority = tree_for(a_asks, 2)
            if verified:
                verify(authority, "A", "A/a:request", 2)
                verify(authority, "B", "B/b:request", 2)
            rep = tree.run_round(1, x)
            check("size_of_request_gains_nothing", surplus(rep) == (1, 1), (verified, a_asks, surplus(rep)))
            check("preservation_untouched", all(rep.award(i, i.lower()).preservation == 2 for i in "AB"))
    tree, x, authority = tree_for(200, 2)
    verify(authority, "A", "A/a:request", 6)
    verify(authority, "B", "B/b:request", 2)
    check("a_verified_increase_counts", surplus(tree.run_round(1, x)) == (F(3, 2), F(1, 2)))
    tree, x, authority = tree_for(200, 2)
    verify(authority, "B", "B/b:request", 2)
    check("verified_requests_come_first", surplus(tree.run_round(1, x)) == (0, 2))

    tree, x, authority = tree_for(2, 2)                        # B files the request already recognized for A
    verify(authority, "A", "shared-request", 2)
    for i in "AB":
        docs = tuple(replace(d, obligation_id="shared-request") if d.need_class is W else d
                     for d in default_claims(i, x[i].entities))
        x[i] = replace(x[i], claims=docs)
    check("one_request_counts_once_across_holons", surplus(tree.run_round(1, x)) == (2, 0))

    tree, x, authority = tree_for(2, 2)
    verify(authority, "A", "A/a:request", 2, through=1)
    verify(authority, "B", "B/b:request", 2)
    check("current_recognition_counts", surplus(tree.run_round(1, with_shock(x, "root", F(3, 8) - F(15, 4)))) == (1, 1)
          and stock(tree) > 63, stock(tree))
    later = surplus(tree.run_round(2, x))
    check("lapsed_recognition_stops_counting", later[1] > 0 and later[0] == max(F(0), sum(later) - 2), later)
    cut = authority.reassess("B/b:request", evidence(0), FRESH, FRESH_VOTES, 3)
    check("reassessment_can_shrink_a_request", cut.status is RecognitionStatus.RECOGNIZED and cut.amount == 0)
    back = verify(authority, "B", "B/b:request", 2, reviewers=tuple(VerifierProfile(n) for n in ("R5", "R6")),
                  votes=(PanelVote("R5", True), PanelVote("R6", True)), at=3, how="appeal")
    check("a_reassessment_can_be_appealed", back.amount == 2)

    tree, x, authority = tree_for(1, 1, 100)                   # 3.5 left for requests of 2: nothing needs checking
    rep = tree.run_round(1, x)
    check("no_check_without_scarcity", surplus(rep) == (1, 1) and not rep.nodes["root"].surplus_is_scarce)

    # The criterion itself is open to challenge, but not before the people who wrote it.
    refused = authority.review(("A", "a"), W, "q", F(2), evidence(2, False), REVIEWERS, REVIEW_VOTES, 2, valid_through=9)
    check("refusal_names_its_criterion", refused.status is RecognitionStatus.REFUSED
          and refused.criterion_id == SIZE_CRITERION and refused.appeal_open_to_claimant)
    authors = tuple(VerifierProfile(n, authored_criteria=frozenset({SIZE_CRITERION})) for n in ("R3", "R4"))
    hear = lambda who: authority.challenge_criterion(SIZE_CRITERION, "A", "it rewards paperwork", who, FRESH_VOTES, 2)
    check("authors_cannot_hear_the_challenge", not hear(authors).upheld)
    check("a_criterion_can_be_struck", hear(FRESH).upheld and not authority.criteria[SIZE_CRITERION].in_force(2))
    authority.adopt_criterion("size-v2", "Size and evidence only, with plain-language filing.", 2)
    again = authority.review(("A", "a"), W, "q", F(2), evidence(2), FRESH, FRESH_VOTES, 2, valid_through=9,
                             criterion_id="size-v2")
    check("refusals_under_it_can_be_filed_afresh", again.status is RecognitionStatus.RECOGNIZED)


def sf04d(f: StageFFaults) -> None:
    tree, x = family(commons(), {"A": (person("a", 2, 0, 0),), "B": (person("b", 2, 0, 0),)}, faults=f)
    x["A"] = NodeRoundInput((person("a", 4, 0, 0),))
    tree.run_round(1, x)
    authority = tree.topology.nodes["root"].authority
    d = authority.appeal(("A", "a"), NeedClass.PRESERVATION, "A/a:preservation", F(4), evidence(1), FRESH, FRESH_VOTES, 2)
    award = tree.run_round(2, x).award("A", "a")
    check("application_never_lowers_entitlement", award.entitlement == 2 and award.preservation == 2, (d.amount, award))
    raised = authority.appeal(("A", "a"), NeedClass.PRESERVATION, "A/a:preservation", F(4), evidence(4),
                              tuple(VerifierProfile(n) for n in ("R5", "R6")),
                              (PanelVote("R5", True), PanelVote("R6", True)), 3)
    check("a_supported_increase_is_recognized", raised.amount == 4
          and tree.run_round(3, x).award("A", "a").preservation == 4)

    # A's 'archive' work is recognized with priority. Naming other work in the document gains nothing.
    a = EntityRoundInput("a", "a", F(0), F(0), (AssignmentClaim("aa", "archive", F(4), F(4), F(4)),
                                                AssignmentClaim("ab", "translate", F(4), F(4), F(4))))
    tree = HolonTree(Holon("root", (Holon("A"), Holon("B")), commons(64)), f)
    doc = default_claims("A", (a,))[0]
    x = {"A": NodeRoundInput((a,), (doc,)), "B": NodeRoundInput((person("b", 0, 4, 0),))}
    recognize(tree, x)
    x["A"] = NodeRoundInput((a,), (replace(doc, assignment_id="ab", commitment_id="translate"),))
    check("recognition_stays_with_its_assignment", got(tree.run_round(1, x), "A", "B") == (0, 4))


# -- SF05 --------------------------------------------------------------------------------------------------


def _pair(p=2):
    return {"A": (person("a", p, 0, 0),), "B": (person("b", p, 0, 0),)}


def sf05a(f: StageFFaults) -> None:
    tree, x = family(commons(20, 3, 16), _pair(), faults=f)
    x = {**x, "root": NodeRoundInput(requested_deposit=F(1))}
    rep = tree.run_round(1, x)
    n = rep.nodes["root"]
    check("reserve_drawn_despite_deposit_request", got(rep, "A", "B") == (F(3, 2), F(3, 2)))
    check("deposit_deferred", n.deposit_made == 0 and n.deposit_deferred_reason == "preservation_priority_over_storage")
    check("reserve_debited_once", reserve(tree) == 0 and n.flow.step.reserve_draw == 3)
    check("gap_is_recorded", all(rep.award(c, c.lower()).preservation_gap == F(1, 2) for c in "AB"))
    check("case_opened", [c.kind for c in n.open_cases] == [CaseKind.TEMPORARY_SHORTAGE])


def sf05b(f: StageFFaults) -> None:
    tree, x = family(commons(25), _pair(), faults=f)
    rep = tree.run_round(1, x)
    paid = sum(got(rep, "A", "B"))
    check("partial_supply_is_delivered", paid > 0)
    check("stock_rises_by_a_quarter_of_need", stock(tree) >= 25 + 1, stock(tree))
    check("exact_partial", paid == F(59, 19) and got(rep, "A", "B") == (F(59, 38), F(59, 38)) and stock(tree) == 26)
    check("same_round_not_pending", rep.nodes["root"].flow.plan.source is Source.PARTIAL_EXCEPTION)
    check("full_next_round", sum(got(tree.run_round(2, x), "A", "B")) == 4)
    for r in range(3, 41):
        tree.run_round(r, x)
    check("commons_recovers", stock(tree) >= 60)
    for opening, expected in ((21, 1), (20, 0), (15, 0)):
        tree, x = family(commons(opening), _pair(), faults=f)
        check("low_stock_amounts", sum(got(tree.run_round(1, x), "A", "B")) == expected, opening)


def sf05c(f: StageFFaults) -> None:
    tree, x = family(commons(F(76, 3)), _pair(), faults=f)
    for r in range(1, 6):
        rep = tree.run_round(r, x)
        check("full_preservation_at_stall_point", sum(got(rep, "A", "B")) == 4 and stock(tree) == F(76, 3))
        check("stall_is_flagged", rep.nodes["root"].stalled
              and [(c.kind, c.rounds_open) for c in rep.nodes["root"].open_cases] == [(CaseKind.STALL, r)])
    rep = tree.run_round(6, with_shock(x, "root", 5))
    rep = tree.run_round(7, x)
    check("stall_closes_when_stock_rises", not rep.nodes["root"].stalled and not rep.nodes["root"].open_cases)


def sf05d(f: StageFFaults) -> None:
    tree, x = family(commons(F(135, 2), 0, 16), {"A": (person("a"),), "B": (person("b"),)}, faults=f)
    for r in range(1, 17):
        rep = tree.run_round(r, x)
        check("reserve_refills_under_full_demand", reserve(tree) == r, (r, reserve(tree)))
        check("preservation_before_refill", all(rep.award(c, c.lower()).preservation == 2 for c in "AB"))
        check("refill_before_operating", sum(rep.award(c, c.lower()).operating for c in "AB") == F(5, 2))
    for r in range(17, 21):
        rep = tree.run_round(r, x)
        check("refill_stops_at_cap", reserve(tree) == 16 and sum(got(rep, "A", "B")) == F(15, 2))


def sf05e(f: StageFFaults) -> None:
    tree, x = family(commons(F(135, 2)), _pair(4), faults=f)
    opened = []
    for r in range(1, 11):
        rep = tree.run_round(r, x)
        opened += rep.nodes["root"].opened_cases
        kinds = [c.kind for c in rep.nodes["root"].open_cases]
        check("standing_shortage_is_reported", kinds == [CaseKind.STANDING_SHORTAGE], kinds)
        check("delivers_maximum_flow", sum(got(rep, "A", "B")) == F(15, 2))
    check("one_case_not_one_per_round", len(opened) == 1 and not tree.state.nodes["root"].closed_cases, len(opened))
    case = tree.state.nodes["root"].open_cases[0]
    check("gap_accumulates", case.rounds_open == 10 and case.unmet_preservation == 5)


def sf05f(f: StageFFaults) -> None:
    """Need far above the maximum flow. Expected amounts are solved by hand from G(S - h) - h = 15/8."""
    for opening, expected in ((25, F(45, 19)), (40, F(70, 17))):
        for each in (4, 6, 10, 15):                            # recognized need of 8, 12, 20 and 30
            tree, x = family(commons(opening), _pair(each), faults=f)
            rep = tree.run_round(1, x)
            paid = sum(got(rep, "A", "B"))
            check("large_need_is_still_supplied", paid == expected, (opening, 2 * each, paid))
            check("stock_still_rises", stock(tree) == opening + F(15, 8), stock(tree))
            check("shared_equally_and_reported", got(rep, "A", "B") == (paid / 2, paid / 2)
                  and CaseKind.STANDING_SHORTAGE in [c.kind for c in rep.nodes["root"].open_cases])
    tree, x = family(commons(25), _pair(10), faults=f)
    for r in range(1, 20):
        check("no_round_without_preservation", sum(got(tree.run_round(r, x), "A", "B")) > 0, r)
    check("commons_recovers_under_large_need", stock(tree) >= 60)


def sf05g(f: StageFFaults) -> None:
    """A is recognized for 2 and now says it needs 4, all or nothing. B is recognized for 2, all or nothing."""
    def outcome(supply, finding=None, complement=0):
        tree, x = family(commons(20, supply, 16), {"A": (person("a", 2, 0, 0, True),), "B": (person("b", 2, 0, 0, True),)},
                         faults=f)
        x["A"] = NodeRoundInput((person("a", 4, 0, 0, True),))
        if finding:
            settled = tree.topology.nodes["root"].authority.find_viability(
                ("A", "a"), F(4), finding, "written reasons", evidence(complement or 2), REVIEWERS, REVIEW_VOTES, 1,
                F(complement))
            check("finding_is_accepted", settled is not None)
        rep = tree.run_round(1, x)
        a = rep.award("A", "a")
        check("recognition_entitlement_and_standing_survive",
              (a.recognized, a.entitlement, a.standing_intact, a.unrecognized_preservation) == (2, 2, True, 2), a)
        return tree, x, rep, got(rep, "A", "B"), a

    for supply in (2, 4):
        _, _, _, paid, a = outcome(supply, Viability.NOT_ALONE)
        check("useless_minimum_goes_to_viable_need", paid == (0, 2) and a.redirected == 2
              and a.continuity is Continuity.UNMET, (supply, paid))
    _, _, _, paid, a = outcome(2)
    check("verified_whole_need_first_while_unsettled", paid == (0, 2), paid)
    tree, x, rep, paid, a = outcome(4)
    check("unsettled_minimum_is_still_paid_when_supply_allows", paid == (2, 2))
    check("unsettled_is_never_reported_as_met", a.continuity is Continuity.UNCONFIRMED)
    case = next(c for c in rep.nodes["A"].open_cases if c.kind is CaseKind.UNCONFIRMED_MINIMUM)
    check("triage_is_expedited", case.due_round == 1 and tree.review_queue()[0][0] == case)
    for finding, more in ((Viability.ALONE, 0), (Viability.COVERED, 2)):
        _, _, _, paid, a = outcome(4, finding, more)
        check("viable_minimum_is_delivered_and_met", paid == (2, 2) and a.continuity is Continuity.MET
              and a.complement == more, (finding, paid, a))
        check("viable_minimum_keeps_its_place", outcome(2, finding, more)[3] == (2, 0))
    # A finding can be reconsidered by people who have not judged it, and the claimant is paid again.
    tree, x, _, _, _ = outcome(4, Viability.NOT_ALONE)
    authority = tree.topology.nodes["root"].authority
    retry = lambda who, votes: authority.find_viability(("A", "a"), F(4), Viability.ALONE, "new evidence", evidence(2),
                                                        who, votes, 2)
    check("same_people_cannot_rehear_it", retry(REVIEWERS, REVIEW_VOTES) is None)
    check("a_finding_can_be_reversed", retry(FRESH, FRESH_VOTES) is not None)
    check("a_reversal_restores_delivery", tree.run_round(2, with_shock(x, "root", 0)).award("A", "a").redirected == 0)


# -- SF06 --------------------------------------------------------------------------------------------------


def sf06(f: StageFFaults) -> None:
    free = lambda: commons(25, rule=SupplyRule.OPEN_ACCESS)
    for use, shock, after, close, kind in ((7, 0, 18, F(171, 8), Breach.RECOVERED_DIP), (9, 0, 16, 19, Breach.SUSTAINED),
                                           (2, -10, 23, F(277, 16), Breach.CLOSING_ONLY), (2, 0, 23, F(437, 16), Breach.NONE)):
        tree, x = family(free(), {"A": (person("a", use, 0, 0),)}, {"A": free()}, faults=f)
        rep = tree.run_round(1, with_shock(with_shock(x, "root", shock), "A", shock))
        for node in ("A", "root"):                             # child and parent report alike
            st, b = rep.nodes[node].flow.step, rep.nodes[node].breach
            check("amounts", (st.post_extraction_stock, st.closing_stock) == (after, close), (use, st))
            check("dip_and_close_reported_separately", b.kind is kind, (node, use, b.kind))
            c = tree.state.nodes[node].breaches
            check("overlap_counted_once", c.rounds_with_any_breach == (kind is not Breach.NONE)
                  and c.consecutive_low_closes == b.at_close)


# -- SF07 --------------------------------------------------------------------------------------------------


def _twins(flow, f, local=None):
    """Both children use the same local entity and assignment names on purpose."""
    return family(commons(100, flow=flow), {"A": (person("x", 2, 1, 3),), "B": (person("x", 2, 1, 3),)}, local, faults=f)


def _suspend(tree, node, rounds=1):
    tree.topology.nodes[node].governance.sanctions.issue_sanction(
        "s1", SanctionTier.TIER_2_PRIVILEGE_SUSPENSION, "x", "sponsor", EvidenceBundle("e1", "b" * 64, 1, True),
        VOTES, PANEL, 1, rounds)


def sf07(f: StageFFaults) -> None:
    for flow, expected, saved in ((F(15, 2), (3, F(9, 2)), 0), (F(11), (3, 6), 2)):
        base, x = _twins(flow, f)
        held, _ = _twins(flow, f)
        _suspend(held, "A")
        before, after = base.run_round(1, x), held.run_round(1, x)
        check("sibling_keeps_everything", got(after, "A", "B") == expected, got(after, "A", "B"))
        check("preservation_protected", after.award("A", "x").preservation == 2 and after.award("A", "x").standing_intact)
        delta = matched_extraction_delta(before, after, "root", f)
        check("savings_are_physical", delta.delta_extraction == saved, delta)
    # Appeal upheld: restored from the appeal round on.
    tree, x = _twins(F(15, 2), f)
    _suspend(tree, "A", 5)
    tree.run_round(1, x)
    tree.topology.nodes["A"].governance.sanctions.overturn_sanction("s1", APPEAL_VOTES, PANEL, 2)
    check("appeal_restores_access", got(tree.run_round(2, x), "A", "B") == (F(15, 4), F(15, 4)))
    # A Stage C hold in A.
    tree, x = _twins(F(15, 2), f)
    vault = tree.topology.nodes["A"].governance.bc_bridge.vault
    vault.commit_probe("p1", "x-job", CommitRevealEvidenceVault.compute_commitment("q", "salt"), 1)
    status, _ = vault.unseal_and_verify("p1", "x", "q", "salt", False, 1)
    check("hold_is_active", status is GateStatus.QUARANTINE)
    rep = tree.run_round(1, x)
    check("sibling_keeps_everything", got(rep, "A", "B") == (2, F(11, 2)), got(rep, "A", "B"))
    # A shortage confined to A, still awaiting review.
    tree, x = _twins(F(15, 2), f, {"A": commons(20)})
    for r in range(1, 4):
        rep = tree.run_round(r, x)
        check("open_case_holds_nobody_up", rep.round_num == r and tree.state.round_num == r
              and rep.award("B", "x").preservation == 2, (r, rep.round_num))
    check("open_case_holds_nobody_up", rep.award("A", "x").preservation > 0)


# -- SF08 --------------------------------------------------------------------------------------------------


def _three_tiers(f, middle, scale=F(1), start=100, people=None):
    k = scale
    def pool(s, flow=F(15, 2)):
        return commons(s * k, 0, 16 * k, k=120 * k, floor=20 * k, flow=flow * k, target=60 * k, refill=k)
    people = people or {"L1": (2, 0, 0), "L2": (3, 0, 0), "mid": (1, 0, 0)}
    leaves = tuple(Holon(i, commons=pool(100)) for i in ("L1", "L2"))
    if middle == "absent":
        root = Holon("root", leaves, pool(start))
    else:
        root = Holon("root", (Holon("mid", leaves, {"clear": None, "ample": pool(100), "tight": pool(62, F(2))}[middle]),),
                     pool(start))
    tree = HolonTree(root, f)
    x = {i: NodeRoundInput((person(f"{i}-e", *(F(v) * k for v in q)),)) for i, q in people.items()
         if i in tree.topology.nodes}
    recognize(tree, x)
    return tree, x


def sf08(f: StageFFaults) -> None:
    for middle in ("clear", "ample"):
        tree, x = _three_tiers(f, middle)
        rep = tree.run_round(1, x)
        check("root_charged_once_per_unit", rep.nodes["root"].flow.step.extraction
              - rep.nodes["root"].flow.refill == 6, rep.nodes["root"].flow.step.extraction)
        check("middle_total", rep.nodes["mid"].delivered_total == 6)
    full = {"L1": (2, 2, 2), "L2": (3, 1, 4)}
    shocks = {6: -52, 12: -15, 30: -40}

    def trace(middle, scale=F(1)):
        tree, x = _three_tiers(f, middle, scale, people=full)
        out = []
        for r in range(1, 41):
            rep = tree.run_round(r, with_shock(x, "root", shocks.get(r, 0) * scale))
            out.append((tuple(v / scale for v in got(rep, "L1", "L2")), stock(tree) / scale,
                        tuple(c.kind for c in rep.nodes["root"].open_cases), rep.nodes["root"].breach.kind))
        return out

    flat = trace("absent")
    check("transparent_tier_changes_nothing", trace("clear") == flat)
    check("binding_tier_does_change_awards", trace("tight") != flat)
    for scale in (F(1, 10), F(10)):
        check("scaling_changes_nothing", trace("clear", scale) == flat, scale)


# -- SF09 --------------------------------------------------------------------------------------------------


def _rehash(rec: LedgerRecord, **changes) -> LedgerRecord:
    payload = {**rec.payload, **changes}
    return LedgerRecord(rec.seq, rec.prev_hash, rec.round_num, rec.node_id, payload,
                        _hash(rec.seq, rec.prev_hash, rec.round_num, rec.node_id, payload))


def sf09(f: StageFFaults) -> None:
    tree, x = _three_tiers(f, "ample", people={"L1": (2, 2, 2), "L2": (2, 2, 2)})
    for r in range(1, 6):
        tree.run_round(r, x)
    anchor, clean = tree.checkpoint(), dict(tree.state.records)
    check("untouched_ledger_verifies", tree.problems(anchor) == [], tree.problems(anchor))

    def tampered(name, records):
        check("child_tampering_detected", tree.problems(anchor, {**clean, **records}) != [], name)

    last = clean["L1"][-1]
    moved = _rehash(last, gaps=(("L1-e", F(0), F(0), F(1)),))   # internally consistent, only the parent knows
    tampered("altered child record", {"L1": clean["L1"][:-1] + (moved,)})
    tampered("replayed child record", {"L1": clean["L1"][:-1] + (clean["L1"][-2],)})
    tampered("siblings swapped", {"L1": clean["L2"], "L2": clean["L1"]})
    tampered("child record dropped", {"L1": clean["L1"][:-1]})
    check("child_tampering_detected", tree.problems(anchor, {k: v for k, v in clean.items() if k != "L1"}) != [])
    other, y = _three_tiers(f, "ample", people={"L1": (2, 2, 1), "L2": (2, 2, 2)})
    for r in range(1, 6):
        other.run_round(r, y)
    check("rewritten_history_needs_outside_checkpoint", other.problems(other.checkpoint()) == []
          and tree.problems(anchor, other.state.records) != [])


def sf09b(f: StageFFaults) -> None:
    def checkpoint(reason="reason one", digest="e1", viability=Viability.ALONE, sanction="b"):
        tree, x = family(commons(25), _pair(), faults=f)
        authority = tree.topology.nodes["root"].authority
        authority.review(("A", "a"), W, "q", F(1), evidence(1, digest=digest), REVIEWERS, REVIEW_VOTES, 0, valid_through=9)
        authority.find_viability(("A", "a"), F(4), viability, "r", evidence(2), REVIEWERS, REVIEW_VOTES, 0)
        tree.topology.nodes["A"].governance.sanctions.issue_sanction(
            "s", SanctionTier.TIER_2_PRIVILEGE_SUSPENSION, "a", "sp", EvidenceBundle("e", sanction * 64, 1, True),
            VOTES, PANEL, 1, 1)
        first = tree.run_round(1, with_shock(x, "root", -1))
        tree.issue_panel_order("o", first.nodes["root"].open_cases[0].case_id, {("A", "a"): F(2)}, reason, VOTES, PANEL, 2, 2)
        tree.run_round(2, x)
        check("ledger_verifies", tree.problems(tree.checkpoint()) == [])
        return tree.checkpoint()
    marks = [checkpoint(), checkpoint(reason="reason two"), checkpoint(digest="e2"),
             checkpoint(viability=Viability.NOT_ALONE), checkpoint(sanction="c")]
    check("every_decision_changes_the_checkpoint", len(set(marks)) == len(marks), len(set(marks)))
    check("same_history_same_checkpoint", checkpoint() == marks[0])


# -- SF10 --------------------------------------------------------------------------------------------------


class Interrupted(Exception):
    pass


def sf10a(f: StageFFaults) -> None:
    people = {"A": (person("a"),), "B": (person("b"),)}

    def ready():
        tree, x = family(commons(100, 2, 16), people, faults=f)
        for r in range(1, 7):
            tree.run_round(r, with_shock(x, "root", -52 if r == 6 else 0))
        return tree, x                                        # round 7 will draw on the reserve

    reference, x = ready()
    old = reference.state.digest()
    points = []
    reference.interrupt = points.append
    reference.run_round(7, x)
    new = reference.state.digest()
    check("every_kind_of_point_covered", {p.split(":")[0] for p in points}
          == {"reserve_moved", "prepared", "before_publish", "after_publish"})

    def stop_at(k):
        seen = []
        def hook(point):
            seen.append(point)
            if len(seen) == k + 1:
                raise Interrupted(point)
        return hook

    for k, point in enumerate(points):
        for again in range(len(points) + 1):                  # interrupt the retry as well
            tree, x = ready()
            tree.interrupt = stop_at(k)
            try:
                tree.run_round(7, x)
            except Interrupted:
                pass
            seen = tree.state.digest()
            check("whole_old_or_whole_new_state", seen == (new if point == "after_publish" else old), point)
            tree.interrupt = stop_at(again)
            try:
                tree.run_round(7, x)
            except Interrupted:
                check("whole_old_or_whole_new_state", tree.state.digest() in (old, new), (point, again))
            tree.interrupt = None
            tree.run_round(7, x)
            check("retry_never_debits_twice", tree.state.digest() == new, (point, again))


def sf10b(f: StageFFaults) -> None:
    review, spaced = review_schedules(), spaced_schedules()
    check("schedule_count", (len(review), len(spaced)) == (114, 72))
    table = {}
    for s in review + spaced:
        arms = matched_run(s, faults=f)
        check("same_shocks_for_every_arm", len({o.shock_digest for o in arms.values()}) == 1, s)
        check("same_opening_assets_for_every_arm", len({o.opening_assets for o in arms.values()}) == 1, s)
        table[s] = arms
    short = lambda arm, group: sum(table[s][arm].short_rounds > 0 for s in group)
    zero = lambda arm, group: sum(table[s][arm].first_zero_round is not None for s in group)
    by_gap = [spaced[i:i + 12] for i in range(0, 72, 12)]
    # Expected values were fixed before Stage F existed, by the two pre-implementation scripts.
    check("matches_pre_implementation_results",
          (short("stage_f", review[:99]), short("stage_f", review[99:])) == (11, 0)
          and (short("stage_e", review[:99]), short("stage_e", review[99:])) == (78, 15)
          and [short("stage_f", g) for g in by_gap] == [7, 2, 0, 0, 0, 0]
          and [short("stage_f_without_refill", g) for g in by_gap] == [7, 5, 5, 5, 5, 5]
          and [short("reserve_last", g) for g in by_gap] == [9, 4, 0, 0, 0, 0]
          and [zero("reserve_last", g) for g in by_gap] == [5, 1, 0, 0, 0, 0]
          and (zero("fixed_6", review[:99]), zero("fixed_4.5", review[:99])) == (66, 0))
    check("never_less_preservation_than_stage_e",
          all(a["stage_f"].unmet_preservation <= a["stage_e"].unmet_preservation for a in table.values()))


# -- SF12: decisions taken together -------------------------------------------------------------------------


def _two_panels(f, middle, root):
    """The root can supply 1 unit and the middle 59/19, against two needs of 2. Orders apply in round 2."""
    tree = HolonTree(Holon("root", (Holon("mid", (Holon("A"), Holon("B")), commons(25)),), commons(21)), f)
    x = {i: NodeRoundInput(e) for i, e in _pair().items()}
    recognize(tree, x)
    first = tree.run_round(1, with_shock(with_shock(x, "root", F(-11, 4)), "mid", F(-7, 2)))
    for node, (a, b) in (("mid", middle), ("root", root)):
        case = first.nodes[node].open_cases[0].case_id
        tree.issue_panel_order(node, case, {("A", "a"): F(a), ("B", "b"): F(b)}, "reasons", VOTES, PANEL, 2, 2)
    return tree, x, tree.run_round(2, x)


def sf12a(f: StageFFaults) -> None:
    for middle, root in (((1, 0), (0, 1)), ((F(3, 4), F(1, 4)), (F(1, 4), F(3, 4)))):
        tree, _, rep = _two_panels(f, middle, root)
        check("viable_supply_is_delivered", sum(got(rep, "A", "B")) == 1, got(rep, "A", "B"))
        check("conflicting_orders_revert_to_automatic", got(rep, "A", "B") == (F(1, 2), F(1, 2))
              and all(rep.nodes[n].panel_order_applied is None and CaseKind.ORDER_SET_ASIDE in
                      [c.kind for c in rep.nodes[n].open_cases] for n in ("mid", "root")))
    tree, x = family(commons(21), _pair(), {"A": commons(20)}, faults=f)      # A cannot draw anything
    first = tree.run_round(1, with_shock(with_shock(x, "root", F(-11, 4)), "A", F(-15, 4)))
    tree.issue_panel_order("o", first.nodes["root"].open_cases[0].case_id, {("A", "a"): F(1)}, "r", VOTES, PANEL, 2, 2)
    check("viable_supply_is_delivered", got(tree.run_round(2, x), "A", "B") == (0, 1))
    _, _, rep = _two_panels(f, (1, 0), (F(3, 5), 0))
    check("unused_supply_is_handed_on", sum(got(rep, "A", "B")) == 1 and rep.award("A", "a").preservation >= F(3, 5),
          got(rep, "A", "B"))
    _, _, rep = _two_panels(f, (1, 0), (1, 0))
    check("agreeing_orders_both_apply", got(rep, "A", "B") == (1, 0)
          and [rep.nodes[n].panel_order_applied for n in ("mid", "root")] == ["mid", "root"])


def _exception(**change):
    base = dict(loss_prevented=F(6, 5), finding="C loses 1.2 units next winter unless stock is held", evidence_digest="x1",
                attested_by="lab", independent=True, necessary=True,
                review_votes=(PanelVote("P3", True), PanelVote("P4", True)), review_panel=PANEL)
    return ContinuityException(**{**base, **change})


def sf12b(f: StageFFaults) -> None:
    tree, x = family(commons(21), _pair(), faults=f)
    first = tree.run_round(1, with_shock(x, "root", F(-11, 4)))
    case = first.nodes["root"].open_cases[0].case_id
    order = lambda name, exception: tree.issue_panel_order(
        name, case, {("A", "a"): F(3, 5)}, "hold some back", VOTES, PANEL, 2, 9, exception)

    def refused(**change):
        try:
            order("bad", _exception(**change))
        except (PermissionError, ValueError):
            return True
        return False
    check("second_panel_is_required", refused(review_votes=VOTES) and refused(review_votes=()) and refused(
        review_votes=(PanelVote("P3", True), PanelVote("a", True)), review_panel=PANEL | {"a"}))
    check("loss_must_be_independently_substantiated", refused(independent=False) and refused(attested_by="a")
          and refused(attested_by="P1") and refused(loss_prevented=F(0)) and refused(finding=" "))
    check("exception_must_be_necessary", refused(necessary=False))

    order("o", backed(tree, _exception(), "root"))
    paid = []
    for r in range(2, 6):                                      # each loss returns the stock to 21
        keeps = r < 4
        rep = tree.run_round(r, with_shock(x, "root", -F(129, 40) if keeps else F(-11, 4)))
        check("same_supply_each_round", stock(tree) == 21, (r, stock(tree)))
        paid.append((sum(got(rep, "A", "B")), rep.nodes["root"].kept_back))
        check("keeping_back_opens_a_review", (CaseKind.WITHHELD in [c.kind for c in rep.nodes["root"].open_cases]) == keeps)
    # 0.4 a round may be held back twice. A third time would reach 1.2, no longer less than what it protects.
    check("exception_ends_before_it_costs_more_than_it_saves",
          paid == [(F(3, 5), F(2, 5)), (F(3, 5), F(2, 5)), (1, 0), (1, 0)], paid)


def sf12c(f: StageFFaults) -> None:
    tree, x = family(commons(25), _pair(), faults=f)
    first = tree.run_round(1, x)
    case = first.nodes["root"].open_cases[0].case_id

    def barred(name):
        good = PanelVote("P2", True)
        for bad in (PanelVote(name, True), PanelVote("P3", False, True, name, True)):
            try:
                tree.issue_panel_order("bad", case, {("A", "a"): F(2)}, "r", (bad, good), PANEL | {name}, 2, 4)
            except PermissionError:
                continue
            return False
        return True
    check("nobody_with_a_stake_sits", all(barred(n) for n in ("a", "b", "A", "B", "root")))
    tree.issue_panel_order("old", case, {("A", "a"): F(2)}, "r", VOTES, PANEL, 2, 4)
    tree.run_round(2, with_shock(x, "root", F(-9, 8)))         # full preservation, so the case closes
    rep = tree.run_round(3, x)                                 # a new shortage within the old order's dates
    check("order_ends_with_its_case", got(rep, "A", "B") == (F(59, 38), F(59, 38))
          and rep.nodes["root"].panel_order_applied is None, got(rep, "A", "B"))


CASES = (
    GateCase("SF01", "Composition trap", sf01, {"siblings_get_own_stock_copy": "shared_stock_empties_in_round_16"}),
    GateCase("SF02", "Shared limit and floor", sf02, {"each_child_gets_full_cap": "aggregate_within_shared_limit",
                                                      "omit_direct_use": "direct_use_is_charged"}),
    GateCase("SF03", "Conservation", sf03, {"count_transfer_twice": "live_harvest_matches_hand_count",
                                            "count_draw_twice": "live_harvest_matches_hand_count"}),
    GateCase("SF04a", "Priority across children", sf04a,
             {"split_by_child_before_ranking": "classes_ranked_before_children"}),
    GateCase("SF04b", "Shared recognition", sf04b,
             {"accept_child_assertion": "aliases_and_unsupported_claims_not_counted",
              "refuse_genuine_obligations": "genuine_obligations_counted"}),
    GateCase("SF04c", "Discretionary requests", sf04c,
             {"surplus_by_request_size": "size_of_request_gains_nothing",
              "expired_surplus_still_counts": "lapsed_recognition_stops_counting"}),
    GateCase("SF04d", "Entitlement and scope", sf04d,
             {"application_lowers_entitlement": "application_never_lowers_entitlement",
              "recognition_follows_document": "recognition_stays_with_its_assignment"}),
    GateCase("SF05a", "Reserve emergency", sf05a, {"deposit_blocks_draw": "reserve_drawn_despite_deposit_request",
                                                   "erase_preservation_gap": "gap_is_recorded"}),
    GateCase("SF05b", "Partial preservation (Rule A)", sf05b,
             {"deliver_zero_when_not_full": "partial_supply_is_delivered",
              "harvest_all_that_replaces_itself": "stock_rises_by_a_quarter_of_need"}),
    GateCase("SF05c", "Stall flag", sf05c, {"report_stall_as_recovery": "stall_is_flagged"}),
    GateCase("SF05d", "Reserve refill (Rule B)", sf05d,
             {"refill_from_unused_only": "reserve_refills_under_full_demand"}),
    GateCase("SF05e", "Standing shortage", sf05e, {"hide_standing_shortage": "standing_shortage_is_reported",
                                                   "reopen_shortage_each_round": "one_case_not_one_per_round"}),
    GateCase("SF05f", "Need above maximum flow", sf05f,
             {"rise_ignores_maximum_flow": "large_need_is_still_supplied"}),
    GateCase("SF05g", "Viability of a partial minimum", sf05g,
             {"deliver_useless_minimum": "useless_minimum_goes_to_viable_need",
              "rank_uncertain_as_verified": "verified_whole_need_first_while_unsettled"}),
    GateCase("SF06", "Breach telemetry", sf06, {"sample_closing_stock_only": "dip_and_close_reported_separately"}),
    GateCase("SF07", "Sibling isolation", sf07, {"count_withheld_as_saved": "savings_are_physical",
                                                 "pending_case_freezes_tree": "open_case_holds_nobody_up",
                                                 "restriction_leaks_to_siblings": "sibling_keeps_everything"}),
    GateCase("SF08", "Three tiers", sf08, {"charge_intermediate_totals": "root_charged_once_per_unit"}),
    GateCase("SF09", "Hierarchical ledger", sf09, {"trust_stored_parent_digest": "child_tampering_detected"}),
    GateCase("SF09b", "Decisions on record", sf09b,
             {"leave_decisions_out_of_ledger": "every_decision_changes_the_checkpoint"}),
    GateCase("SF10a", "Atomic commit", sf10a, {"publish_children_before_commit": "whole_old_or_whole_new_state"}),
    GateCase("SF10b", "Matched disturbances", sf10b, {"redraw_shocks_per_arm": "same_shocks_for_every_arm",
                                                      "extra_assets_for_one_arm": "same_opening_assets_for_every_arm"}),
    GateCase("SF12a", "Orders taken together", sf12a, {"orders_can_cancel": "viable_supply_is_delivered",
                                                       "withhold_without_exception": "unused_supply_is_handed_on"}),
    GateCase("SF12b", "Constrained exception", sf12b, {"exception_skips_second_panel": "second_panel_is_required"}),
    GateCase("SF12c", "Order scope and panels", sf12c, {"order_outlives_its_case": "order_ends_with_its_case"}),
)


def main() -> int:
    passed = caught = total = 0
    for case in CASES:
        case.run(faults_for())
        passed += 1
        for switch, expected in case.catches.items():
            total += 1
            try:
                case.run(faults_for(switch))
            except GateFailure as e:
                ok = e.check == expected
                note = e.check if ok else f"WRONG CHECK {e.check}, expected {expected}"
            except Exception as e:                            # inconclusive, so it counts against the suite
                ok, note = False, f"INCONCLUSIVE {type(e).__name__}: {e}"
            else:
                ok, note = False, "NOT CAUGHT"
            caught += ok
            print(f"  [{'caught' if ok else 'FAILED'}] {switch} -> {note}")
        print(f"[PASS] {case.case_id:6} {case.title}")
    print(f"\nStage F gate v1.2: {passed}/{len(CASES)} cases pass clean, {caught}/{total} planted faults caught by the intended check")
    return 0 if passed == len(CASES) and caught == total else 1


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run with assertions enabled")
    sys.exit(main())
