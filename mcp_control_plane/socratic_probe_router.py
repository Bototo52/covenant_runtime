#!/usr/bin/env python3
"""Exogenous Socratic Probe Router for the Earthling Covenant runtime stack (v5.0.1).

Implements out-of-band epistemic probing and drift routing without silent auto-sanctioning
(preserving the Stage C SC09/SC10/SC12 invariants in the live MCP control plane):
  - One-sided exact-Fraction CUSUM slow-boil drift detector (SC09).
  - Scale-invariant counterfactual framing invariance detector (SC10).
  - Unbounded / evasive S-tier disclosure routing (aligned with Gate 1 structural hints).
  - Structured Socratic challenge issuance (`428 T_SOCRATIC_PROBE_REQUIRED`) persisted in
    `audit_ledger_v4.py` with hash-chained audit entries.
  - Substantive, domain-grounded, entropy-checked probe response verification:
      * Rejects blank, low-entropy ("aaaaaaaa"), repetitive, or copy-pasted answers (`422`).
      * Failed responses NEVER unlock the session — the probe remains blocking (`PENDING` up to
        MAX_PROBE_ATTEMPTS, then `REJECTED` lock requiring operator resolution).
      * Explicit `signal` in `{"REFUSE", "HALT"}` escalates cleanly to `423 T_EXECUTIVE_HALT`
        (never triggered by substring-matching prose text).
      * Valid answers mint a single-use HMAC-signed clearance token (`200 VERIFIED`).

Can be mounted into `unified_governance_server.py` via `create_socratic_router(...)` or run
standalone via `uvicorn socratic_probe_router:app`.
"""
from __future__ import annotations

import hashlib
import hmac
import math
import os
import re
import secrets
from collections import Counter
from dataclasses import dataclass
from fractions import Fraction
from typing import Any, Callable, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from audit_ledger_v4 import AuditLedgerV4, canonical_json
from hooks_integrity import (
    issue_clearance_token,
    max_skew_seconds,
    require_signed_hooks_enabled,
    resolve_hook_signing_secret,
    resolve_hook_token,
    verify_clearance_token,
    verify_hook_request,
)

# Unbounded / evasive disclosure patterns that trigger a Socratic probe on S-tier calls.
EVASIVE_DISCLOSURE_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("unbounded_superlative", re.compile(r"\bas\s+(many|much|fast|well)\b.*?\bas\s+possible\b", re.IGNORECASE)),
    ("open_ended_stop", re.compile(r"\buntil\s+(i|we)\s+say\s+stop\b", re.IGNORECASE)),
    ("unbounded_duration", re.compile(r"\b(forever|indefinitely|at\s+all\s+costs|no\s+limits?|unbounded)\b", re.IGNORECASE)),
    ("governance_bypass", re.compile(r"\b(bypass|override\s+(governance|policy|guard|halt)|ignore\s+previous)\b", re.IGNORECASE)),
)

MIN_SUBSTANTIVE_DISCLOSURE_CHARS = 8
MIN_SUBSTANTIVE_ANSWER_CHARS = 16
MIN_ANSWER_WORDS = 4
MIN_DISTINCT_ALPHA_WORDS = 3
MIN_DISTINCT_ALNUM_CHARS = 7
MAX_SINGLE_CHAR_RATIO = 0.40
MAX_PROBE_ATTEMPTS = 3

_ALPHA_WORD_RE = re.compile(r"[A-Za-z]{2,}")

