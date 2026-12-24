"""Stage B v1.0 ledger: append-only log, escrow, prospective transfers, and 3-fund engine."""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from types import MappingProxyType
from typing import Dict, List, Mapping, Optional, Sequence, Set, Tuple


@dataclass(frozen=True)
class LedgerFaultConfig:
    treat_unfunded_p_as_recognized: bool = False  # B01
    allow_base_escrow_only: bool = False          # B02
    cascade_standing_on_violation: bool = False   # B05
    allow_receipt_replay: bool = False            # B02 / R01
    clear_debt_on_reset: bool = False             # B15
    approve_transfer_on_funds_only: bool = False  # M2
    apply_change_immediately: bool = False        # C3
    terminate_floor_at_12_unused: bool = False    # C11
    reopen_closed_escrow_on_replay: bool = False  # C12
    non_atomic_transfer: bool = False             # R07
    ignore_provisional_credit: bool = False       # R02
    skip_partial_source: bool = False             # T6
    settle_partial_indivisible: bool = False      # T6
    raise_debt_above_cap: bool = False            # T7
    charge_by_headcount: bool = False             # T8
    reset_extra_draw_each_incident: bool = False  # T10
    discard_remaining_extra_draw: bool = False    # T10
    allow_double_bridge_charge: bool = False      # T11
    pay_by_arrival_order: bool = False            # T12


@dataclass(frozen=True)
class CausalEvent:
    event_id: str
    round_num: int
    kind: str
    payload: Mapping[str, object]


@dataclass(frozen=True)
class PreservationClaim:
    claim_id: str
    entity_id: str
    sponsor_id: str
    amount: Fraction
    indivisible: bool = False
    escrow_available: Fraction = Fraction(0)
    sponsor_direct_available: Fraction = Fraction(0)
    panel_authorized: bool = False
    emergency_declared: bool = False
    obligation_id: Optional[str] = None
    service_period: Optional[str] = None


@dataclass(frozen=True)
class FundingSettlement:
    claim_id: str
    paid_escrow: Fraction
    paid_sponsor_direct: Fraction
    paid_pool_ordinary: Fraction
    paid_emergency_reserve: Fraction
    paid_pool_extra: Fraction
    unmet: Fraction
    sponsor_debt_added: Fraction
    host_expense_added: Fraction
    host_pool_reimbursement_owed: Fraction
    recovered: bool


