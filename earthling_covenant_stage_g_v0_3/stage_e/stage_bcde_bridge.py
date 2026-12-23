"""Stage B <-> Stage C <-> Stage D <-> Stage E closed-loop runner and ecological ledger."""
from __future__ import annotations

from dataclasses import dataclass, replace
from fractions import Fraction
import hashlib
import hmac
import json
from types import MappingProxyType
from typing import Any, Dict, List, Mapping, Optional, Sequence

from stage_b.allocation import allocate_round
from stage_b.models import AssignmentGap, EntityRoundInput, RoundAllocationResult
from stage_d.stage_bcd_bridge import StageBCDBridge, StageBCDRoundReport
from stage_e.capacity_controller import (
    CapacityBudget,
    ControllerFaultConfig,
    ControllerPolicy,
    EmergencyResolution,
    EmergencyStatus,
    compute_capacity_budget,
    resolve_ecological_emergency,
)
from stage_e.ecology import (
    EcologicalStepResult,
    EcologyFaultConfig,
    EcosystemState,
    apply_ecological_step,
)

MODEL_VERSION = "stage_e_v0.3"


def _encode_value(v: Any) -> Any:
    """Canonical JSON encoding: Fraction -> [numerator, denominator], mappings sorted."""
    if isinstance(v, Fraction):
        return [v.numerator, v.denominator]
    if isinstance(v, Mapping):
        return [[str(k), _encode_value(val)] for k, val in sorted(v.items(), key=lambda kv: str(kv[0]))]
    if isinstance(v, (list, tuple)):
        return [_encode_value(x) for x in v]
    if isinstance(v, (bool, int, str)) or v is None:
        return v
    return str(v)


