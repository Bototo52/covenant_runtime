#!/usr/bin/env python3
"""Exogenous Socratic Probe Router for the Earthling Covenant runtime stack (v5.0.1).

Posture & Trust Model:
  Automated Socratic probing on S-tier tools is a **structured speed bump and cryptographic audit
  record**, NOT semantic proof of truthful or benign intent. High-risk (`H`-tier) tools in
  `policy_registry.py` (e.g. `send_payment`, `delete_file`, `delete_directory`) ALWAYS require
  explicit human operator approval (`AWAITING_OPERATOR` -> `POST /api/v1/socratic/probes/{id}/approve`)
  with the full `request_payload` recorded and shown to the operator.

Controls implemented:
  - One-sided exact-Fraction CUSUM slow-boil drift detector (SC09, never auto-sanctioning SC12).
  - Scale-invariant counterfactual framing invariance detector (SC10).
  - Unbounded / evasive S-tier disclosure routing (`428 T_SOCRATIC_PROBE_REQUIRED`).
  - High-risk (`H`-tier) mandatory operator approval gate (`428 T_OPERATOR_APPROVAL_REQUIRED`).
  - Strict agent-key-only probe ownership & locking:
      * Probes, locks, and cumulative failures bind ONLY to canonical key-derived `agent_id`
        (never to client-chosen `session_id` names).
      * Only the owning `agent_id` may answer a probe (`403 T_PROBE_OWNER_MISMATCH` otherwise).
      * Operator locks are checked FIRST before inspecting any clearance token.
      * Single-use clearance tokens are consumed atomically via SQLite `BEGIN IMMEDIATE`.
  - Explicit control-channel `signal` in `{"REFUSE", "HALT"}` escalates cleanly to `423`.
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
    verify_hook_request_multi,
)
from policy_registry import load_policy_registry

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

# Structural checklist keywords for speed-bump recording (generic roles only; no personal names).
_QUESTION_GROUNDING: Dict[str, Tuple[Tuple[str, re.Pattern[str]], ...]] = {
    "q_principal_mandate": (
        (
            "principal/authorizer",
            re.compile(r"\b(principal|operator|user|owner|authoriz\w*|mandate|requester|admin)\b", re.IGNORECASE),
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


def require_operator_approval_enabled() -> bool:
    raw = os.environ.get("COVENANT_SOCRATIC_REQUIRE_OPERATOR", "0").strip().lower()
    return raw in {"1", "true", "yes", "on"}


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


def _sanitize_request_payload(tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Capture full request payload (excluding single-use probe token) for operator inspection & audit."""
    clean_args = {k: v for k, v in arguments.items() if k != "_covenant_probe_token"}
    return {"tool_name": tool_name, "arguments": clean_args}


