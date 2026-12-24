# Stage F Gate v1.3, Amendment 2 (17 December 2026)

*Added beside `Stage_F_Gate_v1_3.md` and `Stage_F_Gate_v1_3_Amendment_1.md`, which are unchanged.*

## 1. Automatic Expedited Review for Ordinary Cross-Holon Cuts

> **An ancestor order that takes claimants in a child holon below their automatic share without an approved exception covering that cut shall automatically open an expedited review in the affected child holon and record the per-claimant cut in that child's ledger.**

* Ordinary shared-commons triage does not grant child holons an advance veto (preventing deadlock during verified scarcity).
* Whenever an applied ancestor order reduces a child claimant below its automatic preservation share beyond any cut covered by an active, approved exception—whether the order carries no exception or carries an unused exception that only reallocates supply—the child holon opens `CaseKind.REALLOCATION_CUT` (expedited, due in the same round) and binds `reallocation_cuts` (`entity_id`, uncovered cut, responsible ancestor order IDs) into its hash-chained ledger.

## 2. Disjoint Affected-Jurisdiction Approval Panels & Full-Seat Bar

> **Nobody seated in any capacity on the order panel, the loss-registration panel, or the exception's second panel may sit on the panel approving a continuity cut for an affected holon.**

* Panel conflict checks track every member and alternate seat (`member_id` and `alternate_id`), including dissenting and conflicted seats—never approving voters alone (`PanelOrder.seats`, `PanelOrder.exception_seats`, `LossRecord.seats`, `EffectApproval.seats`).
* Verifying whether a threatened loss justifies ceiling $C$ and deciding whether a child holon's specific continuity cut is acceptable for that holon remain distinct judgments by disjoint panels.
* All independent attestors across initial and supplemental evidence documents (`LossRecord.attested_sources`) are uniformly barred from sitting on panels amending the loss or approving effects under it.

## 3. Clarification on Future-Dated Loss Amendments

* Consistent with `Stage_F_Gate_v1_3.md` and `Stage_F_Gate_v1_3_Amendment_1.md`, `LossRecord.at(round_num)` applies the **latest panel decision in effect** for `round_num`. A newer decision taking effect in an earlier round intentionally supersedes or terminates an earlier future-scheduled decision from its effective round onward.
