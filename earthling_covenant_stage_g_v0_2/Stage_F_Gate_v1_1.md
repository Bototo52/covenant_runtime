# Earthling Covenant | Stage F gate v1.1 (frozen)

**Status.** Frozen 17 December 2026. Sal approved Rules A and B as gate v1, then approved the Rule A amendment below the same day. Later changes need a new version and fresh approval.

**Changed since v1.** Rule A now measures its quarter on the remaining need or the maximum flow, whichever is smaller. SF05f tests it. Nothing else changed.

This file combines the architecture note, the gate review and the policy review into one gate. It contains no Stage F code and certifies nothing.

**Question under test.** What is the least restrictive cross-scale coupling that preserves ecological viability and continuity while maximizing sustainable agency?

For this pilot the terms are measured as follows:

- **Viability:** no harvest takes shared stock below its floor.
- **Continuity:** recognized preservation left unmet, in total and in the worst round.
- **Agency:** operating and discretionary service delivered. This is a proxy for agency, not a measure of it.
- **Scope:** results hold only for the disturbance set in SF10b. Children are described as *locally compliant*. Alignment is not tested.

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
| **SF05a** Reserve emergency | H = 0, reserve 3, two P2 claims: 1.5 each, deposit deferred, reserve debited once. | A deposit blocks the draw, or the gap is erased. |
| **SF05b** Partial delivery | S = 25, B = 0, P = 4: deliver 59/19 (about 3.11), next opening exactly 26, full preservation in round 2. S = 21: deliver 1. S at or below 20: no live harvest. | Deliver zero. Separately: deliver everything that replaces itself. |
| **SF05c** Stall | S = 76/3: full preservation is delivered and stock stays at 76/3. If stock is below 60 and did not rise, raise a stall flag for the panel. | Report the round as normal recovery. |
| **SF05d** Refill | A spent reserve returns to 16 under full demand, and stops there. | Deposits come only from unused harvest. |
| **SF05e** Standing shortage | Recognized P of 8 exceeds maximum flow. Report one standing shortage, not a new emergency each round. | The shortage is hidden or repeatedly reopened. |
| **SF05f** Need above maximum flow | Recognized need of 8, 12, 20 or 30. At S = 25 deliver 45/19 (about 2.37), at S = 40 deliver 70/17 (about 4.12). Stock rises by 15/8 each time. No later round delivers zero. | The rise is measured on the whole need, as in v1. |
| **SF06** Breach reporting | Floor 20, opening 25. Use 7: 18 then 21.375, a recovered dip. Use 9: 16 then 19, a breach at both points. Flag each point separately, at child and parent. | Only closing stock is sampled. |
| **SF07** Isolation | A's suspension or quarantine leaves B's standing and preservation intact. Two P2 O1 W3 claims with A suspended: (3, 4.5) at supply 7.5 saves 0; (3, 6) at supply 11 saves 2. A's pending case does not stop B's round. | All withheld units are counted as saved. Separately: a pending case freezes the tree. |
| **SF08** Three tiers | Leaves 2 and 3 plus intermediate 1 need 6 from the root. Adding or removing a transparent middle node changes no award. Scaling every quantity by 1/10 or 10 leaves service fractions and event times unchanged. | Intermediate totals are charged on top of their leaves. |
| **SF09** Ledger | The parent binds sorted child digests, path, topology version, round and decisions. Recompute from the leaves against an external checkpoint. | Only the stored parent digest is checked. |
| **SF10a** Atomic commit | Interrupt after each child, after the reserve move, around root publication and on retry. The result is the whole old state or the whole new state. | A child publishes before the parent commits. |
| **SF10b** Matched shocks | Identical shocks and opening assets for every arm. Run the policy review's 114 schedules plus 72 with shocks 5, 10, 20, 40, 80 and 200 rounds apart. Include reserve-last as an arm. | Shocks are redrawn per arm, or one arm gets extra assets. |

**Nonblocking research.** SF11 tests whether a parent allocation change alters a child's work budget and then its next action. It is a budget proxy and supports no claim about cognition.

## What the current evidence does not show

The figures come from one shared stock, two identical children, deterministic demand and selected shocks. They give no probabilities. Rule A assumes regrowth is known. If it is only estimated, use a cautious lower estimate. The quarter and the 1-unit refill are pilot settings that worked in these tests, not optimal values.
