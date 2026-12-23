# Earthling Covenant · Stage F v0.14 release review

**Recommendation — hold certification.** Two implementation defects affect Amendment 3. One can restart a superseded preservation cut. The other lets a current stakeholder close a review in a different holon. I recommend a permanent registrar bar for the same loss and a rule carrying review deadlines across equivalent replacement orders.

I reviewed the uploaded v0.14 release separately from its builder. I wrote the earlier v0.11 trial patch and the v0.12 retest. The release says that patch was unused and requests an additional reviewer independent of its author. This is a technical review for Sal and the implementing peer. That separate sign-off remains open. I made no changes to the release code or its evidence.

## 1. A withdrawn or lapsed replacement lets an older order return

**Blocking under Amendment 3 §§2 and 5.** In one uninterrupted shortage, A and B each need 2. The available supply is 1. The ordinary award is 0.5 each. An older order through round 9 would pay B 0.1. A replacement through round 3 pays B 0.2. Both are on file before round 2.

| Round | Decision history | Required B | Actual B |
|---|---|---:|---:|
| 2 | Replacement takes effect | 0.2 | 0.2 |
| 3 | Replacement withdrawn, or its panel loses independence | 0.5 | 0.5 |
| 4 | Replacement passes its original end date. No fresh decision | 0.5 | **0.1** |

In round 4 the report explicitly names the older order. This costs B 80% of its ordinary share. It occurs with timely reviews as well as missed ones. I varied the intervention round, end date, older award and review schedule. The predecessor resumed in **36/36 withdrawal cases and 36/36 lapse cases**. These are constructed boundary cases, not prevalence estimates.

In stage_f/coupling.py, HolonTree._active_order first filters by the original last round, then selects the latest remaining order. Once the newer order leaves that window, the previous one becomes eligible again. The reference model in tests/random_roles.py also filters candidates by their end dates.

**Repair.** For each shortage case, first identify the most recent replacement that has taken effect. Then check its term, withdrawal, lapse and eligibility. If that decision cannot act, return to ordinary division. Retain the record of supersession across expiry, retries and restoration. A later valid order may govern prospectively. Leave future orders inactive until their effective dates. Test different end dates, including a shorter replacement. The shipped withdrawal example gives both orders the same end date.

## 2. A current stakeholder in the loss holon can close a referral

**Blocking under Amendment 3 §4.** Holon B files an order relying on a loss registered in A. The order would withhold 0.4 against a ceiling of 0.4. Equality is barred, so B correctly sets it aside in round 2. Its review remains pending. In round 3 S becomes A’s sponsor and joins the panel closing B’s review.

| S’s connection | Result in v0.14 |
|---|---|
| Sponsored A when B’s order was set aside | Refused |
| Became B’s sponsor afterward | Refused |
| Became A’s sponsor afterward | **Review closed** |
| No stake in either holon | Review closed |

The new sponsor of A was accepted as a yes voter, dissenter and alternate. Those were the three discrepancies in 24 matched referral cases. The underlying order stayed set aside. The defect concerns who can close the review.

The event records both jurisdictions’ stakeholders at the time. In _took_part, the order branch adds current stakeholders of the ordering holon. For a set-aside case there is no separate loss entry that adds the loss holon’s current stakeholders. The random-role simulation submits reviews of withheld and reallocated cuts only.

**Repair.** For a referred order with a registered loss, also exclude current stakeholders in that loss’s jurisdiction. Preserve the historical exclusions and the path for orders that have no registered loss. Verify that a rejected vote leaves the review pending and a disjoint panel can still close it.

## 3. Registrar decision

**Bar everyone on the original registration panel from either order panel for that same loss.** Include dissenting, conflicted and alternate seats. Permit an independent panel to confirm the evidence and another eligible panel to act. Limit the bar to that loss, leaving unrelated work open to the registrar.

The existing exception works as described when a wholly separate panel confirms the terms and accepts other evidence. I also registered a loss with U, V, Q and R together. Q and R then confirmed it and accepted a new document from another source. U and V sat on the order. The engine allowed B’s share to fall from 0.5 to 0.1. The same thing happened when U and V occupied the exception’s second panel instead. The confirmation and order panels were disjoint from each other, but every one of those four seats belonged to an original registrar. The separate approval for B remained necessary in every case.

Section 3 currently allows a confirmation exception despite the unconditional summary at the top of the amendment. I treat this as a policy choice. A permanent bar is easier to verify and avoids asking whether a change in terms qualifies as an independent reconfirmation. Its cost is a smaller pool of reviewers, so designate independent alternates and retain ordinary preservation if seats run short. An identifier alone cannot establish that two separately registered losses are different physical threats.

