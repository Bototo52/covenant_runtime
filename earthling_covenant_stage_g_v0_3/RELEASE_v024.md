# Stage F v0.24 | One ceiling rule for all settlements

**Engineering candidate. Keep Stage G certification on hold pending independent review of this archive.**

The input archive was v0.23, SHA-256 `b3fc563c40bf85b5247f6ab62d73803d82c7d30398381f8579b50fc08d61fb75`. The original ZIP and frozen policy files are unchanged. The ledger model identifier advances to `stage_f_v0.24`.

## What Probe F established

In round 3, the lower order exhausts its half-unit ceiling for A and is refused. The middle order proposes to move half a unit from A to B and keep half a unit back from C. The earlier solver admitted this order alone. When it ran the joint pass, it counted every proposed cut in the preliminary ceiling check, including A's transfer. It rejected the same order. Both original [probe](evidence/peer_review_v0_23/probe_f_initial.py) and [expanded probe](evidence/peer_review_v0_23/probe_f.py) reproduce this on v0.23.

| Round 3 case | Middle order | Loss L charged | Sibling inquiry |
|---|---|---:|---|
| Transfer A to B and hold C | Applied. A receives 1/2, B receives 3/2 and C receives 1/2. | 1/2 | Examines the middle and sibling orders. Only the sibling contributes to its cut. |
| Physically hold A instead | Referred. A keeps 1. | 0 | Examines the sibling alone. |

Both cases reconcile with the ledger. The new [grid](evidence/v024_checks/transfer_grid.py) covers full, partial and zero transfers, two opening loss balances, five amounts held from C, two middle ceilings and six filing orders. The old engine missed 60 of 360 settlements. The candidate matches all 360, including 120 approvals and 240 referrals. See the [baseline](evidence/v024_checks/before_grid.txt) and [candidate](evidence/v024_checks/transfer_grid.txt) outputs.

### Limits of the finding

The sibling's list of examined orders is an eligibility list. Membership alone proves neither material contribution nor a mistaken escalation at 13 orders. In the transfer case the middle order belongs in the inquiry. In the control it must stay out. Both the 12-order boundary and 13-order precaution tests remain in the suite. The supplied two-order example establishes an erroneous refusal. It does not demonstrate a separate false escalation at 13.

## Implementation and review scope

The [peer patch](evidence/peer_review_v0_23/trial.diff) was applied to an isolated v0.23 copy. The unchanged 189 interactions, 27 adversarial tests and switch audit all passed. The candidate also removes the unused provisional calculation and its return value. This required changing a sixth source mutation that still used the previous private method signature. The five mutation sites identified in the note are covered too. See the [complete solver diff](evidence/v024_checks/actual.diff).

The solver calculates the proposed physical journal before enforcing ceilings. It checks each order's full cost, then each shared loss's combined debit after removing overlap. A failed check drops the affected orders and recomputes the division before commit. Only an otherwise eligible solo order that reaches its own ceiling can leave new protection. Physical withholding and verified displacement still count. A transfer to another verified claimant alone cannot trigger that protection.

### Verification

| Check | Candidate result |
|---|---|
| Five unit suites | 496 unique passes. Interactions 193, adversarial 27, authority 64, independence 165 and governance 47. |
| Blocking acceptance | 24/24 clean. The audit caught 37/37 faults, passed 37 neutralized controls and found zero unused switches. |
| Full source mutation sweep | 269/269 detected. 247 assertion or gate failures and 22 exception stops. |
| Targeted source edits | 9/9 stopped on their intended assertions, including all three new edits. |
| Replays | 63 expected command outcomes, six matching baseline CSVs and both versions of Probe F. |
| Earlier checks | All 17 v0.21 independent tests, 10 v0.22 checks and 6 v0.23 checks passed. The 1,800 earlier ceiling settlements matched. |
| Physical attribution | 72/72 live grid cases and 8/8 nested cases matched. The historical negative control failed as intended. |
| Random checks | Zero reported rule failures over 3,000 order trees and 4,000 role histories. |
| Matched sample | 3,000 seeds, 96,663 recorded calls and 0 differing seed records |
| Release checks | 72 protected files and Amendment 5 match v0.23. The 186-schedule ecological CSV and the switch CSV are unchanged. |

The sample counts calls including retries and alternate arrangements. Matching digests cover applied orders, preservation awards, total delivery, transfers, withholding, costs and loss balances. The targeted examples demonstrate that the fix can change awards outside this sample.

The exception stops comprise 4 InvariantError, 1 KeyError, 4 PermissionError, 3 TypeError, 10 ValueError. The [mutation CSV](evidence/stage_f_v024_mutations.csv) records every edit and first detection. The full run used the same fail-fast order for every edit. The [targeted checks](evidence/v024_checks/targeted_mutations.txt) were separate. Existing edits 64, 67, 202, 203, 223 and 262 now operate on the updated solver. New edits 266–268 separately reintroduce a donor veto at the individual or group check, or substitute the net debit for individual cost.

The [replay driver](replay_reviews.py) requires exactly two historical scripts to return exit 1. The v0.2 indivisible-need expectation and the v0.12 overdue-order expectation predate later rulings. It checks their failure names and counts. All other replay commands must exit zero. See the [replay index](evidence/v024_replays/index.txt).

### Independent review priorities

Check cases in which a protected donor transfers some units while the rest are withheld, especially under nested orders sharing the same loss. Check individual cost and aggregate debit independently. The builder ran the tests. This release does not supply independent certification or an external escalation service.
