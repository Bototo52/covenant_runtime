# Stage F v0.18 | Proposed boundary checks

**Keep Stage F certification on hold.** The independent peer reports both the near-floor refusal and the 8-unit harvest against a 7.5 flow limit on the actual v0.17 release. The handoff now includes the ordinary-plan refusal, the reserve control and the two proposed ceiling clarifications. This supplement contains tests only.

## Evidence checked

The complete peer kit has SHA-256 `ee6962c845d418fd68f4096e9c676f4b8e2fbf70cd335e3c3e4bbd4921c4181f`. All 24 entries across the three manifests matched. All 17 original files including the original manifest were preserved. The uploaded confirmation matched the embedded copy. The peer's new trace and paired grid matched the earlier second opinion byte for byte. The names and assertion values for all five failing subcases matched as well.

The peer identifies the actual release by SHA-256 `e2d8d57abc836041364041d62399f2304692f72beb6c73e2751e42614a180dba`. I did not have that release ZIP. I replayed probe_high_stock.py on v0.16 with only the V017 sibling loop substituted as in the second opinion. Its output matched high_stock.txt byte for byte. The two new ceiling cases below are proposed gate tests. The reconstruction retains v0.16 ceiling logic, so its outcomes cannot establish how the actual v0.17 handles these new cases.

## Proposed gate wording

1. Evaluate proposals from the same automatic division. At every shared commons, account once for all competing draws and lawful amounts held back. If the proposals exceed available supply, refer together only those orders competing for additional supply at that commons. Recompute from the unchanged opening state and recheck every tier. Keep unrelated lawful orders in force.
2. Before writing any part of a round, independently verify each tier's spending by authorized source. Check preservation against ordinary supply plus authorized exceptions and reserve draw. Enforce the actual reserve authorization, the live harvest limit and the restrictions on preservation-only funds. Reserve refill must be nonnegative. If a defect leaves invalid funding after resolution, reject the entire commit without changing state. An ordinary disagreement between lawful panels must still resolve to a feasible round.
3. For the same physical withholding covered by nested orders, charge overlap once. Cumulative use must remain strictly below every applicable effective ceiling. A higher tier cannot reimpose the same cut after the lower limit binds. A difference between nested limits alone does not require referral.
4. When separate branches rely on different effective ceilings for the same loss, refer them symmetrically even under a common ancestor order. Retain compatible ordinary ancestor instructions and redistribute supply they leave unused.

## Run from a candidate release root

Set REVIEW to the absolute directory containing the extracted test file. Python 3.12 or later and the candidate's existing tests package are sufficient.

```sh
PYTHONPATH=. python3 -B "$REVIEW/test_v018_boundaries.py"
```

The ten methods supplement the earlier SharedSlack, NestedCeilingScope, test_shared_supply.py and check_grid.py cases. Keep all prior checks. The new methods use the release fixtures and exercise the public round interface.

| Condition | Expected outcome |
|---|---|
| Either sibling alone | 6.5 total. The one order stands. |
| Ordinary plan, both orders, insufficient capacity | 5 total after both referrals. No negative refill or aborted round. |
| Short plan, both orders, no reserve | 5 total after both referrals. No 8-unit harvest. |
| Short plan, authorized reserve available | 8 delivered with 0.5 drawn from reserve and 7.5 harvested. Both orders stand. |
| Shared nested debit reaches 1.2 exactly | After 0.6 of prior use, block another shared 0.6. Pay 0.5 each to A and B and keep cumulative use at 0.6. |
| Nested cumulative 0.8 with limits 1.2 and 2 | Both orders stand. Count the overlapping 0.4 once per round. |
| Independent raise to 2 for both orders | Cumulative use of 1.2 is lawful. |
| Mixed sibling limits beneath an ordinary parent | Refer A and B. Retain the parent and redistribute to 1 each. Cumulative use stays at 0.4. |
| Compatible limits beneath that parent | All orders stand, A and B receive 0.8 each and cumulative use reaches 0.8. |
| Ordinary parent alone | Both branches get 1 after redistribution. No loss debit. |

The attached log comes from the **reconstruction** on Python 3.12.16. Six control methods pass. Four methods expose behavior the proposed gate rejects, across six failed assertions and two exceptions in subtests. The expected release result is ten passing methods. The peer's actual-release run covered the earlier tests only.

One additional implementation check is still needed. Inject an over-budget plan directly between order resolution and settlement so the final guard must reject it independently. Verify the opening checkpoint survives unchanged and removing the guard breaks that test. The end-to-end cases here may all pass once the resolver is fixed, even with that guard absent.
