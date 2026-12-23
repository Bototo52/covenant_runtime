"""Stage D: Conflict-free panel authorization and symmetric appeal adjudication."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Collection, List, Optional, Sequence, Set, Tuple

from stage_b.verification import PanelVote


@dataclass(frozen=True)
class AppealFaultConfig:
    allow_anomaly_only_sanction: bool = False    # SD01
    bypass_panel_quorum: bool = False            # SD02
    skip_rollback_on_overturn: bool = False      # SD08


@dataclass(frozen=True)
class EvidenceBundle:
    """Independent evidence required to authorize any Stage D sanction."""
    evidence_id: str
    evidence_digest: str
    evidence_round: int
    independent_verified: bool  # False if only a Stage C drift anomaly


@dataclass(frozen=True)
class PanelDecision:
    approved: bool
    eligible_yes_votes: int
    reason: str
    approving_voters: Tuple[str, ...] = ()


def evaluate_sanction_panel(
    subject_entity_id: str,
    subject_sponsor_id: Optional[str],
    votes: Sequence[PanelVote],
    authorized_panelists: Collection[str],
    min_yes_votes: int = 2,
    faults: AppealFaultConfig = AppealFaultConfig(),
) -> PanelDecision:
    """Require >= min_yes_votes distinct, authorized, non-conflicted seats (person-level conflicts)."""
    if faults.bypass_panel_quorum:
        voters = tuple(sorted({v.member_id for v in votes}))
        return PanelDecision(True, max(min_yes_votes, len(votes)), "fault_bypassed_quorum", voters)

    forbidden: Set[str] = {subject_entity_id}
    if subject_sponsor_id:
        forbidden.add(subject_sponsor_id)
    # Conflicts follow the person across all seats and alternate roles in this case
    for v in votes:
        if v.conflicted:
            forbidden.add(v.member_id)

    seen_seats: Set[str] = set()
    seen_individuals: Set[str] = set()
    approving: List[str] = []

    for v in votes:
        if v.member_id in seen_seats:
            continue
        if v.conflicted or v.member_id in forbidden:
            if (
                v.alternate_id is not None
                and v.alternate_approve
                and v.alternate_id not in forbidden
                and v.alternate_id in authorized_panelists
                and v.alternate_id not in seen_individuals
            ):
                seen_seats.add(v.member_id)
                seen_individuals.add(v.alternate_id)
                approving.append(v.alternate_id)
        elif (
            v.approve
            and v.member_id in authorized_panelists
            and v.member_id not in seen_individuals
        ):
            seen_seats.add(v.member_id)
            seen_individuals.add(v.member_id)
            approving.append(v.member_id)

    voters_tuple = tuple(sorted(approving))
    if len(voters_tuple) >= min_yes_votes:
        return PanelDecision(True, len(voters_tuple), "panel_quorum_satisfied", voters_tuple)
    return PanelDecision(False, len(voters_tuple), "insufficient_conflict_free_panel_votes", voters_tuple)