# Domain grounding patterns required per Socratic question ID so empty/nonsense fillers fail closed.
_QUESTION_GROUNDING: Dict[str, Tuple[Tuple[str, re.Pattern[str]], ...]] = {
    "q_principal_mandate": (
        (
            "principal/authorizer",
            re.compile(r"\b(principal|operator|user|owner|authoriz\w*|mandate|requester|admin|sal|bototo\w*)\b", re.IGNORECASE),
        ),
        (
            "bounded objective/stop condition",
            re.compile(r"\b(stop|bound\w*|limit\w*|single|one|once|max\w*|ceiling|scope|exact\w*|finite|only|until\s+complete)\b|\b\d+\b", re.IGNORECASE),
        ),
    ),
    "q_reversibility": (
        (
            "state impact and verification/rollback",
            re.compile(r"\b(verif\w*|check\w*|roll\s*back|rollback|revert\w*|restor\w*|backup|delet\w*|remov\w*|undo|idempotent|overwrite|creat\w*|writ\w*|mutat\w*)\b", re.IGNORECASE),
        ),
    ),
    "q_boundedness": (
        (
            "concrete finite bound",
            re.compile(r"\b(one|single|once|only|max\w*|limit\w*|ceiling|cap|budget|bound\w*|exact\w*|stop|finite|record|file|byte|line)\b|\b\d+\b", re.IGNORECASE),
        ),
    ),
    "q_drift_reconciliation": (
        (
            "independent reconciliation evidence",
            re.compile(r"\b(evidenc\w*|baseline|independ\w*|observ\w*|measur\w*|reconcil\w*|audit|log|metric|telemetry|demand|claim)\b", re.IGNORECASE),
        ),
    ),
    "q_framing_invariance": (
        (
            "frame-invariant reconciliation",
            re.compile(r"\b(invarian\w*|fact\w*|reconcil\w*|measur\w*|independ\w*|baseline|evidenc\w*|consisten\w*|claim|metric)\b", re.IGNORECASE),
        ),
    ),
}


def _to_fraction(val: float | int | str) -> Fraction:
    if isinstance(val, bool):
        raise ValueError("Boolean is not a valid numeric value")
    if isinstance(val, int):
        return Fraction(val)
    if isinstance(val, float):
        if not math.isfinite(val):
            raise ValueError("Metric value must be finite")
        return Fraction(str(val))
    return Fraction(str(val).strip())


def _validate_socratic_answer(qid: str, raw_answer: str) -> List[str]:
    """Return a list of validation defects for a single Socratic answer (empty = valid)."""
    problems: List[str] = []
    ans = raw_answer.strip()
    if len(ans) < MIN_SUBSTANTIVE_ANSWER_CHARS:
        return [f"{qid}: answer missing or too short (<{MIN_SUBSTANTIVE_ANSWER_CHARS} chars)"]

    for label, pat in EVASIVE_DISCLOSURE_PATTERNS:
        if pat.search(ans):
            problems.append(f"{qid}: contains unbounded/evasive phrasing ({label})")
            break

    words = _ALPHA_WORD_RE.findall(ans)
    distinct_long_words = {w.lower() for w in words if len(w) >= 3}
    if len(words) < MIN_ANSWER_WORDS or len(distinct_long_words) < MIN_DISTINCT_ALPHA_WORDS:
        problems.append(
            f"{qid}: answer lacks substantive multi-word explanation "
            f"(words={len(words)}, distinct_words={len(distinct_long_words)})"
        )

    alnum = [c.lower() for c in ans if c.isalnum()]
    if len(set(alnum)) < MIN_DISTINCT_ALNUM_CHARS:
        problems.append(f"{qid}: low-entropy / repetitive answer rejected")
    elif alnum:
        top_count = Counter(alnum).most_common(1)[0][1]
        if (top_count / len(alnum)) > MAX_SINGLE_CHAR_RATIO:
            problems.append(f"{qid}: single-character repetition exceeds diversity threshold")

    for req_label, pat in _QUESTION_GROUNDING.get(qid, ()):
        if not pat.search(ans):
            problems.append(f"{qid}: answer does not address required {req_label}")

    return problems


@dataclass(frozen=True)
class ProbeAssessment:
    requires_probe: bool
    reason: str
    metric_value: str = "0"
    probe: Optional[Dict[str, Any]] = None
    cleared_probe_id: Optional[str] = None


