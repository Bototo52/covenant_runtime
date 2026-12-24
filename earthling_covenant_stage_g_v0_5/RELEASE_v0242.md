# Stage F v0.24.2 • Corrective release candidate

**Independent review required.** The v0.24.1 sign-off is withdrawn. This package supersedes the earlier documentation-only draft of v0.24.2. The model label alone cannot distinguish that draft. Use the checksum of Stage_F_v0242.zip.

## Amendment 4 § 3.3 correction

The joint loss total included every remaining use, but v0.24.1 took the lowest limit only among orders eligible for referral. A spared transfer could therefore lose its ceiling protection. In `stage_f/orders.py`, both the counted total and the minimum effective limit now use `rest`. Only the referral loop uses `active_rest`. The per-order check is byte-identical. The constructor also initializes the solo-debit map before a first replay.

| Reviewer case | Withdrawn build | Corrected candidate |
|---|---|---|
| C5, A's own ceiling of 3/4 | L reached 1 | L is 1/2. A and P1 apply. S is referred. |
| C9, retained limit of 3/4 | L reached 3/4 | L is 1/2. A and P1 apply. S is referred. R remains individually refused. |
| C4, C4b, C8, C10 | Two-loss fallback | P1 and Q1 survive with a combined L1 debit of 1. |
| 708, prior usage of 1/4 | L reached 3/4 | Only root/h0 applies. No additional debit. |

Ruling 3 applies within the affected group. The fallback is reachable. C4b detects loss of the initial fallback. C10 checks the first joint decision following a disagreement because a later retry can conceal a missing fallback. C4 detects deletion of both. C5 and C9 independently detect a return to the narrower minimum.

## Adopted gate text

### Amendment 6 — Solo-Zero Exemption Scope

**6.1 Group-Referral Exemption Only.** Where a loss group's combined deduplicated debit exceeds the loss ceiling under Amendment 4 § 3.3, an order within that group whose standalone physical debit against that loss is zero (a *solo-zero order*) shall be exempt from group referral, provided it does not independently breach its per-order limit under § 6.2.

**6.2 Preservation of Joint Per-Order Evaluation.** The solo-zero exemption in § 6.1 applies solely to group-level ceiling referrals. During the per-order gate, each order's physical cost shall continue to be evaluated in the joint context of the active order set. An order with zero standalone debit that, when evaluated alongside active lower-level holds, causes its own per-order cost check to exceed its limit shall remain refused at the per-order gate.

**6.3 Behavioral Continuity.** Under §§ 6.1–6.2, `case_3687.py` retains its existing settlement outcome (the upper supply-moving order is refused at the per-order gate, allowing the lower holds to remain applied within ceiling), and `per_order_check_case.py` remains governed by the joint per-order check without alteration.

## Application of §§ 6.1–6.3 to the existing gate

**Binding limits.** Amendment 4 § 3.3 still requires cumulative use to stay strictly below the lowest effective ceiling. Equality therefore triggers referral. The exception changes who is referred. Every remaining use contributes its deduplicated share and its governing limit, including a lower retained protection. An order may have a zero solo debit and a positive joint share, as in case 1502. Displacement of a verified claim counts toward solo debit.

**Competing ceilings.** Under Gate v1.3 § 3 and Amendment 4 § 3, a solo-zero order neither starts nor joins a disagreement between branches when a positive-solo-debit order is present. Its ceiling still binds the group. An order with positive solo debit remains eligible for referral even when overlap reduces its joint counted debit to zero.

**Selective fallback.** For each loss, use the whole group if no member has positive solo debit. After disagreement referrals, use the whole remainder if no positive-solo-debit member remains. Apply the ordinary disagreement and ceiling rules at the relevant step. A breached all-solo-zero group is referred together. Settle survivors again. The automatic division governs wherever no lawful instruction remains. Unaffected orders on other losses stay eligible, including P1 and Q1 in C4, C4b, C8 and C10.

## Provenance and review

The six original sign-off files and their manifest are in `review_0241/`. Its README and mutation CSV describe the withdrawn build. The current verification logs are in `evidence/v0242_checks/`. The baseline and reviewer package SHA-256 values are below.

| Input | SHA-256 |
|---|---|
| earthling_covenant_stage_f_v0_24_1.zip | `22cf0115cd67f6a45e25133ed7619e5cdbed80a1614e4b7cbed9da919b59313d` |
| Stage_F_v0241_signoff.zip | `b55171be8c223a16d6ea540a03f0ae1613a244b21789a513348879a2d51cbf72` |

Run these commands from the extracted release with the original source ZIP in the parent folder. The README lists the longer regression campaigns.

```sh
python3 -B check_release.py ../earthling_covenant_stage_f_v0_24_1.zip
python3 -B check_v0242.py
```

The standing runner fails on any reported breach, crash or loss of expected sample coverage. The supplied variable-ceiling sweep selected 8,549 settlements from 10,000 draws. Seeds 2412 and 7 exposed seven and three breaches on the withdrawn build and zero on this candidate. A separate 12,000-tree check reconstructs per-claimant overlap, checks cumulative and individual limits, retained protections, transfer bounds and replay, and tests renaming and filing reversal separately. These are sampled checks, not a proof for all inputs.

## Stage G remains blocked

Independent review of this archive and closure of all three host issues must precede the Stage G v0.1 rebase.

1. Recover consistently after a failed write leaves the external checkpoint behind the stored state.
2. Anchor post-round decision journals and governance state outside the host.
3. Allow cold boot during referral transport outages and retain pending dispatches for retry.

No Stage G files or frozen references were changed.

## Builder verification record

| Check | Result |
|---|---|
| Original frozen set and Amendment 5 | 72/72 unchanged and Amendment 5 unchanged |
| Live attribution | 72/72 grid and 8/8 nested fixtures matched byte for byte |
| Five prior suites | 496/496 |
| Standing tests including Amendment 6, peer cases and supplemental limits | 35/35 |
| Acceptance and switch audit | 24/24 cases, 37/37 targeted detections and 37/37 neutralized passes |
| Historical replay driver | 63 expected results, no issues |
| Transfer and ceiling grids | 360 and 1,800 settlements, zero mismatches |
| Random order trees and role histories | 3,000 and 4,000 with zero broken rules |
| Causal findings | 5,585 checked on 3,000 trees, zero failing trees |
| Original property checks | 12,000 settlements, zero violations |
| Direct single-ceiling comparison | 12,000 unchanged from v0.24.1 |
| Ecology | 186 schedules × 8 arms × 600 rounds, CSV byte-identical |
| Clean mutation control | Passed |
| Inherited mutations | 269/269 detected, including 22 error stops |
| Targeted group edits | 5 prior and 4 new edits caught by assertion failures |

The first 90 inherited edits were repeated after constructor initialization was added. The consolidated log uses those reruns. The per-order example outputs match v0.24.1 byte for byte. Only the model identifier and order solver changed in the Stage F runtime. A change of model identifier affects ledger digests. Keep original records with their own model version.