**Proposed §3 wording**

> No person who held a seat on the panel registering a loss may hold any seat on either panel of an order relying on that loss. Later confirmation, amended terms or additional evidence shall not remove this restriction.

## 4. Review deadlines can restart with a new order ID

**Policy clarification under §6.** All 64 single-order schedules matched an independent deadline calculation. I then kept the shortage, people, claimants and terms fixed and issued the same cut as successive one-round orders. The review queue showed an overdue case while new orders continued to cut B. The comparison with the same live order refiled under fresh IDs produced the same effect for ordinary cuts.

| Unreviewed order, rounds 2–7 | Cuts with one continuing order | Cuts with six one-round orders | Total B receives, continuing / refiled |
|---|---:|---:|---:|
| Ordinary reallocation | 1 | 6 | 2.6 / 0.6 |
| Exception | 2 | 6 | 2.2 / 0.6 |

The exception’s cumulative debit rose from 0.8 to 2.4 in the refiled path. The tests hold the opening stock fixed with balancing closing shocks, so these are service and accounting comparisons. They do not measure ecological savings.

The code in _review_overdue matches the exact order ID. Section 6 expressly assigns each order its own deadline, and one bundled test permits a different panel’s fresh order. A policy change is needed to define when a successor continues a previous cut.

**Proposed §6 wording**

> A replacement that continues a substantially equivalent cut against the same claimant in the same unresolved shortage inherits the earliest outstanding review deadline for that cut. Changing the identifier, signatories or duration does not restart the clock. A materially different decision requires recorded reasons and independent review before it may displace an overdue protection.

Use the shortage, affected claimant and reduction from ordinary preservation to identify continuity. Preserve unrelated orders and permit a withdrawal or immediate restoration of ordinary service. An overdue cut should not freeze the whole holon.

## Verification record

Python 3.12.16. The uploaded ZIP contains 116 files and measures 357,997 bytes. Its measured SHA-256 is `05067100b258b6dc94065c01765271b8b087be7bcb68b186f0944096baa2c307`. There was no separate expected digest in the handoff.

| Check | Result |
|---|---|
| Archive integrity | All 115 manifest entries match. No bytecode artifacts |
| Prior gates | Gate v1.2, Gate v1.3 and Amendments 1–2 match the available v0.12 ZIP byte for byte |
| Stage E | All 36 original files match the v0.3 archive, allowing for the README rename |
| Bundled combined tests | 291/291 passed |
| Acceptance and switch audit | 24/24 cases, 37/37 faults detected, 37 neutralized passes, 0 unused |
| Other scripts | 17 Amendment 2, 6 clock, 8 decisions, 2 order, 8 v0.5, 11 v0.6, 13 Gate v1.3 and 10 mutation-boundary tests passed |
| Generated histories | No reported violation in 3,000 random order trees or 4,000 random role histories |
| Ecological comparison | Regenerated CSV identical to v0.14 and v0.12. Separate arithmetic matched 14 fields in all 1,488 rows |
| Full unguided fault injection | 195/195 detected, including 12 error stops |
| New adopted-rule checks | 10 passed, 3 failed by assertion across two defects |
| Separate policy proposals | Six examples distinguish the proposed rules from current behavior |

The suites overlap. The earlier v0.12 test scripts and their two supporting files match my retained copies. Running the original policy file separately gives 11 passes. The original 24-case retest gives 23 passes and the predicted failure of test_overlap_only_when_effective. Round 4 correctly waits without review. B gets 0.5 and the ledger stays at 0.8. The reviewed variant reaches 1.2. The historical v0.2 script retains its documented all-or-nothing mismatch with Rule E. I had no v0.13 archive to verify the reported 83/400 historical comparison.

**Mutation evidence.** I ran all 195 edits with the supplied plant() function, using five workers in place of two. The full detector log matched the packaged evidence byte for byte. Of the 195 detections, 183 were reported as test failures or gate catches and 12 as errors. Two test injections need maintenance. At zero-based index 84 the injected code refers to an undefined x. At index 104 it writes a field that is now a property. I reran corrected forms of those two injections in temporary copies and both triggered assertions. The clean release raised neither error. See error_types.txt and mutant_alternatives.txt.

## Handoff

The companion kit provides public-API examples, runnable regression tests, a 160-row timing grid, verification scripts and logs. The next candidate should clear the adopted-rule tests first, include separate tests for the chosen policy language, and regenerate the reference-model and mutation evidence. Keep this review separate from the independent final sign-off.
