# Stage F v0.23 | Ceiling protection after a refused order

**Engineering candidate for independent review. Certification for Stage G remains on hold.**

This candidate corrects three ways a rejected order could affect another claimant. It keeps the gate and all five amendments unchanged. The starting archive is v0.22, SHA-256 `952ad9bc4c4d5cff1fe9d5ad2d786a88c7da4d490c97ffb31d389f04585e4ca4`.

## Findings and decisions

| Reproduction | v0.22 | v0.23 |
|---|---|---|
| A transfers half a unit to B under the proposed child order. Only C would lose supply to withholding. | The refused order left a ceiling on A. The parent could not act and A received 1. | The parent may withhold half a unit from A and A receives 1/2. The control still blocks the same cut against C. |
| A child continues an overdue cut against D and reaches its ceiling in the same round. | The solver applied the ceiling first, preventing an independent parent cut on A. | The overdue cut stops the child before it can create any protection. The parent order applies and A receives 1/2. |
| The child reaches a 1/2 ceiling on A. A middle order with its own ceiling of 2 would withhold 1/4 from A and 1/4 from B. | The middle order copied A's 1/2 ceiling to B. The supplied trial patch still did this. | The entire middle order fails, but its own ceiling is unspent. The root's separate cut on B remains possible. When the middle tier actually reaches its own ceiling, B retains that protection. |

The third case was found while checking the proposed fix. The interpretation follows Amendment 4 §3 and Amendment 5 §6.1. **A limit can reject a whole order without attaching itself to every claimant that order names.** The code uses the order's own effective limit and opening loss usage to decide what new protection it can leave. Existing lower protections remain in force on their original loss and claimant. Independent reviewers should check this interpretation directly.

The solver now tests a solo order's approvals, overdue status and final physical accounting before recording a ceiling. Only physical withholding or displacement of demonstrated continuity can leave a protection. A transfer to a verified recipient by itself cannot. Each retry rebuilds the standing table from the orders still being considered. A separate test forces a joint referral to inspect the surviving order's limit. That retry check is a controlled solver test, not a claim that a third end-to-end retry failure was observed.

The model identifier is `stage_f_v0.23`. The version assertion in the bundled v0.21 ledger test now expects this identifier. An initial development run failed that assertion while it still expected v0.22. The results below apply to the final candidate after rerunning the clean suites and all edits. At that point the preliminary mutation run was also invalid and was discarded. No external checks were edited.

## Verification record

| Check | Result |
|---|---|
| Five unit suites | 492 passed. Authority 64, independence 165, governance 47, interactions 189, adversarial 27. |
| Peer cases | Both supplied scripts passed unchanged. The 17 earlier independent tests and ten v0.22 tests also passed. These are included in the suites or replays. |
| Blocking gate | 24/24 clean, 37/37 intended detections, 37 neutralized passes and zero unused switches |
| Unguided source edits | 266/266 detected. 245 assertions or explicit gate failures and 21 exception stops. |
| Historical and current replays | 60 expected command outcomes, six matching baseline CSVs including the 144-row grid |
| Retained ceilings | 300 settings × six filing orders, 1,800 matching settlements. The root acted 780 times and was referred 1,020 times. Each setting also checked empty and root-only replay. |
| Random runs | No reported rule failures in 3,000 order trees or 4,000 role histories. The causal checks rebuilt witness comparisons from whole rounds. |
| Comparison to v0.22 | 3,000 seeds, 96,663 recorded calls and 0 differing seed records |
| Ecological schedules | 186 schedules × 8 arms × 600 rounds. The regenerated CSV matches v0.22 byte for byte. |
| Release baseline | All 72 protected files including 36 kernel files match. Amendment 5 is also byte-identical. The physical accounting grid and nested fixtures match 72/72 and 8/8. |

The [source edit CSV](evidence/stage_f_v023_mutations.csv) identifies the first detection for each independently planted edit. Exception stops comprise 4 InvariantError, 4 PermissionError, 3 TypeError, 10 ValueError. They are reported separately from deliberate assertions. Edit 203 was reanchored to the updated budget block. Edits 261–265 cover the two peer findings, retry membership, verified displacement and protection spreading through an intermediate order. The clean driver uses the same fixed test order as each edited run. In a separate [targeted replay](evidence/v023_checks/targeted_mutations.txt), all six edits stopped at the intended assertions.

Two legacy scripts are expected to exit 1. The v0.2 check expects the previous indivisible partial-recognition rule. The v0.12 overlap check assumes an unreviewed order may continue past its deadline. The [driver](replay_reviews.py) checks both failure names and counts. The separate historical attribution control also returns 1 by design.

The [seed comparison](evidence/v023_checks/seeds.csv) includes exact retries, replays of decisions and alternate arrangements. It compares the order applied, preservation awards, total delivery, transfers, withholding, exception costs and loss balances. Matching the sampled cases does not imply universal equivalence. The two peer probes demonstrate award changes outside the sample. The [combined runner](evidence/v023_checks/verify_seeds.py) records calls while running the order and causation checks to avoid generating the same tree twice.

## Review materials

- [Original peer patch](evidence/peer_review_v0_22/trial.diff) and [actual solver diff](evidence/v023_checks/actual.diff).
- [Transfer probe](evidence/peer_review_v0_22/repro_transfer_protection.py) and [overdue probe](evidence/peer_review_v0_22/repro_overdue_protection.py). The original failures are in `evidence/v023_checks/before_*.txt` with the working directory shortened. Current outputs are in `evidence/v023_replays/v022_repro_*.txt`.
- [Mixed-order comparison on the trial](evidence/v023_checks/trial_three_tier.txt), [corrected comparison](evidence/v023_checks/three_tier.txt) and [grid](evidence/v023_checks/ceiling_grid.py).
- [Reproduction instructions](README.md#reproduce) and [replay index](evidence/v023_replays/index.txt).

This build does not add an external referral service. The host must still name the independent recipient, record acknowledgment and monitor the original deadlines. The same builder implemented the changes and ran the checks. A separate reviewer should verify the completed archive.
