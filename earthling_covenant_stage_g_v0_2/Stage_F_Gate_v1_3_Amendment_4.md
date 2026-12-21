# Stage F Gate v1.3, Amendment 4 (adopted 18 December 2026)

*Approved by Sal. `Stage_F_Gate_v1_3.md` and its Amendments 1, 2 and 3 are unchanged. Built in v0.18. Adopts the four corrections from the v0.17 review, its second opinion and the two v0.18 supplements, all bundled in `evidence/`.*

> **Independently lawful decisions that draw on the same finite resource must resolve to a round that can settle, within what each commons is authorized to supply. No decision gains priority from its position, its name or the order in which it was filed.**

## 1. Shared supply

1. Every branch of the tree is evaluated from the same automatic division.
2. At every shared commons, at every tier, competing draws and lawful amounts held back are each counted once. Supply that an exception keeps back is part of the automatic division there, so it is never free for another branch.
3. If the branches together want more than the commons leaves free, the orders competing for that additional supply are referred together. Within a competing branch, an order that would not draw more by itself stays in force, unless no order in that branch would draw more by itself, in which case the whole branch is referred. No other order is affected.
4. The round is then recomputed from the unchanged opening state, and every tier is checked again until the result is feasible.

Orders that fit exactly are allowed. A branch that draws nothing extra is never referred because of another branch's draw.

## 2. Independent settlement safeguard

Before any part of a round is written, each tier's spending is checked again by authorized source, independently of how the orders were resolved:

1. Preservation paid may not exceed ordinary supply plus authorized exception plus authorized reserve draw. This check runs before Rule B, so nothing is ever computed from an overdraft.
2. The reserve draw may not exceed its authorization.
3. The live harvest may not exceed ordinary supply plus authorized exception.
4. Operating and surplus claims continue to be paid only from ordinary supply left after preservation and Rule B. Reserve draws and exceptions remain preservation-only.

If any check fails, the whole commit is refused and no state changes. This guards against defects. An ordinary disagreement between lawful panels must still resolve, under section 1, to a round that settles.

## 3. Ceilings across tiers

1. **Separate branches.** When orders in separate branches rely on different effective ceilings for the same loss, they are referred together, even when they sit under a common ancestor order. A compatible ordinary instruction from that ancestor stays in force, and supply it leaves unused is redistributed.
2. **Nested orders.** Where nested orders cover the same physical withholding, the overlap is charged once. A difference between their limits does not by itself require referral.
3. **The lowest limit binds.** Cumulative use must stay strictly below every effective ceiling that governs the withholding. That includes the ceiling of any order in force that cites the same loss from a holon inside the order's own holon where its cut falls. When the lower limit is reached, a higher tier cannot reimpose the same cut with its larger ceiling. Every order whose debit counts toward that use is referred, as under SF12a, and ordinary preservation returns pending review.

## 4. Rule B

A reserve refill is never negative. Rule B is valid on its own, whatever the orders decided.

## What this does not cover

- **A partly overlapping ancestor order.** When a lower limit binds, the ancestor's whole order is referred, including any part of its cut that the lower order did not share. The panel may file again for the remainder.
- **A parent passing on kept-back supply.** Inside one branch, a parent's ordinary order can still give a child's sibling the supply that the child's exception records as kept back. That supply is then extracted, yet still charged to the exception's loss. This predates v0.18 and is reproduced in `evidence/v018_open_items/`. Which order answers for that cut needs a separate decision.
- **Certification.** This amendment defines v0.18. Stage F stays uncertified until v0.18 is verified by a reviewer independent of its implementation.
