# Earthling Covenant · Stage F v0.17 review

**Hold certification before Stage G.** v0.17 fixes the two v0.16 sibling defects as they were reported, adopts the cross-tier protection, and every bundled check reproduces. But the new sibling-isolation step opens a different failure: two lawful sibling orders that each apply alone can stop the whole tree's round from settling. A second change, to ceiling referral, now also reaches nested orders, which the gate text does not cover and no test exercises.

## 1. Two sibling orders can stop every holon's round

**Blocking. New in v0.17.** It conflicts with Gate v1.2 Rule C (neither panel outranks the other) and with the isolation SF07 tests for (one holon's affairs do not stop another's round).

Three children share a root commons. A and B each have two all-or-nothing claims, a small one and a large one. C has one all-or-nothing claim. Nobody holds an exception.

| Commons | Supplies | All-or-nothing needs |
|---|---:|---|
| Root | 0.9 | shared |
| A | 0.6 | a1 0.3, a2 0.5 |
| B | 0.6 | b1 0.3, b2 0.5 |
| C | 1.0 | c1 0.5 |

The automatic division serves the smallest claims first. a1 and b1 receive 0.3 each. After that, nothing else fits, so 0.3 of the root's supply goes unused. A's ordinary order moves A's preservation from a1 to a2. That needs 0.2 more from the root. B's order does the same in B.

| Round 2 | A | B | C | Root extraction | Result |
|---|---:|---:|---:|---:|---|
| No orders | 0.3 | 0.3 | 0 | 0.6 | Settles |
| A's order alone | 0.5 | 0.3 | 0 | 0.8 | Settles, A's order applies |
| B's order alone | 0.3 | 0.5 | 0 | 0.8 | Settles, B's order applies |
| Both, v0.17 | | | | 1.0 needed | **Round not settled**: `InvariantError: root: harvest crossed the ecological floor` |
| Both, v0.16 sequential loop | 0.5 | 0.3 | 0 | 0.8 | Settles, but only A's order applies because A sorts first |

Filing order makes no difference. The failure stops round 2 for every holon, including C, which has no order. Commit stays atomic: the checkpoint is unchanged, the ledger verifies, and a retry fails the same way. The round settled only after a panel withdrew B's order. Until then, any two sibling panels in this position block the whole tree.

**Replication.** I varied the small and large needs, the root's supply and each child's supply across 120 settings. In 48, each order applied by itself. In 25 of those, v0.17 could not settle the round with both orders. The other 23 applied both orders. Under the old sequential loop, the same 25 settled, but only A's order applied. Neither version treats these mirror-image siblings alike.

**Cause.** In `stage_f/orders.py`, `Orders.settle` now solves each top subtree against the automatic division and merges the results. That is the correction the v0.16 review asked for. It assumes the subtrees cannot draw on the same supply. But all-or-nothing claims can leave shared supply unused, so each subtree finds the same spare 0.3 and both orders claim it. The merged awards are never checked against the shared commons before settlement. The floor check catches the overdraw, so nothing unsafe is committed, but it does so by refusing the round.

**Why the suites missed it.** `tests/random_orders.py` keeps every generated order within its own holon's automatic total (`room = sum(auto[k] ...)`). No generated order ever draws on unused parent supply, although the engine accepts orders that do.

**Correction to consider.** After merging, check the combined awards against every shared commons, counting supply that exceptions keep back. If they do not fit, set aside together every top-level order whose subtree draws more than its automatic total. Refer those orders, then settle again from the same baseline. This follows SF12a and Decision 3: no traversal order or name decides. In a scratch copy, this approach passed all six SharedSlack checks, 24/24 acceptance cases and 360/360 unit tests. I am not supplying it as a patch, so that whoever implements the fix stays separate from this review. Also widen `random_orders.py` so some orders ask for more than their holon's automatic total, and add the invariant that a round whose orders are each lawful always settles.

## 2. Ceiling referral now reaches nested orders

**Decision needed. Not a published-rule failure.**

Gate v1.3 Decision 3 sets aside *sibling* orders that disagree on a loss's effective ceiling. v0.17's `_over_budget` groups every active exception by loss, including a parent and child order that cover the same delivery.

I used the nested setup in `test_v06_interactions.overlapping_orders`. Mid's and root's orders keep back the same 0.4 of A's and B's deliveries, which counts once against loss "winter" (ceiling 1.2). Before either order was filed, a panel raised the ceiling to 2 from round 3.

| Ceiling raised by | Round 3 orders | A, B | Loss used after round 3 |
|---|---|---|---:|
| Nobody | both apply | 0.6, 0 | 0.8 |
| An independent panel | both apply | 0.6, 0 | 0.8 |
| A panel sharing one member with mid's order panel | **both set aside** | 0.5, 0.5 | 0.4 |

