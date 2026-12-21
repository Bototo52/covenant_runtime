# Stage F v0.24.3 • Builder handoff for independent review

**Stage G remains on hold.** Review the implementation and Amendment 6 separately. The two decisions on settlement order and deferral of the per-order ruling are recorded in the 19 December 2026 handoff. The amendment header records the status of the actual wording.

## What changed

C11 involved five orders. P1, Q1 and T disagreed over a loss ceiling. The previous build referred A and A2 too, using charges from a settlement that still included the three departing orders. In v0.24.3 the solver removes the three orders, recalculates the awards, and applies A and A2.

The sole settlement edit removes the trailing `or rest` from `active_rest`. When the disagreement removes every eligible order, the referral loop has no further recipients in that pass. All remaining uses still count toward the total and minimum effective ceiling. The initial `or group` fallback still applies to a group with no positive solo debit. The version label in the ledger is now `stage_f_v0.24.3`.

| Case | Expected behavior |
|---|---|
| C11 | Refer P1, Q1 and T first. A and A2 then apply with the same awards as when settled by themselves. |
| C10 | Refer S and T first, then A and A2 on the recalculated settlement. P1 and Q1 remain applied. |
| C10b | Reconsider the two solo-zero orders after the first disagreement. Their own disagreement is then visible. |
| C12 | With a positive-debit order present, zero-debit orders do not trigger disagreement. L2 usage is 9/8, below the governing limit. |
| C13 | Using a solver a second time yields the same outcome as a fresh solver in C1. |
| C5 and C9 | A spared order’s own ceiling and a retained protection still bind. |
| 3687 and the separate per-order example | Output matches v0.24.2. These are compatibility observations while the policy decision is deferred. |

## Questions for the independent reviewer

Check §6.1 against the actual debit calculation before approval. With one verified and one unconfirmed donor and an unconfirmed recipient, the solver can record 1 unit withheld and 1/2 unit of verified displacement but a solo debit of 1. Adding those quantities produces 3/2. Both are positive for the referral decision. Run `python3 -B review_amendment6.py` to reproduce this distinction. One possible clarification is “An order’s solo debit is the amount charged to that loss when the order is settled alone, accounting for withholding and verified displacement.”

In §6.4, the protection for other losses concerns the scope of referral. Re-settlement can still recalculate awards. The fallback is evaluated per loss. Review the disagreement rule against Gate v1.3 §3, titled “Shared Loss Register & Pre-Commit Joint Budgeting”, and Amendment 4 §§3.1 and 3.3.

## Reproduction

Use Python 3.12 or later with assertions enabled. Run from the extracted root with the corrective v0.24.2 archive and its extracted directory alongside it.

```sh
python3 -B check_release.py ../Stage_F_v0242.zip
python3 -B compare_v0243.py ../earthling_covenant_stage_f_v0_24_2
```

The release verifier runs the standing gate automatically. Supplying the archive also checks the complete solver against the one-edit specification, compares the ledger and verifies the frozen files. The README lists the longer campaigns. The original handoff is in `review_0243/`. The new tests match its file byte for byte. Prior evidence and release notes describe historical builds.

Although the handoff anticipated no change to `plant_bugs.py`, the mixed-ceilings mutation embeds the removed fallback in its source pattern. The pattern was updated to keep that mutation executable. Restoring same-pass referral is detected independently by C10 and both C11 assertions. Restricting the minimum to `active_rest` is detected by assertion failures in C5 and C9. Removing the whole-group fallback is detected by C4 and C4b. The pre-settlement replay test now supplies a real order and verifies the group check ran.

## Provenance

| Input | SHA-256 |
|---|---|
| Stage_F_v0242.zip | `d76c3b0b80f7be0900786b93a0dde49ccefbc8c088c2bf0755088f928801f88f` |
| Stage_F_v0243_Handoff.zip | `d4e1acd32bf47fa7a06c70a485cafb00a7e2df5b31f300099d5e0014655ef3e7` |

## Stage G

Keep the current Stage G baseline until independent review clears this candidate and the three host issues are resolved. Those issues are checkpoint recovery after a failed write, external anchoring for decision journals and successful cold boot with durable pending referrals during transport outages. This archive changes no Stage G files.

## Builder evidence

The logs in `evidence/v0243_checks/` cover this build. The two failures in `baseline.txt` are the expected C11 failures on the unmodified corrective v0.24.2 source. The current run is in `standing.txt`.

| Check | Result |
|---|---|
| Five existing suites | 496/496 passed |
| Permanent gate | 40/40 passed, including the five supplied tests |
| Historical replays | 63 expected results and six identical baseline CSVs |
| Acceptance and switch audit | 24/24 cases, 37/37 intended catches and 37/37 neutralized controls |
| Inherited mutation sweep | 269/269 detected, including 22 error stops |
| Targeted mutations | Five prior and three current edits caught by assertions |
| Reviewer variable ceilings | Zero breaches across 8,549 settlements |
| Additional variable limits and original properties | 12,000 trees and 12,000 settlements respectively, no violations |
| Grid checks | No mismatches in 360 transfer and 1,800 ceiling cases |
| Random campaigns | 3,000 order trees and 4,000 role histories passed |
| Causal review | 5,585 findings checked over 3,000 trees, no failures |
| Ecology | 186 schedules with byte-identical result CSV |

The direct comparison found no changes across 12,000 single-ceiling settlements on seeds 2412, 7 and 99. The original reviewer fixtures C1–C10, C4b and C6b had identical output, as did the two deferred per-order examples. C11 is a fixed counterexample outside that comparison. The randomized results do not establish equivalence for every tree.
