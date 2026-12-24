# Stage F v0.14 review kit

Read Stage_F_v014_Review.md first. This kit includes tests and evidence only. It contains no production patch and no release archive.

## Run the new checks

Place this folder beside the extracted earthling_covenant_stage_f_v0_14 folder. Use Python 3.12 and a POSIX shell. Start in the extracted release root, the directory that contains stage_f. Run each group separately to see the expected failures. Do not enable Python’s optimization flag.

```sh
export PYTHONPATH=.
R=../Stage_F_v014_Review
(cd "$R" && sha256sum -c SHA256SUMS.txt)
sha256sum -c SHA256SUMS.txt
python3 -B "$R/probe.py"
python3 -B "$R/test_gate_findings.py"
python3 -B "$R/test_policy_options.py"
python3 -B "$R/timing_grid.py" /tmp/stage_f_v014_grid.csv
cmp /tmp/stage_f_v014_grid.csv "$R/timing_grid.csv"
```

The adopted-rule tests should return 1 with three assertion failures on unmodified v0.14. The separate policy file returns 1 with six failures. It tests the recommended choices. Do not add these six to the release criteria until the rules are adopted. The two scripts are intentionally separate.

The probe logs tuples of B’s preservation, applied order and overdue flag for order histories. The final six traces show round, B’s preservation, order ID, overdue flag and cumulative debit. The registrar controls include both panels. The referral example uses a separate commons in each child.

## Timing grid

- Withdrawn and lapsed rows vary the intervention round, the shorter order’s last round, the earlier award and whether outstanding cuts are reviewed each round. Expected and observed awards refer to B in the first round after the replacement’s scheduled end. In each case the older order remains inside its original date range.
- Referral tuples give sponsor holon, reviewer seat, sponsor identity and whether the sponsor acquired the stake after the referral. S sits on the review panel, T is the unrelated control. B is the ordering holon. A is the loss holon.
- Clock masks select a review before rounds 3 through 7. The least significant bit corresponds to round 2 and stays zero. Each six-character result has one bit for each round from 2 through 7. A 1 means B received 0.1 and a 0 means B received 0.5. Fixed opening stock isolates the governance choice.

## Repeat the release comparisons

The README in the release lists the bundled suites. For checksum and history comparisons, pass absolute or relative paths to the three indicated ZIPs. The checker normalizes the leading ./ on manifest paths.

```sh
python3 -B "$R/check_archives.py" ../earthling_covenant_stage_f_v0_14.zip ../earthling_covenant_stage_f_v0_12.zip ../earthling_covenant_stage_e_v0_3.zip
python3 -B evidence/independent_review_v0_12/test_amendment3_policy.py
python3 -B evidence/independent_review_v0_12/test_v012_retest.py
python3 -B evidence/independent_review_v0_2/review.py .
python3 -B evidence/independent_review_v0_2/oracle.py .
```

The second retest script and the historical v0.2 review each have one explained failure. Run the experiments in a disposable copy because they write the CSV. The included oracle log comes from the identical v0.2 oracle retained in the previous review kit.

```sh
tmp=$(mktemp -d)
cp -R . "$tmp/experiment"
(cd "$tmp/experiment" && python3 -B run_stage_f_experiments.py)
cmp "$tmp/experiment/evidence/stage_f_counterfactual.csv" evidence/stage_f_counterfactual.csv
```

## Mutation evidence

```sh
python3 -B "$R/sweep.py" 5
python3 -B "$R/check_errors.py"
python3 -B "$R/recheck_mutants.py"
```

sweep.py runs every supplied plant() through the usual unguided suites in temporary copies. The worker count is configurable. check_errors.py separately replays the individual detectors for entries marked as errors in the bundled evidence. recheck_mutants.py runs alternative test injections for indices 84 and 104. It is specific to this version. The sweep leaves the source archive unchanged. Local paths have been shortened in the logs.