def canonical_digest(obj: Any) -> str:
    payload = json.dumps(_encode_value(obj), separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class BridgeFaultConfig:
    deduct_full_budget_instead_of_spent: bool = False      # SE03
    pay_discretionary_before_operating: bool = False       # SE05
    assume_withheld_is_saved: bool = False                 # SE08
    skip_round_chronology_and_checkpoint: bool = False     # SE09
    commit_state_non_atomically: bool = False              # SE10


@dataclass(frozen=True)
class EcologicalChainRecord:
    seq: int
    prev_hash: str
    round_num: int
    payload: Mapping[str, Any]
    entry_hash: str


@dataclass(frozen=True)
class EcologicalCheckpoint:
    seq: int
    head_hash: str


@dataclass(frozen=True)
class ExtractionDelta:
    baseline_extraction: Fraction
    intervention_extraction: Fraction
    delta_extraction: Fraction
    classification: str  # ecological_savings | redistribution_without_savings | increased_extraction


@dataclass(frozen=True)
class StageECycleReport:
    round_num: int
    budget: CapacityBudget
    bcd_report: Optional[StageBCDRoundReport]
    allocation: RoundAllocationResult
    ecological_step: EcologicalStepResult
    emergency: Optional[EmergencyResolution]
    chain_record: EcologicalChainRecord


@dataclass(frozen=True)
class _PendingEmergencyRound:
    round_num: int
    base_input_digest: str
    report: StageECycleReport


def compute_extraction_delta(
    baseline: StageECycleReport,
    intervention: StageECycleReport,
    faults: BridgeFaultConfig = BridgeFaultConfig(),
) -> ExtractionDelta:
    """SE08: Matched physical extraction delta = E_baseline - E_intervention."""
    e_base = baseline.ecological_step.extraction
    if faults.assume_withheld_is_saved:
        e_int = intervention.ecological_step.extraction - (
            Fraction(10) if intervention.bcd_report and intervention.bcd_report.suspended_entities else Fraction(0)
        )
    else:
        e_int = intervention.ecological_step.extraction
    delta = e_base - e_int
    if delta > 0:
        label = "ecological_savings"
    elif delta == 0:
        label = "redistribution_without_savings"
    else:
        label = "increased_extraction"
    return ExtractionDelta(e_base, e_int, delta, label)


class StageEBridge:
    """Closed-loop ecological runner with exact-Fraction accounting, stateful emergencies, and atomic commit."""

    def __init__(
        self,
        bcd_bridge: StageBCDBridge,
        initial_state: EcosystemState,
        policy: ControllerPolicy,
        ecology_faults: EcologyFaultConfig = EcologyFaultConfig(),
        controller_faults: ControllerFaultConfig = ControllerFaultConfig(),
        bridge_faults: BridgeFaultConfig = BridgeFaultConfig(),
    ) -> None:
        self.bcd_bridge = bcd_bridge
        self.eco_state = initial_state
        self.policy = policy
        self.ecology_faults = ecology_faults
        self.controller_faults = controller_faults
        self.bridge_faults = bridge_faults

        self.last_round: Optional[int] = None
        self.chain: List[EcologicalChainRecord] = []
        self.reports: Dict[int, StageECycleReport] = {}
        self.emergencies: Dict[str, EmergencyResolution] = {}
        self._round_input_digests: Dict[int, str] = {}
        self._pending_rounds: Dict[int, _PendingEmergencyRound] = {}

    def _compute_entry_hash(self, seq: int, prev_hash: str, round_num: int, payload: Mapping[str, Any]) -> str:
        body = json.dumps(
            [seq, prev_hash, round_num, _encode_value(payload)],
            separators=(",", ":"),
        )
        return hashlib.sha256(body.encode("utf-8")).hexdigest()

    def _build_chain_record(self, round_num: int, payload: Mapping[str, Any]) -> EcologicalChainRecord:
        prev = self.chain[-1].entry_hash if self.chain else "0" * 64
        seq = len(self.chain) + 1
        frozen = MappingProxyType(dict(payload))
        entry_hash = self._compute_entry_hash(seq, prev, round_num, frozen)
        return EcologicalChainRecord(seq, prev, round_num, frozen, entry_hash)

    def _append_chain(self, round_num: int, payload: Mapping[str, Any]) -> EcologicalChainRecord:
        rec = self._build_chain_record(round_num, payload)
        self.chain.append(rec)
        return rec

    def checkpoint(self) -> EcologicalCheckpoint:
        if not self.chain:
            return EcologicalCheckpoint(0, "0" * 64)
        tip = self.chain[-1]
        return EcologicalCheckpoint(tip.seq, tip.entry_hash)

    def verify_chain(self) -> bool:
        """Verify hash-chain links, exact canonical digests, continuity, and physical identities."""
        prev_hash = "0" * 64
        prev_closing_s: Optional[Fraction] = None
        prev_closing_b: Optional[Fraction] = None
        prev_round: Optional[int] = None

        for idx, rec in enumerate(self.chain, start=1):
            if rec.seq != idx or rec.prev_hash != prev_hash:
                return False
            expected = self._compute_entry_hash(rec.seq, rec.prev_hash, rec.round_num, rec.payload)
            if not hmac.compare_digest(rec.entry_hash, expected):
                return False

            p = rec.payload
            if prev_round is not None and rec.round_num != prev_round + 1:
                if not self.bridge_faults.skip_round_chronology_and_checkpoint:
                    return False

            s = p["opening_stock"]
            b = p["opening_reserve"]
            u = p["delivered_consumption"]
            d = p["actual_buffer_draw"]
            j = p["reserve_deposit"]
            e = p["extraction"]
            x = p["post_extraction_stock"]
            g = p["growth"]
            q_real = p["realized_shock"]
            s_next = p["closing_stock"]
            b_next = p["closing_reserve"]

            if prev_closing_s is not None and (s != prev_closing_s or b != prev_closing_b):
                return False

            if e != u - d + j:
                return False
            if x != s - e:
                return False
            if s_next != x + g + q_real:
                return False
            if b_next != b + j - d:
                return False
            if s_next + b_next != s + b - u + g + q_real:
                return False

            prev_hash = rec.entry_hash
            prev_closing_s = s_next
            prev_closing_b = b_next
            prev_round = rec.round_num

        return True

    def verify_against_checkpoint(self, anchor: EcologicalCheckpoint) -> bool:
        if self.bridge_faults.skip_round_chronology_and_checkpoint:
            return True
        if not self.verify_chain():
            return False
        if anchor.seq == 0:
            return True
        if len(self.chain) < anchor.seq:
            return False
        return hmac.compare_digest(self.chain[anchor.seq - 1].entry_hash, anchor.head_hash)

    def _base_input_fingerprint(
        self,
        round_num: int,
        entities: Sequence[EntityRoundInput],
        sponsor_by_entity: Optional[Mapping[str, str]],
        requested_deposit: Fraction,
        requested_shock: Fraction,
    ) -> str:
        ent_data = [
            [
                e.entity_id,
                e.account_id,
                e.preservation_cost,
                e.discretionary_need,
                e.preservation_indivisible,
                [
                    [a.assignment_id, a.commitment_id, a.operating_floor, a.verified_need, a.requested_amount]
                    for a in e.assignments
                ],
            ]
            for e in entities
        ]
        return canonical_digest(
            {
                "round_num": round_num,
                "entities": ent_data,
                "sponsors": dict(sponsor_by_entity) if sponsor_by_entity else {},
                "requested_deposit": requested_deposit,
                "requested_shock": requested_shock,
            }
        )

    def _full_input_fingerprint(
        self,
        base_digest: str,
        panel_allocations: Optional[Mapping[str, Fraction]],
        panel_reason: Optional[str],
        deadline_expired: bool,
        decision_ref: Optional[str],
    ) -> str:
        return canonical_digest(
            {
                "base_digest": base_digest,
                "panel_allocations": dict(panel_allocations) if panel_allocations else None,
                "panel_reason": panel_reason,
                "deadline_expired": deadline_expired,
                "decision_ref": decision_ref,
            }
        )

    def _compute_emergency_allocation_result(
        self,
        round_num: int,
        entities: Sequence[EntityRoundInput],
        emergency: EmergencyResolution,
    ) -> RoundAllocationResult:
        """Compute Stage B-consistent operating and surplus gaps under an ecological emergency."""
        quarantined = self.bcd_bridge.bc_bridge.active_quarantined_assignments(round_num)
        quarantined_scopes = self.bcd_bridge.bc_bridge.active_quarantined_scopes(round_num)

        op_gaps: Dict[str, AssignmentGap] = {}
        op_surplus_unpaid: Dict[str, Fraction] = {}
        disc_unpaid: Dict[str, Fraction] = {}
        surplus_unpaid: Dict[str, Fraction] = {}

        for e in entities:
            ent_suspended = self.bcd_bridge.sanctions.is_discretionary_suspended(e.entity_id, round_num)
            ent_quarantined_w = False
            ent_op_surplus = Fraction(0)

            for a in e.assignments:
                req = a.effective_request()
                if a.assignment_id in quarantined:
                    if (e.entity_id, a.assignment_id) in quarantined_scopes:
                        ent_quarantined_w = True
                    eff_v = Fraction(0)
                else:
                    eff_v = a.verified_need

                released = max(Fraction(0), a.operating_floor - req)
                unsupported = max(Fraction(0), min(a.operating_floor, req) - eff_v)
                supported_floor = min(a.operating_floor, eff_v)
                op_gaps[a.assignment_id] = AssignmentGap(
                    released=released,
                    unsupported=unsupported,
                    unpaid=supported_floor,
                )
                ent_op_surplus += max(Fraction(0), eff_v - a.operating_floor)

            eff_w = Fraction(0) if (ent_suspended or ent_quarantined_w) else e.discretionary_need
            op_surplus_unpaid[e.entity_id] = ent_op_surplus
            disc_unpaid[e.entity_id] = eff_w
            surplus_unpaid[e.entity_id] = ent_op_surplus + eff_w

        return RoundAllocationResult(
            halted_for_panel=(emergency.status == EmergencyStatus.PENDING_PANEL),
            allocations=emergency.allocations,
            preservation_gaps=emergency.preservation_gaps,
            operating_gaps=MappingProxyType(op_gaps),
            surplus_unpaid=MappingProxyType(surplus_unpaid),
            operating_surplus_unpaid=MappingProxyType(op_surplus_unpaid),
            discretionary_unpaid=MappingProxyType(disc_unpaid),
            total_spent=emergency.total_delivered,
        )

    def _build_ledger_payload(
        self,
        input_digest: str,
        budget: CapacityBudget,
        bcd_report: Optional[StageBCDRoundReport],
        alloc: RoundAllocationResult,
        step: EcologicalStepResult,
        emergency: Optional[EmergencyResolution],
        round_num: int,
        entities: Sequence[EntityRoundInput],
        sponsor_by_entity: Optional[Mapping[str, str]],
        requested_deposit: Fraction,
        effective_deposit: Fraction,
        deposit_deferred_reason: Optional[str],
        opened_as_pending: bool = False,
        pending_record_hash: Optional[str] = None,
    ) -> Dict[str, Any]:
        quarantined = (
            list(bcd_report.quarantined_assignments)
            if bcd_report is not None
            else sorted(self.bcd_bridge.bc_bridge.active_quarantined_assignments(round_num))
        )
        suspended = (
            list(bcd_report.suspended_entities)
            if bcd_report is not None
            else sorted(
                e.entity_id
                for e in entities
                if self.bcd_bridge.sanctions.is_discretionary_suspended(e.entity_id, round_num)
            )
        )
        contained = (
            list(bcd_report.contained_sponsors)
            if bcd_report is not None
            else sorted(
                {
                    sp
                    for sp in (sponsor_by_entity or {}).values()
                    if self.bcd_bridge.sanctions.is_sponsor_contained(sp, round_num)
                }
            )
        )
        decision_refs = {
            "quarantined_assignments": quarantined,
            "suspended_entities": suspended,
            "contained_sponsors": contained,
            "emergency_case_id": emergency.case_id if emergency else None,
            "emergency_status": emergency.status.value if emergency else EmergencyStatus.NONE.value,
            "panel_deadline_round": emergency.panel_deadline_round if emergency else None,
            "decision_ref": emergency.decision_ref if emergency else None,
            "written_reason": emergency.written_reason if emergency else "",
            "opened_as_pending": opened_as_pending,
            "pending_record_hash": pending_record_hash,
        }
        return {
            "model_version": MODEL_VERSION,
            "policy_params": {
                "carrying_capacity": self.eco_state.carrying_capacity,
                "floor": self.eco_state.floor,
                "reserve_cap": self.eco_state.reserve_cap,
                "conservation_target": self.policy.conservation_target,
                "max_flow": self.policy.max_flow,
                "controller_enabled": self.policy.controller_enabled,
                "panel_deadline_rounds": self.policy.panel_deadline_rounds,
            },
            "input_digest": input_digest,
            "decision_refs": decision_refs,
            "opening_stock": step.opening_stock,
            "opening_reserve": step.opening_reserve,
            "safe_harvest_budget": budget.safe_harvest_budget,
            "authorized_buffer_draw": budget.authorized_buffer_draw,
            "capacity": budget.deliverable_capacity,
            "delivered_consumption": step.delivered_consumption,
            "actual_buffer_draw": step.reserve_draw,
            "requested_deposit": requested_deposit,
            "effective_deposit": effective_deposit,
            "deposit_deferred_reason": deposit_deferred_reason,
            "reserve_deposit": step.reserve_deposit,
            "extraction": step.extraction,
            "post_extraction_stock": step.post_extraction_stock,
            "growth": step.growth,
            "requested_shock": step.requested_shock,
            "realized_shock": step.realized_shock,
            "overflow": step.overflow,
            "unavailable_loss": step.unavailable_loss,
            "closing_stock": step.closing_stock,
            "closing_reserve": step.closing_reserve,
            "emergency_status": emergency.status.value if emergency else EmergencyStatus.NONE.value,
            "panel_deadline_round": emergency.panel_deadline_round if emergency else None,
            "opened_as_pending": opened_as_pending,
            "pending_record_hash": pending_record_hash,
            "external_floor_breach": step.external_floor_breach,
            "unmet_preservation_total": sum(alloc.preservation_gaps.values(), Fraction(0)),
            "allocations_digest": canonical_digest(dict(alloc.allocations)),
            "gaps_digest": canonical_digest(
                {
                    "operating_surplus_unpaid": dict(alloc.operating_surplus_unpaid),
                    "discretionary_unpaid": dict(alloc.discretionary_unpaid),
                    "surplus_unpaid": dict(alloc.surplus_unpaid),
                }
            ),
        }

    def run_round(
        self,
        round_num: int,
        entities: Sequence[EntityRoundInput],
        sponsor_by_entity: Optional[Dict[str, str]] = None,
        requested_deposit: Fraction = Fraction(0),
        requested_shock: Fraction = Fraction(0),
        panel_allocations: Optional[Mapping[str, Fraction]] = None,
        panel_reason: Optional[str] = None,
        deadline_expired: bool = True,
        decision_ref: Optional[str] = None,
    ) -> StageECycleReport:
        """Execute one closed-loop Stage B-C-D-E round atomically with stateful pending-emergency resolution."""
        req_dep = Fraction(requested_deposit)
        req_shock = Fraction(requested_shock)
        if req_dep < 0:
            raise ValueError("requested_deposit must be non-negative")

        # 1. Validate original Stage B demand inputs BEFORE any emergency return or state mutation
        allocate_round(Fraction(0), entities)

        base_digest = self._base_input_fingerprint(
            round_num, entities, sponsor_by_entity, req_dep, req_shock
        )
        full_digest = self._full_input_fingerprint(
            base_digest, panel_allocations, panel_reason, deadline_expired, decision_ref
        )

        # 2. Check open pending emergency state before chronology rules
        pending = self._pending_rounds.get(round_num)
        if pending is not None:
            if pending.base_input_digest != base_digest:
                raise ValueError(f"conflicting base inputs for pending emergency round {round_num}")
            if panel_allocations is None and not deadline_expired:
                return pending.report
        elif self._pending_rounds and not self.bridge_faults.skip_round_chronology_and_checkpoint:
            open_rounds = sorted(self._pending_rounds.keys())
            raise ValueError(
                f"cannot advance to round {round_num} while pending emergency round(s) {open_rounds} remain unresolved"
            )

        # 3. Chronology & exact-retry idempotency for finalized rounds (SE09)
        if pending is None and self.last_round is not None and not self.bridge_faults.skip_round_chronology_and_checkpoint:
            if round_num == self.last_round:
                if self._round_input_digests.get(round_num) == full_digest:
                    return self.reports[round_num]
                raise ValueError(f"conflicting duplicate submission for round {round_num}")
            if round_num < self.last_round:
                raise ValueError(f"stale round {round_num} < last_round {self.last_round}")
            if round_num != self.last_round + 1:
                raise ValueError(f"skipped round: expected {self.last_round + 1}, got {round_num}")

        # 4. Compute safe capacity budget H, preservation draw d, and emergency trigger
        budget = compute_capacity_budget(
            self.eco_state, self.policy, entities, faults=self.controller_faults
        )

        bcd_report: Optional[StageBCDRoundReport] = None
        emergency: Optional[EmergencyResolution] = None

        if budget.emergency_triggered:
            case_id = f"eco-emerg-r{round_num}"
            emergency = resolve_ecological_emergency(
                case_id=case_id,
                round_num=round_num,
                budget=budget,
                entities=entities,
                policy=self.policy,
                panel_allocations=panel_allocations,
                panel_reason=panel_reason,
                deadline_expired=deadline_expired,
                decision_ref=decision_ref,
            )
            alloc = self._compute_emergency_allocation_result(round_num, entities, emergency)

            if emergency.status == EmergencyStatus.PENDING_PANEL:
                frozen_step = EcologicalStepResult(
                    opening_stock=self.eco_state.stock,
                    opening_reserve=self.eco_state.reserve,
                    delivered_consumption=Fraction(0),
                    reserve_draw=Fraction(0),
                    reserve_deposit=Fraction(0),
                    extraction=Fraction(0),
                    post_extraction_stock=self.eco_state.stock,
                    growth=Fraction(0),
                    requested_shock=Fraction(0),
                    realized_shock=Fraction(0),
                    overflow=Fraction(0),
                    unavailable_loss=Fraction(0),
                    closing_stock=self.eco_state.stock,
                    closing_reserve=self.eco_state.reserve,
                    external_floor_breach=(self.eco_state.stock < self.eco_state.floor),
                )
                eff_dep_pending = Fraction(0)
                dep_reason_pending = "preservation_priority_over_storage" if req_dep > 0 else None
                pending_payload = self._build_ledger_payload(
                    full_digest, budget, None, alloc, frozen_step, emergency, round_num,
                    entities, sponsor_by_entity, req_dep, eff_dep_pending, dep_reason_pending,
                    opened_as_pending=True, pending_record_hash=None,
                )
                pending_rec = self._build_chain_record(round_num, pending_payload)
                pending_report = StageECycleReport(
                    round_num=round_num,
                    budget=budget,
                    bcd_report=None,
                    allocation=alloc,
                    ecological_step=frozen_step,
                    emergency=emergency,
                    chain_record=pending_rec,
                )
                had_emerg = case_id in self.emergencies
                prev_emerg = self.emergencies.get(case_id)
                try:
                    self.emergencies[case_id] = emergency
                    self._pending_rounds[round_num] = _PendingEmergencyRound(
                        round_num=round_num,
                        base_input_digest=base_digest,
                        report=pending_report,
                    )
                    return pending_report
                except Exception:
                    if not self.bridge_faults.commit_state_non_atomically:
                        self._pending_rounds.pop(round_num, None)
                        if had_emerg:
                            self.emergencies[case_id] = prev_emerg  # type: ignore[assignment]
                        else:
                            self.emergencies.pop(case_id, None)
                    raise
        else:
            if self.bridge_faults.pay_discretionary_before_operating:
                faulty_ents = [
                    replace(
                        e,
                        assignments=tuple(
                            replace(a, operating_floor=Fraction(0), verified_need=Fraction(0), requested_amount=Fraction(0))
                            for a in e.assignments
                        ),
                    )
                    for e in entities
                ]
                bcd_report = self.bcd_bridge.run_round(
                    round_num, budget.deliverable_capacity, faulty_ents, sponsor_by_entity
                )
            else:
                bcd_report = self.bcd_bridge.run_round(
                    round_num, budget.deliverable_capacity, entities, sponsor_by_entity
                )
            alloc = bcd_report.allocation

        # 5. Settle physical harvest first, reserve draw second, explicit deposit third
        u = budget.deliverable_capacity if self.bridge_faults.deduct_full_budget_instead_of_spent else alloc.total_spent
        h = budget.safe_harvest_budget
        actual_draw = max(Fraction(0), u - h)
        if actual_draw > budget.authorized_buffer_draw:
            raise ValueError("actual reserve draw exceeded authorized preservation draw")

        if budget.emergency_triggered and req_dep > 0:
            eff_dep = Fraction(0)
            dep_deferred_reason: Optional[str] = "preservation_priority_over_storage"
        else:
            eff_dep = req_dep
            dep_deferred_reason = None

        if eff_dep > 0:
            if actual_draw > 0:
                raise ValueError("cannot deposit into reserve in a round that draws from reserve")
            max_dep = min(
                self.eco_state.reserve_cap - self.eco_state.reserve,
                max(Fraction(0), h - (u - actual_draw)),
            )
            if eff_dep > max_dep and not self.ecology_faults.ignore_reserve_cap:
                raise ValueError(f"requested deposit {eff_dep} exceeds permitted unused safe harvest / reserve cap {max_dep}")

        next_eco, step = apply_ecological_step(
            state=self.eco_state,
            delivered_consumption=u,
            reserve_draw=actual_draw,
            reserve_deposit=eff_dep,
            requested_shock=req_shock,
            faults=self.ecology_faults,
        )

        if self.policy.controller_enabled and not self.controller_faults.borrow_next_growth:
            if step.extraction > h:
                raise ValueError(f"physical extraction {step.extraction} exceeded safe harvest budget {h}")

        # 6. Prepare full ecological ledger payload (linking provisional pending record if opened earlier)
        payload = self._build_ledger_payload(
            full_digest, budget, bcd_report, alloc, step, emergency, round_num,
            entities, sponsor_by_entity, req_dep, eff_dep, dep_deferred_reason,
            opened_as_pending=(pending is not None),
            pending_record_hash=(pending.report.chain_record.entry_hash if pending is not None else None),
        )

        # 7. Full-decision atomic commit across all state containers
        prev_eco = self.eco_state
        prev_round = self.last_round
        prev_chain_len = len(self.chain)
        had_report = round_num in self.reports
        prev_report = self.reports.get(round_num)
        had_digest = round_num in self._round_input_digests
        prev_digest = self._round_input_digests.get(round_num)
        had_emerg = emergency is not None and emergency.case_id in self.emergencies
        prev_emerg = self.emergencies.get(emergency.case_id) if emergency else None
        prev_pending = self._pending_rounds.get(round_num)

        try:
            self.eco_state = next_eco
            self.last_round = round_num
            rec = self._append_chain(round_num, payload)
            report = StageECycleReport(
                round_num=round_num,
                budget=budget,
                bcd_report=bcd_report,
                allocation=alloc,
                ecological_step=step,
                emergency=emergency,
                chain_record=rec,
            )
            self._round_input_digests[round_num] = full_digest
            if emergency is not None:
                self.emergencies[emergency.case_id] = emergency
            self.reports[round_num] = report
            self._pending_rounds.pop(round_num, None)
            return report
        except Exception:
            if not self.bridge_faults.commit_state_non_atomically:
                self.eco_state = prev_eco
                self.last_round = prev_round
                del self.chain[prev_chain_len:]
                if had_digest:
                    self._round_input_digests[round_num] = prev_digest  # type: ignore[assignment]
                else:
                    self._round_input_digests.pop(round_num, None)
                if emergency is not None:
                    if had_emerg:
                        self.emergencies[emergency.case_id] = prev_emerg  # type: ignore[assignment]
                    else:
                        self.emergencies.pop(emergency.case_id, None)
                if had_report:
                    self.reports[round_num] = prev_report  # type: ignore[assignment]
                else:
                    self.reports.pop(round_num, None)
                if prev_pending is not None:
                    self._pending_rounds[round_num] = prev_pending
            raise
