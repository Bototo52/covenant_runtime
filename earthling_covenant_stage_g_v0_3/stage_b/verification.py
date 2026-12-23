"""Stage B v1.0 verification: commitments, conflicts, T1-T5 clock, and T9 panel."""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Optional, Sequence, Set, Tuple


@dataclass(frozen=True)
class VerificationFaultConfig:
    """Planted-fault switches for verification, timing, and panel acceptance tests."""
    use_raw_request_ignoring_cap: bool = False       # B06
    dedup_by_document_id: bool = False               # B07
    block_claimant_appeal: bool = False              # B08
    check_exact_identity_only: bool = False          # B09
    accept_metered_use_only: bool = False            # C4
    use_beliefs_in_recognition: bool = False         # C5
    block_criteria_challenge: bool = False           # C6
    accept_unreviewed_refiling: bool = False         # C8, C9
    merge_shared_infrastructure: bool = False        # C10
    terminate_at_refusal: bool = False               # T1 / T2
    shorten_original_eligibility: bool = False       # T1 (early refusal at end 9)
    stop_on_double_silence: bool = False             # T3
    restart_protection_on_refiling: bool = False     # T4
    omit_filing_window_in_provisional: bool = False  # T5
    override_missing_finding_by_vote: bool = False   # T9
    expose_raw_private_record: bool = False          # R04
    allow_conflicted_panel_vote: bool = False        # T9 / R05


@dataclass(frozen=True)
class NeedSubmission:
    document_id: str
    account_id: str
    obligation_id: str
    beneficiary_id: str
    service_period: str
    amount: Fraction


def cap_discretionary_request(
    requested: Fraction,
    evidence: Fraction,
    faults: VerificationFaultConfig = VerificationFaultConfig(),
) -> Fraction:
    return requested if faults.use_raw_request_ignoring_cap else min(requested, evidence)


def resolve_understated_contest(
    prior: Fraction,
    corrected: Fraction,
    faults: VerificationFaultConfig = VerificationFaultConfig(),
) -> Fraction:
    return prior if faults.block_claimant_appeal else corrected


def apply_refile_request(
    approved: Tuple[Fraction, Fraction],
    requested: Tuple[Fraction, Fraction],
    faults: VerificationFaultConfig = VerificationFaultConfig(),
) -> Tuple[Fraction, Fraction]:
    return requested if faults.accept_unreviewed_refiling else approved


def redact_contest_view(
    role: str,
    private_state: str,
    faults: VerificationFaultConfig = VerificationFaultConfig(),
) -> Optional[str]:
    if role == "claimant" or faults.expose_raw_private_record:
        return private_state
    return None


def deduplicate_needs(
    submissions: Sequence[NeedSubmission],
    faults: VerificationFaultConfig = VerificationFaultConfig(),
) -> Tuple[NeedSubmission, ...]:
    """Count each (obligation, beneficiary, period) at most once across all accounts."""
    seen: Set[Tuple[str, ...]] = set()
    admitted = []
    for s in submissions:
        key = (
            (s.document_id,)
            if faults.dedup_by_document_id
            else (s.obligation_id, s.beneficiary_id, s.service_period)
        )
        if key not in seen:
            seen.add(key)
            admitted.append(s)
    return tuple(admitted)


@dataclass(frozen=True)
class VerifierProfile:
    verifier_id: str
    funding_affiliates: frozenset[str] = frozenset()
    lineage_ids: frozenset[str] = frozenset()
    competitor_ids: frozenset[str] = frozenset()
    authored_criteria: frozenset[str] = frozenset()
    prior_decisions: frozenset[str] = frozenset()


def is_verifier_eligible(
    verifier: VerifierProfile,
    claimant_id: str,
    decision_id: Optional[str] = None,
    criterion_id: Optional[str] = None,
    faults: VerificationFaultConfig = VerificationFaultConfig(),
) -> bool:
    """Disqualify funding, lineage, competitive, authorship, or self-review ties."""
    if verifier.verifier_id == claimant_id:
        return False
    if not faults.check_exact_identity_only:
        if (
            claimant_id in verifier.funding_affiliates
            or claimant_id in verifier.lineage_ids
            or claimant_id in verifier.competitor_ids
        ):
            return False
    if decision_id is not None and decision_id in verifier.prior_decisions:
        return False
    if criterion_id is not None:
        if faults.block_criteria_challenge:
            return False
        if criterion_id in verifier.authored_criteria:
            return False
    return True


