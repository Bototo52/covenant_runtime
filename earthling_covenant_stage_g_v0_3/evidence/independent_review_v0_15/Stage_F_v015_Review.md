# Earthling Covenant · Stage F v0.15 technical review

**Hold certification before Stage G.** The four v0.14 retests pass. Two independently lawful orders can still repeat an overdue preservation cut when combined. A temporary sponsor can also close a pending review involving a round in which that person had a stake. I recommend clarifying one further point about the meaning of an unresolved shortage.

The review covers the uploaded v0.15 ZIP and Amendment 3 as packaged. I left the release and its evidence unchanged. I wrote the earlier v0.11 trial patch and some of the prior review tests. This review is independent of the v0.15 implementation work. A sign-off requiring someone independent of the earlier trial patch still needs a separate reviewer.

## 1. An overdue cut can continue through a pair of orders

**Blocking under Amendment 3 §6.** A and B belong to an inner holon. C is its sibling under the root. Each needs 2 divisible units. Both constrained commons open with 21½ units, an ecological floor of 20 and no reserve. The root can deliver 1½ units. Automatic division gives each claimant ½.

In round 2 a root order gives A and B 5/16 each and C 7/8. A’s cut receives independent review. B’s does not. The root and inner shortages stay open. The next round uses new orders and different panels.

| Round 3 decision | A | B | C |
|---|---:|---:|---:|
| Automatic division | 1/2 | 1/2 | 1/2 |
| Root order alone | 1/5 | 1/2 | 4/5 |
| Inner order alone, after redistribution | 1/2 | 1/2 | 1/2 |
| Both, while B’s review is overdue | 5/16 | **5/16** | 7/8 |
| Both, after independent review of B | 5/16 | 5/16 | 7/8 |

The inner order directs 1/5 each to A and B. Combining the two orders gives initial awards of 1/5, 1/5 and 4/5. The engine redistributes the remaining 3/10 in proportion to residual need. B gets 1/5 + 9/80 = 5/16. The queue correctly marks B’s original review overdue and names both new orders behind the new cut. The engine has already paid it.

I varied the two orders across 45 size combinations and two prior allocations. All **90/90** pairs repeated B’s overdue cut. One variant preserved the whole prior allocation. In the other, B alone had been cut in round 2. All 360 controls matched, including each order alone and both together after timely review.

**The effect persists.** In rounds 3–12, repeatedly filing the original division as one order correctly paid B a total of 5. Renewing the pair every round paid B 25/8 (3.125), a **37.5% reduction**. Both histories showed B overdue in all ten rounds. Leaving a single pair in force cut B once before the pause applied. The replay matches opening stocks with balancing closing shocks. It measures service under controlled scarcity and makes no claim about environmental savings.

**Where to fix it.** In stage_f/coupling.py, _pay_preservation checks planned_cuts using each order’s outcome in isolation. Orders.settle in stage_f/orders.py combines directions and redistributes residual supply afterward. Retain the early checks and check the final proposed awards against the automatic baseline before committing. If an overdue cut would continue, set aside the orders behind it together and recompute from the unchanged opening state. Repeat until stable. Preserve unrelated orders, avoid duplicate charges and verify the final result before recording a cut.

## 2. A repeated referral forgets a temporary sponsor

**Independence finding under Amendment 3 §4.** I read the stake condition as covering every application included in a still-pending review. The same order in B, tied to a loss in A, is set aside in rounds 2 and 3 because it would reach the loss ceiling. S sponsors an entity only in round 3. After round 4, S can close the review covering both rounds. This happens with sponsorship in either A or B and with S as an approving member, dissenter or alternate. All **6/6** such panels were accepted. All 20 controls behaved as expected, including refusal for sponsorship in round 2 or at the time of review.

The case records last_round = 3 and events = (2,). In stage_f/holon.py, Case.continued keeps new acts only when it creates an event. With the same referral reason, it discards the new stakeholder snapshot supplied by _prepare. The closing check sees only the original and current participants. The single-review rule is useful and can stay.

**Recommended correction.** While a referral is awaiting review, retain the union of people who had a stake in either holon each time the order was set aside. Keep the original event and deadline. A repeated reason alone need not reopen a completed review. These examples establish an eligibility error under that reading. They show no additional physical loss from the referral itself.

## 3. A classification change can reset the deadline

**Clarify Amendment 3 §6 alongside SF12c.** The code equates the same unresolved shortage with the same case ID. A change between temporary and standing shortage closes one case and opens another, even with no recovery. The old order correctly stops. A new order can immediately repeat the overdue cut.

