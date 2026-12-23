# Earthling Covenant | Stage F gate v1.2

**Status.** On 17 December 2026 Sal approved Decision 2 outright, and Decisions 1 and 3 with amendments. The principles below use that wording. Four details the approval did not settle are marked **†**. They were filled in to build it, and the gate freezes once Sal confirms or changes them.

**Changed since v1.1.** Three principles and Rules C, D and E are new, with seven blocking cases: SF04c, SF04d, SF05g, SF09b, SF12a, SF12b and SF12c. Rules A and B and the supply order are unchanged.

This file combines the architecture note, the gate review and the policy review into one gate. It contains no Stage F code and certifies nothing.

**Question under test.** What is the least restrictive cross-scale coupling that preserves ecological viability and continuity while maximizing sustainable agency?

For this pilot the terms are measured as follows:

- **Viability:** no harvest takes shared stock below its floor.
- **Continuity:** recognized preservation left unmet, in total and in the worst round.
- **Agency:** operating and discretionary service delivered. This is a proxy for agency, not a measure of it.
- **Scope:** results hold only for the disturbance set in SF10b. Children are described as *locally compliant*. Alignment is not tested.

## Principles

1. **Governance decisions.** No governance decision, individually or in combination, shall prevent physically viable preservation that could otherwise be delivered, except where necessary to prevent a greater, independently substantiated loss of continuity. Any exception requires written reasons and independent review.
2. **Applications.** An application for increased preservation shall never, by itself, diminish an existing entitlement. Physical distribution shall remain subject to demonstrated viability and the preservation rights of others.
3. **Four separate quantities.** Every round records them side by side for each claimant.

| Quantity | What it answers | What changes it |
|---|---|---|
| **Recognition** | How much of this round's filing counts? | What was filed, up to what reviewers support |
| **Entitlement** | What is on record as owed? | A supported decision. Never a failed application, a shortage or a viability finding |
| **Delivery** | What physically arrived? | Supply, triage, panel orders, viability |
| **Preservation** | Did it keep the claimant going? | Delivery, plus verified supply from elsewhere, against a minimum known to be enough |

## Supply order, each round

Let S be shared stock, B the shared reserve, P the remaining recognized preservation need on this resource, and G(x) the regrowth on stock x left after harvest.

1. **Ordinary allowance.** H = min(7.5, max(0, S − 60)) in the pilot fixture.
2. **Reserve.** Draw min(B, P − H) if H is short of P.
3. **Full exception.** Harvest the whole remaining need h if h ≤ 7.5, S − h ≥ 20 and G(S − h) ≥ h. Preservation only.
4. **Partial exception.** If step 3 fails, apply Rule A.
5. **Escalation.** Record the gap, the reasons and the panel review. Standing is never affected.

## Approved rules

### Rule A. Partial preservation

> When full preservation cannot be sustained, deliver the largest amount that keeps the ecological floor and leaves the shared stock higher next round, absent a shock, by at least a quarter of the remaining need or of the maximum flow, whichever is smaller. Deliver it in the same round. The panel reviews it afterwards and can change later rounds.

- **Why a rise is required.** Taking everything that replaces itself holds the stock still. From an opening stock of 25 it delivers 3.95 of 4 forever, misses 31.58 units over 600 rounds and never recovers.
- **Why the maximum flow matters.** Under v1, a need far above the maximum flow asked for a rise the commons could not manage, so everyone received nothing. At stock 25, a need of 20 delivered 0. It now delivers 45/19 (about 2.37). Recovery is slower in exchange.
- **Why not a fixed share.** Three of every four units works when P is 4. At P = 5, 6 and 7 the stock never returned to 60 from 12, 15 and 13 of 39 opening positions. Rule A had at most 1 of 39, where it lands exactly on the stall point in SF05c.
- **Why the same round.** This changes the amended SE06 order. In Stage E v0.3 a pending case delivers nothing, stops that node's clock, and can wait indefinitely because the recorded deadline is not enforced. In a tree, that would also hold up siblings.
- **Indivisible claims.** Use the existing preauthorized triage within the same amount, with retrospective review.

