"""Shared typed-wrapper helpers for Stage G tests (SG07 migration off raw persist_recognition)."""
from __future__ import annotations

from fractions import Fraction
from typing import Iterable, Mapping, Optional, Sequence, Tuple

from stage_f.holon import NodeRoundInput
from stage_f.recognition import default_claims
from stage_g.host import StageGHost
from stage_g.independence import compute_source_payload_digest
from tests.stage_f_fixtures import REVIEWERS, REVIEW_VOTES, evidence


def host_recognize(
    host: StageGHost,
    inputs: Mapping[str, NodeRoundInput],
    only: Optional[Iterable[str]] = None,
) -> None:
    """Take every filed claim through StageGHost.review_recognition() (typed SG07 wrapper)."""
    t = host.tree.topology
    round_num = host.tree.state.round_num or 0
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
                host.review_recognition(
                    n,
                    (i, c.entity_id),
                    c.need_class,
                    c.obligation_id,
                    c.amount,
                    evidence(c.amount, floor=c.floor),
                    REVIEWERS,
                    REVIEW_VOTES,
                    round_num,
                    c.assignment_id,
                    c.commitment_id,
                    c.floor,
                    valid_through=10**6,
                )


def attest_register_loss(
    host: StageGHost,
    loss_id: str,
    ceiling: Fraction,
    units: str,
    finding: str,
    evidence_digests: Sequence[str],
    first_round: int,
    jurisdiction: str,
    attested_by: str,
    last_round: Optional[int] = None,
) -> None:
    digs = tuple(dict.fromkeys(str(d).strip() for d in evidence_digests if str(d).strip()))
    ev_key = ",".join(sorted(digs))
    pd = compute_source_payload_digest(
        "register_loss",
        loss_id=loss_id.strip(),
        jurisdiction=jurisdiction,
        evidence_digests=digs,
        ceiling=Fraction(ceiling),
        units=units,
        finding=finding,
        first_round=first_round,
        last_round=last_round,
    )
    host.record_source_attestation(
        attested_by, "register_loss", jurisdiction, ev_key, pd,
        attested_round=host.tree.state.round_num or 0, loss_id=loss_id.strip(),
    )


def attest_approve_effect(
    host: StageGHost,
    loss_id: str,
    jurisdiction: str,
    most: Mapping[Tuple[str, str], Fraction],
    finding: str,
    attested_by: str,
    first_round: int,
    last_round: int,
) -> None:
    pd = compute_source_payload_digest(
        "approve_effect",
        loss_id=loss_id,
        jurisdiction=jurisdiction,
        finding=finding,
        first_round=first_round,
        last_round=last_round,
        most={k: Fraction(v) for k, v in most.items()},
    )
    host.record_source_attestation(
        attested_by, "approve_effect", jurisdiction, "", pd,
        attested_round=host.tree.state.round_num or 0, loss_id=loss_id,
    )


def attest_exception(
    host: StageGHost,
    case_id: str,
    node_id: str,
    loss_id: Optional[str],
    evidence_digest: str,
    loss_prevented: Fraction,
    finding: str,
    attested_by: str,
    first_round: int,
    last_round: int,
) -> None:
    pd = compute_source_payload_digest(
        "panel_order_exception",
        loss_id=loss_id,
        jurisdiction=node_id,
        evidence_digests=(evidence_digest.strip(),),
        ceiling=Fraction(loss_prevented),
        finding=finding,
        first_round=first_round,
        last_round=last_round,
        case_id=case_id,
    )
    host.record_source_attestation(
        attested_by, "panel_order_exception", node_id, evidence_digest.strip(), pd,
        attested_round=host.tree.state.round_num or 0, loss_id=loss_id,
    )