With one unit of supply and two equal claimants, a round 2 order gives B 1/10. If both requests remain at 3.75, the unreviewed replacement waits and B receives 1/2 in round 3. If both requests increase by just 0.000001 in round 2, total demand crosses the 7.5 maximum flow threshold. The replacement pays B 1/10 in round 3 while the original review is overdue. Time, supply, division and identities are unchanged. The grid found the same effect in all 12 classification changes in either direction. All 63 controls matched.

I recommend adopting the following clarification before the next release.

> Reclassifying an uninterrupted shortage shall carry forward outstanding protection for the same claimant. Authority to cut ends with the original case. A new order may continue the cut only when its inherited review requirements have been met.

Track the uninterrupted shortage separately from its case type. Define an actual end to the shortage and test a genuine recovery followed by a new shortage. Keep the original review open for accountability even after recovery.

## 4. Three missed source mutations

I ran the release’s plant function on all 199 source edits using six workers and fresh temporary copies. **196/199 detected, exit code 1.** Of those detections, 186 were reported as test failures or gate catches and 10 as error stops. I reproduced the 10 errors individually in edited copies. All 199 substitutions match once and compile. The release accurately reports 12 targeted assertion catches. I reproduced all 12, including the repairs to #84 and #104.

| Zero-based index | Why the missed edit matters | Extra test in the review kit |
|---|---|---|
| #188 | Skipping the first overdue check leaves a second check in place. When the award also exceeds current need, the stated reason changes. Payment stayed the same in this case. | Record the overdue reason even when the award is also invalid. Treat this as optional diagnostic priority or replace this mutation. |
| #189 | Giving the order one extra round can reduce A from 2/3 to 3/5 once B’s demand falls. | Keep the same order but change which claimant would lose. Its earlier cut still requires review. |
| #190 | Counting from the latest exception cut can reduce A from 10/11 to 1/2 after B’s demand falls. | Use the exception twice, then change demand and check the first deadline. |

All three additional clock tests passed on unmodified v0.15. In a separate targeted replay they distinguished all three edited copies by assertion. The bundled sweep remains 196/199. These mutations are testing gaps and are separate from the findings on the clean release.

## Verification record

Python 3.12.16. The submitted earthling_covenant_stage_f_v0_15.zip contains 127 files and measures 367,172 bytes. Measured SHA-256 is `61cd74c1acf562eb8da9519f7accac9dd9bb80d1e03c746e1dde5eb3542ae254`. There was no independent expected digest for v0.15 in the handoff.

| Check | Observed |
|---|---|
| Archive and kernel | 126/126 internal hashes. All 36 Stage E v0.3 files match, allowing the README rename. Gate v1.2, Gate v1.3 and Amendments 1–2 match v0.14. |
| Combined unit tests | 310/310 passed. This includes the 19 prior review checks. |
| Acceptance and switches | 24/24 cases, 37/37 catches, 37 neutralized passes, zero unused switches. |
| Additional scripts | 17 Amendment 2, 6 clock, 8 decisions, 2 order, 8 v0.5, 11 v0.6, 13 Gate v1.3 and 10 mutation-boundary tests passed. Suites overlap. |
| Prior review | 13/13 findings, 6/6 policy checks and 160/160 timing rows. The three scripts match my retained copies. The supplied helper adjusts closing shocks dynamically. The retained timing run gave the same CSV. |
| Generated histories | The supplied models reported no broken rule in 3,000 order trees or 4,000 role histories. |
| Ecology | The 186-schedule CSV regenerated byte for byte and matched v0.14. Separate arithmetic matched 14 fields across all 1,488 rows at published precision. |
| New focused tests | 12 controls passed and eight assertions failed across the three findings. Three additional mutation checks passed on the clean build. |
| New grid | 443 control rows matched. The constructed examples gave 90 joint deadline, six stakeholder and 12 reclassification differences. These counts measure selected boundaries, with no inference about prevalence. |

Two older standalone checks retain their known mismatches. The v0.2 script expects no payment of a partially recognized indivisible claim where Rule E allows an unconfirmed payment. The original v0.12 retest passed 23/24 and failed test_overlap_only_when_effective because an overdue order must now wait. Its current paired version passes with and without timely review. The standalone v0.12 policy suite passed 11/11.

## Release recommendation

Keep the ecological rules unchanged. Fix the joint result check and preserve stakeholder history for each pending referral. Explicitly settle the classification question and keep review deadlines across a continuous deficit. Add the distinguishing clock tests, rerun the full sweep, and give the next candidate to a separate reviewer. The accompanying ZIP includes reproduction instructions, exact histories, assertions and logs.