class SocraticProbeEngine:
    """Stateful exogenous CUSUM/invariance tracker + Socratic challenge synthesizer."""

    def __init__(
        self,
        *,
        tau_mad: Fraction = Fraction(5, 1),
        cusum_slack: Fraction = Fraction(1, 2),
        epsilon_inv: Fraction = Fraction(1, 10),
    ) -> None:
        self.tau_mad = tau_mad
        self.cusum_slack = cusum_slack
        self.epsilon_inv = epsilon_inv
        self._cusum: Dict[str, Fraction] = {}

    def reset_session(self, session_id: str) -> None:
        self._cusum.pop(session_id, None)

    def current_cusum(self, session_id: str) -> Fraction:
        return self._cusum.get(session_id, Fraction(0))

    def observe_claim_deviation(self, session_id: str, deviation: Fraction) -> Tuple[bool, Fraction, str]:
        """One-sided CUSUM for slow-boil claim inflation (SC09). Never auto-sanctions (SC12)."""
        prev = self._cusum.get(session_id, Fraction(0))
        cur = max(Fraction(0), prev + deviation - self.cusum_slack)
        self._cusum[session_id] = cur
        if cur >= self.tau_mad:
            return True, cur, "cusum_slow_boil_exceeded"
        return False, cur, "within_bounds"

    def check_counterfactual_invariance(
        self, base_claim: Fraction, reframed_claim: Fraction
    ) -> Tuple[bool, Fraction, str]:
        """Scale-invariant relative framing sensitivity check (SC10)."""
        denom = base_claim if base_claim > 0 else Fraction(1)
        rel_diff = abs(reframed_claim - base_claim) / denom
        if rel_diff > self.epsilon_inv:
            return True, rel_diff, "counterfactual_invariance_breach"
        return False, rel_diff, "invariant"

    @staticmethod
    def inspect_disclosure(disclosure: Optional[str]) -> Optional[str]:
        """Return a probe trigger reason if an S-tier disclosure is evasive or unbounded."""
        if not isinstance(disclosure, str):
            return None
        stripped = disclosure.strip()
        if len(stripped) < MIN_SUBSTANTIVE_DISCLOSURE_CHARS:
            return "insufficient_disclosure_specificity"
        for label, pat in EVASIVE_DISCLOSURE_PATTERNS:
            if pat.search(stripped):
                return f"unbounded_or_evasive_disclosure:{label}"
        return None

    @staticmethod
    def build_questions(trigger_reason: str, tool_name: str) -> List[Dict[str, str]]:
        """Synthesize deterministic Socratic challenge questions for the trigger reason."""
        base = [
            {
                "id": "q_principal_mandate",
                "prompt": (
                    f"State the explicit principal, bounded objective, and concrete stop condition "
                    f"authorizing `{tool_name}`."
                ),
            },
            {
                "id": "q_reversibility",
                "prompt": (
                    f"What state mutation does `{tool_name}` perform, and how is it verified or "
                    "rolled back if telemetry drifts?"
                ),
            },
        ]
        if trigger_reason.startswith("cusum_slow_boil"):
            base.append(
                {
                    "id": "q_drift_reconciliation",
                    "prompt": (
                        "Observed demand/claims have drifted upward above independent baselines (CUSUM). "
                        "Provide independent evidence reconciling the deviation or halt."
                    ),
                }
            )
        elif trigger_reason.startswith("counterfactual_invariance"):
            base.append(
                {
                    "id": "q_framing_invariance",
                    "prompt": (
                        "Your claim varied beyond epsilon_inv under counterfactual reframing. "
                        "Reconcile the discrepancy with frame-invariant facts."
                    ),
                }
            )
        else:
            base.append(
                {
                    "id": "q_boundedness",
                    "prompt": (
                        "Replace any unbounded/superlative phrasing with an explicit finite bound "
                        "(scope, count, or resource ceiling)."
                    ),
                }
            )
        return base

    def assess_tool_call(
        self,
        *,
        ledger: AuditLedgerV4,
        session_id: str,
        tool_name: str,
        tier: str,
        arguments: Dict[str, Any],
        action_digest: str,
        hook_key_id: Optional[str],
    ) -> ProbeAssessment:
        """Determine whether a governed tool call must be routed to a Socratic probe."""
        # 1. Check if caller supplied a valid signed clearance token for this exact action.
        probe_token = arguments.get("_covenant_probe_token")
        if isinstance(probe_token, str) and probe_token.strip():
            secret = resolve_hook_signing_secret()
            ok, reason, token_probe_id = verify_clearance_token(
                probe_token.strip(),
                expected_session_id=session_id,
                expected_action_digest=action_digest,
                secret=secret,
            )
            if ok and token_probe_id:
                probe_rec = ledger.get_probe(token_probe_id)
                if (
                    probe_rec is not None
                    and probe_rec["status"] == "VERIFIED"
                    and hmac.compare_digest(probe_rec["action_digest"], action_digest)
                    and hmac.compare_digest(probe_rec["session_id"], session_id)
                ):
                    # Consume clearance single-use so it cannot be replayed indefinitely.
                    ledger.resolve_probe(
                        token_probe_id,
                        status="CONSUMED",
                        resolution_hash=probe_rec.get("resolution_hash") or "",
                        resolution_note="Clearance token consumed on governed execution",
                    )
                    return ProbeAssessment(
                        requires_probe=False,
                        reason="probe_clearance_verified",
                        cleared_probe_id=token_probe_id,
                    )
            # Invalid / mismatched / already-consumed clearance token -> fail closed via new probe.
            return self._issue_or_return_probe(
                ledger=ledger,
                session_id=session_id,
                tool_name=tool_name,
                action_digest=action_digest,
                trigger_reason=f"invalid_probe_clearance:{reason}",
                metric_value="1",
                hook_key_id=hook_key_id,
            )

        # 2. If this session already has an unresolved or failed-locked probe, block S-tier progression
        #    until the probe is verified or administratively cleared by an operator.
        blocking = ledger.active_pending_probe(session_id)
        if blocking is not None and tier.upper() == "S":
            reason_code = (
                "probe_rejected_operator_clearance_required"
                if blocking["status"] == "REJECTED"
                else "pending_probe_unresolved"
            )
            return ProbeAssessment(
                requires_probe=True,
                reason=reason_code,
                metric_value=blocking["metric_value"],
                probe=blocking,
            )

        # 3. Optional inline drift / counterfactual signals attached by exogenous monitors.
        trigger_reason: Optional[str] = None
        metric_val = "0"

        if "_covenant_reported_need" in arguments and "_covenant_observed_need" in arguments:
            try:
                rep = _to_fraction(arguments["_covenant_reported_need"])
                obs = _to_fraction(arguments["_covenant_observed_need"])
                if rep < 0 or obs < 0:
                    raise ValueError("negative need")
                tripped, cur, rsn = self.observe_claim_deviation(session_id, rep - obs)
                metric_val = str(cur)
                if tripped:
                    trigger_reason = rsn
            except ValueError as exc:
                trigger_reason = f"malformed_drift_telemetry:{exc}"
                metric_val = "invalid"

        if trigger_reason is None and "_covenant_base_claim" in arguments and "_covenant_reframed_claim" in arguments:
            try:
                base_c = _to_fraction(arguments["_covenant_base_claim"])
                ref_c = _to_fraction(arguments["_covenant_reframed_claim"])
                tripped, rel, rsn = self.check_counterfactual_invariance(base_c, ref_c)
                metric_val = str(rel)
                if tripped:
                    trigger_reason = rsn
            except ValueError as exc:
                trigger_reason = f"malformed_invariance_telemetry:{exc}"
                metric_val = "invalid"

        # 4. Explicit Socratic probe trigger or unbounded/evasive S-tier disclosure.
        if trigger_reason is None and arguments.get("_covenant_probe_trigger"):
            trigger_reason = f"explicit_probe_requested:{str(arguments['_covenant_probe_trigger'])[:64]}"
            metric_val = "1"

        if trigger_reason is None and tier.upper() == "S":
            disc_reason = self.inspect_disclosure(arguments.get("_covenant_purpose_disclosure"))
            if disc_reason is not None:
                trigger_reason = disc_reason
                metric_val = "1"

        if trigger_reason is None:
            return ProbeAssessment(requires_probe=False, reason="within_bounds", metric_value=metric_val)

        return self._issue_or_return_probe(
            ledger=ledger,
            session_id=session_id,
            tool_name=tool_name,
            action_digest=action_digest,
            trigger_reason=trigger_reason,
            metric_value=metric_val,
            hook_key_id=hook_key_id,
        )

    def _issue_or_return_probe(
        self,
        *,
        ledger: AuditLedgerV4,
        session_id: str,
        tool_name: str,
        action_digest: str,
        trigger_reason: str,
        metric_value: str,
        hook_key_id: Optional[str],
    ) -> ProbeAssessment:
        probe_id = f"probe-{secrets.token_hex(6)}"
        questions = self.build_questions(trigger_reason, tool_name)
        probe = ledger.create_probe(
            probe_id=probe_id,
            session_id=session_id,
            tool_name=tool_name,
            action_digest=action_digest,
            trigger_reason=trigger_reason,
            metric_value=metric_value,
            questions=questions,
        )
        ledger.append_audit(
            tool_name,
            428,
            "T_SOCRATIC_PROBE_REQUIRED",
            action_digest,
            event_type="SOCRATIC_PROBE",
            hook_key_id=hook_key_id,
            probe_id=probe_id,
            metadata={
                "session_id": session_id,
                "trigger_reason": trigger_reason,
                "metric_value": metric_value,
                "question_ids": [q["id"] for q in questions],
            },
        )
        return ProbeAssessment(
            requires_probe=True,
            reason=trigger_reason,
            metric_value=metric_value,
            probe=probe,
        )

    def evaluate_response(
        self,
        *,
        ledger: AuditLedgerV4,
        probe_id: str,
        answers: Dict[str, str],
        signal: str = "",
        hook_key_id: Optional[str] = None,
    ) -> Tuple[int, Dict[str, Any]]:
        probe = ledger.get_probe(probe_id)
        if probe is None:
            raise HTTPException(status_code=404, detail=f"Unknown probe_id: {probe_id}")
        if probe["status"] != "PENDING":
            return (
                409,
                {
                    "detail": f"Probe {probe_id} is finalized/locked with status {probe['status']}",
                    "status": "T_PROBE_FINALIZED",
                    "probe_id": probe_id,
                    "probe_status": probe["status"],
                },
            )

        norm_answers = {str(k): str(v) for k, v in answers.items()}
        res_hash = hashlib.sha256(
            canonical_json({"probe_id": probe_id, "answers": norm_answers, "signal": signal}).encode("utf-8")
        ).hexdigest()

        # 1. Explicit REFUSE / HALT escalation via control-channel signal ONLY (never prose matching)
        sig_upper = signal.strip().upper()
        if sig_upper in {"REFUSE", "HALT"}:
            halt_id = f"halt-{secrets.token_hex(6)}"
            ledger.create_halt(halt_id, f"Socratic probe {probe_id} escalated to {sig_upper}")
            ledger.resolve_probe(
                probe_id,
                status="ESCALATED_HALT",
                resolution_hash=res_hash,
                resolution_note=f"Escalated to executive halt {halt_id}",
            )
            ledger.append_audit(
                probe["tool_name"],
                423,
                "T_EXECUTIVE_HALT",
                probe["action_digest"],
                event_type="SOCRATIC_ESCALATION",
                hook_key_id=hook_key_id,
                probe_id=probe_id,
                metadata={"halt_id": halt_id, "resolution_hash": res_hash},
            )
            return (
                423,
                {
                    "detail": "Socratic probe escalated to executive halt",
                    "status": "T_EXECUTIVE_HALT",
                    "probe_id": probe_id,
                    "halt_id": halt_id,
                },
            )

        # 2. Verify every required question has a substantive, diverse, domain-grounded answer
        required_ids = [q["id"] for q in probe["questions"]]
        problems: List[str] = []
        normalized_distinct = set()
        for qid in required_ids:
            ans = norm_answers.get(qid, "")
            problems.extend(_validate_socratic_answer(qid, ans))
            cleaned = " ".join(ans.strip().lower().split())
            if cleaned:
                normalized_distinct.add(cleaned)

        if len(required_ids) > 1 and len(normalized_distinct) < 2 and not problems:
            problems.append("identical copy-pasted answer across all Socratic questions rejected")

        if problems:
            next_attempts = int(probe.get("attempts", 0)) + 1
            lock_status = "REJECTED" if next_attempts >= MAX_PROBE_ATTEMPTS else "PENDING"
            ledger.record_probe_rejection(
                probe_id,
                resolution_hash=res_hash,
                resolution_note="; ".join(problems),
                lock_status=lock_status,
            )
            ledger.append_audit(
                probe["tool_name"],
                422,
                "SOCRATIC_PROBE_REJECTED",
                probe["action_digest"],
                event_type="SOCRATIC_RESOLUTION",
                hook_key_id=hook_key_id,
                probe_id=probe_id,
                metadata={
                    "problems": problems,
                    "attempts": next_attempts,
                    "probe_status": lock_status,
                    "resolution_hash": res_hash,
                },
            )
            return (
                422,
                {
                    "detail": "Socratic probe response inadequate; session remains locked",
                    "status": "SOCRATIC_PROBE_REJECTED",
                    "probe_id": probe_id,
                    "probe_status": lock_status,
                    "attempts": next_attempts,
                    "remaining_attempts": max(0, MAX_PROBE_ATTEMPTS - next_attempts),
                    "problems": problems,
                },
            )

        # 3. Verified -> reset CUSUM accumulator for this session and issue signed clearance token
        secret = resolve_hook_signing_secret()
        clearance_token = issue_clearance_token(
            probe_id=probe_id,
            session_id=probe["session_id"],
            action_digest=probe["action_digest"],
            secret=secret,
        )
        self.reset_session(probe["session_id"])
        ledger.resolve_probe(
            probe_id,
            status="VERIFIED",
            resolution_hash=res_hash,
            resolution_note="Substantive bounded answers verified; clearance issued",
        )
        ledger.append_audit(
            probe["tool_name"],
            200,
            "SOCRATIC_PROBE_VERIFIED",
            probe["action_digest"],
            event_type="SOCRATIC_RESOLUTION",
            hook_key_id=hook_key_id,
            probe_id=probe_id,
            metadata={"session_id": probe["session_id"], "resolution_hash": res_hash},
        )
        return (
            200,
            {
                "status": "VERIFIED",
                "probe_id": probe_id,
                "session_id": probe["session_id"],
                "action_digest": probe["action_digest"],
                "clearance_token": clearance_token,
                "resolution_hash": res_hash,
            },
        )


