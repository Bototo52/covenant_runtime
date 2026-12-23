# Stage F v0.22 | Review independence and panel availability

**Status — Engineering candidate. Hold certification for Stage G until a separate reviewer checks the packaged release.** Python 3.12.16, standard library. The implementation and verification runs reported here are by the builder. The 17 external tests were written independently for v0.21.

## What reviewers should try first

1. Compare a round with 12 individually lawful orders to the same round with a thirteenth rejected order. Both must examine the same 12. The refused order must neither suspend a reviewed sibling nor exclude its panel. A thirteenth lawful order triggers precautionary exclusion. The live examples are in [boundary.txt](evidence/v022_causal_independence/boundary.txt).
2. Vary sponsorship before application, at application and at review. Someone who left before the cut has no bar from that earlier stake alone. Someone with a stake at the cut remains excluded after leaving. A new stake at review also disqualifies the reviewer.
3. Try to evade an exhausted inner ceiling by repeating the cut from above. Then change only the claimant or remove approval. Confirm the distinct results below. Check both the live settlement and its subset replays.
4. Exhaust the authorized roster and then make an independent replacement available before the original deadline. The system must immediately report the shortage and still allow timely independent review.

## The two repairs

**Admission.** Each order passes through an isolated settlement, including physical matching, final debit limits and checks on overdue cuts. A group conflict does not by itself disqualify a lawful individual order from a causal comparison. The same solver replays subsets against the opening balances, automatic allocation and retained protections.

**Effective ceilings.** Each settlement rebuilds its active order table. A refused order cannot contribute an active limit through a stale entry. Amendment 4 §3 still prevents an ancestor from repeating a cut blocked by an exhausted inner ceiling. The solver retains that protection separately, keyed by loss and claimant, before evaluating higher tiers. It never counts that protection as an order. A missing approval gives no such protection. An independently admissible lower order removed from a comparison no longer supplies an active ceiling in that comparison.

**Participant snapshot.** Settlement uses current-round interests consistently when building the ledger. Case acts preserve the stakes at application. Review checks current interests again under Amendment 3 §4.

## Ledger and roster interface

The model identifier is `stage_f_v0.22`. Amendment 5 §6 is prospective. Readers of `payload["causal_review"]` can distinguish evidence of material contribution from the earlier overlap bar and the precautionary bar. The three sorted lists preserve the complete order bar through their union. The case, accounting jurisdiction, determination format, exclusions and escalation flag retain their roles. In particular, the legacy per-determination list for a 13-order inquiry still includes all examined orders. Only witnessed orders belong in the new top-level contributor list. See the [schema examples](README.md#how-to-read-a-review).

The host supplies the authorized roster to `review_eligibility` when a case opens and whenever availability changes. For a pending case without a quorum the call returns an immediate referral signal and the original deadline. This is a read-only response. It neither sends an external notice nor grants review authority. The host must identify and log the recipient, obtain and log receipt acknowledgment and monitor the deadline before deployment. Ordinary cuts require review before the next round. Exception reviews have one additional round.

## Verified scope

| Check | Result |
|---|---|
| Five unit suites | 486 passed, including 64 authority, 165 independence, 47 governance, 183 interactions and 27 adversarial |
| Included in interactions | 17/17 external tests unchanged and 10/10 additional v0.22 tests |
| Blocking acceptance | 24/24 clean, 37/37 intended fault detections, 37 neutralized passes, zero unused switches |
| Source edits | 261/261 detected, 240 assertion or gate failures and 21 exception stops |
| Physical attribution | 72/72 grid settings and 8/8 nested cases match the v0.20 fixtures. The historical control fails 30/72 and 3/8 respectively, as expected. |
| Earlier and current replays | 57 expected command outcomes, six exact CSV matches, including the 144-row grid |
| Random orders and roles | 3,000 trees and 4,000 role histories, zero reported rule failures |
| Independent method of checking causation | 4,551 cases, 5,585 findings and 6,223 witnesses across 3,000 trees. Rebuilding whole rounds confirmed the findings. 633 contributors required a smaller subset. |
| Physical comparison | 3,000 matched seed digests, 96,663 calls, no differences in sampled fields |
| Ecology | All 186 schedules × 8 regimes × 600 rounds regenerated. The CSV matches v0.21 byte for byte. |

Two historical scripts deliberately return exit 1. The v0.2 check expects a different treatment of partial recognition for indivisible need. The v0.12 overlap check assumes an order can keep acting with its review overdue. The [replay index](evidence/v022_replays/index.txt) and driver identify both checks and enforce their expected failure names and counts.

### Mutation audit

The first 485-test run missed edit 59. The new solo checks caught the invalid order before the old test reached the joint displacement guard. A new test supplies two individually admissible orders. The child can shift a verified unit from B to D, and the parent alone preserves both. Together their limits would divert a verified unit to an unconfirmed claimant. An idle exception supplies no authority for that displacement. The test checks the referral reason and both solo results. No production code or mutation was changed to obtain the detection.

The final sweep ran every edit again in a separate copy with the same fail-fast ordering for all edits. The ordering includes the unmodified external tests. [The final CSV](evidence/stage_f_v022_mutations.csv) gives the first detection and exception detail for every edit. [The initial CSV](evidence/v022_causal_independence/initial_mutations.csv) preserves the escape. The three physical attribution edits were also checked directly against their dedicated tests.

| First stop | Count |
|---|---:|
| Assertion or explicit gate failure | 240 |
| `InvariantError` | 4 |
| `PermissionError` | 4 |
| `TypeError` | 3 |
| `ValueError` | 10 |
| Survived, failed to plant or driver errors | 0 |

### What the comparison establishes

Physical accounting is identical for the same opening conditions and effective orders. The comparison covers applied orders, individual preservation awards, total delivery, transfer journals, withheld amounts, exception charges and loss balances. It includes retries and alternate arrangements. It does not compare every field of every award. The [seed table](evidence/v022_causal_independence/seeds.csv) also matches the independent review's v0.21 digests.

Review exclusions and missed deadlines can pause contributing orders and change later awards. In the [three-order example](evidence/v022_causal_independence/fixed_inputs.txt), round 3 pays A, B and C two thirds each when the transfer review is overdue. With timely outside review the same opening stocks and shocks yield 1/2, 5/6 and 1/2. The v0.21 pause remains in force. The corrected admission rule can also restore a sibling's reviewed transfer where a refused order previously caused false escalation.

## Provenance

- v0.21 baseline SHA-256 `8415afd3755100258fc0d6ccaf795685b5492b8e5fceeb8e867a4aa0a5a8ecc4`
- Independent review ZIP SHA-256 `0b90dcdae7a3d7747252de6be491befd44270e0ed4e9a0dbe6e19cb6d9170f61`
- [Original review](evidence/independent_review_v0_21/README.md), including the historical logs and trial diff, preserved separately from current results.
- [Reproduction instructions](README.md#reproduce). Run the release checker with the original v0.21 ZIP to verify frozen files and the append-only amendment.
