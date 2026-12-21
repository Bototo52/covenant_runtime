# Stage F v0.20 verification record

**Engineering review candidate. Independent certification remains open.** The checks below were run while building the candidate. They cannot substitute for an outside review of the completed archive.

The source archive `earthling_covenant_stage_f_v0_19.zip` was 558,586 bytes with SHA-256 `57a28e6b25f151724c1eab04467e49d043d371579762ec67ab00a44faa7119e2`. Its 251 internal manifest entries matched. The baseline passed 420 unit tests. The original gates through v1.3, Amendments 1–4, all 36 Stage A–E files, supply rules, experiment module and 186-schedule CSV are unchanged. Amendment 5 retains its prior bytes and adds §4 prospectively. The new model label is `stage_f_v0.20`.

## Accounting controls

| Run | Grid failures | Nested failures | Strict process exit |
|---|---:|---:|---:|
| Supplied v0.19 grid and archived v0.18 nested log | 30/72 | 3/8 | 1 |
| Fresh v0.19 baseline replay | 30/72 | 1/8 | 1 |
| Fresh v0.20 candidate | 0/72 | 0/8 | 0 |

On v0.19, the grid matched the historical CSV byte for byte. Transfer amounts were high on 28 rows and low on two. Ten rows recorded transfers without a recipient gain. The four nested failures reported in the handoff did not reproduce on this archive. The one v0.19 failure occurred with all three orders active. Transfers summed to 41/150 for a gain of 1/6. The v0.20 records assign exactly 1/6 from A to B at the intermediate tier, zero from C to B, zero to L and 1/6 to M.

Both the stored and regenerated v0.20 grid agree byte for byte with the independent expected CSV. The original strict checker and all three reports are in [the attribution folder](evidence/v020_attribution_oracle/README.md). The six positive and negative fixture controls passed. The review cases and physical transfer journal serve different purposes. Use the journal when reconciling all recipient gains.

## Executed checks

| Check | Outcome | Evidence under `evidence/` |
|---|---|---|
| Authority, independence, governance, interactions, adversarial | 64 + 165 + 47 + 131 + 27 = 434 passed | Five matching `stage_f_*.txt` logs |
| New accounting and boundary tests, included above | 14 passed | `v020_replays/stage_f_v020_checks.txt` |
| Acceptance and independent switch audit | 24 clean, 37 intended catches, 37 neutralized passes, 0 unused | `stage_f_acceptance.txt`, `stage_f_switches.csv` |
| Historical reviews, supplements and other checks | 53 commands returned expected outcomes, six baseline CSV comparisons matched | `v020_replays/index.txt` |
| Three-branch shared-loss grid | 144 rows, 0 mismatches | `v020_replays/v018_grid.txt` |
| Random order trees and competing branches | 0 broken across seeds 0–2999 | `stage_f_random_orders.txt` |
| Random role changes | 0 broken across seeds 0–3999 | `stage_f_random_roles.txt` |
| Ecological counterfactuals | 186 schedules × 8 arms × 600 rounds, byte-identical CSV | `stage_f_counterfactual.csv` |

Two prior checks deliberately return exit 1. The v0.2 test `indivisible_partial_recognition` expects the former Rule E treatment. The v0.12 test `test_overlap_only_when_effective` assumes an overdue, unreviewed order can keep cutting. Both failures are retained in `v020_replays/old02.txt` and `old12.txt`. The replay driver checks the failure names and counts.

During development, 27 of the 3,000 trees exposed underreporting of lower-tier withholding at an outer tier. The corrected report takes the union of idle amounts per claimant across active nested tiers. Order-specific costs remain separate. Six regression seeds and the complete rerun passed.

## Source mutation audit

All 233 single-edit patterns matched once and compiled. The unchanged test driver passed. The full sweep detected 233/233 in fresh temporary copies. The first failure determined the category.

| Outcome | Count |
|---|---:|
| Assertion or acceptance check | 211 |
| InvariantError | 4 |
| PermissionError | 4 |
| ValueError | 10 |
| TypeError | 3 |
| StopIteration | 1 |
| Survived, failed to plant or test infrastructure failed | 0 |

The 22 exception stops provide weaker evidence than a direct assertion. [The CSV](evidence/stage_f_v020_mutations.csv) gives the first test and exception detail for each edit. The same clean timing order runs for every edit. A separate diagnostic, `python3 -B replay_attribution_mutations.py`, confirmed that the local-first, counterfactual-transfer and nested-double-debit edits each fail a dedicated accounting assertion. Those three replays add no detections to the full sweep.

## Independent review priorities

1. Recheck equal-tier ties. The engine prioritizes cuts that cannot lawfully remain withheld and uses proportional matching within a tied group.
2. Check overlapping orders on distinct losses. The existing independent ceilings can constrain the same underlying cut. Physical idle supply must be read from the union of withholdings, never by adding those ceilings or adding parent and child totals.
3. Review the distinction between the full transfer journal and cases grouped under a single decision. Confirm that an order with zero physical debit can still disqualify its panel from review.