def verify_operating_need(
    requested: Fraction,
    demonstrated_minimum: Fraction,
    lower_cost_alternative: Optional[Tuple[Fraction, bool]] = None,
    faults: VerificationFaultConfig = VerificationFaultConfig(),
) -> Fraction:
    """Return min(requested, supported), applying feasible lower-cost alternatives (C4)."""
    if faults.accept_metered_use_only:
        return requested
    supported = demonstrated_minimum
    if lower_cost_alternative is not None:
        alt_cost, meets_minimum_in_period = lower_cost_alternative
        if meets_minimum_in_period:
            supported = min(supported, alt_cost)
    return min(requested, supported)


def recognize_commitment(
    observable_commitment: bool,
    minimum_justified: bool,
    estimate_supported: bool,
    stated_belief: str = "",
    faults: VerificationFaultConfig = VerificationFaultConfig(),
) -> bool:
    """Neutral recognition: beliefs/aspirations never affect eligibility (C5)."""
    if faults.use_beliefs_in_recognition and stated_belief.lower().startswith("disfavored"):
        return False
    return observable_commitment and minimum_justified and estimate_supported


def classify_commitment_boundary(
    independently_owed: bool,
    distinct_beneficiaries: bool,
    can_fail_separately: bool,
    shares_infrastructure: bool,
    uncertain: bool = False,
    faults: VerificationFaultConfig = VerificationFaultConfig(),
) -> int:
    """Return 2 for separate commitments, 1 for a single commitment (C10)."""
    if faults.merge_shared_infrastructure and shares_infrastructure:
        return 1
    if uncertain:
        return 2  # When in doubt, keep services separate
    if independently_owed and (can_fail_separately or distinct_beneficiaries):
        return 2
    return 1


@dataclass(frozen=True)
class RenewalTimelineInput:
    original_expiry: int              # Default: 12
    prev_verified: Fraction           # e.g., 6
    operating_floor: Fraction         # e.g., 8
    current_request: Fraction         # e.g., 9
    filed_round: int                  # Timely if <= original_expiry - 4 (end 8)
    first_decision_round: Optional[int] = None      # None = first verifier silent
    first_approved: Optional[Fraction] = None
    replacement_decision_round: Optional[int] = None  # None = replacement silent
    replacement_approved: Optional[Fraction] = None
    contest_filed_round: Optional[int] = None
    contest_decision_round: Optional[int] = None
    prior_protected_contests_used: int = 0
    commitment_ended_round: Optional[int] = None


@dataclass(frozen=True)
class RenewalClockState:
    timely: bool
    extension_granted: bool
    auto_contest_opened: bool
    escalated: bool
    disputed_continuation_amount: Fraction
    last_protected_round: int
    effective_decision_round: Optional[int]


