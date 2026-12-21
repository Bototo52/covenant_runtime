# Stage F v0.21 verification record

**Engineering review candidate. Independent certification remains open.** The checks below were run by the builder while building the candidate. They cannot substitute for an outside review of the completed archive.

The source archive `earthling_covenant_stage_f_v0_20.zip` was 697,540 bytes with SHA-256 `4bebe94e7f49fb5c8d82956f805d8814a306e75b59899df5d9e743e922a86a13`. Its 372 manifest entries matched. The original gates through v1.3, Amendments 1–4, all 36 Stage A–E files, the supply rules, the physical attribution module, the experiment module, the attribution kit and both result CSVs are byte-identical to v0.20. Amendment 5 retains its prior bytes and adds §5. The new model label is `stage_f_v0.21`, so every ledger hash differs from v0.20.

## What was built

Amendment 5 §5, as approved on 18 December 2026: the subset definition of material contribution, the 12-order pilot limit with escalation, the no-eligible-panel fallback, and three separate ledger records.

| File | Change |
|---|---|
| `stage_f/causation.py` | New. The subset test, the limit and the findings. |
| `stage_f/coupling.py` | Settlement keeps its solver so the round can be settled again with fewer orders. Contributing orders join the acts behind each `WITHHELD` and `REALLOCATION_CUT` case. The ledger gains `causal_review`. `review_eligibility` reports who may review and whether a roster is exhausted. |
| `stage_f/orders.py` | One new field on the division, carrying the inquiry. |
| `stage_f/ledger.py` | Model label. |

## Physical accounting is unchanged

| Check | Outcome | Evidence under `evidence/` |
|---|---|---|
| Attribution kit, live on v0.21 | 0/72 grid and 0/8 nested failures; both outputs equal the stored v0.20 fixtures byte for byte | `check_release.py` |
| 3,000 random trees against v0.20 | 96,663 round settlements, 0 trees differ in any award, transfer, hold, exception cost or loss balance | `v021_causal_independence/compare_with_v020.txt` |
| Ecological counterfactuals | 186 schedules × 8 arms × 600 rounds, CSV byte-identical to v0.20 | `stage_f_counterfactual.csv` |
| Fault switch audit | CSV byte-identical to v0.20 | `stage_f_switches.csv` |
| Six historical grid CSVs | all match their baselines | `v021_replays/index.txt` |

One stated reason changed. In random tree 1087, round 3, an order waits in both versions. v0.20 gives the reason as its loss authority not being in force. v0.21 gives the overdue review of a cut it contributed to, which is checked first. Nothing delivered differs. The tally `waits: not in force` falls from 20 to 19 for that reason, and every other tally in both random suites equals v0.20.

## The approved regression table

| Scenario | Result in v0.21 | Test in `tests/stage_f_v021_checks.py` |
|---|---|---|
| Child + root, hold charged to M | Child and root panels barred, intermediate and outside panels eligible | `test_child_and_root_hold_charged_to_m` |
| All three orders | Child and root barred from the hold, intermediate eligible | `test_all_three_orders` |
| Child receives zero debit | Exclusion remains, for the hold and for A's transfer | `test_zero_debit_gives_no_exemption` |
| Unrelated sibling order | Its panel stays eligible, and the contributing panels stay barred | `test_unrelated_sibling_order_stays_eligible` |
| Independent replacement panel | Review permitted in every scene | `test_independent_replacement_panel_may_review` |
| Two sufficient orders | Both barred, for the same transfer and for the same hold | `test_two_sufficient_orders_are_both_barred` |

Further checks cover a mitigating order, the three ledger records, reproduction of every finding from its record, panel exhaustion, the limit at 2, 3, 12 and 13 orders, and the definition alone on settlements written out by hand.

## Consequences to review

1. **The root's panel is barred from the review of A's transfer in the three-order case.** v0.20 allowed it. With the child's order in force, the root's order moves A's 1/6 to B without the intermediate order. This is the redundant-cause rule applied to a transfer.
2. **Exclusion can cross branches.** In the four-order sibling scene the child's panel is barred from the review of D's cut. With the intermediate order on file, the root's order takes effect only because the child's does (`test_referral_interactions_count`).
3. **Contributing orders wait with the case.** An order named as contributing waits once that case's review is overdue, as an overlapping order already did under §1. This is how the no-eligible-panel fallback reaches the order charged nothing.
4. **Sections 1 and 2 still bar panels the subset test does not name.** Removing either older rule is now caught only by `test_section_1_overlap_still_bars_without_a_causal_finding`. The random trees contain rounds where the older rule adds an exclusion, for example tree 119.
5. **No order is excluded as unrelated.** §5.2 permits it on a demonstration. A first version kept unrelated orders in force in every comparison and one check. That hid a redundant cause in a hand-written case, so it was removed.

