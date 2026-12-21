# Stage F Gate v1.3, Amendment 5 (adopted 18 December 2026)

*Approved by Sal. `Stage_F_Gate_v1_3.md` and its Amendments 1, 2, 3 and 4 are unchanged. Built in v0.19. Resolves all four findings from `Stage_F_v018_Independent_Review`.*

> **Authority, responsibility and accountability shall follow the actual consequences of collective decisions across every scale. No unit of preservation shall be counted twice, and no deprivation shall escape independent review through the distribution of authority.**

## 1. Cross-review bar for overlapping reductions

> **No participant in a decision that contributes to a reduction in an Earthling's preservation may review or authorize the continuation of that overlapping reduction, regardless of jurisdiction, administrative designation, or division of authority.**

- The exclusion applies to actual overlapping reductions—including full or partial overlaps across nested exceptions, paired orders, or combined parent-reallocation and child-exception orders affecting the same claimant in the same round.
- Merely sharing a registered loss identifier without an overlapping claimant reduction shall not disqualify an otherwise independent reviewer.
- Each decision retains its own review record, accountability, and review deadline.

## 2. Parent reassignment of a child's exception withholding (Option A with qualification)

When a parent's independently lawful ordinary order would produce the same preservation reduction on a claimant without the child's exception and extracts the full shared supply:

- The reduction is accounted for at the shared tier as the parent's ordinary reallocation (expedited `REALLOCATION_CUT` review required).
- The child holon records zero `kept_back` and zero exception debit against the loss (`loss_usage` unchanged), preventing phantom debits and avoiding an unintended child veto over the shared commons.
- Under Section 1, participants in both the parent order panel and the child order panel are barred from closing the review; an independent panel may close it.

**Qualification.** This rule applies only to the portion of a reduction that the parent's independently lawful ordinary order would produce without the child's exception. Any additional deprivation attributable to the child's exception (and any actual non-extraction at the shared commons) remains separately accounted for as the child's `WITHHELD` exception cost and loss debit, without double-counting the parent-reallocated share.

An explicit ecological non-extraction mandate overriding parent reassignment (Option B) is reserved for future explicit constitutional authorization and is not conferred automatically by an ordinary continuity exception.

## 3. Tree-wide loss conflict resolution and non-preservation funding safeguard

Enforces Amendment 4 §§2.4 and 3 without premature pruning or safeguard gaps:

- **Tree-wide loss ceilings (Amendment 4 §3).** Individual order admissibility is checked first, while group-level loss ceiling comparisons and mixed-ceiling disagreement checks run only after all otherwise feasible uses across the entire tree are assembled against the opening balance. Grouping branches under a compatible ordinary parent order never splits a shared loss or leaves an ungrouped peer in force.
- **Non-preservation funding eligibility (Amendment 4 §2.4).** Before any commit at any tier (root or intermediate), the settlement safeguard independently recomputes ordinary supply remaining after preservation, Rule B refill, and storage deposits (`max(0, ordinary - preservation_paid - refill - deposit)`), refuses any commit where operating or surplus service exceeds that remainder or is nonzero during a preservation shortfall, and validates actual reserve draw and exception harvest bounds separately from total harvest.

## Certification status

This amendment defines v0.19. Stage F remains uncertified pending independent verification of v0.19 before advancing to Stage G.

## 4. Prospective clarification of §2 for v0.20

> Where multiple lawful attributions are consistent with physical conservation, transfers shall be attributed within the lowest common jurisdiction capable of accounting for them, before attribution passes to a higher jurisdiction. No attribution shall create authority that did not otherwise exist.

For rounds settled under v0.20, the final awards against the automatic division determine the transfer and withholding amounts. This supersedes the standalone-order subtraction in §2. Each transferred unit must have a distinct recipient gain. The existing independent review, displacement and authorization requirements remain in force. Earlier rounds remain closed. Certification for Stage G remains on hold pending independent review of v0.20.

## 5. Causal independence of review (approved 18 December 2026, built in v0.21)

> **No participant in a governing decision may review, approve retrospectively, or close a case concerning a deprivation whose occurrence, magnitude, or disposition that decision materially contributed to, regardless of the jurisdiction in which the deprivation occurred or the loss against which it was charged.**
>
> **A zero accounting debit shall confer no exemption from this requirement.**

