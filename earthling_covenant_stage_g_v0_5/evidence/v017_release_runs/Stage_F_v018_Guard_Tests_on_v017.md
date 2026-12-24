# Proposed v0.18 guard and exact-limit tests · run on the actual v0.17 release

The supplement's 5 files match their manifest. `test_v018_boundaries.py` is unchanged from the earlier supplement (`bbefcb64…824cad`). The v0.17 log it cites (`a61d3f05…724cc0`) matches the one delivered. Runs used the unmodified release (`e2d8d57a…180dba`, 158/158 manifest entries before and after) with Python 3.13.18.

## On the release

`test_v018_guard.py`: 3 methods, all failing, with 4 failures. The log matches the reconstruction's line for line, apart from traceback caret lines.

| Method | Actual v0.17 |
|---|---|
| `test_guard_root` | Fails: "InvariantError not raised". The injected 8 against 7.5 settles at the root. |
| `test_guard_intermediate_with_ample_root` | Fails the same way at mid. |
| `test_same_cut_cannot_survive_as_an_ancestor_order` | Fails in both filing orders: A 0.4, B 0, use 1.2, applied flags (mid False, root True). |

The injection point exists on the release (`HolonTree._pay_preservation`, returning `orders.Division` with `paid`). Both guard tests fail on the assertion they target, not on an unrelated error. The exact-limit test now records what the earlier log could not: root's order is the one left applied, reimposing the cut after mid's order reaches its ceiling.

## Positive control on the release

In a disposable copy I added two lines immediately after `used = total(paid_p, n)` and before Rule B in `stage_f/coupling.py`:

```python
if used > plans[n].preservation_capacity:      # TEMPORARY POSITIVE CONTROL ONLY
    raise InvariantError(f"{n}: preservation {used} exceeds authorized {plans[n].preservation_capacity}")
```

| Check with the control in place | Result |
|---|---|
| Both guard tests | Pass |
| Exact-limit test | Still fails, as expected. It needs the ceiling fix, not the guard. |
| Release acceptance and fault switches | 24/24 cases. 37/37 faults caught by the intended check, 37 neutralized passes, 0 unused switches. |
| Release unit tests, including the loss register | 373/373 |
| Standalone scripts (Amendment 2, review clock, v1.2 decisions, order accounting, v0.5, v0.6, E02 follow-up, Stage E review) | All pass |
| Generated histories | 0 broken rules in 1,000 order trees and 1,000 role histories |
| Shared-supply cases from the review kit, the addendum and the second opinion | Every overdraw is now refused with `InvariantError: <tier>: preservation … exceeds authorized …` before any state changes: near the floor, the "ordinary" path that raised a negative refill, the silent 8 against 7.5, and the intermediate tier. The tests still fail, because they expect the resolver fix: both orders referred and the round settled. |

So a check this simple fits every lawful case the release suites exercise and catches every overdraw form found so far. That supports making it the independent final guard. It is not the fix: the shared-supply resolver must still make lawful disagreements settle. The generated histories never produce an overdraw, so "no lawful case trips it" holds only for the cases those suites cover.

## For v0.18

* Keep the final guard separate from the resolver, and keep the second opinion's mutations, including one that removes the guard. With the resolver fixed, the end-to-end cases pass whether or not the guard exists. Only the injection tests prove the guard works.
* This control checks preservation against the plan's total authorized supply. As both supplements say, reserve authorization, eligible uses, live harvest limits and conservation still need their own checks.
* The guard fires before Rule B, so it also stops the negative-refill path. Guard `refill_amount` anyway, so that a refill is never computed from an overdrawn plan.

## Files

| File | SHA-256 |
|---|---|
| `v017_guard_log.txt` (release run) | `48b8f978227dbd92e10f0ba40ad02565608aee98a1dc9a10cc97854e0fef9dcb` |
| `v017_positive_control.txt` (guard tests with the control) | `c6762b1b88a20d1679adebd1790745879417dfd6309e3b5bfea107fed3e3b9cc` |