## Executed checks

| Check | Outcome | Evidence under `evidence/` |
|---|---|---|
| Authority, independence, governance, interactions, adversarial | 64 + 165 + 47 + 156 + 27 = 459 passed | Five matching `stage_f_*.txt` logs |
| New causal-independence tests, included above | 25 passed | `v021_replays/stage_f_v021_checks.txt` |
| Acceptance and independent switch audit | 24 clean, 37 intended catches, 37 neutralized passes, 0 unused | `stage_f_acceptance.txt`, `stage_f_switches.csv` |
| Historical reviews, supplements and other checks | 54 commands returned expected outcomes, six baseline CSV comparisons matched | `v021_replays/index.txt` |
| Three-branch shared-loss grid | 144 rows, 0 mismatches | `v021_replays/v018_grid.txt` |
| Random order trees and competing branches | 0 broken across seeds 0–2999 | `stage_f_random_orders.txt` |
| Random role changes | 0 broken across seeds 0–3999, tallies equal to v0.20 | `stage_f_random_roles.txt` |
| Causal findings replayed by a separate route | 0 failures across seeds 0–2999: 4,551 cases, 5,585 findings, 6,223 witnesses reproduced | `v021_causal_independence/random_causal.txt` |
| Three physical attribution edits | each fails a dedicated accounting assertion | `replay_attribution_mutations.py` |

The separate route prepares whole rounds again from the state before the round, with the orders of the absent holons taken off the file. It shares no code with the subset solver beyond the round itself. In 633 findings a contributor was found only by a subset smaller than all the others, which one-at-a-time removal would have missed.

As in v0.20, two prior checks deliberately return exit 1 (`old02`, `old12`). The replay driver checks the failure names and counts.

## Source mutation audit

All 247 single-edit patterns matched once and compiled. The unchanged test driver passed. The sweep detected 247/247 in fresh temporary copies. The first failure determined the category.

| Outcome | Count |
|---|---:|
| Assertion or acceptance check | 226 |
| InvariantError | 4 |
| PermissionError | 4 |
| ValueError | 10 |
| TypeError | 3 |
| Survived, failed to plant or test infrastructure failed | 0 |

Fourteen edits are new and target §5: one-at-a-time removal, ignoring conversion into withholding, counting a mitigating order, measuring a transfer as a hold, presuming independence above the limit, not enforcing the limit, leaving contributors out of either review bar, keeping every order in force in the comparisons, self-review on exhaustion, not reporting exhaustion, and three ledger omissions. All fourteen fail an assertion. Two v0.19 edits were repointed at code that moved, with the same meaning. The 21 exception stops provide weaker evidence than a direct assertion. [The CSV](evidence/stage_f_v021_mutations.csv) gives the first test and exception detail for each edit.

On the first sweep two v0.19 edits survived, because §5 had come to cover every fixed test of the §1 overlap rule. The random trees showed the older rule still adds exclusions, so a test that isolates it was added and the sweep was run again in full.

## Not done

- No fixed test builds a real tree with more than 12 orders in force. The limit is tested by lowering it to 2 and 3 on a real tree, and at 12 and 13 on hand-written settlements.
- The random suites do not search trees deeper than those of v0.20, and they rarely put more than four orders in force.
- The test timings in `tests/clean_timings.txt` were recorded again for 459 tests, so the fail-fast order differs from v0.20's.

## Independent review priorities

1. Check the definition against cases of your own, especially the two consequences that widen exclusion (1 and 2 above).
2. Check that settling with a subset of orders is a fair counterfactual. It uses the same automatic division, opening loss balances, ceilings and review deadlines as the round, and drops only the absent orders.
3. Decide whether exhaustion should act at once instead of at the review deadline.
4. The v0.20 priorities remain open: equal-tier ties, and overlapping orders on distinct losses.
