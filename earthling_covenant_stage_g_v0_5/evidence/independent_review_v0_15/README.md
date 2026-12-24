# Stage F v0.15 review kit

Read Stage_F_v015_Review.md first. This kit contains tests and evidence only. Use an extracted copy of the release separately. Run Python 3.12 with assertions enabled. From the package folder containing stage_f and tests, set R to this kit’s absolute directory.

```sh
export PYTHONPATH=.
R=/path/to/Stage_F_v015_Review
(cd "$R" && sha256sum -c SHA256SUMS.txt)
sha256sum -c SHA256SUMS.txt
python3 -B "$R/test_v015.py" -v
```

On the reviewed build the last command deliberately exits 1. It has 12 passing controls and eight assertion failures. Run JointDeadline, ReferralStakes or ShortageContinuity separately by appending that class name. The last class isolates the recommended reading of continuous shortage. None of the new examples sets an engine fault flag. They use the release’s public methods and test fixture constructors with independently specified expected payments and eligibility.

## Detailed examples

```sh
python3 -B "$R/joint.py"
python3 -B "$R/referrals.py"
python3 -B "$R/recategorize.py"
python3 -B "$R/grid.py" /tmp/stage_f_15_grid.csv
python3 -B "$R/series.py" /tmp/stage_f_15_series.csv
cmp "$R/grid.csv" /tmp/stage_f_15_grid.csv
cmp "$R/series.csv" /tmp/stage_f_15_series.csv
```

The CSV generators report observations. Use test_v015.py for pass/fail assertions. The cmp commands compare the submitted build against the observations recorded here. A successful correction should change those files.

* In grid.csv the joint settings are (inner share b, root award c for C, exact previous outcome). Root directs (1−c, 1/2, c). Inner directs (b,b). The exact variant repeats the whole previous allocation and reviews A. The second variant holds only B’s earlier cut constant and needs no review of A. B’s previous review remains outstanding in both. Cases labeled reviewed also complete B’s review.
* Stake settings are (holon, seat, rounds of sponsorship). The repeated referral covers rounds 2 and 3, with a decision on review after round 4. Two controls end the referral after round 2.
* Classification settings are (initial demand per person, demand from round 2, review completed, fresh order). A and B have equal demand and share a single unit.
* In series.csv every history starts with the same cut in round 2. From round 3, ordinary has no orders, single renews the original allocation, pair renews two one-round orders, lasting leaves the two orders on file, and reviewed completes all cuts before renewing the pair. The other histories review A alone. Balancing shocks restore identical opening stocks in the two constrained commons. They are calculated from delivery by replaying public round calls. The histories measure governance outcomes under controlled supply.

## Reproducibility checks

The original release README contains the combined test, acceptance, switch, additional and historical commands. Regenerate its experiment CSV in a disposable copy. The primary archive is unchanged throughout this review.

```sh
python3 -B "$R/oracle.py" .
python3 -B "$R/targeted.py"
python3 -B "$R/sweep.py" 6 > /tmp/stage_f_15_mutations.txt
python3 -B "$R/check_errors.py" /tmp/stage_f_15_mutations.txt
python3 -B "$R/check_archives.py" /path/to/earthling_covenant_stage_f_v0_15.zip /path/to/earthling_covenant_stage_f_v0_14.zip /path/to/earthling_covenant_stage_e_v0_3.zip
```

The archive comparison requires all three ZIPs. All new regression cases need only v0.15. The sweep calls the submitted plant function on each edit in its own temporary tree. Adjust worker count for available resources. Its detailed error replay requires the complete sweep log. The arithmetic oracle comes from the earlier independent review. The two timing CSVs use the submitted and retained versions of the earlier review fixtures. Verification logs may include paths relative to the original review workspace. Absolute local paths have been shortened.

## Additional clock tests

```sh
python3 -B "$R/test_clock_edges.py"
python3 -B "$R/replay_clock.py"
```

The first command runs three passing tests on the clean release. The second checks the clean release plus each of the three escaped edits in separate temporary copies. It expects a deliberate assertion failure on each edited copy and verifies that the tests did not stop with an error. The diagnostic priority check for #188 is optional. These are separate from the 20 tests in test_v015.py.