def evaluate_renewal_clock(
    inp: RenewalTimelineInput,
    faults: VerificationFaultConfig = VerificationFaultConfig(),
) -> RenewalClockState:
    """Compute exact protection window and disputed continuation amount (B10, T1-T4)."""
    cutoff = inp.original_expiry - 4        # 8
    first_due = inp.original_expiry - 1     # 11
    ext_expiry = inp.original_expiry + 2    # 14
    hard_stop = ext_expiry + 5              # 19 (zero in round 20)

    if inp.filed_round > cutoff:
        return RenewalClockState(False, False, False, False, Fraction(0), inp.original_expiry, None)

    if inp.prior_protected_contests_used > 0 and not faults.restart_protection_on_refiling:
        return RenewalClockState(True, False, False, False, Fraction(0), inp.original_expiry, None)

    cap_base = min(inp.prev_verified, inp.current_request, inp.operating_floor)

    if inp.first_decision_round is not None and inp.first_decision_round <= first_due:
        approved = inp.first_approved if inp.first_approved is not None else Fraction(0)
        disputed = max(Fraction(0), cap_base - approved)
        filing_close = inp.first_decision_round + 2
        base_end = filing_close if faults.shorten_original_eligibility else max(inp.original_expiry, filing_close)
        if faults.terminate_at_refusal:
            return RenewalClockState(True, False, False, False, disputed, inp.first_decision_round, None)
        if inp.contest_filed_round is not None and inp.contest_filed_round <= filing_close:
            review_due = inp.contest_filed_round + 3
            overdue = inp.contest_decision_round is not None and inp.contest_decision_round > review_due
            end_round = min(
                inp.contest_decision_round if inp.contest_decision_round is not None else review_due,
                review_due,
                inp.original_expiry + 5,
            )
            eff = (inp.contest_decision_round + 1) if inp.contest_decision_round is not None else (end_round + 1)
            if inp.commitment_ended_round is not None:
                end_round = min(end_round, inp.commitment_ended_round)
            return RenewalClockState(True, False, False, overdue, disputed, end_round, eff)
        if inp.commitment_ended_round is not None:
            base_end = min(base_end, inp.commitment_ended_round)
        return RenewalClockState(True, False, False, False, disputed, base_end, None)

    if inp.replacement_decision_round is not None and inp.replacement_decision_round <= ext_expiry:
        approved = inp.replacement_approved if inp.replacement_approved is not None else Fraction(0)
        disputed = max(Fraction(0), cap_base - approved)
        filing_close = inp.replacement_decision_round + 2  # 16
        if faults.terminate_at_refusal:
            return RenewalClockState(True, True, False, False, disputed, inp.replacement_decision_round, None)
        if inp.contest_filed_round is not None and inp.contest_filed_round <= filing_close:
            review_due = inp.contest_filed_round + 3       # 19
            overdue = inp.contest_decision_round is not None and inp.contest_decision_round > review_due
            end_round = min(
                inp.contest_decision_round if inp.contest_decision_round is not None else review_due,
                review_due,
                hard_stop,
            )
            eff = (inp.contest_decision_round + 1) if inp.contest_decision_round is not None else (end_round + 1)
            if inp.commitment_ended_round is not None:
                end_round = min(end_round, inp.commitment_ended_round)
            return RenewalClockState(True, True, False, overdue, disputed, end_round, eff)
        end_round = (
            filing_close
            if inp.commitment_ended_round is None
            else min(filing_close, inp.commitment_ended_round)
        )
        return RenewalClockState(True, True, False, False, disputed, end_round, None)

    if faults.stop_on_double_silence:
        return RenewalClockState(True, True, False, False, Fraction(0), ext_expiry, None)

    auto_due = ext_expiry + 3  # 17
    disputed = cap_base
    if inp.contest_decision_round is not None and inp.contest_decision_round <= hard_stop:
        escalated = inp.contest_decision_round > auto_due
        end_round = inp.contest_decision_round
        if inp.commitment_ended_round is not None:
            end_round = min(end_round, inp.commitment_ended_round)
        return RenewalClockState(True, True, True, escalated, disputed, end_round, end_round + 1)

    end_round = hard_stop if inp.commitment_ended_round is None else min(hard_stop, inp.commitment_ended_round)
    return RenewalClockState(True, True, True, True, disputed, end_round, None)


def provisional_preservation_rounds(
    faults: VerificationFaultConfig = VerificationFaultConfig(),
) -> int:
    """First decision (3) + replacement (3) + filing (2) + contest (3) = 11 rounds (T5)."""
    return 9 if faults.omit_filing_window_in_provisional else 11


@dataclass(frozen=True)
class PanelFindings:
    imminent_irreversible_loss: bool
    ordinary_funding_insufficient: bool
    minimum_viable_and_feasible: bool
    no_timely_alternative: bool
    non_duplicate: bool

    def all_satisfied(self) -> bool:
        return (
            self.imminent_irreversible_loss
            and self.ordinary_funding_insufficient
            and self.minimum_viable_and_feasible
            and self.no_timely_alternative
            and self.non_duplicate
        )


@dataclass(frozen=True)
class PanelVote:
    member_id: str
    approve: bool
    conflicted: bool = False
    alternate_id: Optional[str] = None
    alternate_approve: Optional[bool] = None


def evaluate_panel_decision(
    findings: PanelFindings,
    votes: Sequence[PanelVote],
    faults: VerificationFaultConfig = VerificationFaultConfig(),
) -> Tuple[bool, int]:
    """Require all 5 findings AND >= 2 distinct seats/voters; substitute alternates for conflicts."""
    if not findings.all_satisfied() and not faults.override_missing_finding_by_vote:
        return False, 0

    seen_seats: Set[str] = set()
    seen_individuals: Set[str] = set()
    eligible_yes = 0
    for v in votes:
        if v.member_id in seen_seats:
            continue
        if v.conflicted:
            if faults.allow_conflicted_panel_vote and v.approve and v.member_id not in seen_individuals:
                seen_seats.add(v.member_id)
                seen_individuals.add(v.member_id)
                eligible_yes += 1
            elif v.alternate_id is not None and v.alternate_approve and v.alternate_id not in seen_individuals:
                seen_seats.add(v.member_id)
                seen_individuals.add(v.alternate_id)
                eligible_yes += 1
        elif v.approve and v.member_id not in seen_individuals:
            seen_seats.add(v.member_id)
            seen_individuals.add(v.member_id)
            eligible_yes += 1

    return (eligible_yes >= 2), eligible_yes
