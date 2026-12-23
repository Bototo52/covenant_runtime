"""SF04b: recognition of claims on a shared commons.

The lowest authority common to everyone drawing on a commons decides which preservation and
operating claims count there. It decides nothing else. This module has no access to a child's
standing, purpose or local claims, so a refusal here cannot alter them.

A recognition covers one duty, for one claimant, on one assignment and commitment, up to one amount
and one operating floor. Anything a later document changes beyond that counts for nothing until it is
reviewed. A refusal never occupies a duty, and every decision can be appealed by its claimant. Asking
for more never lowers what is already recognized.

Discretionary requests are checked for size, evidence, duplication and whether they still apply. No
field here records what a request is for. The criterion used is named, and can itself be challenged.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum
from fractions import Fraction
from typing import Collection, Dict, List, Mapping, Optional, Sequence, Tuple

from stage_b.models import AssignmentClaim, EntityRoundInput, NeedClass
from stage_b.verification import (
    NeedSubmission,
    PanelVote,
    VerifierProfile,
    deduplicate_needs,
    is_verifier_eligible,
    recognize_commitment,
)
from stage_f.faults import StageFFaults
from stage_f.ledger import canonical_digest

ZERO = Fraction(0)
EntityKey = Tuple[str, str]                      # (node_id, entity_id)
Slot = Tuple[NeedClass, str]                     # one real-world duty, per class of need
# (class, obligation, entity, assignment) -> (need, operating floor)
Counted = Dict[Tuple[NeedClass, str, str, Optional[str]], Tuple[Fraction, Fraction]]


def qualified(key: EntityKey) -> str:
    return f"{key[0]}/{key[1]}"


@dataclass(frozen=True)
class SharedClaim:
    """One document asking for priority supply from a commons the claimant shares."""
    document_id: str
    account_id: str
    entity_id: str
    need_class: NeedClass
    obligation_id: str                           # the real-world duty; the same duty filed twice counts once
    amount: Fraction
    assignment_id: Optional[str] = None          # which local assignment an operating claim supports
    commitment_id: Optional[str] = None          # and the commitment that assignment serves
    floor: Fraction = ZERO                       # the part of `amount` that asks for operating priority

    def __post_init__(self) -> None:
        if self.amount < 0 or self.floor < 0:
            raise ValueError("claim amounts must be non-negative")
        operating = self.need_class is NeedClass.OPERATING
        if operating != (self.assignment_id is not None) or operating != (self.commitment_id is not None):
            raise ValueError("operating claims name an assignment and its commitment; preservation claims do not")
        if not operating and self.floor != 0:
            raise ValueError("only operating claims have a floor")


@dataclass(frozen=True)
class SharedEvidence:
    evidence_digest: str
    attested_by: str
    independent: bool                            # False when only the claimant's own holon attests
    supported_amount: Fraction
    supported_floor: Fraction = ZERO             # operating priority the evidence supports
    observable_commitment: bool = True
    minimum_justified: bool = True
    estimate_supported: bool = True

    def terms(self) -> list:
        return [self.evidence_digest, self.attested_by, self.independent, self.supported_amount, self.supported_floor,
                self.observable_commitment, self.minimum_justified, self.estimate_supported]


class RecognitionStatus(str, Enum):
    RECOGNIZED = "recognized"
    REFUSED = "refused"


@dataclass(frozen=True)
class RecognitionDecision:
    decision_id: str
    claimant: EntityKey
    need_class: NeedClass
    obligation_id: str
    amount: Fraction
    status: RecognitionStatus
    reason: str
    evidence_digest: str
    round_num: int                               # takes effect from this round
    reviewers: Tuple[str, ...]
    appeal_of: Optional[str] = None
    replaces: Optional[str] = None               # the recognition this one ends, from round_num on
    floor: Fraction = ZERO
    assignment_id: Optional[str] = None
    commitment_id: Optional[str] = None
    basis_digest: str = ""                       # evidence, request, reviewers, conflicts and every vote
    valid_through: Optional[int] = None          # discretionary recognitions lapse after this round
    criterion_id: Optional[str] = None           # the criterion a discretionary request was checked against
    reassessment: bool = False                   # made to check a recognition, not to answer a request
    appeal_open_to_claimant: bool = True

    def terms(self) -> list:
        """Everything a ledger has to bind."""
        return [self.decision_id, list(self.claimant), self.need_class.value, self.obligation_id, self.amount,
                self.status.value, self.reason, self.evidence_digest, self.round_num, list(self.reviewers),
                self.appeal_of, self.replaces, self.floor, self.assignment_id, self.commitment_id, self.basis_digest,
                self.valid_through, self.criterion_id, self.reassessment]

    def lapsed(self, round_num: int) -> bool:
        return self.valid_through is not None and round_num > self.valid_through


SIZE_CRITERION = "size-of-request"


@dataclass(frozen=True)
class Criterion:
    criterion_id: str
    text: str
    adopted_round: int
    struck_from: Optional[int] = None

    def in_force(self, round_num: int) -> bool:
        return self.adopted_round <= round_num and (self.struck_from is None or round_num < self.struck_from)


@dataclass(frozen=True)
class CriterionRuling:
    """The answer to a challenge against a criterion itself, not against one decision made under it."""
    ruling_id: str
    criterion_id: str
    challenger: str
    upheld: bool
    reason: str
    round_num: int
    reviewers: Tuple[str, ...]
    basis_digest: str


class Viability(str, Enum):
    """Whether a smaller recognized amount does any good when the claimant says it needs more, all or nothing."""
    ALONE = "viable_alone"                       # it still provides meaningful continuity
    COVERED = "covered"                          # verified resources from elsewhere supply the rest
    NOT_ALONE = "not_viable_alone"               # shown to be useless without the rest
    UNCERTAIN = "uncertain"                      # nobody independent has settled it yet


@dataclass(frozen=True)
class ViabilityFinding:
    finding_id: str
    claimant: EntityKey
    stated_minimum: Fraction
    recognized: Fraction
    viability: Viability
    reason: str
    round_num: int
    reviewers: Tuple[str, ...]
    complement: Fraction
    basis_digest: str


class SharedAuthority:
    """Keeps reasoned, appealable decisions for one commons, with their full history."""

    def __init__(self, commons_id: str, quorum: int = 2) -> None:
        if quorum < 2:
            raise ValueError("shared recognition needs at least two reviewers")
        self.commons_id = commons_id
        self.quorum = quorum
        self.log: List[RecognitionDecision] = []
        self._by_slot: Dict[Slot, List[RecognitionDecision]] = {}
        self._slots_of: Dict[EntityKey, Dict[Slot, None]] = {}
        self._sealed_through: Optional[int] = None
        self.findings: List[ViabilityFinding] = []
        self.rulings: List[CriterionRuling] = []
        self.criteria: Dict[str, Criterion] = {}
        self.faults = StageFFaults()
        self.adopt_criterion(SIZE_CRITERION, "How much is asked for, on what evidence, counted once, and for "
                                             "how long. Not what it is for.", 0)

    def record_terms(self) -> list:
        """Everything this authority has decided, in order, for the ledger to bind."""
        return [[d.terms() for d in self.log],
                [[g.finding_id, list(g.claimant), g.stated_minimum, g.recognized, g.viability.value, g.reason,
                  g.round_num, list(g.reviewers), g.complement, g.basis_digest] for g in self.findings],
                [[c.criterion_id, c.text, c.adopted_round, c.struck_from] for c in self.criteria.values()],
                [[u.ruling_id, u.criterion_id, u.challenger, u.upheld, u.reason, u.round_num, list(u.reviewers),
                  u.basis_digest] for u in self.rulings]]

    # -- history -------------------------------------------------------------------------------

    def effective(self, need_class: NeedClass, obligation_id: str, round_num: int) -> Optional[RecognitionDecision]:
        """The recognition in force in a given round. Refusals do not disturb it.

        Each discretionary approval keeps its own amount for its own term, so a later one can neither stretch
        an earlier amount nor cut it short. The largest still in term counts. A supported reassessment caps
        every approval made before it.
        """
        made = [d for d in reversed(self._by_slot.get((need_class, obligation_id), ()))
                if d.status is RecognitionStatus.RECOGNIZED and d.round_num <= round_num]
        if not made or need_class is not NeedClass.DISCRETIONARY or self.faults.expired_surplus_still_counts:
            return made[0] if made else None
        best, cap = None, None
        for d in made:                                         # latest first
            if d.claimant != made[0].claimant:
                break                                          # an earlier holder's approvals ended with the transfer
            if d.reassessment:
                cap = d.amount if cap is None else min(cap, d.amount)
            elif not d.lapsed(round_num):
                amount = d.amount if cap is None else min(cap, d.amount)
                if best is None or amount > best.amount:
                    best = replace(d, amount=amount)
        return best

    def entitlement(self, claimant: EntityKey, round_num: int) -> Fraction:
        """Preservation on record for this claimant, whatever it files or receives this round."""
        held = [self.effective(*slot, round_num) for slot in self._slots_of.get(claimant, ())
                if slot[0] is NeedClass.PRESERVATION]
        return sum((d.amount for d in held if d is not None and d.claimant == claimant), ZERO)

    def latest_for(self, claimant: EntityKey, need_class: NeedClass, obligation_id: str) -> Optional[RecognitionDecision]:
        return next((d for d in reversed(self._by_slot.get((need_class, obligation_id), ()))
                     if d.claimant == claimant), None)

    def _last_ruling(self, claimant: EntityKey, need_class: NeedClass, obligation_id: str) -> Optional[RecognitionDecision]:
        """A failed reassessment is logged but does not replace the decision under review."""
        return next((d for d in reversed(self._by_slot.get((need_class, obligation_id), ()))
                     if d.claimant == claimant and not (d.reassessment and
                     d.status is RecognitionStatus.REFUSED)), None)

    def seal(self, round_num: int) -> None:
        """Called once a round is committed. Later decisions cannot reach back into it."""
        self._sealed_through = max(round_num, self._sealed_through or 0)

    # -- decisions -------------------------------------------------------------------------

    def review(
        self,
        claimant: EntityKey,
        need_class: NeedClass,
        obligation_id: str,
        requested: Fraction,
        evidence: SharedEvidence,
        reviewers: Sequence[VerifierProfile],
        votes: Sequence[PanelVote],
        round_num: int,
        assignment_id: Optional[str] = None,
        commitment_id: Optional[str] = None,
        floor: Fraction = ZERO,
        valid_through: Optional[int] = None,
        criterion_id: str = SIZE_CRITERION,
    ) -> RecognitionDecision:
        """A claimant's first filing for a duty. An earlier refusal of someone else is no obstacle.

        A discretionary request may be filed afresh once its recognition has lapsed, or if it was refused
        under a criterion that has since been struck.
        """
        slot = (need_class, obligation_id)
        mine = self._last_ruling(claimant, need_class, obligation_id)
        if mine is not None and not mine.lapsed(round_num) and not (
                mine.status is RecognitionStatus.REFUSED and mine.criterion_id is not None
                and not self.criteria[mine.criterion_id].in_force(round_num)):
            raise ValueError("already decided for this claimant; use appeal()")
        owner = self._owner(slot, round_num)
        contested = owner is not None and owner.claimant != claimant
        return self._decide(claimant, slot, requested, floor, evidence, reviewers, votes, round_num,
                            assignment_id, commitment_id, None, owner, contested, valid_through, criterion_id)

    def appeal(
        self,
        claimant: EntityKey,
        need_class: NeedClass,
        obligation_id: str,
        requested: Fraction,
        evidence: SharedEvidence,
        reviewers: Sequence[VerifierProfile],
        votes: Sequence[PanelVote],
        round_num: int,
        assignment_id: Optional[str] = None,
        commitment_id: Optional[str] = None,
        floor: Fraction = ZERO,
        decision_id: Optional[str] = None,
        valid_through: Optional[int] = None,
        criterion_id: str = SIZE_CRITERION,
    ) -> RecognitionDecision:
        """Reconsider the claimant's own latest decision before people who have not judged it.

        This is also how a recognized duty moves to another assignment, and how a duty recognized for
        someone else is contested. If a contest succeeds, recognition passes over from round_num on, so
        the duty is never paid twice. The other party can appeal in turn.

        Asking for more on the same terms never leaves the claimant with less than it already had.
        """
        slot = (need_class, obligation_id)
        mine = self._last_ruling(claimant, need_class, obligation_id)
        if mine is None or (decision_id is not None and decision_id != mine.decision_id):
            raise ValueError("nothing to appeal for this claimant and obligation")
        if round_num < max(d.round_num for d in self._by_slot[slot]):
            raise ValueError("an appeal cannot predate the decisions it contests")
        return self._decide(claimant, slot, requested, floor, evidence, reviewers, votes, round_num,
                            assignment_id, commitment_id, mine.decision_id, self._owner(slot, round_num), False,
                            valid_through, criterion_id)

    def reassess(
        self,
        obligation_id: str,
        evidence: SharedEvidence,
        reviewers: Sequence[VerifierProfile],
        votes: Sequence[PanelVote],
        round_num: int,
    ) -> RecognitionDecision:
        """Check whether a recognized discretionary request still applies. It can only stay or shrink.

        There is no such route for preservation or operating need: those change only on the claimant's own
        filing or when another claimant wins the duty.
        """
        held = self.effective(NeedClass.DISCRETIONARY, obligation_id, round_num)
        if held is None:
            raise ValueError("no discretionary recognition in force for this obligation")
        return self._decide(held.claimant, (NeedClass.DISCRETIONARY, obligation_id), held.amount, ZERO, evidence,
                            reviewers, votes, round_num, None, None, held.decision_id, held, False,
                            held.valid_through, held.criterion_id, reassessing=True)

    def _owner(self, slot: Slot, round_num: int) -> Optional[RecognitionDecision]:
        last = next((d for d in reversed(self._by_slot.get(slot, ()))
                     if d.status is RecognitionStatus.RECOGNIZED), None)
        return None if last is None or last.lapsed(round_num) else last

    def _open_round(self, round_num: int) -> None:
        if self._sealed_through is not None and round_num <= self._sealed_through:
            raise ValueError("a decision cannot take effect in a round that is already committed")

    def _decide(self, claimant, slot, requested, floor, evidence, reviewers, votes, round_num,
                assignment_id, commitment_id, appeal_of, owner, contested, valid_through, criterion_id,
                reassessing=False) -> RecognitionDecision:
        requested, floor = Fraction(requested), Fraction(floor)
        optional = slot[0] is NeedClass.DISCRETIONARY
        if optional:
            if valid_through is None or valid_through < round_num:
                raise ValueError("recognizing a discretionary request needs a last round it applies to")
            if criterion_id not in self.criteria or not self.criteria[criterion_id].in_force(round_num):
                raise ValueError("that criterion is not in force")
        else:
            valid_through = criterion_id = None
        SharedClaim("-", "-", claimant[1], slot[0], slot[1], requested, assignment_id, commitment_id, floor)   # validates
        if evidence.supported_amount < 0 or evidence.supported_floor < 0:
            raise ValueError("amounts must be non-negative")
        self._open_round(round_num)
        # In a contest, nobody tied to either party, or who has already judged either, may sit.
        parties = {claimant} | ({owner.claimant} if owner is not None else set())
        judged = {r for d in self._by_slot.get(slot, ()) if d.claimant in parties and not d.lapsed(round_num)
                  for r in d.reviewers}
        names = {n for p in parties for n in (p[0], p[1], qualified(p))}
        eligible = {r.verifier_id for r in reviewers
                    if r.verifier_id not in judged and all(is_verifier_eligible(r, n) for n in names)}
        conflicted = {v.member_id for v in votes if v.conflicted}
        yes = {v.member_id for v in votes if v.approve and v.member_id in eligible - conflicted}

        amount = granted_floor = ZERO
        status = RecognitionStatus.REFUSED
        if contested:
            reason = f"obligation already recognized for {qualified(owner.claimant)}; the claimant may appeal"
        elif not evidence.independent or evidence.attested_by in names:
            reason = "no independent evidence"
        elif not (evidence.estimate_supported if optional else recognize_commitment(
                evidence.observable_commitment, evidence.minimum_justified, evidence.estimate_supported)):
            reason = "evidence does not support the claim"
        elif len(yes) < self.quorum:
            reason = "too few conflict-free approvals"
        else:
            status, reason = RecognitionStatus.RECOGNIZED, "independently supported"
            amount = min(requested, evidence.supported_amount)
            granted_floor = min(floor, evidence.supported_floor, amount)
            same_terms = (owner is not None and owner.claimant == claimant
                          and (owner.assignment_id, owner.commitment_id) == (assignment_id, commitment_id))
            if same_terms and not reassessing and not self.faults.application_lowers_entitlement:
                if requested >= owner.amount > amount:
                    # Where approvals have terms, the existing one runs to its own end beside the new amount.
                    amount = amount if optional else owner.amount
                    reason = "no increase supported; the existing recognition stands"
                if floor >= owner.floor > granted_floor:
                    granted_floor = owner.floor
        sat = () if contested else tuple(sorted({v.member_id for v in votes} & eligible))
        basis = canonical_digest({
            "request": [requested, floor, assignment_id, commitment_id],
            "evidence": evidence.terms(),
            "reviewers": reviewer_terms(reviewers, eligible),
            "votes": vote_terms(votes),
            "quorum": self.quorum,
            "reassessment": reassessing,
        })
        decision = RecognitionDecision(
            f"{self.commons_id}:rec{len(self.log) + 1}", claimant, slot[0], slot[1], amount, status, reason,
            evidence.evidence_digest, round_num, sat, appeal_of,
            owner.decision_id if owner is not None and status is RecognitionStatus.RECOGNIZED else None,
            granted_floor, assignment_id, commitment_id, basis, valid_through, criterion_id, reassessing)
        self.log.append(decision)
        self._by_slot.setdefault(slot, []).append(decision)
        self._slots_of.setdefault(claimant, {})[slot] = None
        return decision

    # -- the criteria themselves ---------------------------------------------------------------

    def adopt_criterion(self, criterion_id: str, text: str, round_num: int) -> Criterion:
        if criterion_id in self.criteria:
            raise ValueError("criterion already exists; adopt a new one under a new name")
        if not text.strip():
            raise ValueError("a criterion must be written down")
        self._open_round(round_num)
        self.criteria[criterion_id] = Criterion(criterion_id, text.strip(), round_num)
        return self.criteria[criterion_id]

    def challenge_criterion(self, criterion_id: str, challenger: str, reason: str,
                            reviewers: Sequence[VerifierProfile], votes: Sequence[PanelVote],
                            round_num: int) -> CriterionRuling:
        """Anyone may challenge a criterion. Nobody who wrote it may hear the challenge."""
        held = self.criteria.get(criterion_id)
        if held is None or not held.in_force(round_num):
            raise ValueError("no such criterion in force")
        if not reason.strip():
            raise ValueError("a challenge needs written reasons")
        self._open_round(round_num)
        eligible = {r.verifier_id for r in reviewers
                    if is_verifier_eligible(r, challenger, criterion_id=criterion_id)}
        conflicted = {v.member_id for v in votes if v.conflicted}
        yes = {v.member_id for v in votes if v.approve and v.member_id in eligible - conflicted}
        ruling = CriterionRuling(
            f"{self.commons_id}:crit{len(self.rulings) + 1}", criterion_id, challenger, len(yes) >= self.quorum,
            reason.strip(), round_num, tuple(sorted({v.member_id for v in votes} & eligible)),
            canonical_digest([reviewer_terms(reviewers, eligible), vote_terms(votes), self.quorum]))
        self.rulings.append(ruling)
        if ruling.upheld:
            self.criteria[criterion_id] = replace(held, struck_from=round_num)
        return ruling

    # -- viability of a smaller amount -----------------------------------------------------------

    def find_viability(
        self,
        claimant: EntityKey,
        stated_minimum: Fraction,
        viability: Viability,
        reason: str,
        evidence: SharedEvidence,
        reviewers: Sequence[VerifierProfile],
        votes: Sequence[PanelVote],
        round_num: int,
        complement: Fraction = ZERO,
    ) -> Optional[ViabilityFinding]:
        """Settle what the recognized amount is worth on its own. Returns None if it is not settled.

        This changes physical delivery only. Recognition, entitlement and standing stay as they were, and
        a later finding by people who have not judged the question replaces this one.
        """
        self._open_round(round_num)
        stated_minimum, complement = Fraction(stated_minimum), Fraction(complement)
        recognized = self.entitlement(claimant, round_num)
        if viability is Viability.UNCERTAIN or not reason.strip():
            raise ValueError("a finding needs a definite conclusion and written reasons")
        if not 0 < recognized < stated_minimum:
            raise ValueError("nothing to settle: the stated minimum is not partly recognized")
        names = (claimant[0], claimant[1], qualified(claimant))
        judged = {r for g in self.findings if (g.claimant, g.stated_minimum) == (claimant, stated_minimum)
                  for r in g.reviewers}
        eligible = {r.verifier_id for r in reviewers
                    if r.verifier_id not in judged and all(is_verifier_eligible(r, n) for n in names)}
        conflicted = {v.member_id for v in votes if v.conflicted}
        yes = {v.member_id for v in votes if v.approve and v.member_id in eligible - conflicted}
        supported = (evidence.independent and evidence.attested_by not in names and evidence.estimate_supported)
        if viability is Viability.COVERED:
            supported = supported and min(complement, evidence.supported_amount) >= stated_minimum - recognized
        elif complement != 0:
            raise ValueError("a complement belongs only with a finding that the rest is covered")
        if not supported or len(yes) < self.quorum:
            return None
        finding = ViabilityFinding(
            f"{self.commons_id}:via{len(self.findings) + 1}", claimant, stated_minimum, recognized, viability,
            reason.strip(), round_num, tuple(sorted({v.member_id for v in votes} & eligible)), complement,
            canonical_digest([evidence.terms(), reviewer_terms(reviewers, eligible), vote_terms(votes)]))
        self.findings.append(finding)
        return finding

    def viability(self, claimant: EntityKey, stated_minimum: Fraction, round_num: int) -> Tuple[Viability, Fraction]:
        """The finding in force for exactly this stated minimum and recognized amount, with any complement."""
        recognized = self.entitlement(claimant, round_num)
        for g in reversed(self.findings):
            if (g.claimant, g.stated_minimum, g.recognized) == (claimant, stated_minimum, recognized) \
                    and g.round_num <= round_num:
                return g.viability, g.complement
        return Viability.UNCERTAIN, ZERO

    # -- use in a round ----------------------------------------------------------------------

    def counted(
        self,
        node_id: str,
        claims: Sequence[SharedClaim],
        round_num: int,
        faults: StageFFaults = StageFFaults(),
    ) -> Counted:
        """What this commons counts, duty by duty. A document outside its recognition counts for nothing."""
        out: Counted = {}
        if faults.accept_child_assertion:
            return {(c.need_class, c.document_id, c.entity_id, c.assignment_id): (c.amount, c.floor) for c in claims}
        usable = []
        for c in sorted(claims, key=lambda c: (c.document_id, c.obligation_id)):
            held = self.effective(c.need_class, c.obligation_id, round_num)
            if (held is not None and held.claimant == (node_id, c.entity_id)
                    and ((held.assignment_id, held.commitment_id) == (c.assignment_id, c.commitment_id)
                         or faults.recognition_follows_document)):
                usable.append((c, held))
        for need_class in NeedClass:
            group = {c.document_id: (c, held) for c, held in usable if c.need_class is need_class}
            documents = [NeedSubmission(c.document_id, c.account_id, c.obligation_id,
                                        qualified((node_id, c.entity_id)), f"round-{round_num}", c.amount)
                         for c, _ in group.values()]
            seen: set = set()
            for d in deduplicate_needs(documents):
                c, held = group[d.document_id]
                if faults.refuse_genuine_obligations and c.entity_id in seen:
                    continue
                seen.add(c.entity_id)
                amount = min(c.amount, held.amount)
                out[(need_class, c.obligation_id, c.entity_id, c.assignment_id)] = (
                    amount, min(c.floor, held.floor, amount))
        return out

    def recognized_amounts(
        self, node_id: str, claims: Sequence[SharedClaim], round_num: int, faults: StageFFaults = StageFFaults()
    ) -> Mapping[Tuple[str, Optional[str]], Fraction]:
        """Totals by (entity_id, None) for preservation and (entity_id, assignment_id) for operating need.

        Discretionary bounds are separate: see surplus_bounds().
        """
        return {slot: need for slot, (need, _) in by_assignment(self.counted(node_id, claims, round_num, faults)).items()}


def reviewer_terms(reviewers: Sequence[VerifierProfile], eligible: Collection[str]) -> list:
    return sorted([r.verifier_id, r.verifier_id in eligible, sorted(r.funding_affiliates), sorted(r.lineage_ids),
                   sorted(r.competitor_ids), sorted(r.authored_criteria), sorted(r.prior_decisions)]
                  for r in reviewers)


def vote_terms(votes: Sequence[PanelVote]) -> list:
    return sorted(([v.member_id, v.approve, v.conflicted, v.alternate_id, v.alternate_approve] for v in votes),
                  key=str)


def recognized_by_all(tables: Sequence[Counted]) -> Counted:
    """A duty counts only if every shared commons on the path recognizes that same duty."""
    first, *rest = tables
    return {k: (min([v[0]] + [t[k][0] for t in rest]), min([v[1]] + [t[k][1] for t in rest]))
            for k, v in first.items() if all(k in t for t in rest)}


def by_assignment(counted: Counted) -> Dict[Tuple[str, Optional[str]], Tuple[Fraction, Fraction]]:
    out: Dict[Tuple[str, Optional[str]], Tuple[Fraction, Fraction]] = {}
    for (need_class, _, entity_id, assignment_id), (need, floor) in counted.items():
        if need_class is NeedClass.DISCRETIONARY:
            continue
        a, b = out.get((entity_id, assignment_id), (ZERO, ZERO))
        out[(entity_id, assignment_id)] = (a + need, b + floor)
    return out


def _is_refused(
    authority: SharedAuthority, claimant: EntityKey, need_class: NeedClass, obligation_id: str, round_num: int
) -> bool:
    """Return True if nothing is approved for this claimant and its latest decision is a refusal.

    Refusing an increase refuses only the increase: an approval already in force stays in force until it
    lapses or is reassessed. Once it lapses, the refusal stands. A refusal remains in effect until
    superseded by a later appeal or supported reassessment; expiry alone never returns a refused request
    to the awaiting-review queue. A reassessment that fails for want of support decides nothing.
    """
    held = authority.effective(need_class, obligation_id, round_num)
    if held is not None and held.claimant == claimant:
        return False
    for d in reversed(authority._by_slot.get((need_class, obligation_id), ())):
        if d.claimant == claimant and d.round_num <= round_num and not (
                d.reassessment and d.status is RecognitionStatus.REFUSED):
            return d.status is RecognitionStatus.REFUSED
    return False


def surplus_bounds(
    authorities: Sequence[SharedAuthority], node_id: str, claims: Sequence[SharedClaim], round_num: int
) -> Dict[str, Tuple[Fraction, Fraction]]:
    """Per entity: (size verified by every authority on the path, size filed and awaiting review).

    A request recognized for someone else counts for nothing. A request refused by any authority on
    the path is ineligible pending appeal or supported reassessment (not awaiting review).
    """
    out: Dict[str, Tuple[Fraction, Fraction]] = {}
    seen = set()
    for c in sorted(claims, key=lambda c: c.document_id):
        if c.need_class is not NeedClass.DISCRETIONARY or (c.entity_id, c.obligation_id) in seen:
            continue
        seen.add((c.entity_id, c.obligation_id))
        claimant = (node_id, c.entity_id)
        if any(_is_refused(a, claimant, c.need_class, c.obligation_id, round_num) for a in authorities):
            continue
        held = [a.effective(c.need_class, c.obligation_id, round_num) for a in authorities]
        if any(h is not None and h.claimant != claimant for h in held):
            continue
        size = min([c.amount] + [h.amount for h in held if h is not None])
        verified, waiting = out.get(c.entity_id, (ZERO, ZERO))
        if all(h is not None for h in held):
            verified += size
        else:
            waiting += size
        out[c.entity_id] = (verified, waiting)
    return out


def surplus_waiting_by_obligation(
    authorities: Sequence[SharedAuthority], node_id: str, claims: Sequence[SharedClaim], round_num: int
) -> Dict[str, Dict[str, Fraction]]:
    """Per entity: mapping of pending obligation_id -> waiting amount (excluding refused/verified)."""
    out: Dict[str, Dict[str, Fraction]] = {}
    seen = set()
    for c in sorted(claims, key=lambda c: c.document_id):
        if c.need_class is not NeedClass.DISCRETIONARY or (c.entity_id, c.obligation_id) in seen:
            continue
        seen.add((c.entity_id, c.obligation_id))
        claimant = (node_id, c.entity_id)
        if any(_is_refused(a, claimant, c.need_class, c.obligation_id, round_num) for a in authorities):
            continue
        held = [a.effective(c.need_class, c.obligation_id, round_num) for a in authorities]
        if any(h is not None and h.claimant != claimant for h in held):
            continue
        if all(h is not None for h in held):
            continue
        size = min([c.amount] + [h.amount for h in held if h is not None])
        if size > 0:
            out.setdefault(c.entity_id, {})[c.obligation_id] = size
    return out


def default_claims(node_id: str, entities: Sequence[EntityRoundInput]) -> Tuple[SharedClaim, ...]:
    """One document per need, assignment and discretionary request, for holons that file nothing unusual."""
    out: List[SharedClaim] = []
    for e in entities:
        if e.preservation_cost > 0:
            out.append(SharedClaim(f"{e.entity_id}:P", e.account_id, e.entity_id,
                                   NeedClass.PRESERVATION, f"{node_id}/{e.entity_id}:preservation",
                                   Fraction(e.preservation_cost)))
        for a in e.assignments:
            if a.verified_need > 0:
                out.append(SharedClaim(f"{e.entity_id}:{a.assignment_id}", e.account_id, e.entity_id,
                                       NeedClass.OPERATING, f"{node_id}/{e.entity_id}:{a.assignment_id}",
                                       Fraction(a.verified_need), a.assignment_id, a.commitment_id,
                                       Fraction(a.operating_floor)))
        if e.discretionary_need > 0:
            out.append(SharedClaim(f"{e.entity_id}:W", e.account_id, e.entity_id, NeedClass.DISCRETIONARY,
                                   f"{node_id}/{e.entity_id}:request", Fraction(e.discretionary_need)))
    return tuple(out)


def apply_recognition(
    entities: Sequence[EntityRoundInput],
    amounts: Mapping[Tuple[str, Optional[str]], Tuple[Fraction, Fraction]],
) -> Tuple[EntityRoundInput, ...]:
    """Cap preservation, verified operating need and operating floors at what the authorities recognize."""
    none = (ZERO, ZERO)
    out = []
    for e in entities:
        assignments = []
        for a in e.assignments:
            need, floor = amounts.get((e.entity_id, a.assignment_id), none)
            assignments.append(AssignmentClaim(a.assignment_id, a.commitment_id, min(a.operating_floor, floor),
                                               min(a.verified_need, need), a.effective_request()))
        out.append(replace(e, preservation_cost=min(e.preservation_cost, amounts.get((e.entity_id, None), none)[0]),
                           assignments=tuple(assignments)))
    return tuple(out)
