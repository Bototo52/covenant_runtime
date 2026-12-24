# Stage F v0.17 independent review kit

Read `Stage_F_v017_Review.md` first. This kit holds independent checks and the output they produced. It includes no production patch. Keep it outside the extracted release. Run from the release root (the folder holding `stage_f` and `tests`) with assertions enabled, and set R to this kit's absolute path.

```sh
export PYTHONPATH=.:$R
(cd "$R" && sha256sum -c SHA256SUMS.txt)
sha256sum -c SHA256SUMS.txt
python3 -B "$R/test_v017.py" SharedSlack
python3 -B "$R/test_v017.py" NestedCeilingScope
```

`SharedSlack` checks published rules. On v0.17 it runs 6 tests: 3 rounds cannot be settled and the grid assertion fails in 25 of 48 settings. A corrected release should pass all 6. The 2 controls pass now and should keep passing.

`NestedCeilingScope` tests a reading that needs Sal's decision (Finding 2). On v0.17 it runs 3 tests and fails 1. If nested orders are meant to be referred when their ceilings disagree, reverse its last test and amend the gate's wording.

Both commands exit 1 on v0.17. No Stage F fault switch is set. The probes use unmodified production code and the release's own fixtures.

## Matched examples

```sh
python3 -B "$R/probe_slack.py"                       # Finding 1, with the recovery check
python3 -B "$R/grid_slack.py" /tmp/slack_grid.csv    # 120 settings
cmp /tmp/slack_grid.csv "$R/slack_grid.csv"
python3 -B "$R/probe_nested_ceiling.py"              # Finding 2
```

`probe_slack.py` prints each arm (no orders, A alone, B alone, both, in both filing orders), then shows that a failed round changes nothing, fails again on retry, and settles once one order is withdrawn.

To compare with the v0.16 sibling loop, make a separate copy and run the same grid there:

```sh
python3 -I "$R/make_sequential_copy.py" /path/to/v0.17 /tmp/sequential
(cd /tmp/sequential && PYTHONPATH=.:$R python3 -B "$R/grid_slack.py" /tmp/seq.csv)
cmp /tmp/seq.csv "$R/slack_grid_sequential.csv"
```

The copy changes only the loop in `Orders.settle`. It is for comparison, not a proposed fix.

### How to read slack_grid.csv

Each row is one setting: the small and large all-or-nothing needs in A and in B, the root's supply and each child's supply. C always has one all-or-nothing need of 0.5 and room for it locally. The three outcome columns are A's order alone, B's order alone and both orders. "No shortage case to order on" means the child was not short in round 1, so no order could be filed. The last column is the root's extraction when both orders were filed and the round settled.

## Captured output

| File | Contents |
|---|---|
| `slack.txt` | `probe_slack.py` on v0.17 |
| `slack_grid.csv`, `slack_grid.txt` | The grid on v0.17 |
| `slack_grid_sequential.csv`, `slack_grid_sequential.txt` | The grid on the sequential-loop copy |
| `nested_ceiling.txt` | `probe_nested_ceiling.py` on v0.17 |
| `regressions.txt` | Both test classes on v0.17 |
| `regressions_sequential.txt` | `SharedSlack` on the sequential-loop copy |
| `release_runs.txt` | Summary of the release's own suites as rerun for this review |

Workspace paths in the logs are shortened to `<release>` and `<kit>`.