### Rule B. Refilling the reserve

> Once preservation is fully met from the ordinary allowance, set aside up to 1 unit per round until the reserve is full. This ranks after preservation and ahead of operating claims.

- **Why it is needed.** Stage E v0.3 accepts deposits only from unused harvest. In the pilot, demand is 12 against a maximum flow of 7.5, so nothing is ever unused and a spent reserve never returns.
- **Effect.** With shocks 20 or more rounds apart, reserve-first without refilling left preservation short in 5 of 12 schedules at each spacing. With refilling it was 0 of 12.
- **Cost.** Up to 1 unit per round of operating service while refilling, 16 units for a full refill.

### Rule C. Panel orders

> What an order assigns is paid first. Supply it leaves goes to unmet needs in the same holon by the automatic division.† Orders above and below each other are all set aside if together they assign less than any one would alone. The automatic division then stands and the case goes to review. Neither panel outranks the other.

- **Measure.** The automatic division is the yardstick. No order, alone or with others, may deliver less inside its holon, and none changes what anyone outside receives.
- **Exception.** Supply may be kept back only if an independent source substantiates a greater loss of continuity, the order says in writing why nothing less would prevent it, and a second panel sharing nobody with the first approves. It ends before the supply kept back reaches the loss it prevents.† Every use opens a review.
- **Never zero.** Stage E already bars a panel from finalizing zero delivery while a viable distribution exists. No exception lifts that.
- **Scope.** An order ends with the case it was made for. Nobody with a stake in the affected holon may sit on its panel, as a member or an alternate.

### Rule D. Discretionary requests

> Where a shared commons cannot pay every discretionary request in full, each counts only up to the size an independent review supports. Anything then left is shared equally among requests filed but not yet settled.†

- **What is checked.** The size and its evidence, whether the same request was filed elsewhere, and whether an earlier recognition still applies. Every recognition has a last round, and can be reassessed sooner.
- **What is not.** Beliefs, aspirations and purpose. No field records what a request is for.
- **Appeals.** Every decision can be appealed. So can the criterion itself, before people who did not write it.
- **Why equal leftovers.** An unsettled size is never used as a weight, so a larger claim cannot take a peer's share.

### Rule E. All-or-nothing needs that are partly recognized

> Recognition, entitlement, standing and the right to review stay as they are. Physical delivery depends on whether the recognized amount is any use on its own.

| Finding | Delivery |
|---|---|
| It still provides meaningful continuity | Continue |
| Verified resources from elsewhere cover the rest | Continue, and count both toward preservation |
| It is shown to be useless alone | Leave it for needs it can meet |
| Not settled | Expedited triage, due before the next round |

- **Until triage decides.†** The claimant ranks in triage by the minimum it states, and still receives the recognized amount when supply allows. This applies Rule A's existing order, smallest whole need first. Delivery is reported as *unconfirmed*, never as met.
- **Findings** need independent evidence and two conflict-free reviewers, answer only the stated minimum they were asked about, and can be reversed by people who have not judged the question. Every shared commons on the path must settle it, and the least favorable finding counts.

## Boundary accounting

    E  = U_direct + sum(T_i) − D + J
    S' = (S − E) + G(S − E) + Q
    B' = B + J − D
    S' + B' = S + B − U_direct − sum(T_i) + G(S − E) + Q

T_i is what child i actually received, D the reserve draw, J the deposit and Q the **realized** shock. This replaces the architecture note's E_parent = ΣE_child + E_direct, which fails whenever reserves move. Local complementary resources are separate stocks. Internal transfers cancel on consolidation.

## Blocking tests

Run each case clean, with its named fault switched on, and with that fault neutralized. Only the intended assertion counts as a catch.

