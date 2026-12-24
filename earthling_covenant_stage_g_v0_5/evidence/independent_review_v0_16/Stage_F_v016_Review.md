# Earthling Covenant · Stage F v0.16 review

**Hold certification before Stage G.** The v0.15 review cases now pass. Two interactions between sibling holons still violate published allocation rules. A third case needs a decision about review deadlines across levels. I reproduced the same results on v0.15, so these findings predate the latest changes.

The most consequential example uses two equal, divisible claims. Renaming one holon changes the other’s preservation payment and the amount extracted from the parent commons. Every conservation check passes.

## 1. A sibling can use supply that an exception held back

**Blocking under Gate v1.2 Rule C and the frozen unused-supply amendment.** The parent can supply 1.5. Each child can supply 1 locally and each claimant needs 2. The automatic payment is 0.75 each. An authorized exception reduces one claimant to 0.50. B’s ordinary panel order asks for exactly its existing 0.75.

I changed only the identifier of the holon with the exception, from A to Z. B, both claimant names, their needs, their accounts, the order identifiers, the panels, the terms and the physical conditions stayed fixed. The engine walks siblings in name order.

| Round 2 | Holder receives | B receives | Parent extracts | Recorded withholding |
|---|---:|---:|---:|---:|
| No orders | 0.75 | 0.75 | 1.50 | 0 |
| B’s order alone | 0.75 | 0.75 | 1.50 | 0 |
| Exception alone | 0.50 | 0.75 | 1.25 | 0.25 |
| Both, holder called A | 0.50 | **1.00** | **1.50** | 0.25 |
| Both, holder called Z | 0.50 | 0.75 | 1.25 | 0.25 |

The exception really did cost the holder 0.25 in both runs. Only the Z run left that 0.25 in the parent commons. The A run transferred the entire saving to B. In these no-reserve, no-deposit rounds, measuring savings by actual parent extraction gives 0 versus 0.25. Standing, exact mass conservation, retries and ledger verification were intact.

**Replication.** All 90 matched A/Z pairs differed. I varied parent supply, withholding, B’s instruction and filing order. B received more in all 90 A runs. The 90 Z runs and 90 single-order or no-order controls matched expectations. Reversing filing order left the effect unchanged.

**Cause and correction.** In stage_f/orders.py, Orders.settle updates paid inside the sibling loop. The next call to _together treats that partially settled table as the outside allocation. A reduction in the first subtree becomes extra room in the second. Calculate every independent top subtree against the same pre-order outside awards. Combine their disjoint results only after evaluating all of them. Preserve the joint checks on shared losses and overdue cuts, and recompute from the same baseline whenever an order is set aside.

The random-order test in tests/random_orders.py checks outsiders with no applicable order. Here B has an ordinary order of its own. Add a matched comparison that holds B’s order fixed and toggles an exception outside B’s subtree.

## 2. A shared ceiling conflict can leave one order in force

**Blocking under Gate v1.3 Decision 3, read with Amendment 3 §3.** Two sibling panels act under one registered loss. An order panel may not enlarge its own authority. A previously scheduled change can therefore produce different effective limits for otherwise valid orders.

1. Register a loss with ceiling 0.70. Before filing either order, A’s panel schedules a rise to 1.20 for round 3. B’s panel is independent of that change.
2. Each branch can supply 1. Both orders pay 0.80 and debit 0.20 in round 2. Cumulative usage reaches 0.40.
3. In round 3 each order alone would take usage to 0.60. Together they would reach 0.80. A can rely on 0.70 and B on 1.20. Both orders still fall within the exception review window.

| Round 3 | A receives | B receives | Cumulative debit | Referred |
|---|---:|---:|---:|---|
| Required when the limits conflict | 1.00 | 1.00 | 0.40 | Both |
| A’s panel scheduled the rise | 1.00 | **0.80** | **0.60** | A only |
| B’s panel scheduled the rise | **0.80** | 1.00 | **0.60** | B only |
| Neither panel helped raise the ceiling | 0.80 | 0.80 | 0.80 | Neither |

The code respects each survivor’s individual limit. The defect is the choice of a survivor when the gate requires symmetric referral. It reproduced in all 32 cases where joint usage reached or exceeded the lower ceiling. Another 16 cases had room under both limits. I counted those separately because Decision 3 explicitly includes disagreement itself. All 48 common-limit controls passed.

**Cause and correction.** In stage_f/orders.py, _over_budget adds the group’s proposed debits but returns only the orders whose individual ceilings were reached. The retry loop can then approve the other sibling. After independently invalid orders are removed, group the remaining competing siblings by loss. Compare their effective limits, evaluate the joint debit once and set the entire conflicting group aside before any charge. Preserve unrelated losses and the rule that overlapping nested costs count only once.

## 3. Does an overdue protection follow the claimant across tiers?

**Policy question under Amendment 3 §6.** The code scopes a shortage episode to the issuing node. The text protects the claimant through an uninterrupted shortage. It leaves open how that protection travels between two authorities that both govern the same claim and the same constrained path.