class StageBLedger:
    def __init__(
        self,
        pool_opening_balance: Fraction = Fraction(1000),
        emergency_reserve_balance: Fraction = Fraction(250),
        pool_target: Fraction = Fraction(1000),
        emergency_target: Fraction = Fraction(250),
        faults: LedgerFaultConfig = LedgerFaultConfig(),
    ) -> None:
        self.faults = faults
        self.events: List[CausalEvent] = []
        self._event_seq = 0
        self._current_round = 0
        self._period_start_round: Optional[int] = None

        self.pool_opening = pool_opening_balance
        self.pool_balance = pool_opening_balance
        self.pool_target = pool_target
        self.emergency_balance = emergency_reserve_balance
        self.emergency_target = emergency_target

        self.pool_weekly_cap = pool_opening_balance * Fraction(3, 100)
        self.sponsor_debt_cap = pool_opening_balance * Fraction(10, 100)
        self.extra_draw_period_cap = pool_opening_balance * Fraction(25, 100)
        self.extra_draw_used = Fraction(0)
        self.pool_weekly_used = Fraction(0)

        self.used_receipts: Set[str] = set()
        self.closed_commitments: Dict[str, Fraction] = {}  # assignment_id -> released
        self.settled_incidents: Set[str] = set()
        self.settled_economic_keys: Set[Tuple[str, str, str]] = set()
        self.economic_unmet: Dict[Tuple[str, str, str], Fraction] = {}
        self.active_bridges: Dict[str, Tuple[str, Fraction]] = {}

        self.used_bridges: Set[str] = set()

        self.sponsor_debts: Dict[str, Fraction] = {}
        self.host_emergency_expenses: Fraction = Fraction(0)
        self.host_pool_reimbursement_owed: Fraction = Fraction(0)
        self.operating_floors: Dict[str, Tuple[str, Fraction]] = {}
        self._pending_transfers: List[Tuple[int, str, str, Fraction]] = []
        self._pending_closures: List[Tuple[int, str]] = []
        self.escrow_held: Dict[str, Fraction] = {}
        self.contest_reserves: Dict[str, Fraction] = {}
        self.disputed_escrow: Dict[str, Fraction] = {}

    def _append(self, round_num: int, kind: str, **payload: object) -> CausalEvent:
        self._event_seq += 1
        frozen = {
            k: (MappingProxyType(dict(v)) if isinstance(v, dict) else v)
            for k, v in payload.items()
        }
        ev = CausalEvent(f"ev-{self._event_seq:06d}", round_num, kind, MappingProxyType(frozen))
        self.events.append(ev)
        return ev

    # --- Lifecycle & policy helpers ---
    def admitted_preservation(self, verified_need: Fraction, funded: Fraction) -> Fraction:
        if verified_need < 0 or funded < 0:
            raise ValueError("preservation amounts must be non-negative")
        return verified_need if self.faults.treat_unfunded_p_as_recognized else min(verified_need, funded)

    def record_sponsor_violation(self, entity_id: str) -> bool:
        return not self.faults.cascade_standing_on_violation

    def reset_cache(self) -> None:
        if self.faults.clear_debt_on_reset:
            self.sponsor_debts.clear()

    def approve_commitment_change(self, round_num: int) -> int:
        return round_num if self.faults.apply_change_immediately else round_num + 1

    def record_unused_round(self, streak: int) -> bool:
        return not (self.faults.terminate_floor_at_12_unused and streak >= 12)

    def remaining_after_provisional(self, paid: Fraction, confirmed: Fraction) -> Fraction:
        return confirmed if self.faults.ignore_provisional_credit else max(Fraction(0), confirmed - paid)

    def start_new_round(self, round_num: int) -> None:
        """Advance monotonically to a new round and apply prospective changes."""
        if round_num <= self._current_round:
            raise ValueError(f"round {round_num} already started (current {self._current_round})")
        self._current_round = round_num
        self.pool_weekly_used = Fraction(0)

        still_transfers = []
        for eff, aid, to_ent, amt in self._pending_transfers:
            if eff <= round_num:
                self.operating_floors[aid] = (to_ent, amt)
            else:
                still_transfers.append((eff, aid, to_ent, amt))
        self._pending_transfers = still_transfers

        still_closures = []
        for eff, aid in self._pending_closures:
            if eff <= round_num:
                self.operating_floors.pop(aid, None)
            else:
                still_closures.append((eff, aid))
        self._pending_closures = still_closures

        self._append(round_num, "round_start", pool_balance=self.pool_balance)

    def start_new_period(self, round_num: int) -> None:
        if self._period_start_round is not None and round_num < self._period_start_round + 26:
            raise ValueError("cannot start a new 26-round period early")
        self.start_new_round(round_num)
        self._period_start_round = round_num
        self.pool_opening = self.pool_balance
        self.pool_weekly_cap = self.pool_opening * Fraction(3, 100)
        self.sponsor_debt_cap = self.pool_opening * Fraction(10, 100)
        self.extra_draw_period_cap = self.pool_opening * Fraction(25, 100)
        self.extra_draw_used = Fraction(0)
        self._append(round_num, "period_start", opening_balance=self.pool_opening)

    def activate_operating_floor(
        self,
        round_num: int,
        receipt_id: str,
        assignment_id: str,
        entity_id: str,
        sponsor_id: str,
        floor_amount: Fraction,
        base_escrow: Fraction,
        contest_reserve: Fraction,
    ) -> bool:
        if not self.faults.allow_receipt_replay and receipt_id in self.used_receipts:
            return False
        if self.sponsor_debts.get(sponsor_id, Fraction(0)) >= self.sponsor_debt_cap:
            return False
        if base_escrow < floor_amount * 14:
            return False
        if not self.faults.allow_base_escrow_only and contest_reserve < floor_amount * 5:
            return False

        self.used_receipts.add(receipt_id)
        self.operating_floors[assignment_id] = (entity_id, floor_amount)
        self.escrow_held[assignment_id] = base_escrow
        self.contest_reserves[assignment_id] = contest_reserve
        self._append(round_num, "floor_activated", receipt_id=receipt_id, assignment_id=assignment_id)
        return True

    def transfer_operating_floor(
        self,
        round_num: int,
        transfer_id: str,
        assignment_id: str,
        from_entity: str,
        to_entity: str,
        reviewed_with_commitment: bool,
        simulate_interrupt: bool = False,
    ) -> bool:
        """Schedule atomic prospective transfer (effective round_num + 1)."""
        if not self.faults.allow_receipt_replay and transfer_id in self.used_receipts:
            return False
        if not reviewed_with_commitment and not self.faults.approve_transfer_on_funds_only:
            self._append(round_num, "transfer_refused_no_commitment", assignment_id=assignment_id)
            return False
        if any(aid == assignment_id for _, aid, _, _ in self._pending_transfers):
            return False
        current = self.operating_floors.get(assignment_id)
        if current is None or current[0] != from_entity:
            return False

        _, floor_amt = current
        try:
            if simulate_interrupt:
                if self.faults.non_atomic_transfer:
                    del self.operating_floors[assignment_id]
                raise RuntimeError("simulated mid-transfer interruption")
            self._pending_transfers.append((round_num + 1, assignment_id, to_entity, floor_amt))
            self.used_receipts.add(transfer_id)
            self._append(
                round_num,
                "floor_transferred",
                transfer_id=transfer_id,
                assignment_id=assignment_id,
                from_entity=from_entity,
                to_entity=to_entity,
                effective_round=round_num + 1,
            )
            return True
        except RuntimeError:
            return False

    def close_commitment(
        self,
        round_num: int,
        assignment_id: str,
        owed_amount: Fraction,
        disputed_amount: Fraction,
    ) -> Fraction:
        """Retire floor prospectively (round_num + 1); settle owed, hold disputed, release once."""
        if assignment_id in self.closed_commitments:
            if self.faults.reopen_closed_escrow_on_replay:
                return self.closed_commitments[assignment_id]
            return Fraction(0)
        held = self.escrow_held.get(assignment_id, Fraction(0))
        release = max(Fraction(0), held - owed_amount - disputed_amount)
        self._pending_closures.append((round_num + 1, assignment_id))
        self.escrow_held[assignment_id] = Fraction(0)
        self.disputed_escrow[assignment_id] = disputed_amount
        self.closed_commitments[assignment_id] = release
        self._append(round_num, "commitment_closed", assignment_id=assignment_id, released=release)
        return release

    def issue_automatic_bridge(
        self, round_num: int, incident_id: str, entity_id: str, amount: Fraction
    ) -> bool:
        if amount <= 0:
            raise ValueError("bridge amount must be strictly positive")
        if not self.faults.allow_double_bridge_charge and (
            incident_id in self.active_bridges
            or incident_id in self.used_bridges
            or incident_id in self.settled_incidents
        ):
            return False
        if self.emergency_balance < amount:
            self._append(round_num, "bridge_insufficient_escalate", incident_id=incident_id)
            return False
        self.emergency_balance -= amount
        self.active_bridges[incident_id] = (entity_id, amount)
        self.used_bridges.add(incident_id)
        self._append(round_num, "bridge_paid", incident_id=incident_id, amount=amount)
        return True

    def settle_preservation_batch(
        self,
        round_num: int,
        claims: Sequence[PreservationClaim],
    ) -> Dict[str, FundingSettlement]:
        for c in claims:
            if c.amount < 0 or c.escrow_available < 0 or c.sponsor_direct_available < 0:
                raise ValueError("claim monetary fields must be non-negative")
            if c.claim_id in self.active_bridges:
                bridge_entity, _ = self.active_bridges[c.claim_id]
                if c.entity_id != bridge_entity:
                    raise ValueError(f"bridge {c.claim_id!r} belongs to {bridge_entity!r}")

        if self.faults.pay_by_arrival_order:
            return {c.claim_id: self._settle_single_claim(round_num, c) for c in claims}

        # Deduplicate both claim_id and economic key within batch AND against history
        active: List[PreservationClaim] = []
        seen_batch_ids: Set[str] = set()
        seen_batch_econ: Set[Tuple[str, str, str]] = set()
        results: Dict[str, FundingSettlement] = {}
        for c in claims:
            econ_key = (
                c.obligation_id or c.entity_id,
                c.entity_id,
                c.service_period or f"round-{round_num}",
            )
            econ_blocked = (
                econ_key in self.settled_economic_keys
                and self.economic_unmet.get(econ_key, Fraction(0)) < c.amount
            )
            if not self.faults.allow_receipt_replay and (
                c.claim_id in self.settled_incidents
                or econ_blocked
                or c.claim_id in seen_batch_ids
                or econ_key in seen_batch_econ
            ):
                results.setdefault(
                    c.claim_id,
                    FundingSettlement(
                        c.claim_id, Fraction(0), Fraction(0), Fraction(0), Fraction(0),
                        Fraction(0), Fraction(0), Fraction(0), Fraction(0), Fraction(0), False
                    ),
                )
                continue
            seen_batch_ids.add(c.claim_id)
            seen_batch_econ.add(econ_key)
            active.append(c)

        if not active:
            return results

        # Step 1 & 2: Self-funded escrow + direct sponsor payment (per claim)
        rem_need: Dict[str, Fraction] = {}
        paid_esc: Dict[str, Fraction] = {}
        paid_sp: Dict[str, Fraction] = {}
        for c in active:
            e_pay = min(c.amount, c.escrow_available)
            s_pay = min(c.amount - e_pay, c.sponsor_direct_available)
            paid_esc[c.claim_id] = e_pay
            paid_sp[c.claim_id] = s_pay
            rem_need[c.claim_id] = c.amount - e_pay - s_pay

        # Cap aggregate ordinary pool eligibility per sponsor at remaining debt headroom
        ord_elig: Dict[str, Fraction] = {}
        by_sponsor: Dict[str, List[PreservationClaim]] = {}
        for c in active:
            by_sponsor.setdefault(c.sponsor_id, []).append(c)
        for sp_id, sp_claims in by_sponsor.items():
            sp_need = sum((rem_need[c.claim_id] for c in sp_claims), Fraction(0))
            if self.faults.raise_debt_above_cap:
                sp_cap = sp_need
            else:
                sp_cap = max(Fraction(0), self.sponsor_debt_cap - self.sponsor_debts.get(sp_id, Fraction(0)))
            scale = min(Fraction(1), sp_cap / sp_need) if sp_need > 0 else Fraction(0)
            for c in sp_claims:
                ord_elig[c.claim_id] = rem_need[c.claim_id] * scale

        ord_avail = min(self.pool_balance, max(Fraction(0), self.pool_weekly_cap - self.pool_weekly_used))
        ord_tot = sum(ord_elig.values(), Fraction(0))
        ord_draw = min(ord_tot, ord_avail)
        p_ord_map = {
            c.claim_id: (ord_draw * ord_elig[c.claim_id] / ord_tot if ord_tot > 0 else Fraction(0))
            for c in active
        }

        # Emergency reserve: ONLY for panel_authorized claims; bridge stays attached to its incident
        emg_elig = {
            c.claim_id: (
                max(Fraction(0), rem_need[c.claim_id] - p_ord_map[c.claim_id])
                if c.panel_authorized
                else Fraction(0)
            )
            for c in active
        }
        bridge_cover = {
            c.claim_id: (
                min(emg_elig[c.claim_id], self.active_bridges[c.claim_id][1])
                if (c.claim_id in self.active_bridges and c.panel_authorized)
                else Fraction(0)
            )
            for c in active
        }
        shared_emg_elig = {c.claim_id: emg_elig[c.claim_id] - bridge_cover[c.claim_id] for c in active}
        emg_avail = self.emergency_balance
        emg_tot = sum(shared_emg_elig.values(), Fraction(0))
        emg_draw = min(emg_tot, emg_avail)
        p_emg_map = {
            c.claim_id: bridge_cover[c.claim_id]
            + (emg_draw * shared_emg_elig[c.claim_id] / emg_tot if emg_tot > 0 else Fraction(0))
            for c in active
        }

        # Extra pool draw: ONLY for claims with panel_authorized AND emergency_declared
        ext_elig = {
            c.claim_id: (
                max(Fraction(0), rem_need[c.claim_id] - p_ord_map[c.claim_id] - p_emg_map[c.claim_id])
                if (c.panel_authorized and c.emergency_declared)
                else Fraction(0)
            )
            for c in active
        }
        extra_rem = (
            self.extra_draw_period_cap
            if self.faults.reset_extra_draw_each_incident
            else max(Fraction(0), self.extra_draw_period_cap - self.extra_draw_used)
        )
        extra_avail = min(max(Fraction(0), self.pool_balance - ord_draw), extra_rem)
        ext_tot = sum(ext_elig.values(), Fraction(0))
        ext_draw = min(ext_tot, extra_avail)
        p_ext_map = {
            c.claim_id: (ext_draw * ext_elig[c.claim_id] / ext_tot if ext_tot > 0 else Fraction(0))
            for c in active
        }

        # Pre-check: reject unbacked bridge settlement before mutating any state (T11)
        for c in active:
            cid = c.claim_id
            if cid in self.active_bridges:
                _, bridged = self.active_bridges[cid]
                backed = paid_esc[cid] + paid_sp[cid] + p_ord_map[cid] + p_emg_map[cid] + p_ext_map[cid]
                if backed < bridged:
                    raise ValueError(f"bridge {cid!r} has insufficient backing/authorization to settle")

        # Compute order-independent proportional sponsor debt headroom across the batch (T7/T12)
        settled_shared: Dict[str, Fraction] = {}
        for c in active:
            cid = c.claim_id
            funded_shared = p_ord_map[cid] + p_emg_map[cid] + p_ext_map[cid]
            unmet = rem_need[cid] - funded_shared
            if not (c.indivisible and rem_need[cid] > 0 and unmet > 0 and not self.faults.settle_partial_indivisible):
                settled_shared[cid] = funded_shared

        debt_ratio_by_sponsor: Dict[str, Fraction] = {}
        for sp_id, sp_claims in by_sponsor.items():
            tot_funded = sum((settled_shared.get(c.claim_id, Fraction(0)) for c in sp_claims), Fraction(0))
            if self.faults.raise_debt_above_cap or tot_funded == 0:
                debt_ratio_by_sponsor[sp_id] = Fraction(1)
            else:
                headroom = max(Fraction(0), self.sponsor_debt_cap - self.sponsor_debts.get(sp_id, Fraction(0)))
                debt_ratio_by_sponsor[sp_id] = min(Fraction(1), headroom / tot_funded)

        # Commit settlements (indivisible claims needing shared funds are skipped if unmet > 0)
        actual_ord = actual_emg = actual_ext = Fraction(0)
        for c in active:
            cid = c.claim_id
            funded_shared = p_ord_map[cid] + p_emg_map[cid] + p_ext_map[cid]
            unmet = rem_need[cid] - funded_shared
            if c.indivisible and rem_need[cid] > 0 and unmet > 0 and not self.faults.settle_partial_indivisible:
                results[cid] = FundingSettlement(
                    cid, Fraction(0), Fraction(0), Fraction(0), Fraction(0),
                    Fraction(0), c.amount, Fraction(0), Fraction(0), Fraction(0), False
                )
                continue

            p_ord, p_emg, p_ext = p_ord_map[cid], p_emg_map[cid], p_ext_map[cid]
            actual_ord += p_ord
            actual_ext += p_ext

            if cid in self.active_bridges:
                _, bridged = self.active_bridges.pop(cid)
                self.emergency_balance += (bridged - p_emg)
            else:
                actual_emg += p_emg

            ratio = debt_ratio_by_sponsor[c.sponsor_id]
            debt_add = funded_shared * ratio
            host_exp = funded_shared - debt_add
            self.sponsor_debts[c.sponsor_id] = self.sponsor_debts.get(c.sponsor_id, Fraction(0)) + debt_add
            self.host_emergency_expenses += host_exp
            host_pool_reimb = min(p_ext, host_exp)
            self.host_pool_reimbursement_owed += host_pool_reimb

            self.settled_incidents.add(cid)
            econ_key = (c.obligation_id or c.entity_id, c.entity_id, c.service_period or f"round-{round_num}")
            self.settled_economic_keys.add(econ_key)
            if econ_key in self.economic_unmet:
                self.economic_unmet[econ_key] = max(Fraction(0), self.economic_unmet[econ_key] - (c.amount - unmet))
            else:
                self.economic_unmet[econ_key] = unmet
            results[cid] = FundingSettlement(
                cid, paid_esc[cid], paid_sp[cid], p_ord, p_emg, p_ext,
                unmet, debt_add, host_exp, host_pool_reimb, (unmet == 0)
            )
            self._append(round_num, "preservation_settled", claim_id=cid, unmet=unmet)

        self.pool_balance -= (actual_ord + actual_ext)
        self.pool_weekly_used += actual_ord
        self.emergency_balance -= actual_emg
        if self.faults.discard_remaining_extra_draw and actual_ext > 0:
            self.extra_draw_used = self.extra_draw_period_cap
        else:
            self.extra_draw_used += actual_ext

        return results

    def _settle_single_claim(self, round_num: int, c: PreservationClaim) -> FundingSettlement:
        saved = self.faults
        self.faults = LedgerFaultConfig(**{**saved.__dict__, "pay_by_arrival_order": False})
        try:
            return self.settle_preservation_batch(round_num, [c])[c.claim_id]
        finally:
            self.faults = saved

    def assess_contributions(
        self,
        round_num: int,
        target_contribution: Fraction,
        obligations_by_party: Mapping[str, Fraction],
        independent_surplus: Mapping[str, Fraction],
    ) -> Tuple[Dict[str, Fraction], Fraction]:
        if self.pool_balance >= self.pool_target:
            return ({k: Fraction(0) for k in obligations_by_party}, Fraction(0))

        n = len(obligations_by_party)
        total_ob = sum(obligations_by_party.values(), Fraction(0))
        assessed: Dict[str, Fraction] = {}
        host_cover = Fraction(0)

        for party, ob in obligations_by_party.items():
            share = (
                target_contribution / n
                if self.faults.charge_by_headcount
                else (target_contribution * ob / total_ob if total_ob > 0 else Fraction(0))
            )
            if party in independent_surplus:
                cap = max(Fraction(0), independent_surplus[party] * Fraction(10, 100))
                paid = min(share, cap)
                host_cover += share - paid
                assessed[party] = paid
            else:
                assessed[party] = share

        self._append(round_num, "contributions_assessed", assessed=assessed, host_cover=host_cover)
        return assessed, host_cover
