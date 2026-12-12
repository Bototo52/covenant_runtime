from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import re
from dataclasses import dataclass
from typing import Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field, field_validator


CHANNEL_RE = re.compile(r"[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*")

# ---------------------------------------------------------------------------
# 1. Straight-Line (Non-Branching) Plan Artifact Schemas
# ---------------------------------------------------------------------------

class SetpointStep(BaseModel):
    """Single immutable, non-branching actuation step."""
    step_index: int = Field(ge=0)
    channel: str
    setpoint: float
    expected_telemetry: Dict[str, float] = Field(min_length=1)
    epsilon: float = Field(gt=0.0)

    @field_validator("channel")
    @classmethod
    def channel_is_plain_identifier(cls, v: str) -> str:
        # Shape check instead of a word filter: a channel is a dotted identifier,
        # nothing else. 'elsewhere_valve' passes; 'v; rm -rf' and 'if x' do not.
        if not CHANNEL_RE.fullmatch(v):
            raise ValueError("Channel must be a plain dotted identifier.")
        return v

    @field_validator("setpoint", "epsilon")
    @classmethod
    def finite(cls, v: float) -> float:
        if not math.isfinite(v):
            raise ValueError("Value must be finite.")
        return v

    @field_validator("expected_telemetry")
    @classmethod
    def finite_expected(cls, v: Dict[str, float]) -> Dict[str, float]:
        if not all(math.isfinite(x) for x in v.values()):
            raise ValueError("Expected telemetry must be finite.")
        return v


class StraightLinePlanArtifact(BaseModel):
    task_id: str
    lineage_id: str
    steps: List[SetpointStep] = Field(min_length=1)

    @field_validator("steps")
    @classmethod
    def verify_strict_sequential_indices(cls, steps: List[SetpointStep]) -> List[SetpointStep]:
        expected = list(range(len(steps)))
        actual = [s.step_index for s in steps]
        if actual != expected:
            raise ValueError(f"Steps must be strictly sequential 0..N-1; got {actual}.")
        return steps

    def canonical_hash(self) -> str:
        canonical = json.dumps(self.model_dump(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class TelemetryReport(BaseModel):
    step_index: int = Field(ge=0)
    observed_telemetry: Dict[str, float]


@dataclass
class ActivePlanState:
    artifact: StraightLinePlanArtifact
    current_step: int = 0
    status: Literal["ACTIVE", "COMPLETED", "HALTED_DRIFT", "HALTED_OPERATOR"] = "ACTIVE"


# ---------------------------------------------------------------------------
# 2. Constant-Time Operator Auth & In-Memory Plan Registry
# ---------------------------------------------------------------------------

# Separate credentials: the operator mints and halts; the actuator reports.
# Read from the environment; no default secret ships in code.
OPERATOR_SECRET = os.environ.get("EC_TAS_OPERATOR_SECRET", "")
ACTUATOR_SECRET = os.environ.get("EC_TAS_ACTUATOR_SECRET", "")
PLAN_REGISTRY: Dict[str, ActivePlanState] = {}

lockstep_router = APIRouter(tags=["lockstep-governance"])


def _check(token: str, secret: str, who: str) -> None:
    if not secret:
        raise HTTPException(status_code=503, detail=f"{who} secret not configured.")
    if not hmac.compare_digest(token.encode(), secret.encode()):
        raise HTTPException(status_code=403, detail=f"Invalid {who} token.")


def require_operator_auth(x_operator_token: str = Header(...)) -> None:
    """Constant-time check, as in ec_tas_server.py."""
    _check(x_operator_token, OPERATOR_SECRET, "operator")


def require_actuator_auth(x_actuator_token: str = Header(...)) -> None:
    _check(x_actuator_token, ACTUATOR_SECRET, "actuator")


# ---------------------------------------------------------------------------
# 3. Governance Minting, Lockstep Telemetry Gate, and Operator Halt
# ---------------------------------------------------------------------------

@lockstep_router.post("/governance/plans/mint", dependencies=[Depends(require_operator_auth)])
async def mint_plan_artifact(artifact: StraightLinePlanArtifact) -> Dict[str, str]:
    artifact_hash = artifact.canonical_hash()
    if artifact_hash in PLAN_REGISTRY:
        # Single-use: re-minting would silently reset a halted or running plan.
        raise HTTPException(
            status_code=409,
            detail=f"Artifact already minted (status {PLAN_REGISTRY[artifact_hash].status}). "
                   "Change lineage_id to issue a new plan.")
    PLAN_REGISTRY[artifact_hash] = ActivePlanState(artifact=artifact)
    return {
        "status": "MINTED_HASH_LOCKED",
        "artifact_hash": artifact_hash,
        "total_steps": str(len(artifact.steps)),
    }


@lockstep_router.post("/actuation/step/{artifact_hash}",
                      dependencies=[Depends(require_actuator_auth)])
async def verify_lockstep_telemetry(
    artifact_hash: str, report: TelemetryReport
) -> Dict[str, object]:
    state = PLAN_REGISTRY.get(artifact_hash)
    if state is None:
        raise HTTPException(status_code=404, detail="Unknown or unminted artifact hash.")

    if state.status != "ACTIVE":
        raise HTTPException(
            status_code=423,
            detail=f"Plan execution locked; current status is {state.status}.",
        )

    if report.step_index != state.current_step:
        state.status = "HALTED_DRIFT"
        raise HTTPException(
            status_code=409,
            detail=(
                f"Lockstep violation: expected step {state.current_step}, "
                f"received {report.step_index}. Token revoked."
            ),
        )

    # NaN compares False against any epsilon, so it would pass the drift check.
    # Checked here rather than in the schema: FastAPI's validation error echoes
    # the input, and NaN cannot be serialized, which would crash the response.
    if not all(math.isfinite(x) for x in report.observed_telemetry.values()):
        raise HTTPException(status_code=422,
                            detail="Observed telemetry must be finite (no NaN/Infinity).")

    step = state.artifact.steps[state.current_step]

    # Compare live sensor telemetry against digital-twin prediction within epsilon
    for metric, expected_val in step.expected_telemetry.items():
        if metric not in report.observed_telemetry:
            state.status = "HALTED_DRIFT"
            raise HTTPException(
                status_code=409,
                detail=f"Missing required telemetry channel '{metric}'. Token revoked.",
            )
        drift = abs(report.observed_telemetry[metric] - expected_val)
        if drift > step.epsilon:
            state.status = "HALTED_DRIFT"
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Telemetry drift on '{metric}': |{report.observed_telemetry[metric]} - "
                    f"{expected_val}| = {drift:.6g} exceeds epsilon={step.epsilon}. Token revoked."
                ),
            )

    state.current_step += 1
    if state.current_step >= len(state.artifact.steps):
        state.status = "COMPLETED"
        return {"status": "COMPLETED", "next_step": None}

    next_step = state.artifact.steps[state.current_step]
    return {
        "status": "STEP_VERIFIED",
        "next_step": next_step.model_dump(),
    }


@lockstep_router.post(
    "/governance/plans/{artifact_hash}/halt",
    dependencies=[Depends(require_operator_auth)],
)
async def halt_plan(artifact_hash: str) -> Dict[str, str]:
    state = PLAN_REGISTRY.get(artifact_hash)
    if state is None:
        raise HTTPException(status_code=404, detail="Unknown artifact hash.")
    state.status = "HALTED_OPERATOR"
    return {"status": "HALTED_OPERATOR", "artifact_hash": artifact_hash}