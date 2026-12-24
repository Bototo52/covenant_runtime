# Stage F v0.18 | Independent release review

**Hold certification before Stage G.** The candidate fixes the previously supplied cases. A fresh three-branch test still changes a claimant's preservation merely because two other orders are grouped under an ordinary parent instruction. A separate fault-injection test shows that the settlement safeguard can approve the wrong use of a preservation exception. A third test identifies a gap in review independence that deserves an explicit ruling.

I authored the earlier settlement supplement and reviewed this build independently of the v0.18 implementation. I tested the uploaded release under Python 3.12.16. The original ZIP is unchanged. Diagnostic changes ran only in disposable copies.

## 1. One loss is still decided in separate groups

**Blocking under Gate v1.3 Decision 3 and Amendment 4 §3.** This requires only public round and panel operations. No fault switch or injected change is involved.

A and B sit under an intermediate holon. C sits alongside it at the root. Each normally receives one unit. Each has an exception that would lower its payment to 0.8 against the same registered loss. The first use has already charged 0.6. The ceiling is 1. Each new debit of 0.2 is individually lawful. The three together would reach 1.2, so all three should be referred. The optional intermediate order is ordinary. When acting alone it leaves the automatic payments unchanged after redistribution.

| Round 3 on v0.18 | A | B | C | Cumulative charge | Referred |
|---|---:|---:|---:|---:|---|
| Three exceptions | 1 | 1 | 1 | 0.6 | A, B, C |
| Same exceptions plus ordinary parent order | 1 | 1 | 0.8 | 0.8 | A, B |
| Required with that parent order | 1 | 1 | 1 | 0.6 | A, B, C |

The consequence is selective authority. C loses 0.2 even though the final charge remains below the ceiling. Reversing the filing order preserves the error. Rotating the outsider moves the cut to that branch.

The grid varied the grouping, the filing sequence, the ceiling, and which panel participated in a ceiling increase. The 144 rows are designed tests, not estimates of prevalence.

| Group | Runs | Mismatches |
|---|---:|---:|
| No intermediate order | 48 | 0 |
| Intermediate order, common ceiling | 60 | 24 |
| Intermediate order, mixed effective ceilings | 36 | 24 |
| All settings | 144 | 48 |

The common-ceiling failures occur at 0.9 and 1.0. At 1.1 and 1.2 the inner pair fits by itself and the engine correctly refers all three together. In the mixed cases, the error occurs when one of the two inner panels participated in the increase.

**Cause.** In `stage_f/orders.py`, `Orders._together` evaluates the inner group's joint ceiling before `Orders.settle` assembles the whole tree's proposed uses. Once A and B have been removed, C is the only order compared with the remaining balance. The same early removal can hide disagreement about a ceiling.

**Correction.** Keep individual admissibility checks. Assemble all otherwise feasible uses against the same opening balance before any group-level decision for a loss. Count overlapping units once. Refer all competing branches together and recompute. Preserve the compatible ordinary order. Keep the already-passing exact-limit and below-limit nested tests.

## 2. The settlement safeguard checks totals but misses eligibility

**Blocking safeguard gap under Amendment 4 §2.4.** The clean allocator behaved correctly. This finding requires a deliberately injected internal error, using the approach of the earlier guard tests.

At stock 21, the constrained commons has zero ordinary supply and a one-unit preservation exception. A needs two indivisible units. B has a verified discretionary request for one. The clean round pays neither. I then changed only B's internal surplus award from zero to one after allocation. The root and intermediate variants each committed the payment. The ledger verified, conservation held and the harvest was exactly one. Every harvested unit went to a use barred from this funding source.

**Correction.** Independently recompute the amount of ordinary supply still available for operating and discretionary service at each tier. Account for preservation, refill and deposits. Enforce the restriction during preservation shortfalls. Validate the actual use of reserve and exceptional supply separately from the harvest total. Refuse the whole commit if those checks fail. Add mutations removing the eligibility check and confining it to the root. The tests verify the unchanged checkpoint and successful clean retry once the guard exists.

## 3. Two panels can clear each other's reviews of the same cut

**Policy ruling recommended before sign-off.** Amendment 3 §4 bars people who took part in the decision under review. I recommend applying that bar to everyone who jointly imposed the same physical cut. The current implementation identifies contributors separately for each order record.

In a nested example, the intermediate and root panels direct identical withholding against one loss. Round 2 pays A 0.6 and B zero. A single 0.4 debit is recorded. Both orders continue through round 4. I varied only who reviewed round 2.