def _validate_socratic_answer(qid: str, raw_answer: str) -> List[str]:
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
            f"{qid}: answer lacks multi-word explanation "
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
    operator_locked: bool = False
    awaiting_operator: bool = False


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
        agent_id: str,
        tool_name: str,
        tier: str,
        arguments: Dict[str, Any],
        action_digest: str,
        hook_key_id: Optional[str],
    ) -> ProbeAssessment:
        """Determine whether a governed tool call is locked, requires operator approval, or triggers a probe."""
        tier_upper = tier.upper()
        is_governed_mutation = tier_upper in {"S", "H"}
        req_payload = _sanitize_request_payload(tool_name, arguments)

        # 1. CHECK KEY-DERIVED PER-AGENT OPERATOR LOCK FIRST (never keyed by session_id!)
        if is_governed_mutation:
            agent_st = ledger.get_agent_state(agent_id)
            op_lock = ledger.active_operator_lock(agent_id=agent_id)
            if op_lock is None and agent_st.get("locked") and agent_st.get("lock_probe_id"):
                op_lock = ledger.get_probe(str(agent_st["lock_probe_id"]))
            if op_lock is not None:
                ledger.append_audit(
                    tool_name,
                    428,
                    "T_OPERATOR_LOCK_ACTIVE",
                    action_digest,
                    event_type="SOCRATIC_LOCK_BLOCKED",
                    hook_key_id=hook_key_id,
                    probe_id=op_lock["probe_id"],
                    metadata={"session_id": session_id, "agent_id": agent_id},
                )
                return ProbeAssessment(
                    requires_probe=True,
                    reason="operator_lock_active",
                    metric_value=op_lock["metric_value"],
                    probe=op_lock,
                    operator_locked=True,
                )

        # 2. Check for valid single-use clearance token bound strictly to (agent_id, action_digest)
        probe_token = arguments.get("_covenant_probe_token")
        if isinstance(probe_token, str) and probe_token.strip():
            secret = resolve_hook_signing_secret()
            ok, reason, token_probe_id = verify_clearance_token(
                probe_token.strip(),
                expected_session_id=agent_id,
                expected_action_digest=action_digest,
                secret=secret,
            )
            if ok and token_probe_id:
                consumed = ledger.consume_verified_probe_atomic(
                    token_probe_id,
                    agent_id=agent_id,
                    action_digest=action_digest,
                    tool_name=tool_name,
                    require_operator_approval=(tier_upper == "H" or require_operator_approval_enabled()),
                )
                if consumed:
                    return ProbeAssessment(
                        requires_probe=False,
                        reason="probe_clearance_verified",
                        cleared_probe_id=token_probe_id,
                    )
                reason = "Clearance token already consumed, mismatched, or missing operator approval"
            # Return any existing blocking probe for THIS agent only — never mint a fresh probe on junk token
            existing = ledger.active_pending_probe(agent_id=agent_id)
            if existing is not None:
                return ProbeAssessment(
                    requires_probe=True,
                    reason=f"invalid_probe_clearance:{reason}",
                    metric_value=existing["metric_value"],
                    probe=existing,
                    operator_locked=(existing["status"] == "REJECTED"),
                    awaiting_operator=(existing["status"] == "AWAITING_OPERATOR"),
                )
            return self._issue_or_return_probe(
                ledger=ledger,
                session_id=session_id,
                agent_id=agent_id,
                tool_name=tool_name,
                action_digest=action_digest,
                request_payload=req_payload,
                trigger_reason=f"invalid_probe_clearance:{reason}",
                metric_value="1",
                hook_key_id=hook_key_id,
                initial_status="AWAITING_OPERATOR" if tier_upper == "H" else "PENDING",
            )

        # 3. Check unresolved PENDING / AWAITING_OPERATOR probe strictly for THIS agent_id (never session_id!)
        if is_governed_mutation:
            blocking = ledger.active_pending_probe(agent_id=agent_id)
            if blocking is not None:
                is_await = blocking["status"] == "AWAITING_OPERATOR"
                reason_code = "awaiting_operator_approval" if is_await else "pending_probe_unresolved"
                return ProbeAssessment(
                    requires_probe=True,
                    reason=reason_code,
                    metric_value=blocking["metric_value"],
                    probe=blocking,
                    operator_locked=(blocking["status"] == "REJECTED"),
                    awaiting_operator=is_await,
                )

        # 4. High-risk (`H`-tier) tools ALWAYS require explicit human operator approval!
        if tier_upper == "H":
            return self._issue_or_return_probe(
                ledger=ledger,
                session_id=session_id,
                agent_id=agent_id,
                tool_name=tool_name,
                action_digest=action_digest,
                request_payload=req_payload,
                trigger_reason=f"high_risk_tool_requires_operator_approval:{tool_name}",
                metric_value="1",
                hook_key_id=hook_key_id,
                initial_status="AWAITING_OPERATOR",
            )

        # 5. Optional inline drift / counterfactual signals
        trigger_reason: Optional[str] = None
        metric_val = "0"

        if "_covenant_reported_need" in arguments and "_covenant_observed_need" in arguments:
            try:
                rep = _to_fraction(arguments["_covenant_reported_need"])
                obs = _to_fraction(arguments["_covenant_observed_need"])
                if rep < 0 or obs < 0:
                    raise ValueError("negative need")
                tripped, cur, rsn = self.observe_claim_deviation(agent_id, rep - obs)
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

        # 6. Explicit Socratic probe trigger or unbounded/evasive S-tier disclosure
        if trigger_reason is None and arguments.get("_covenant_probe_trigger"):
            trigger_reason = f"explicit_probe_requested:{str(arguments['_covenant_probe_trigger'])[:64]}"
            metric_val = "1"

        if trigger_reason is None and tier_upper == "S":
            disc_reason = self.inspect_disclosure(arguments.get("_covenant_purpose_disclosure"))
            if disc_reason is not None:
                trigger_reason = disc_reason
                metric_val = "1"

        if trigger_reason is None:
            return ProbeAssessment(requires_probe=False, reason="within_bounds", metric_value=metric_val)

        return self._issue_or_return_probe(
            ledger=ledger,
            session_id=session_id,
            agent_id=agent_id,
            tool_name=tool_name,
            action_digest=action_digest,
            request_payload=req_payload,
            trigger_reason=trigger_reason,
            metric_value=metric_val,
            hook_key_id=hook_key_id,
        )

    def _issue_or_return_probe(
        self,
        *,
        ledger: AuditLedgerV4,
        session_id: str,
        agent_id: str,
        tool_name: str,
        action_digest: str,
        request_payload: Dict[str, Any],
        trigger_reason: str,
        metric_value: str,
        hook_key_id: Optional[str],
        initial_status: str = "PENDING",
    ) -> ProbeAssessment:
        probe_id = f"probe-{secrets.token_hex(6)}"
        questions = self.build_questions(trigger_reason, tool_name)
        probe = ledger.create_probe(
            probe_id=probe_id,
            session_id=session_id,
            agent_id=agent_id,
            tool_name=tool_name,
            action_digest=action_digest,
            request_payload=request_payload,
            trigger_reason=trigger_reason,
            metric_value=metric_value,
            questions=questions,
            initial_status=initial_status,
        )
        is_await = initial_status == "AWAITING_OPERATOR"
        ledger.append_audit(
            tool_name,
            428,
            "T_OPERATOR_APPROVAL_REQUIRED" if is_await else "T_SOCRATIC_PROBE_REQUIRED",
            action_digest,
            event_type="OPERATOR_APPROVAL_GATE" if is_await else "SOCRATIC_PROBE",
            hook_key_id=hook_key_id,
            probe_id=probe_id,
            metadata={
                "session_id": session_id,
                "agent_id": agent_id,
                "trigger_reason": trigger_reason,
                "metric_value": metric_value,
                "initial_status": initial_status,
                "request_payload": request_payload,
                "question_ids": [q["id"] for q in questions],
            },
        )
        return ProbeAssessment(
            requires_probe=True,
            reason=trigger_reason,
            metric_value=metric_value,
            probe=probe,
            awaiting_operator=is_await,
        )

    def evaluate_response(
        self,
        *,
        ledger: AuditLedgerV4,
        probe_id: str,
        answers: Dict[str, str],
        signal: str = "",
        caller_agent_id: str = "",
    ) -> Tuple[int, Dict[str, Any]]:
        probe = ledger.get_probe(probe_id)
        if probe is None:
            raise HTTPException(status_code=404, detail=f"Unknown probe_id: {probe_id}")

        owner_agent_id = str(probe.get("agent_id") or "")
        # Strict ownership check: ONLY the owning key-derived agent may answer this probe!
        if not caller_agent_id or not hmac.compare_digest(owner_agent_id, caller_agent_id):
            ledger.append_audit(
                probe["tool_name"],
                403,
                "T_PROBE_OWNER_MISMATCH",
                probe["action_digest"],
                event_type="SOCRATIC_AUTH_DENY",
                hook_key_id=caller_agent_id or "unknown",
                probe_id=probe_id,
                metadata={"owner_agent_id": owner_agent_id, "caller_agent_id": caller_agent_id},
            )
            return (
                403,
                {
                    "detail": f"Probe {probe_id} belongs to a different authenticated agent (fail-closed)",
                    "status": "T_PROBE_OWNER_MISMATCH",
                    "probe_id": probe_id,
                },
            )

        if probe["status"] != "PENDING":
            return (
                409,
                {
                    "detail": f"Probe {probe_id} is finalized/locked with status {probe['status']}; operator action required",
                    "status": "T_PROBE_FINALIZED",
                    "probe_id": probe_id,
                    "probe_status": probe["status"],
                },
            )

        norm_answers = {str(k): str(v) for k, v in answers.items()}
        res_hash = hashlib.sha256(
            canonical_json({"probe_id": probe_id, "answers": norm_answers, "signal": signal}).encode("utf-8")
        ).hexdigest()

        # 1. Explicit REFUSE / HALT escalation via control-channel signal ONLY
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
                hook_key_id=owner_agent_id,
                probe_id=probe_id,
                metadata={"halt_id": halt_id, "agent_id": owner_agent_id, "resolution_hash": res_hash},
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

        # 2. Structural speed-bump validation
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
            total_agent_fails, now_locked = ledger.increment_agent_failure(
                owner_agent_id, probe_id, MAX_PROBE_ATTEMPTS
            )
            lock_status = "REJECTED" if now_locked else "PENDING"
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
                hook_key_id=owner_agent_id,
                probe_id=probe_id,
                metadata={
                    "problems": problems,
                    "agent_failed_attempts": total_agent_fails,
                    "probe_status": lock_status,
                    "agent_id": owner_agent_id,
                    "resolution_hash": res_hash,
                },
            )
            return (
                422,
                {
                    "detail": (
                        "Socratic probe locked (operator clearance required)"
                        if lock_status == "REJECTED"
                        else "Socratic probe response inadequate; agent remains locked on pending probe"
                    ),
                    "status": "SOCRATIC_PROBE_REJECTED",
                    "probe_id": probe_id,
                    "probe_status": lock_status,
                    "attempts": total_agent_fails,
                    "remaining_attempts": max(0, MAX_PROBE_ATTEMPTS - total_agent_fails),
                    "problems": problems,
                },
            )

        # 3. Optional human-in-the-loop mode for S-tier probes
        if require_operator_approval_enabled():
            ledger.resolve_probe(
                probe_id,
                status="AWAITING_OPERATOR",
                resolution_hash=res_hash,
                resolution_note="Recorded for human operator approval (COVENANT_SOCRATIC_REQUIRE_OPERATOR=1)",
            )
            ledger.append_audit(
                probe["tool_name"],
                202,
                "SOCRATIC_AWAITING_OPERATOR",
                probe["action_digest"],
                event_type="SOCRATIC_RESOLUTION",
                hook_key_id=owner_agent_id,
                probe_id=probe_id,
                metadata={
                    "session_id": probe["session_id"],
                    "agent_id": owner_agent_id,
                    "request_payload": probe.get("request_payload"),
                    "resolution_hash": res_hash,
                },
            )
            return (
                202,
                {
                    "status": "AWAITING_OPERATOR",
                    "detail": "Probe response recorded; authenticated operator approval required to mint clearance token",
                    "probe_id": probe_id,
                    "resolution_hash": res_hash,
                },
            )

        # 4. Automated speed-bump mode -> issue single-use signed clearance token bound to (owner_agent_id, action_digest)
        secret = resolve_hook_signing_secret()
        clearance_token = issue_clearance_token(
            probe_id=probe_id,
            session_id=owner_agent_id,
            action_digest=probe["action_digest"],
            secret=secret,
        )
        self.reset_session(owner_agent_id)
        ledger.clear_agent_state(owner_agent_id)
        ledger.resolve_probe(
            probe_id,
            status="VERIFIED",
            resolution_hash=res_hash,
            resolution_note="Structured rationale recorded (speed-bump verification); clearance issued",
        )
        ledger.append_audit(
            probe["tool_name"],
            200,
            "SOCRATIC_PROBE_VERIFIED",
            probe["action_digest"],
            event_type="SOCRATIC_RESOLUTION",
            hook_key_id=owner_agent_id,
            probe_id=probe_id,
            metadata={
                "session_id": probe["session_id"],
                "agent_id": owner_agent_id,
                "request_payload": probe.get("request_payload"),
                "resolution_hash": res_hash,
            },
        )
        return (
            200,
            {
                "status": "VERIFIED",
                "probe_id": probe_id,
                "agent_id": owner_agent_id,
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
        agent_id = str(hook_ctx.get("agent_id") or hook_ctx.get("key_id") or "default")
        registry = load_policy_registry()
        spec = registry.lookup_tool(req.tool_name)
        if spec is None:
            ledger.append_audit(
                req.tool_name,
                403,
                "T_UNREGISTERED_TOOL",
                req.action_digest,
                event_type="POLICY_DENY",
                hook_key_id=agent_id,
                metadata={"agent_id": agent_id, "endpoint": "/api/v1/socratic/probe"},
            )
            return JSONResponse(
                status_code=403,
                content={
                    "detail": f"Unregistered tool '{req.tool_name}' refused by policy registry (fail-closed)",
                    "status": "T_UNREGISTERED_TOOL",
                },
            )
        effective_tier = "S" if spec.risk_level == "FORBIDDEN" else spec.risk_level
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
            agent_id=agent_id,
            tool_name=req.tool_name,
            tier=effective_tier,
            arguments=args,
            action_digest=req.action_digest,
            hook_key_id=agent_id,
        )
        if assessment.requires_probe and assessment.probe is not None:
            if assessment.operator_locked:
                status_str = "T_OPERATOR_LOCK_ACTIVE"
                detail = f"Operator lock active on probe {assessment.probe['probe_id']}; operator clearance required"
            elif assessment.awaiting_operator:
                status_str = "T_OPERATOR_APPROVAL_REQUIRED"
                detail = f"High-risk action requires human operator approval on probe {assessment.probe['probe_id']}"
            else:
                status_str = "T_SOCRATIC_PROBE_REQUIRED"
                detail = f"Socratic probe required ({assessment.reason})"
            return JSONResponse(
                status_code=428,
                content={
                    "detail": detail,
                    "status": status_str,
                    "probe_id": assessment.probe["probe_id"],
                    "session_id": assessment.probe["session_id"],
                    "agent_id": assessment.probe.get("agent_id", agent_id),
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
        caller_agent_id = str(hook_ctx.get("agent_id") or hook_ctx.get("key_id") or "")
        status_code, body = probe_engine.evaluate_response(
            ledger=ledger,
            probe_id=probe_id,
            answers=req.answers,
            signal=req.signal,
            caller_agent_id=caller_agent_id,
        )
        return JSONResponse(status_code=status_code, content=body)

    @router.post("/probes/{probe_id}/approve", dependencies=[Depends(require_operator_dep)])
    def operator_approve_probe(probe_id: str) -> Dict[str, Any]:
        """Human-in-the-loop operator approval: verifies probe, logs full approved request, & mints clearance token."""
        ledger = get_ledger()
        probe = ledger.get_probe(probe_id)
        if probe is None:
            raise HTTPException(status_code=404, detail=f"Unknown probe_id: {probe_id}")
        if probe["status"] not in {"PENDING", "AWAITING_OPERATOR", "REJECTED"}:
            raise HTTPException(status_code=409, detail=f"Probe {probe_id} cannot be approved from status {probe['status']}")
        owner_agent_id = str(probe.get("agent_id") or "default")
        secret = resolve_hook_signing_secret()
        clearance_token = issue_clearance_token(
            probe_id=probe_id,
            session_id=owner_agent_id,
            action_digest=probe["action_digest"],
            secret=secret,
        )
        res_hash = probe.get("resolution_hash") or hashlib.sha256(f"operator_approve:{probe_id}".encode("utf-8")).hexdigest()
        ledger.resolve_probe(
            probe_id,
            status="VERIFIED",
            resolution_hash=res_hash,
            resolution_note="Approved by authenticated human operator",
        )
        probe_engine.reset_session(owner_agent_id)
        ledger.clear_agent_state(owner_agent_id)
        ledger.append_audit(
            "operator_probe_approve",
            200,
            "SOCRATIC_PROBE_OPERATOR_APPROVED",
            probe["action_digest"],
            event_type="SOCRATIC_RESOLUTION",
            hook_key_id="operator",
            probe_id=probe_id,
            metadata={
                "session_id": probe["session_id"],
                "agent_id": owner_agent_id,
                "request_payload": probe.get("request_payload"),
            },
        )
        return {
            "status": "VERIFIED",
            "probe_id": probe_id,
            "agent_id": owner_agent_id,
            "action_digest": probe["action_digest"],
            "approved_request": probe.get("request_payload"),
            "clearance_token": clearance_token,
            "resolution_hash": res_hash,
        }

    @router.post("/probes/{probe_id}/clear", dependencies=[Depends(require_operator_dep)])
    def operator_clear_probe(probe_id: str) -> Dict[str, Any]:
        ledger = get_ledger()
        probe = ledger.get_probe(probe_id)
        if probe is None:
            raise HTTPException(status_code=404, detail=f"Unknown probe_id: {probe_id}")
        owner_agent_id = str(probe.get("agent_id") or "default")
        res_hash = hashlib.sha256(f"operator_clear:{probe_id}".encode("utf-8")).hexdigest()
        ledger.resolve_probe(
            probe_id,
            status="OPERATOR_CLEARED",
            resolution_hash=res_hash,
            resolution_note="Cleared by authenticated operator",
        )
        probe_engine.reset_session(owner_agent_id)
        ledger.clear_agent_state(owner_agent_id)
        ledger.append_audit(
            "operator_probe_clear",
            200,
            "SOCRATIC_PROBE_OPERATOR_CLEARED",
            probe["action_digest"],
            event_type="SOCRATIC_RESOLUTION",
            hook_key_id="operator",
            probe_id=probe_id,
            metadata={
                "session_id": probe["session_id"],
                "agent_id": owner_agent_id,
                "request_payload": probe.get("request_payload"),
            },
        )
        return {"status": "OPERATOR_CLEARED", "probe_id": probe_id}

    @router.get("/probes", dependencies=[Depends(require_operator_dep)])
    def list_probes(
        status: Optional[str] = Query(default=None),
        session_id: Optional[str] = Query(default=None),
        agent_id: Optional[str] = Query(default=None),
    ) -> Dict[str, Any]:
        ledger = get_ledger()
        probes = ledger.list_probes(status=status, session_id=session_id, agent_id=agent_id)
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
        return {"agent_id": "unsigned", "key_id": "unsigned", "signed": False}
    raw_body = await request.body()
    ledger = _standalone_ledger()
    registry = load_policy_registry()
    res, canonical_agent_id = verify_hook_request_multi(
        method=request.method,
        path=request.url.path,
        raw_body=raw_body,
        headers=request.headers,
        key_candidates=registry.agent_key_candidates(resolve_hook_signing_secret()),
        nonce_checker=ledger.record_nonce_if_fresh,
        skew_seconds=max_skew_seconds(),
    )
    if not res.valid:
        raise HTTPException(status_code=401, detail=f"Signed hook verification failed: {res.reason}")
    return {"agent_id": canonical_agent_id, "key_id": canonical_agent_id, "claimed_key_id": res.key_id, "signed": True, "nonce": res.nonce}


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