Section 5 applies to rounds settled under v0.21 and later. It changes who may review. It changes no award, transfer, withholding or loss debit, and the physical accounting of §4 stands as built in v0.20. Earlier rounds remain closed.

### 5.1 Material contribution

An order materially contributes when, for at least one subset of the other orders in force during the relevant round, its inclusion causes, increases, or converts into withholding the specific deprivation under review.

- The round is settled again with and without the order, for each subset of the other orders in force, from the same automatic division and the same opening balances. The order contributes if, in any one of those comparisons, the claimant's cut is larger with it, or more of the cut falls in the disposition under review (withheld or transferred).
- Two orders that are each sufficient both contribute. Removing either one alone would show no change, so one-at-a-time removal is not the test.
- An order whose inclusion only ever reduces or removes the deprivation does not contribute, and its panel stays eligible.
- An order that changes whether another order takes effect contributes to what that order then does.

### 5.2 Scope and computational limit

- The inquiry covers the specific deprivation and the orders in force during the relevant round. An order is in force when it is active and individually admissible in that round.
- Pilot limit: 12 orders in force, which permits 4,096 cached settlement configurations.
- Above the limit no finding is attempted. Every order in force is treated as contributing, and the case is marked for escalation to a body with no part in any of them. A computational limit never establishes a presumption of independence.
- An order may be left out of the inquiry as unrelated only on a demonstration that it cannot affect the deprivation through shared supply. v0.21 leaves none out.

### 5.3 No eligible panel

Where the exclusions leave too few eligible members to form a panel, nobody is authorized. The existing fallback applies: once the review is overdue, every order behind the case waits, the automatic division returns, and the case stays open for an independent panel. Settled rounds, standing, recognized preservation and ecological boundaries are unaffected. Panel exhaustion never authorizes self-review.

### 5.4 Ledger separation

For each deprivation under review the ledger records three things independently:

- **Accounting jurisdiction.** Where the transfer or withholding was recorded, under which order, and against which loss.
- **Materially contributing orders.** The decisions that produced the outcome, whatever they were charged.
- **Review exclusions.** Everyone who is consequently ineligible to adjudicate it.

Each causal finding keeps the pair of settlements that shows it, so the determination can be reproduced.

### 5.5 Relation to sections 1 and 2

Section 5 adds to the exclusions of §§1 and 2 and removes none. A panel whose order overlaps a claimant's reduction in the same round remains barred under §1 even where the subset test does not name its order.

Certification for Stage G remains on hold pending independent review of v0.21.

## 6. Prospective implementation of §5 in v0.22

The provisions below apply to new rounds. They preserve the earlier review exclusions and the original suspension deadlines.

### 6.1 Scope of the inquiry

An order must survive settlement on its own, including physical attribution and the final debit check, before it counts toward the twelve-order limit. The inquiry retains orders that qualify individually even when a joint decision refers them. A rejected order gives its panel no causal status, cannot increase the count and cannot by itself bar review.

The live division and its subset comparisons start with the same opening protections. Under Amendment 4 §3 an exhausted ceiling still constrains the same loss and claimant at higher tiers. That protection persists separately from the rejected order. A missing approval conveys no such limit. The protection cannot migrate to another claimant.

### 6.2 Reasons for exclusion

Keep the full review bar in case acts and review exclusions. Record three sorted, disjoint sets of order identifiers for each case in each round.

- `contributing_orders` lists orders supported by a witness from a completed, non-escalated determination.
- `overlap_excluded_orders` lists the remaining orders barred solely under §1.
- `precautionary_orders` lists orders excluded because the inquiry exceeded its limit. In a wholly escalated inquiry the first two sets are empty.

Preserve the original determination format, including the conservative list in an escalated finding. Only witnesses support a causal conclusion. Record stakes at application in the case history. Use that round's participant snapshot in the ledger and recheck current interests when a review takes place.

### 6.3 Panel exhaustion and timing

On confirmation that the authorized roster lacks an independent quorum, escalate immediately. Nobody may review their own case. A referral does not restart or advance the suspension clock. Ordinary reallocation cuts must be reviewed before the next round. Exception cuts have one additional round. Overdue orders wait under Amendment 3 §§4 and 6. Prior settlements stand.

Before deployment the host must designate an independent recipient, send the referral immediately, obtain and log acknowledgment and monitor the original deadline. These operational responsibilities remain outside the engine. Certification for Stage G remains on hold.