| Review arrangement | Round 2 reviews | B in round 4 | Cumulative use after round 4 |
|---|---|---:|---:|
| No review | Open | 0.5 | 0.8 |
| Each panel reviews itself | Both refused | 0.5 | 0.8 |
| Panels review one another | Both accepted | 0 | 1.2 |
| Independent reviewers | Both accepted | 0 | 1.2 |

The two panels can obtain the same continuation as an independent review without a single outside reviewer. This occurs through normal public methods. In `HolonTree._prepare`, each WITHHELD case records its own order. `complete_review` derives exclusions from that case. A reviewer who helped cause the same physical cut through the other order is therefore absent from the exclusion list.

**Proposed clarification.** When multiple decisions jointly reduce the same claimant's preservation in the same episode, every review covering the overlapping reduction must exclude all participants in those decisions. Preserve each decision's own accountability and deadline. Sharing a loss ID alone is insufficient to establish joint responsibility. An independent panel can still resolve the case.

## 4. The release's disclosed parent reassignment case

I reproduced the open example. A and B begin at 0.75 each. A's exception alone leaves 0.25 unused at the root. With the parent instruction, A receives 0.5 and B receives 1. The root extracts the full 1.5 and the exception still charges 0.25. This is a policy choice expressly reserved by Amendment 4.

My recommendation is to record the actual destination at each tier. The parent's order alone produces the same awards in this example. Treat the passed-on 0.25 as a parent reallocation at the shared tier, retain the claimant's gap and expedited review, and give the child exception no additional debit for a reduction that the parent order already causes on its own. If the panel's purpose requires actual non-extraction, a conflicting parent instruction should be referred before settlement. A unit cannot be both consumed and reserved at the same commons.

## Diagnostic controls

The included `control.py` makes three small changes in a temporary copy only. It defers the joint ceiling comparison, checks non-preservation funding, and extends the panel exclusion for the shared-cut fixture. The 144-row grid then had zero mismatches. All 12 new methods, the 13 earlier supplemental methods and eight earlier shared-supply methods passed on that copy. This establishes test sensitivity. The changes have not been qualified as a candidate release. Partial overlaps, alternative funding policies and review deadlines require separate treatment.

## Release verification

Candidate `earthling_covenant_stage_f_v0_18.zip` · 533,022 bytes · 227 regular files

SHA-256 `8e5f0461dc0469997c22db80ee98b96d3bfebf8054f5beda5112b5a236860ab7`

| Check | Result on the supplied release |
|---|---|
| Archive | 226/226 manifest hashes, no missing, extra or duplicate files. All seven nested manifests match. |
| Prior review kits | All 55 files in the four relevant external review and test archives match the bundled copies. |
| Kernel | 36/36 files matched the original Stage E v0.3 ZIP after the README rename. Stage E acceptance 11/11, 11 switches and 30 combined adversarial, review and follow-up checks passed. |
| Gate history | Gates v1 through v1.3 and Amendments 1 and 2 match v0.16. Amendment 3 differs from v0.16 as expected for the adopted cross-tier protection. I had no original v0.17 ZIP to verify the claimed byte identity against that release. |
| Stage F | 24/24 acceptance cases, 37/37 intended catches and 37 neutralized passes. Combined unit run 399/399. |
| Separate reruns | The 13 external v0.18 tests passed, as did the eight earlier shared-supply tests, nine v0.17 tests, and both filing sequences for all 48 earlier paired settings. The release's nine additional checks passed too. Some tests overlap the 399. |
| Earlier reviews | v0.14 to v0.16 checks passed. Five historical CSVs regenerated byte for byte, including the 546 comparison rows and 165 rotation rows. The v0.2 script retained its single documented disagreement over partial recognition. |
| Ecological comparisons | The table and 186-schedule CSV regenerated byte for byte. The v0.2 oracle checked 1,488 rows across eight arms. |
| Source mutations | Replayed all 223 edits individually against their named tests or acceptance script in fresh copies. 205 unit failures, 4 acceptance catches, 14 test errors. This targeted replay uses the supplied detection map. I did not rerun the slow unguided search. |
| Generated histories | 3,000 order trees, 3,000 paired competition searches and 4,000 role histories reported zero broken rules. Both aggregate logs matched byte for byte. The competition generator uses one root. It does not exercise the extra intermediate order in section 1. |

## Release decision

Keep the v0.18 archive as the regression baseline. For v0.19, resolve loss-wide conflicts across the whole tree, enforce funding eligibility independently, and settle who may review a jointly imposed cut. Preserve the passing earlier checks and add the new cases to the blocking suite. Rerun the source mutations with separate counts for assertion catches and test errors. Have another reviewer check the implementation and the proposed review rule before Stage G.