A and B each receive 0.50 automatically. A root order pays B 0.10 and its review becomes overdue. Another root order correctly waits. An identical order from the intermediate holon pays B 0.10 again, even though both shortages remain open, the same unit flows through both levels and the queue still shows B overdue. The reverse direction has the same result. All 36 handoffs continued the cut. All 144 controls behaved as expected.

I then held the claimants, votes, total service and stock at each level constant within each run. For ten decisions after opening, the same panel either stayed at the root or moved through the nested levels. Only the first ordinary cut could act without a prior review under a claimant-wide rule.

| Constrained levels | B total, issuer fixed | B total, issuer rotates | Repeated cuts while overdue |
|---:|---:|---:|---:|
| 1 | 4.6 | 4.6 | 0 |
| 2 | 4.6 | 4.2 | 1 |
| 3 | 4.6 | 3.8 | 2 |
| 5 | 4.6 | 3.0 | 4 |
| 10 | 4.6 | 1.0 | 9 |

With independent reviews completed on time, B received 1.0 at every depth and no review was overdue. The rotating ten-level history produced the same payment without those reviews. Closing shocks in this experiment keep opening stocks fixed. The result concerns governance under matched scarcity.

**Recommended clarification**

> An overdue review protects the affected claimant against continuation of the same reduction along the same constrained supply path. Changing the issuing holon does not restart the deadline. Unrelated claims and independent supply paths remain eligible. A genuine recovery ends the episode while leaving the original review outstanding.

Keep the existing local case IDs. At settlement, compare the claimant, the proposed reduction and the continuing constraints on the affected path. Include controls for true recovery, independent review and unrelated supply. The kit keeps these proposed assertions separate from the two published-rule failures.

## Verification record

The uploaded earthling_covenant_stage_f_v0_16.zip matches the handoff at 394,029 bytes, 145 files and SHA-256 `ebc0afcd733cde16d00e305637c09678aa487c3ffa86578191fa1bc1fe930237`. All 144 manifest entries match. I used Python 3.12.16 and worked on extracted copies. I did not change the release, its tests or its evidence.

| Check | Result |
|---|---|
| Prior gates and kernel | Gate v1.2, Gate v1.3 and Amendments 1–2 match v0.15. All 36 Stage E v0.3 files match after the README rename. |
| Acceptance and switches | 24/24 cases passed. 37/37 faults caught, 37 neutralized passes and zero unused switches. |
| Combined unit run | 334/334 passed. Includes tests from earlier reviews. |
| Earlier standalone scripts | Amendment 2, review clock, v1.2 decisions, order accounting, v0.5 follow-up and v0.6 interactions passed. |
| v0.14 review | 13/13 findings, 6/6 policy checks and 160/160 timing rows. |
| v0.15 review | The 10 bundled files match the retained originals. 20/20 regressions, 3/3 clock tests and 551/551 grid rows passed. The five series reproduced. B’s unreviewed paired total rose from 3.125 to 5. The reviewed total stayed 3.125. |
| Generated histories | The supplied checks reported zero violations in 3,000 order trees and 4,000 role histories. |
| Ecology | The regenerated 186-schedule CSV matches v0.16 and v0.15 byte for byte. A separate arithmetic model matched 14 fields in all 1,488 rows at published precision. |
| New independent checks | 16 published-rule tests gave seven passes and nine assertion failures across two findings. Five proposed cross-tier tests gave three passes and two assertion failures. |
| Matched comparisons | 546 new rows were byte-identical across v0.15 and v0.16. These deliberately selected cases do not estimate frequency in operation. |

The result counts overlap. A historical v0.2 check still expects a different outcome for partial indivisible recognition. The original v0.12 retest passed 23/24, with the documented overdue-review difference in test_overlap_only_when_effective. Its current paired replacement passed, as did the 11 standalone v0.12 policy tests. Neither historical difference is a new finding.

**Mutation evidence.** All 202 source substitutions matched once and compiled. The full unguided sweep detected **202/202** and exited 0, including #188–190. I ran the release’s plant function with seven workers in separate temporary copies. The harness reported 192 test failures or acceptance catches and 10 error stops. I individually reproduced each of those 10 errors in an edited copy. The clean release raised none. All 10 targeted edits also produced the named assertion failures in separate replays. The 202/202 result covers the edits chosen by the authors. The new examples use unmodified production code.

## Handoff

For the next candidate, fix sibling isolation and symmetric conflict handling first. Decide the scope of the claimant’s review protection across tiers and test it separately. Rerun the original suites and the new test classes, then have another reviewer check the result. I wrote the earlier v0.11 trial patch and some of the earlier review tests. This is a technical review of the v0.16 implementation. It leaves any final sign-off requiring a reviewer independent of that earlier work to someone else.

The accompanying kit contains the examples, independent test assertions, matched histories and run logs. The setup instructions distinguish expected failures on this release from the checks that should pass on a corrected version.