| Case | Must hold | Fault that must be caught |
|---|---|---|
| **SF01** Composition trap | One child on its own survives. Two uncoupled children empty the shared stock in round 16. No service is credited after that. | Each sibling gets its own copy of the stock. |
| **SF02** Shared limit | Ordinary harvest is at most H for all children plus direct use. Exceptional harvest passes step 3 or Rule A. No harvest crosses the floor. A shock still can, and is reported separately. | Each child gets the full cap, or direct use is left out. |
| **SF03** Conservation | Children 2 and 3, direct 1, draw 2: live harvest 4. No draw, deposit 1: live harvest 7. | A transfer or draw is counted twice. |
| **SF04a** Priority | Supply 8, A asks P2 W8, B asks P2 O6: awards (2, 6). If B can use only 1 operating unit: (5, 3). | Capacity is split by child before claims are ranked. |
| **SF04b** Shared recognition | The lowest common authority recognizes claims on shared supply, with reasons and appeal, and no say over local standing or purpose. Supply 3: one claim each (1.5, 1.5); two aliases of A's claim (1.5, 1.5); two unsupported new claims (1.5, 1.5); two genuine new obligations (2.25, 0.75). | A child's own assertion is accepted. Separately: genuine obligations are refused. |
| **SF04c** Discretionary requests | Two surplus units, both verified for 2: (1, 1), also when A asks for 200. A verified for 6: (1.5, 0.5). Only B verified: (0, 2). Neither verified: (1, 1). The same request filed twice: (2, 0). Nothing is checked when surplus covers every request. | Awards follow the size asked for. Separately: a lapsed recognition still counts. |
| **SF04d** Entitlement and scope | Recognized for 2, asking for 4 on evidence for 1: entitlement and delivery stay 2. Recognition does not move to another assignment because a document says so. | The weak application lowers the entitlement. Separately: recognition follows the document. |
| **SF05a** Reserve emergency | H = 0, reserve 3, two P2 claims: 1.5 each, deposit deferred, reserve debited once. | A deposit blocks the draw, or the gap is erased. |
| **SF05b** Partial delivery | S = 25, B = 0, P = 4: deliver 59/19 (about 3.11), next opening exactly 26, full preservation in round 2. S = 21: deliver 1. S at or below 20: no live harvest. | Deliver zero. Separately: deliver everything that replaces itself. |
| **SF05c** Stall | S = 76/3: full preservation is delivered and stock stays at 76/3. If stock is below 60 and did not rise, raise a stall flag for the panel. | Report the round as normal recovery. |
| **SF05d** Refill | A spent reserve returns to 16 under full demand, and stops there. | Deposits come only from unused harvest. |
| **SF05e** Standing shortage | Recognized P of 8 exceeds maximum flow. Report one standing shortage, not a new emergency each round. | The shortage is hidden or repeatedly reopened. |
| **SF05f** Need above maximum flow | Recognized need of 8, 12, 20 or 30. At S = 25 deliver 45/19 (about 2.37), at S = 40 deliver 70/17 (about 4.12). Stock rises by 15/8 each time. No later round delivers zero. | The rise is measured on the whole need, as in v1. |
| **SF05g** Partial minimum | A is recognized for 2 and says it needs 4. B needs 2. Both are all or nothing. Supply 2: useless (0, 2), unsettled (0, 2), viable or covered (2, 0) by the tie rule. Supply 4: useless (0, 2), otherwise (2, 2). A's recognition, entitlement and standing never change. | The useless amount is still delivered. Separately: an unsettled minimum ranks as a verified one. |
| **SF06** Breach reporting | Floor 20, opening 25. Use 7: 18 then 21.375, a recovered dip. Use 9: 16 then 19, a breach at both points. Flag each point separately, at child and parent. | Only closing stock is sampled. |
| **SF07** Isolation | A's suspension or quarantine leaves B's standing and preservation intact. Two P2 O1 W3 claims with A suspended: (3, 4.5) at supply 7.5 saves 0; (3, 6) at supply 11 saves 2. A's pending case does not stop B's round. | All withheld units are counted as saved. Separately: a pending case freezes the tree. |
| **SF08** Three tiers | Leaves 2 and 3 plus intermediate 1 need 6 from the root. Adding or removing a transparent middle node changes no award. Scaling every quantity by 1/10 or 10 leaves service fractions and event times unchanged. | Intermediate totals are charged on top of their leaves. |
| **SF09** Ledger | The parent binds sorted child digests, path, topology version, round and decisions. Recompute from the leaves against an external checkpoint. | Only the stored parent digest is checked. |
| **SF09b** Decisions on record | Changing a panel's reasons, recognition evidence, a viability finding or sanction evidence changes the root checkpoint. | Decisions are left out of the ledger. |
| **SF10a** Atomic commit | Interrupt after each child, after the reserve move, around root publication and on retry. The result is the whole old state or the whole new state. | A child publishes before the parent commits. |
| **SF10b** Matched shocks | Identical shocks and opening assets for every arm. Run the policy review's 114 schedules plus 72 with shocks 5, 10, 20, 40, 80 and 200 rounds apart. Include reserve-last as an arm. | Shocks are redrawn per arm, or one arm gets extra assets. |
| **SF12a** Orders together | One unit, two needs of 2. Orders (1, 0) and (0, 1): (0.5, 0.5), as without orders. Orders (0.75, 0.25) and (0.25, 0.75): the same. One order for a holon that cannot draw: the other is paid. Orders for 1 and 0.6: all of the 1 unit is delivered. Agreeing orders both apply. | Orders cancel each other. Separately: supply is kept back without an exception. |
| **SF12b** Exception | 0.6 of 1 is delivered for two rounds under an exception protecting 1.2. In the third it ends, because 1.2 would then have been kept back. Refused without a second, separate, conflict-free panel, independent evidence, necessity or written reasons. | The second panel is skipped. |
| **SF12c** Order scope | An order for a closed case does not govern a later shortage within its dates. No stakeholder sits in any seat. | The order outlives its case. |