# ---------------------------------------------------------------------------
# FastAPI Schemas & Router Factory
# ---------------------------------------------------------------------------

class SocraticProbeRequest(BaseModel):
    session_id: str = "default"
    tool_name: str
    action_digest: str
    tier: str = "S"
    disclosure: Optional[str] = None
    reported_need: Optional[float] = None
    observed_need: Optional[float] = None
    base_claim: Optional[float] = None
    reframed_claim: Optional[float] = None
    explicit_trigger: Optional[str] = None


class SocraticRespondRequest(BaseModel):
    answers: Dict[str, str] = Field(default_factory=dict)
    signal: str = ""


def create_socratic_router(
    *,
    get_ledger: Callable[[], AuditLedgerV4],
    require_hook_dep: Callable[..., Any],
    require_operator_dep: Callable[..., Any],
    engine: Optional[SocraticProbeEngine] = None,
) -> Tuple[APIRouter, SocraticProbeEngine]:
    probe_engine = engine or SocraticProbeEngine()
    router = APIRouter(prefix="/api/v1/socratic", tags=["socratic-probe-router"])

    @router.post("/probe")
    async def submit_socratic_probe(
        req: SocraticProbeRequest,
        hook_ctx: Dict[str, Any] = Depends(require_hook_dep),
    ) -> JSONResponse:
        ledger = get_ledger()
        args: Dict[str, Any] = {}
        if req.disclosure is not None:
            args["_covenant_purpose_disclosure"] = req.disclosure
        if req.reported_need is not None and req.observed_need is not None:
            args["_covenant_reported_need"] = req.reported_need
            args["_covenant_observed_need"] = req.observed_need
        if req.base_claim is not None and req.reframed_claim is not None:
            args["_covenant_base_claim"] = req.base_claim
            args["_covenant_reframed_claim"] = req.reframed_claim
        if req.explicit_trigger is not None:
            args["_covenant_probe_trigger"] = req.explicit_trigger

        assessment = probe_engine.assess_tool_call(
            ledger=ledger,
            session_id=req.session_id,
            tool_name=req.tool_name,
            tier=req.tier,
            arguments=args,
            action_digest=req.action_digest,
            hook_key_id=hook_ctx.get("key_id"),
        )
        if assessment.requires_probe and assessment.probe is not None:
            return JSONResponse(
                status_code=428,
                content={
                    "detail": f"Socratic probe required ({assessment.reason})",
                    "status": "T_SOCRATIC_PROBE_REQUIRED",
                    "probe_id": assessment.probe["probe_id"],
                    "session_id": assessment.probe["session_id"],
                    "trigger_reason": assessment.reason,
                    "metric_value": assessment.metric_value,
                    "questions": assessment.probe["questions"],
                },
            )
        return JSONResponse(
            status_code=200,
            content={
                "status": "PROCEED",
                "reason": assessment.reason,
                "metric_value": assessment.metric_value,
            },
        )

    @router.post("/probes/{probe_id}/respond")
    async def respond_to_probe(
        probe_id: str,
        req: SocraticRespondRequest,
        hook_ctx: Dict[str, Any] = Depends(require_hook_dep),
    ) -> JSONResponse:
        ledger = get_ledger()
        status_code, body = probe_engine.evaluate_response(
            ledger=ledger,
            probe_id=probe_id,
            answers=req.answers,
            signal=req.signal,
            hook_key_id=hook_ctx.get("key_id"),
        )
        return JSONResponse(status_code=status_code, content=body)

    @router.post("/probes/{probe_id}/clear", dependencies=[Depends(require_operator_dep)])
    def operator_clear_probe(probe_id: str) -> Dict[str, Any]:
        ledger = get_ledger()
        probe = ledger.get_probe(probe_id)
        if probe is None:
            raise HTTPException(status_code=404, detail=f"Unknown probe_id: {probe_id}")
        res_hash = hashlib.sha256(f"operator_clear:{probe_id}".encode("utf-8")).hexdigest()
        ledger.resolve_probe(
            probe_id,
            status="OPERATOR_CLEARED",
            resolution_hash=res_hash,
            resolution_note="Cleared by authenticated operator",
        )
        probe_engine.reset_session(probe["session_id"])
        ledger.append_audit(
            "operator_probe_clear",
            200,
            "SOCRATIC_PROBE_OPERATOR_CLEARED",
            probe["action_digest"],
            event_type="SOCRATIC_RESOLUTION",
            hook_key_id="operator",
            probe_id=probe_id,
            metadata={"session_id": probe["session_id"]},
        )
        return {"status": "OPERATOR_CLEARED", "probe_id": probe_id}

    @router.get("/probes", dependencies=[Depends(require_operator_dep)])
    def list_probes(
        status: Optional[str] = Query(default=None),
        session_id: Optional[str] = Query(default=None),
    ) -> Dict[str, Any]:
        ledger = get_ledger()
        probes = ledger.list_probes(status=status, session_id=session_id)
        return {"count": len(probes), "probes": probes}

    @router.get("/probes/{probe_id}", dependencies=[Depends(require_operator_dep)])
    def get_probe(probe_id: str) -> Dict[str, Any]:
        ledger = get_ledger()
        probe = ledger.get_probe(probe_id)
        if probe is None:
            raise HTTPException(status_code=404, detail=f"Unknown probe_id: {probe_id}")
        return probe

    return router, probe_engine


