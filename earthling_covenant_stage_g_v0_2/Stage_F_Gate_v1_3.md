# Stage F Gate v1.3 — Canonical Loss Governance, Refusal Clock & Cross-Jurisdictional Continuity

*Amends frozen `Stage_F_Gate_v1_2.md` (preserved unchanged in this package) prior to Stage G.*

## 1. Net Lost Service Counting (Decision 1)

When an exception is in use during a round, each missed unit of protected continuity counts **once** against the loss the exception prevents, however many nested holons it was missed in:

* Within a single holon and round, the exception cost is the larger of (a) viable supply withheld and (b) verified continuity displaced in favor of unconfirmed continuity (`max(withheld, displaced)`).
* Across nested holons citing the same loss, overlapping missed units are counted once; distinct units missed in disjoint sibling branches are summed.
* Claimant-level records (`recognition`, `entitlement`, `delivery`, `continuity`, and `preservation_gap`) remain preserved per entity so a gain elsewhere never conceals or substitutes for review of who lost continuity.

## 2. Refusal Clock & Appeal Preservation (Decision 2)

* Refusing an increase to an active discretionary approval refuses **only the increase**; the existing approval stays eligible through its original expiry.
* Once the underlying approval lapses, an outstanding refusal bars automatic return to the awaiting-review surplus pool. The claimant may appeal during the refusal's term and submit a fresh supported filing after the term expires.
* An unsuccessful reassessment (`reassessment=True, status=REFUSED`) is logged for auditability (`latest_for()`), but **changes neither the fresh-filing clock nor the appeal target** (`_last_ruling()`).

## 3. Shared Loss Register & Pre-Commit Joint Budgeting (Decision 3)

Before Stage G, threatened losses used to justify continuity exceptions are tracked in a shared register (`HolonTree.losses`) rather than keyed solely by transient evidence digests:

* **Canonical Identity (`loss_id`)**: The independent, conflict-free second panel registers each threat under a stable `loss_id` with one authorized `ceiling`, explicit `units`, written `finding`, attached `evidence_digests`, effective dates (`first_round`, `last_round`), responsible `jurisdiction`, and cumulative usage (`loss_usage(loss_id)`).
* **No Renewal by Redocumentation**: Attaching a new evidence document (`attach_loss_evidence()` or referencing the registered `loss_id` in a new `ContinuityException`) carries forward all prior cumulative debits. Already-registered digests cannot be relabelled under a fresh `loss_id`.
* **Ceiling Amendments**: Changing a registered ceiling (`amend_loss_ceiling()`) requires a separate conflict-free panel decision with written reasons and is bound into the root checkpoint. Amending a ceiling **never restores spent capacity**.
* **Pre-Commit Joint Debit & Conflict Set-Aside**:
  * Combined proposed debits across sibling orders citing the same loss are computed against the pre-round cumulative balance before committing any order.
  * Any combined debit that would reach or exceed the ceiling (`used + combined >= ceiling`) is prohibited.
  * Where sibling orders disagree on the ceiling for the same loss, or jointly compete for an insufficient remaining balance, **all competing orders are set aside**, ordinary preservation allocation runs, and the dispute is referred to the review queue (`CaseKind.ORDER_SET_ASIDE`) rather than resolving priority by traversal order or node name.

## 4. Cross-Jurisdictional Continuity Boundary (Decision 4)

> *An exception granted in one jurisdiction confers no authority to diminish protected continuity in another unless the specific consequence has been independently shown necessary to prevent a greater loss and approved in advance by a conflict-free panel with authority over the affected jurisdiction.*

* Affected claims and approval scope are recorded per jurisdiction.
* Separate panel authorization is required for each affected jurisdiction; missing approval leaves ordinary preservation intact while the exceptional measure awaits review.

## 5. Gate v1.3 Verification Additions

* `tests/test_gate_v13_loss_register.py`: 7 loss-register & joint-budgeting checks + 6 imported refusal-clock checks (`test_review_clock.py`) — **13 checks** wired into `tests/test_stage_f_interactions.py` (total **57** interaction tests).
* `plant_bugs.py`: expanded from **80** to **85** unique source mutations covering the refusal clock, appeal-by-ID preservation, conflicting sibling ceilings, canonical `loss_id` binding, and registered ceiling amendments.