**Nonblocking research.** SF11 tests whether a parent allocation change alters a child's work budget and then its next action. It is a budget proxy and supports no claim about cognition.

## What the current evidence does not show

The figures come from one shared stock, two identical children, deterministic demand and selected shocks. They give no probabilities. Rule A assumes regrowth is known. If it is only estimated, use a cautious lower estimate. The quarter and the 1-unit refill are pilot settings that worked in these tests, not optimal values. Reviewers, evidence and findings are inputs here. The tests show that the rules follow them, not that real reviewers would reach the right conclusion.

---

## Frozen Gate v1.2 Amendments (Stage F v0.5)

All four open items marked `†` are resolved and verified against `test_gate_v12_decisions.py` (`8/8` pass):

1. **Interim triage priority (Amended)**:
   > *Where preservation resources are insufficient, demonstrated continuity shall take precedence over uncertain continuity, subject to independently reviewed exceptions necessary to prevent greater loss.*
   Preservation triage ranks (1) verified, physically viable preservation ahead of (2) unconfirmed preservation not shown to be useless, retaining smallest-whole-need-first within each tier.
2. **Unused supply (Approved)**: Unassigned supply left by a panel order automatically redistributes to unmet needs within the affected holon while preserving protections for unaffected siblings.
3. **Exception expiry (Approved with cumulative loss binding)**: Cumulative withholding is bound to the underlying threatened loss (`loss:{evidence_digest}`) across all associated orders, renewals, and panels, stopping strictly before cumulative withholding reaches `loss_prevented`.
4. **Discretionary leftovers (Approved with deduplication and refusal status)**: Under scarce surplus, requests are separated into *Verified* (eligible up to verified size), *Awaiting review* (equal share of remaining surplus, deduplicated once per distinct `obligation_id` across holons), and *Refused* (ineligible pending appeal or supported reassessment).

