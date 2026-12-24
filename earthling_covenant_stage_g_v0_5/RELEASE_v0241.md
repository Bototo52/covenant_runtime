# Stage F v0.24.1 • Engineering candidate

Independent review is pending. Stage G stays on its frozen v0.24 baseline. No certification or rebase is authorized by this package.

## Scope

An admitted order with zero solo debit on a loss is spared from group referral when a positive solo debit remains. Verified displacement counts as a debit. The group total includes all remaining joint shares, including the 1/6 assigned to a solo-zero order in case 1502. Only active orders set the group limit or trigger a disagreement. The solver settles survivors again. Probe K with separate branches is a fixed regression.

If filtering empties a group or its remainder after a disagreement, use the full group or remainder. This is a defensive guard. The direct tests in test_group_guard.py inject synthetic group data. They do not establish reachability through normal settlement. Fallback deletion is excluded from required mutation results by the builder decision allowed in the check note.

The individual check (single_over), solo admission and retained protections are unchanged. The two scripts in review_r2 are evidence for a future ruling. Both printed identical results on this build and v0.24. Their outcomes remain outside the acceptance criteria. The model identifier changed, so a new ledger digest need not equal its predecessor.

## Reproduction

Use the README commands and run the following from the extracted candidate. Supply paths to extracted package roots containing stage_f. The second comparison uses the same random draws as the property checker. Relabeling consumes random numbers and changes later trees.

```sh
python3 -B compare_r2.py "$V024" "$V023"
PROPERTY_STREAM=1 python3 -B compare_r2.py "$V024" "$V023"
PYTHONPATH=. python3 -B review_r2/per_order_check_case.py
PYTHONPATH=. python3 -B review_r2/case_3687.py
```

The comparison checks applied orders, awards, referral reasons and counted debits against v0.24. It reports whether awards and applied orders match v0.23 on changed cases. Case indexes start at zero. These samples do not establish a population rate or exhaust all possible inputs.

## Builder observations

In the direct seed 2412 sample, 6 of 4,000 outcomes changed at indexes 221, 480, 1019, 1416, 1502 and 3089. Across seeds 2412, 7 and 99, 14 of 12,000 direct cases changed. With relabeling, 2 of 12,000 changed. Each added a previously group-referred order with zero solo debit. All changed awards and applied sets matched v0.23. The property checker found zero violations in 12,000 settlements.

The original seven r2 tests passed. Six peer probes ran with local imports. Four synthetic group checks passed. Five targeted edits were detected by assertion failures. The inherited mutation runner also counts errors as detections and lists them separately in the evidence. During development an outdated model identifier assertion was corrected. The first 45 inherited mutations were repeated after correction and their rerun results supersede the initial results.

The Stage F gate passed 24 cases and detected all 37 switches. Both settlement grids had zero mismatches (360 transfer and 1,800 ceiling cases). The live attribution outputs matched all 72 grid and 8 nested fixtures. Both regenerated CSVs matched v0.24, including the 186-schedule ecology experiment. All 4,000 role histories passed.

The corrected five-suite run passed 496/496. Historical replays reported no issues. All 3,000 order trees passed, with 5,585 causal findings checked and no violations. The clean mutation control passed. All 269 inherited edits were detected, including 22 marked as stopped with an error. See evidence/v0241_checks for the consolidated results. The five new mutation checks are additional to those 269.

The baseline archive is earthling_covenant_stage_f_v0_24.zip with SHA-256 5b3a463f8f80c34b4c863f60d483ae720fa00655fb8ca333484abd9e59672b5a. The seven ruling tests and property checker come from Stage_F_v0241_Handoff_r2.zip with SHA-256 641360856da83e163dbc07be03457c185a9e85a45ae7c6891d85e06463f272a2.
