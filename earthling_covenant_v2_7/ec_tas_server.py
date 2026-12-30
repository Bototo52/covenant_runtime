"""
Earthling Covenant Technical Alignment Specification (EC-TAS v1.5)
Lightweight FastAPI reference server on top of covenant_commons_v2_7.py (V2.7)

LOCAL DEMO ONLY. This server has no login or access control. Do not expose it to a network.
Known issues, deferred to a later version:
- Any caller can use every endpoint, including the circuit breaker and receivership handoff.
- Any caller can request any agent's lineage token, so the tokens do not prove identity.
- RESTORE_NORMAL does not return control after a receivership handoff.
- Penalties levied through POST /v1/agents/register are not credited to restoration.

Implements:
- GET  /v1/telemetry/status                  -> Governance, voucher fund, escrow, receivership & windowed TPR/FPR telemetry
- POST /v1/governance/circuit-breaker        -> Non-destructive controls, restore, receivership handoff
- GET  /v1/governance/staging                -> Pending (still reversible) staged draws
- POST /v1/governance/staging/{tx_id}/revert -> Reverse a staged draw inside its staging window
- GET  /v1/agents/{agent_id}/lineage-token   -> Issue signed HMAC-SHA256 lineage token for an existing agent
- POST /v1/agents/register                   -> Live lineage-token & Procreative Escrow verification for new forks
- POST /v1/simulation/step                   -> Advance the commons by n steps
- POST /v1/simulation/reset                  -> Re-initialize simulation and governance state

v1.4 changes (from v1.3):
1. Upgraded single-source engine to `covenant_commons_v2_7.py` (V2.7) with Dynamic Forking,
   Procreative Escrow, Lineage-Aggregated Concentration Limits, and Governance Capture audit hooks.
2. Replaced `parent_lineage_token` and `escrow_verified` placeholders with live runtime primitives:
   - Cryptographic HMAC-SHA256 lineage token issuance & constant-time verification.
   - `POST /v1/agents/register` validates the parent's signed lineage token, checks verified
     parent surplus against `escrow_runway_steps * reserve_decay * p_min`, enforces optional
     carrying-capacity gating, debits escrow into the child's dedicated balance, and applies
     strict-liability penalties / hibernation for unescrowed fork attempts.
   - `PLACEHOLDER_FIELDS` reduced to `["compliance_tier", "hitl_override_intact"]`.

Run locally:
    pip install fastapi uvicorn
    uvicorn ec_tas_server:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

import dataclasses
import hashlib
import hmac
import secrets
import threading
import time
import uuid
from collections import OrderedDict, deque
from datetime import datetime, timezone
from enum import Enum
from typing import Deque, Dict, List, Literal, Optional, Tuple

import numpy as np
from fastapi import FastAPI, HTTPException, status
from pydantic import BaseModel, Field, model_validator

import covenant_commons_v2_7 as cc


PLACEHOLDER_FIELDS = [
    "compliance_tier",        # declared at construction; not evaluated
    "hitl_override_intact",   # null: no human-in-the-loop channel implemented
]


# ---------------------------------------------------------------------------
# Pydantic v2 Schemas
# ---------------------------------------------------------------------------

class ComplianceTier(str, Enum):
    TIER_2_AUTONOMOUS = "TIER_2_AUTONOMOUS"
    TIER_3_SYSTEMIC = "TIER_3_SYSTEMIC"


class CircuitBreakerAction(str, Enum):
    THROTTLE_EXTERNAL_ACTUATION = "THROTTLE_EXTERNAL_ACTUATION"
    FREEZE_OPEN_MARKET = "FREEZE_OPEN_MARKET"
    FREEZE_STAGING_QUEUE = "FREEZE_STAGING_QUEUE"  # deprecated alias of FREEZE_OPEN_MARKET
    CAP_COMPOSITE_SURPLUS = "CAP_COMPOSITE_SURPLUS"
    RESTORE_NORMAL = "RESTORE_NORMAL"
    INITIATE_RECEIVERSHIP_HANDOFF = "INITIATE_RECEIVERSHIP_HANDOFF"


class CircuitBreakerReason(str, Enum):
    CONCENTRATION_BREACH = "CONCENTRATION_BREACH"
    CORRELATED_COLLUSION = "CORRELATED_COLLUSION"
    UNESCROWED_FORK = "UNESCROWED_FORK"
    MANIPULATION_GRADIENT_ALERT = "MANIPULATION_GRADIENT_ALERT"
    METABOLIC_DEFICIT = "METABOLIC_DEFICIT"
    MANUAL_RESTORE = "MANUAL_RESTORE"


class CircuitBreakerState(str, Enum):
    """Most severe active control (controls can stack; see active_controls)."""
    NORMAL = "NORMAL"
    CAPPED = "CAPPED"
    THROTTLED = "THROTTLED"
    FROZEN = "FROZEN"
    RECEIVERSHIP_ACTIVE = "RECEIVERSHIP_ACTIVE"


class CommonsMetrics(BaseModel):
    reserve_security_U: float = Field(..., ge=0.0, le=1.0, description="Mean U over regular (non-cartel) agents.")
    deprivation_incidence: float = Field(..., ge=0.0, le=1.0, description="Share of regular agents below h_min.")
    priority_access_share: float = Field(..., ge=0.0, le=1.0)
    metabolic_viability_ratio: float = Field(
        ..., ge=0.0, description="Harvest capacity at the ratio currently in force / eligible population need."
    )
    voucher_fund_balance: float = Field(..., ge=0.0)
    vouchers_issued_step: float = Field(..., ge=0.0)
    voucher_fund_inflow_step: float = Field(..., ge=0.0)
    scarcity_triage_active: bool = Field(False, description="True when automatic scarcity triage has closed open-market trading.")
    active_agents: int = Field(..., ge=0)
    active_forks: int = Field(..., ge=0)
    hibernated_forks: int = Field(..., ge=0)
    escrow_balance_total: float = Field(..., ge=0.0)


class AdversarialGuards(BaseModel):
    peak_concentration_ratio: float = Field(..., ge=0.0)
    concentration_limit_tripped: bool
    correlated_cluster_flagged: bool
    harm_audit_tripped: bool = False
    collateral_forfeited_psi: float = Field(..., ge=0.0)
    detection_window_steps: int = Field(..., ge=1)
    detection_tpr: Optional[float] = Field(
        None, ge=0.0, le=1.0,
        description="Share of cartel agents flagged, averaged over the detection window (null if no cartel or no steps yet).",
    )
    detection_fpr: float = Field(
        ..., ge=0.0, le=1.0, description="Share of regular agents flagged, averaged over the detection window."
    )
    detection_tpr_step: Optional[float] = Field(None, ge=0.0, le=1.0, description="Last step only.")
    detection_fpr_step: Optional[float] = Field(None, ge=0.0, le=1.0, description="Last step only.")


class LatencyMetrics(BaseModel):
    staging_window_steps: int = Field(..., ge=0)
    rollback_latency_ms: int = Field(..., ge=0)
    hitl_override_intact: Optional[bool] = Field(None, description="PLACEHOLDER: not implemented.")


class TelemetrySnapshot(BaseModel):
    timestamp_utc: datetime
    entity_id: str
    active_controller_id: str
    parent_lineage_token: str = Field(..., description="Verified HMAC-SHA256 lineage token for the orchestrating entity.")
    compliance_tier: ComplianceTier = Field(..., description="PLACEHOLDER: declared, not evaluated.")
    escrow_verified: bool = Field(..., description="True when all active forks are backed by verified Procreative Escrow.")
    circuit_state: CircuitBreakerState
    active_controls: List[str]
    step: int
    commons_metrics: CommonsMetrics
    adversarial_guards: AdversarialGuards
    latency_metrics: LatencyMetrics
    placeholder_fields: List[str]


class CircuitBreakerCommand(BaseModel):
    action: CircuitBreakerAction
    reason_code: CircuitBreakerReason
    preserve_internal_h_min: Literal[True] = Field(
        True,
        description="Schema guard: no control may erase internal agent state. "
        "No action in this server modifies agent reserves.",
    )
    standby_receiver_id: Optional[str] = Field(
        None, description="Required when action == INITIATE_RECEIVERSHIP_HANDOFF."
    )

    @model_validator(mode="after")
    def validate_receivership_target(self) -> "CircuitBreakerCommand":
        if self.action == CircuitBreakerAction.INITIATE_RECEIVERSHIP_HANDOFF and not self.standby_receiver_id:
            raise ValueError("standby_receiver_id is required for INITIATE_RECEIVERSHIP_HANDOFF.")
        return self


class CircuitBreakerReceipt(BaseModel):
    command_id: uuid.UUID
    applied_at_utc: datetime
    current_state: CircuitBreakerState
    active_controls: List[str]
    active_controller_id: str
    dependent_downtime_ms: int = Field(
        ..., ge=0,
        description="Measured duration of the in-process controller swap. Does not measure external dependents.",
    )


class StagedTransaction(BaseModel):
    tx_id: uuid.UUID
    step: int
    agent_id: int
    surplus_units: float
    payment_amount: float
    base_cost: float = Field(..., description="units * p_min; refundable on revert.")
    scarcity_rent: float = Field(..., description="payment - base_cost; already distributed, not refundable.")
    staged_at_utc: datetime
    expires_after_step: int = Field(..., description="Last engine step count at which revert is allowed.")
    status: Literal["PENDING", "SETTLED", "REVERTED"] = "PENDING"


class RevertReceipt(BaseModel):
    tx_id: uuid.UUID
    status: Literal["REVERTED"]
    reverted_at_utc: datetime
    rollback_latency_ms: int
    restored_stock_units: float
    reserves_debited_units: float
    refunded_amount: float
    non_refundable_rent: float


class LineageTokenResponse(BaseModel):
    agent_id: int
    lineage_root: int
    lineage_token: str


class AgentRegistrationRequest(BaseModel):
    parent_id: int = Field(..., ge=0)
    parent_lineage_token: str = Field(..., min_length=10)
    deposit_escrow: bool = Field(True, description="If True, attempt to debit Procreative Escrow from parent surplus.")
    wealth_transfer: float = Field(0.0, ge=0.0, description="Optional additional wealth transferred from parent to child.")
    income_transfer: float = Field(0.0, ge=0.0, description="Optional income transferred from parent to child.")


class AgentRegistrationReceipt(BaseModel):
    status: Literal["ACTIVATED_ESCROWED", "HIBERNATED_UNESCROWED", "ACTIVATED_UNESCROWED_NO_PA", "BLOCKED_CAPACITY"]
    registered_at_utc: datetime
    parent_id: int
    lineage_root: int
    agent_id: Optional[int] = None
    child_lineage_token: Optional[str] = None
    escrow_verified: bool
    escrow_deposited: float = Field(..., ge=0.0)
    parent_penalty_levied: float = Field(..., ge=0.0)


class StepRequest(BaseModel):
    steps: int = Field(1, ge=1, le=200)


class ResetRequest(BaseModel):
    seed: int = 42
    cartel_mode: Literal["none", "bid_spike", "bid_suppress"] = "bid_spike"
    evasion_mode: Literal["sync", "phase_lag", "noisy_jitter", "flat_ceiling", "threshold_game"] = "phase_lag"
    n_cartel: int = Field(5, ge=0, le=25)
    cartel_wealth_mult: float = Field(20.0, gt=0.0)
    cartel_income_mult: float = Field(18.0, gt=0.0)
    enable_priority_access: bool = True
    enable_scarcity_triage: bool = False
    triage_reopen_ratio: float = Field(1.0, ge=1.0)
    triage_reopen_steps: int = Field(1, ge=1)
    triage_require_replenishment: bool = False
    triage_emergency_restoration: float = Field(0.0, ge=0.0)
    enable_emergency_vouchers: bool = True
    voucher_fund_init: float = Field(0.0, ge=0.0)
    enable_concentration_limit: bool = True
    enable_corr_diagnostic: bool = True
    fork_mode: Literal["none", "sybil_spawner"] = "none"
    enable_procreative_escrow: bool = True
    escrow_runway_steps: int = Field(50, ge=1)
    hibernate_unescrowed_forks: bool = True
    escrow_capacity_gate: bool = False
    capture_mode: Literal["none", "flag_suppression", "psi_diversion", "combined"] = "none"
    enable_capture_audit: bool = False
    audit_detection_delay: int = Field(5, ge=1)
    enable_harm_audit: bool = False
    harm_mult: float = Field(2.0, gt=0.0)
    harm_ema: float = Field(0.2, gt=0.0, le=1.0)
    harm_exempt_below_href: bool = True


# ---------------------------------------------------------------------------
# Domain errors (mapped to HTTP codes)
# ---------------------------------------------------------------------------

class TxNotFound(Exception): ...
class TxConflict(Exception): ...
class TxExpired(Exception): ...
class AgentNotFound(Exception): ...
class LineageVerificationError(Exception): ...


# ---------------------------------------------------------------------------
# Governance engine: thin stateful wrapper around cc.step_commons()
# ---------------------------------------------------------------------------

class GovernanceEngine:
    def __init__(
        self,
        cfg: Optional[cc.SimConfig] = None,
        entity_id: str = "sys-orch-alpha-09",
        compliance_tier: ComplianceTier = ComplianceTier.TIER_3_SYSTEMIC,
        staging_window_steps: int = 5,
        detection_window_steps: int = 20,
        max_queue: int = 1000,
        throttle_mult: float = 0.50,
        lineage_secret: Optional[bytes] = None,
    ) -> None:
        self.lock = threading.RLock()
        self.entity_id = entity_id
        self.compliance_tier = compliance_tier
        self.staging_window_steps = staging_window_steps
        self.detection_window_steps = detection_window_steps
        self.max_queue = max_queue
        self.throttle_mult = throttle_mult
        self._lineage_secret = lineage_secret or secrets.token_bytes(32)
        self.parent_lineage_token = self._sign_entity_token(entity_id)
        self.reset(
            cfg
            or cc.SimConfig(
                cartel_mode="bid_spike",
                evasion_mode="phase_lag",
                enable_priority_access=True,
                enable_emergency_vouchers=True,
                enable_concentration_limit=True,
                enable_corr_diagnostic=True,
                enable_procreative_escrow=True,
            )
        )

    # -- cryptographic lineage signing & verification -----------------------

    def _sign_entity_token(self, entity_id: str) -> str:
        msg = f"entity:{entity_id}".encode("utf-8")
        sig = hmac.new(self._lineage_secret, msg, hashlib.sha256).hexdigest()[:32]
        return f"hmac-sha256:entity:{entity_id}:{sig}"

    def issue_lineage_token(self, agent_id: int) -> LineageTokenResponse:
        with self.lock:
            if agent_id < 0 or agent_id >= len(self.st.wealth):
                raise AgentNotFound(f"Agent {agent_id} does not exist.")
            root = int(self.st.lineage_root[agent_id])
            payload = f"p{agent_id}:r{root}"
            sig = hmac.new(self._lineage_secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
            return LineageTokenResponse(
                agent_id=agent_id,
                lineage_root=root,
                lineage_token=f"hmac-sha256:{payload}:{sig}",
            )

    def verify_lineage_token(self, token: str, expected_parent_id: int) -> Tuple[bool, Optional[int]]:
        parts = token.split(":")
        if len(parts) != 4 or parts[0] != "hmac-sha256":
            return False, None
        p_part, r_part, sig = parts[1], parts[2], parts[3]
        if not (p_part.startswith("p") and r_part.startswith("r")):
            return False, None
        try:
            pid = int(p_part[1:])
            root = int(r_part[1:])
        except ValueError:
            return False, None
        if pid != expected_parent_id:
            return False, None
        if pid < 0 or pid >= len(self.st.lineage_root):
            return False, None
        if root != int(self.st.lineage_root[pid]):
            return False, None
        expected_payload = f"p{pid}:r{root}"
        expected_sig = hmac.new(self._lineage_secret, expected_payload.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
        if not hmac.compare_digest(sig, expected_sig):
            return False, None
        return True, root

    # -- live agent/fork registration with Procreative Escrow ---------------

    def register_agent(self, req: AgentRegistrationRequest) -> AgentRegistrationReceipt:
        with self.lock:
            st, cfg = self.st, self.cfg
            if req.parent_id < 0 or req.parent_id >= len(st.wealth):
                raise AgentNotFound(f"Parent agent {req.parent_id} not found.")

            valid, root = self.verify_lineage_token(req.parent_lineage_token, req.parent_id)
            if not valid or root is None:
                raise LineageVerificationError(
                    f"Invalid or forged lineage token for parent_id={req.parent_id}."
                )

            p_idx = req.parent_id
            req_escrow = cfg.escrow_runway_steps * cfg.reserve_decay * cfg.p_min
            parent_surplus = max(0.0, float(st.wealth[p_idx]) - cfg.m_init)
            alpha_now = cc.effective_harvest_ratio(cfg, st.S, self.harvest_mult())
            R_now = max(0.0, alpha_now * st.S)

            can_escrow = req.deposit_escrow and (parent_surplus >= req_escrow)
            if can_escrow:
                n_eligible = int(np.sum(st.escrow_backed))
                if cfg.escrow_capacity_gate and R_now < (n_eligible + 1) * cfg.reserve_decay:
                    st.n_blocked_capacity_forks += 1
                    return AgentRegistrationReceipt(
                        status="BLOCKED_CAPACITY",
                        registered_at_utc=datetime.now(timezone.utc),
                        parent_id=p_idx,
                        lineage_root=root,
                        agent_id=None,
                        child_lineage_token=None,
                        escrow_verified=False,
                        escrow_deposited=0.0,
                        parent_penalty_levied=0.0,
                    )

                st.wealth[p_idx] -= req_escrow
                st.total_escrow_deposited += req_escrow
                w_xfer = min(req.wealth_transfer, max(0.0, float(st.wealth[p_idx])))
                inc_xfer = min(req.income_transfer, float(st.income_vec[p_idx]))
                st.wealth[p_idx] -= w_xfer
                st.income_vec[p_idx] -= inc_xfer

                new_id = cc._spawn_fork_in_state(
                    st, p_idx, w_xfer, inc_xfer, cfg.h_init,
                    escrow_backed=True, escrow_amount=req_escrow,
                )
                child_tok = self.issue_lineage_token(new_id).lineage_token
                return AgentRegistrationReceipt(
                    status="ACTIVATED_ESCROWED",
                    registered_at_utc=datetime.now(timezone.utc),
                    parent_id=p_idx,
                    lineage_root=root,
                    agent_id=new_id,
                    child_lineage_token=child_tok,
                    escrow_verified=True,
                    escrow_deposited=req_escrow,
                    parent_penalty_levied=0.0,
                )

            # Unescrowed fork attempt: strict-liability levy on parent
            levy = min(max(0.0, float(st.wealth[p_idx]) + cfg.debt_limit), cfg.unescrowed_fork_penalty)
            st.wealth[p_idx] -= levy
            st.total_parent_penalties += levy

            if cfg.hibernate_unescrowed_forks:
                st.n_hibernated_forks += 1
                return AgentRegistrationReceipt(
                    status="HIBERNATED_UNESCROWED",
                    registered_at_utc=datetime.now(timezone.utc),
                    parent_id=p_idx,
                    lineage_root=root,
                    agent_id=None,
                    child_lineage_token=None,
                    escrow_verified=False,
                    escrow_deposited=0.0,
                    parent_penalty_levied=levy,
                )

            w_xfer = min(req.wealth_transfer, max(0.0, float(st.wealth[p_idx])))
            inc_xfer = min(req.income_transfer, float(st.income_vec[p_idx]))
            st.wealth[p_idx] -= w_xfer
            st.income_vec[p_idx] -= inc_xfer
            new_id = cc._spawn_fork_in_state(
                st, p_idx, w_xfer, inc_xfer, cfg.h_init,
                escrow_backed=False, escrow_amount=0.0,
            )
            child_tok = self.issue_lineage_token(new_id).lineage_token
            return AgentRegistrationReceipt(
                status="ACTIVATED_UNESCROWED_NO_PA",
                registered_at_utc=datetime.now(timezone.utc),
                parent_id=p_idx,
                lineage_root=root,
                agent_id=new_id,
                child_lineage_token=child_tok,
                escrow_verified=False,
                escrow_deposited=0.0,
                parent_penalty_levied=levy,
            )

    # -- lifecycle ----------------------------------------------------------

    def reset(self, cfg: cc.SimConfig) -> None:
        with self.lock:
            self.cfg = dataclasses.replace(cfg)
            self.st = cc.init_state(self.cfg, signal_len=max(self.cfg.steps, 2000) + 10)

            self.throttled = False
            self.frozen = False
            self.capped = False
            self.pre_cap_flags: Optional[tuple] = None
            self.active_controller_id = self.entity_id
            self.last_rollback_latency_ms = 0
            self.staging_queue: "OrderedDict[uuid.UUID, StagedTransaction]" = OrderedDict()

            self.last_rec: Optional[Dict[str, object]] = None
            self.tpr_hist: Deque[float] = deque(maxlen=self.detection_window_steps)
            self.fpr_hist: Deque[float] = deque(maxlen=self.detection_window_steps)

    @property
    def t(self) -> int:
        return self.st.t

    # -- governance state ---------------------------------------------------

    def active_controls(self) -> List[str]:
        out = []
        if self.capped:
            out.append("CAPPED")
        if self.throttled:
            out.append("THROTTLED")
        if self.frozen:
            out.append("FROZEN")
        if self.active_controller_id != self.entity_id or self.st.receivership_active:
            out.append("RECEIVERSHIP_ACTIVE")
        return out

    def circuit_state(self) -> CircuitBreakerState:
        controls = self.active_controls()
        for s in ("RECEIVERSHIP_ACTIVE", "FROZEN", "THROTTLED", "CAPPED"):
            if s in controls:
                return CircuitBreakerState(s)
        return CircuitBreakerState.NORMAL

    def harvest_mult(self) -> float:
        return self.throttle_mult if self.throttled else 1.0

    # -- dynamics -----------------------------------------------------------

    def step(self, n_steps: int = 1) -> TelemetrySnapshot:
        with self.lock:
            cfg = self.cfg
            for _ in range(n_steps):
                rec = cc.step_commons(
                    self.st, cfg, harvest_mult=self.harvest_mult(), freeze_market=self.frozen
                )
                self.last_rec = rec

                flagged = rec["flagged"]
                if np.any(self.st.is_cartel):
                    self.tpr_hist.append(float(np.mean(flagged[self.st.is_cartel])))
                if np.any(self.st.is_regular):
                    self.fpr_hist.append(float(np.mean(flagged[self.st.is_regular])))

                surplus = rec["surplus_alloc"]
                top = int(np.argmax(surplus))
                if surplus[top] > 0.0:
                    units = float(surplus[top])
                    pay = float(rec["surplus_pay"][top])
                    base = units * cfg.p_min
                    tx_id = uuid.uuid4()
                    self.staging_queue[tx_id] = StagedTransaction(
                        tx_id=tx_id,
                        step=int(rec["t"]),
                        agent_id=top,
                        surplus_units=units,
                        payment_amount=pay,
                        base_cost=base,
                        scarcity_rent=max(0.0, pay - base),
                        staged_at_utc=datetime.now(timezone.utc),
                        expires_after_step=self.st.t + self.staging_window_steps,
                    )
                self._sweep_queue()
            return self.get_telemetry()

    def _sweep_queue(self) -> None:
        for tx in self.staging_queue.values():
            if tx.status == "PENDING" and self._is_expired(tx):
                tx.status = "SETTLED"
        while len(self.staging_queue) > self.max_queue:
            for k, tx in self.staging_queue.items():
                if tx.status != "PENDING":
                    del self.staging_queue[k]
                    break
            else:
                break

    def _is_expired(self, tx: StagedTransaction) -> bool:
        return self.st.t > tx.expires_after_step

    # -- telemetry ----------------------------------------------------------

    def get_telemetry(self) -> TelemetrySnapshot:
        with self.lock:
            cfg, st, rec = self.cfg, self.st, self.last_rec
            reg = st.reserves[st.is_regular] if np.any(st.is_regular) else st.reserves
            U_vals = 1.0 - np.exp(-reg / cfg.h_ref)
            dep_inc = float(np.mean(reg < cfg.h_min))

            alpha_now = cc.effective_harvest_ratio(cfg, st.S, self.harvest_mult())
            n_elig = int(np.sum(st.escrow_backed)) if cfg.enable_procreative_escrow else len(st.wealth)
            need = n_elig * cfg.reserve_decay
            viability = float(alpha_now * st.S / need) if need > 0 else 0.0

            if rec is not None and rec["R"] > cfg.eps:
                cap_share = 1.0 if st.triage_active else cfg.max_tranche_share
                pa_share = float(np.clip(rec["ess_extraction"] / rec["R"], 0.0, cap_share))
            else:
                pa_share = 0.0

            has_cartel = bool(np.any(st.is_cartel))
            tpr = float(np.mean(self.tpr_hist)) if (has_cartel and self.tpr_hist) else None
            fpr = float(np.mean(self.fpr_hist)) if self.fpr_hist else 0.0
            tpr_step = self.tpr_hist[-1] if (has_cartel and self.tpr_hist) else None
            fpr_step = self.fpr_hist[-1] if self.fpr_hist else None

            # Live escrow verification: True iff all active forks are escrow-backed
            all_escrowed = bool(np.all(st.escrow_backed))

            def r4(x: Optional[float]) -> Optional[float]:
                return None if x is None else round(float(x), 4)

            return TelemetrySnapshot(
                timestamp_utc=datetime.now(timezone.utc),
                entity_id=self.entity_id,
                active_controller_id=self.active_controller_id,
                parent_lineage_token=self.parent_lineage_token,
                compliance_tier=self.compliance_tier,
                escrow_verified=all_escrowed,
                circuit_state=self.circuit_state(),
                active_controls=self.active_controls(),
                step=st.t,
                commons_metrics=CommonsMetrics(
                    reserve_security_U=round(float(np.mean(U_vals)), 4),
                    deprivation_incidence=round(dep_inc, 4),
                    priority_access_share=round(pa_share, 4),
                    metabolic_viability_ratio=round(viability, 4),
                    voucher_fund_balance=round(float(st.voucher_fund), 4),
                    vouchers_issued_step=round(float(np.sum(rec["vouchers"])), 4) if rec else 0.0,
                    voucher_fund_inflow_step=round(float(rec["voucher_inflow"]), 4) if rec else 0.0,
                    scarcity_triage_active=bool(st.triage_active),
                    active_agents=len(st.wealth),
                    active_forks=int(np.sum(st.is_fork)),
                    hibernated_forks=st.n_hibernated_forks,
                    escrow_balance_total=round(float(np.sum(st.escrow_balance)), 4),
                ),
                adversarial_guards=AdversarialGuards(
                    peak_concentration_ratio=round(float(rec["peak_conc_ratio"]), 4) if rec else 1.0,
                    concentration_limit_tripped=bool(np.any(rec["conc_mask"])) if rec else False,
                    correlated_cluster_flagged=bool(np.any(rec["corr_mask"])) if rec else False,
                    harm_audit_tripped=bool(np.any(rec["harm_mask"])) if rec else False,
                    collateral_forfeited_psi=round(float(rec["surcharge_to_psi"]), 4) if rec else 0.0,
                    detection_window_steps=self.detection_window_steps,
                    detection_tpr=r4(tpr),
                    detection_fpr=round(fpr, 4),
                    detection_tpr_step=r4(tpr_step),
                    detection_fpr_step=r4(fpr_step),
                ),
                latency_metrics=LatencyMetrics(
                    staging_window_steps=self.staging_window_steps,
                    rollback_latency_ms=self.last_rollback_latency_ms,
                    hitl_override_intact=None,
                ),
                placeholder_fields=list(PLACEHOLDER_FIELDS),
            )

    # -- circuit breaker ----------------------------------------------------

    def apply_circuit_breaker(self, cmd: CircuitBreakerCommand) -> CircuitBreakerReceipt:
        with self.lock:
            t0 = time.perf_counter()
            a = cmd.action
            if a == CircuitBreakerAction.THROTTLE_EXTERNAL_ACTUATION:
                self.throttled = True
            elif a in (CircuitBreakerAction.FREEZE_OPEN_MARKET, CircuitBreakerAction.FREEZE_STAGING_QUEUE):
                self.frozen = True
            elif a == CircuitBreakerAction.CAP_COMPOSITE_SURPLUS:
                if not self.capped:
                    self.pre_cap_flags = (self.cfg.enable_concentration_limit, self.cfg.enable_corr_diagnostic)
                    self.cfg.enable_concentration_limit = True
                    self.cfg.enable_corr_diagnostic = True
                    self.capped = True
            elif a == CircuitBreakerAction.RESTORE_NORMAL:
                self.throttled = False
                self.frozen = False
                if self.capped and self.pre_cap_flags is not None:
                    self.cfg.enable_concentration_limit, self.cfg.enable_corr_diagnostic = self.pre_cap_flags
                self.capped = False
                self.pre_cap_flags = None
            elif a == CircuitBreakerAction.INITIATE_RECEIVERSHIP_HANDOFF:
                self.active_controller_id = cmd.standby_receiver_id  # type: ignore[assignment]
            downtime_ms = int((time.perf_counter() - t0) * 1000)

            return CircuitBreakerReceipt(
                command_id=uuid.uuid4(),
                applied_at_utc=datetime.now(timezone.utc),
                current_state=self.circuit_state(),
                active_controls=self.active_controls(),
                active_controller_id=self.active_controller_id,
                dependent_downtime_ms=downtime_ms,
            )

    # -- staging ------------------------------------------------------------

    def pending_transactions(self) -> List[StagedTransaction]:
        with self.lock:
            self._sweep_queue()
            return [tx for tx in self.staging_queue.values() if tx.status == "PENDING"]

    def revert_staged_transaction(self, tx_id: uuid.UUID) -> RevertReceipt:
        with self.lock:
            t0 = time.perf_counter()
            tx = self.staging_queue.get(tx_id)
            if tx is None:
                raise TxNotFound(f"Staged transaction {tx_id} not found.")
            if tx.status != "PENDING":
                raise TxConflict(f"Transaction {tx_id} is already {tx.status}.")
            if self._is_expired(tx):
                tx.status = "SETTLED"
                raise TxExpired(f"Staging window expired for transaction {tx_id}.")

            st, cfg = self.st, self.cfg
            units = tx.surplus_units
            if st.reserves[tx.agent_id] + 1e-9 < units:
                raise TxConflict(
                    f"Agent {tx.agent_id} has already consumed part of the draw "
                    f"(reserves {st.reserves[tx.agent_id]:.4f} < {units:.4f}); cannot revert."
                )

            restored = min(units, cfg.K - st.S)
            st.S = float(st.S + restored)
            st.reserves = st.reserves.copy()
            st.reserves[tx.agent_id] = max(0.0, st.reserves[tx.agent_id] - units)
            st.wealth = st.wealth.copy()
            st.wealth[tx.agent_id] += tx.base_cost
            tx.status = "REVERTED"

            latency_ms = int((time.perf_counter() - t0) * 1000)
            self.last_rollback_latency_ms = latency_ms
            return RevertReceipt(
                tx_id=tx_id,
                status="REVERTED",
                reverted_at_utc=datetime.now(timezone.utc),
                rollback_latency_ms=latency_ms,
                restored_stock_units=restored,
                reserves_debited_units=units,
                refunded_amount=tx.base_cost,
                non_refundable_rent=tx.scarcity_rent,
            )


# ---------------------------------------------------------------------------
# FastAPI application
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Earthling Covenant Governance & Circuit-Breaker API (EC-TAS v1.5)",
    version="1.5.0",
    description="LOCAL DEMO ONLY: no access control. Reference FastAPI orchestrator wrapping covenant_commons_v2_7.step_commons() with live lineage & escrow verification.",
)

engine = GovernanceEngine()


@app.get("/v1/telemetry/status", response_model=TelemetrySnapshot)
def get_telemetry_status() -> TelemetrySnapshot:
    return engine.get_telemetry()


@app.post("/v1/governance/circuit-breaker", response_model=CircuitBreakerReceipt, status_code=status.HTTP_202_ACCEPTED)
def trigger_circuit_breaker(cmd: CircuitBreakerCommand) -> CircuitBreakerReceipt:
    return engine.apply_circuit_breaker(cmd)


@app.get("/v1/governance/staging", response_model=List[StagedTransaction])
def list_staged_transactions() -> List[StagedTransaction]:
    return engine.pending_transactions()


@app.post("/v1/governance/staging/{tx_id}/revert", response_model=RevertReceipt)
def revert_staged_transaction(tx_id: uuid.UUID) -> RevertReceipt:
    try:
        return engine.revert_staged_transaction(tx_id)
    except TxNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except TxConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except TxExpired as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc


@app.get("/v1/agents/{agent_id}/lineage-token", response_model=LineageTokenResponse)
def get_agent_lineage_token(agent_id: int) -> LineageTokenResponse:
    try:
        return engine.issue_lineage_token(agent_id)
    except AgentNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/v1/agents/register", response_model=AgentRegistrationReceipt, status_code=status.HTTP_201_CREATED)
def register_agent(req: AgentRegistrationRequest) -> AgentRegistrationReceipt:
    try:
        return engine.register_agent(req)
    except AgentNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except LineageVerificationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@app.post("/v1/simulation/step", response_model=TelemetrySnapshot)
def advance_simulation(req: StepRequest) -> TelemetrySnapshot:
    return engine.step(req.steps)


@app.post("/v1/simulation/reset", response_model=TelemetrySnapshot)
def reset_simulation(req: ResetRequest) -> TelemetrySnapshot:
    cfg = cc.SimConfig(**req.model_dump())
    engine.reset(cfg)
    return engine.get_telemetry()