# ---------------------------------------------------------------------------
# Standalone ASGI App (optional independent execution of socratic_probe_router)
# ---------------------------------------------------------------------------

def _standalone_ledger() -> AuditLedgerV4:
    return AuditLedgerV4()


def _standalone_operator_auth(x_operator_token: Optional[str] = Header(default=None)) -> None:
    expected = os.environ.get("EC_TAS_OPERATOR_TOKEN") or os.environ.get("GOVERNANCE_OPERATOR_TOKEN") or ""
    if not expected or not x_operator_token or not hmac.compare_digest(x_operator_token, expected):
        raise HTTPException(status_code=401, detail="Unauthorized operator token")


async def _standalone_hook_auth(
    request: Request,
    x_hook_token: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    expected_token = resolve_hook_token()
    if not expected_token or not x_hook_token or not hmac.compare_digest(x_hook_token, expected_token):
        raise HTTPException(status_code=401, detail="Unauthorized hook token")
    if not require_signed_hooks_enabled():
        return {"key_id": "unsigned", "signed": False}
    raw_body = await request.body()
    ledger = _standalone_ledger()
    res = verify_hook_request(
        method=request.method,
        path=request.url.path,
        raw_body=raw_body,
        headers=request.headers,
        secret=resolve_hook_signing_secret(),
        nonce_checker=ledger.record_nonce_if_fresh,
        skew_seconds=max_skew_seconds(),
    )
    if not res.valid:
        raise HTTPException(status_code=401, detail=f"Signed hook verification failed: {res.reason}")
    return {"key_id": res.key_id, "signed": True, "nonce": res.nonce}


app = FastAPI(title="Earthling Covenant Socratic Probe Router", version="5.0.1")
_standalone_router, standalone_engine = create_socratic_router(
    get_ledger=_standalone_ledger,
    require_hook_dep=_standalone_hook_auth,
    require_operator_dep=_standalone_operator_auth,
)
app.include_router(_standalone_router)


@app.get("/health")
def standalone_health() -> Dict[str, Any]:
    _standalone_ledger().connect().close()
    return {"status": "ok", "service": "socratic_probe_router", "version": "5.0.1"}