In the third row, mid may rely on 1.2 and root on 2. Use would reach 0.8, well under both. Both orders were still referred because their limits differed. The result protects ordinary preservation. But one member who took part in a ceiling change can now remove protection at two tiers. The new ceiling tests use only siblings, so this case is unspecified as well as untested.

Choose one:

* **Extend the rule to nested orders.** Amend Decision 3's wording to say so, and add nested tests.
* **Keep it to siblings.** Group only orders in separate subtrees. Nested orders keep their own limits, with overlapping costs counted once. This matches the v0.16 review's recommendation. `NestedCeilingScope` asserts this reading. Reverse its last check if you choose the first option.

## 3. What v0.17 fixed

* **Sibling isolation.** In the v0.16 examples, the holder's name and the filing order no longer change B's payment or the parent's extraction. All 546 matched rows reproduce. This holds whenever the merged awards fit. Finding 1 covers the cases where they do not.
* **Symmetric referral between siblings.** The 48 common-limit, 32 tight and 16 ample cases reproduce. Both orders are referred whenever their ceilings disagree or their combined use reaches the lower ceiling.
* **Cross-tier protection (Amendment 3 §6).** The code matches the adopted text. A cut is recorded against every constrained commons on the claimant's supply path. A later cut that would continue it is blocked while any of those shortages is unbroken, whichever tier issues the order. Recovery starts a new episode, and the old review stays open. The 36 handoffs, 144 controls and 15 rotation arms reproduce. At every depth from 1 to 10, B now receives 4.6 whether the issuer stays fixed or rotates, with no cuts while a review is overdue. With timely reviews the cuts may lawfully continue, and B receives 1.0.

## Minor points

* The release README calls `evidence/independent_review_v0_16/` a verbatim bundle. It holds 8 of the kit's files. The kit README's own commands refer to `SHA256SUMS.txt`, `oracle.py`, `targeted.py`, `sweep.py`, `check_errors.py`, `check_archives.py`, `recheck.sh`, `new_grid.csv` and `rotation.csv`, none of which is included. Bundle the whole kit or describe the folder as a subset.
* Only v0.17 was uploaded, so I could not confirm byte for byte that Gates v1.2 and v1.3 and Amendments 1 and 2 are unchanged from v0.16. All 36 Stage E files match their recorded sums.
* I ran Python 3.13.18. The release asks for 3.12 or later. The v0.15 replay differs from the bundled log only in the format of unittest test names and in timings. Every outcome matches.

## Verification record

The upload `earthling_covenant_stage_f_v0_17.zip` is 420,112 bytes and has 159 files and SHA-256 `e2d8d57abc836041364041d62399f2304692f72beb6c73e2751e42614a180dba`. I worked on extracted copies and changed nothing in the release, its tests or its evidence.

| Check | Result |
|---|---|
| Manifest | 158/158 entries match. No unlisted or missing files. |
| Stage E kernel | 36/36 files match `evidence/stage_e_v0_3_SHA256SUMS.txt` after the README rename. |
| Acceptance and switches | 24/24 cases. 37/37 faults caught by the intended check, 37 neutralized passes, 0 unused switches. |
| Combined unit run | 360/360. |
| Earlier standalone scripts | Amendment 2, review clock, v1.2 decisions, order accounting, v0.5 follow-up and v0.6 interactions pass. |
| v0.14 review | 13/13, 6/6, 160/160 timing rows, byte-identical to the bundled CSV. |
| v0.15 review | 20/20, 3/3 clock edges, 551/551 grid rows, five series. Grid and series CSVs are byte-identical. |
| v0.16 review | 21/21. 546 comparison rows and the rotation series are byte-identical to the bundled CSVs. |
| Generated histories | 0 broken rules in 3,000 order trees and 0 in 4,000 role histories. |
| Ecology | The regenerated 186-schedule CSV and summary are byte-identical. The table matches the README. |
| v0.2 reviewer scripts | 12 pass. The documented `indivisible_partial_recognition` failure remains. The oracle runs. |
| Mutation sweep | All 207 planted bugs noticed in 19.5 minutes: 197 by failing assertions or acceptance checks and 10 by tests stopping with an error. The v0.16 review also recorded 10 error stops. This covers the edits the authors chose. Finding 1 occurs in the unmodified release. |
| New checks | SharedSlack: 6 tests, 4 fail on v0.17 (3 rounds not settled, 1 grid assertion with 25 of 48 settings). On the sequential loop, 2 fail (asymmetric outcomes). NestedCeilingScope: 3 tests, 1 fails on v0.17. |

## Handoff

Fix Finding 1 before certification. Settle Finding 2 in the gate text and test whichever reading you choose. Then rerun the release suites and this kit. SharedSlack should pass in full.

On independence: I worked in a fresh session without access to earlier review sessions or their notes, so I did not rely on earlier conclusions. But earlier reviews in this series may also have come from Claude sessions, and the v0.16 review says its author wrote the v0.11 trial patch. If certification needs a reviewer outside that lineage, this review is a technical check, not that sign-off.
