# Stage F v0.24.1 sign-off: not signed off, and v0.24.2 requirements

19 December 2026. Fresh reviewer (no prior context) plus my reproduction. Archive reviewed: earthling_covenant_stage_f_v0_24_1.zip, SHA-256 22cf0115cd67f6a45e25133ed7619e5cdbed80a1614e4b7cbed9da919b59313d.

## Rulings (Sal, 19 December 2026)

1. **v0.24.1's certification is withdrawn.** The Stage G rebase stays unlocked until a reviewed v0.24.2 replaces it.
2. **Competing ceilings:** every governed order's ceiling counts toward the group limit, and only orders that hold supply back alone are referred (the one-line fix below). An order that holds nothing alone is not set aside under Gate v1.3 §3 for disagreeing on the ceiling.
3. **Fallback kept as is:** when every order in a group holds nothing alone, the whole group is referred and the automatic division applies.

## Required for v0.24.2

- Ship `fix_group_limit.diff` and rewrite `test_group_guard.test_zero_does_not_force_split`, which asserts the defect.
- Initialize `_solo_debit` in `Orders.__init__` so a replay before any settlement cannot crash.
- Restore the fallback mutations (`or group`, `or rest`, and both), each caught by a fixed test; at least one must take the two-loss path (`cases.py` C4 or C4b).
- Add a gate amendment that records the ruling as an exception to Amendment 4 §3.3 ("every order whose debit counts toward that use is referred"), its interaction with Gate v1.3 §3, ruling 2 and ruling 3.

Recommended so the defect stays covered (reviewer's and my suggestion, not part of the rulings):
- Add C5 and C9 as fixed tests, and `eff_ceiling_props.py` (orders on one loss with different ceilings) to the randomized checks.
- Add a mutation that takes the group limit over `active_rest` again; C5 or C9 should catch it.
- Rerun the full verification list from the r2 handoff, then hold certification for an independent review.

## Findings: blocking

**B1. The group check can commit a loss at or above the ceiling of an order that stays applied.** `stage_f/orders.py` line 156 takes the group limit over `active_rest` only, so a spared order's own ceiling (or a retained protection that lowers it) no longer binds the group. Amendment 4 §3.3: "Cumulative use must stay strictly below every effective ceiling that governs the withholding."
- `cases.py` C5: spared A (ceiling 3/4) and S (ceiling 2) in separate branches. v0.24.1 applies both; loss L reaches 1.
- `cases.py` C9: equal ceilings, but a retained protection lowers A's limit to 3/4. v0.24.1 commits L at 3/4.
- `eff_ceiling_props.py` (orders on one loss may carry different ceilings): 10 breaches in 8,549 settlements on v0.24.1 (seeds 2412 and 7, 5,000 draws each), 0 on v0.24. Every breach involves a spared order. `case708.py` is the first.
- Fix: `fix_group_limit.diff` (take the limit over `rest`). With it: 0 breaches; C5 and C9 refer only S; r2 tests 7/7; peer cases 6/6; five new mutations 5/5; property test 0/8,000; five suites 496/496; acceptance 24/24 with 37/37 faults; no change from v0.24.1 in 4,000 single-ceiling settlements. One bundled test, `test_group_guard.test_zero_does_not_force_split`, asserts the defect and must be rewritten.

**S1. The ruling is not written into the gate.** It is an exception to Amendment 4 §3.3 ("Every order whose debit counts toward that use is referred": the spared order in case 1502 has a counted debit of 1/6) and touches Gate v1.3 §3 ("all competing orders are set aside"). No gate document changed.

## Also needs action

**S2. The fallback is reachable.** It runs every time an order is settled alone, and in the joint pass with two losses (`cases.py` C4, C4b, C8, C10). Deleting both fallbacks makes every case raise ValueError; deleting `or group` changes C4b. The "dropping the fallback" mutation requirement should be restored, and `test_group_guard.py`'s "reachability unproven" corrected.

**S3. Ambiguity: do spared orders join a competing-ceilings disagreement?** As built they do not (C5). Gate v1.3 §3 says sibling orders that disagree on a loss's ceiling are all set aside.

**B2 (minor).** `_solo_debit` is first set in `settle()`, not `__init__`; `replay()` before any `settle()` would raise AttributeError. Stage F's own code never does this.

## Confirmed

- Scope: only `stage_f/orders.py` changed in logic; Stage A–E and the rest of `stage_f` are byte-identical to v0.24.
- Inherited mutation sweep rerun: 269/269 detected (247 assertions, 22 exception stops), `mutation_sweep_v0241.csv`.
- Ruling cases C1–C4, C6–C8, C10 behave as the ruling intends. C7 is the deferred per-order case.

## Why the earlier checks missed B1

The r1 handoff advised that a spared order's limit should not tighten the group's. The property test assumes one ceiling per loss and checks the group total against the loss ceiling, not against each applied order's own limit. The six peer probes and r2's tests use equal ceilings.

## Files

| File | Purpose |
|---|---|
| `cases.py` | The reviewer's eleven cases; run from a Stage F root with `PYTHONPATH=.` |
| `eff_ceiling_props.py` | Per-order ceiling property: `PYTHONPATH=. python3 -B eff_ceiling_props.py <folder with solver_properties.py> <cases> <seed>` |
| `case708.py` | First random breach |
| `fix_group_limit.diff` | One-line fix, tested as above |
| `mutation_sweep_v0241.csv` | My rerun of the 269-edit sweep |
