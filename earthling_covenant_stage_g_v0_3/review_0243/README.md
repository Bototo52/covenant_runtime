# Stage F v0.24.3 handoff

19 December 2026. This handoff is for the team that built v0.24.2. It is based on the review of
`Stage_F_v0242.zip` (SHA-256 `d76c3b0b80f7be0900786b93a0dde49ccefbc8c088c2bf0755088f928801f88f`).

## Where v0.24.2 stands

The v0.24.2 code is correct. It contains only the required changes: the group limit is taken over
every remaining order, and `_solo_debit` is set up in `__init__`. B1 is fixed: C5 and C9 now refer
only S, and the ceiling property test finds 0 breaches in about 12,800 settlements.

All 4,000 random settlements match v0.24.1. The six zero-debit cases match v0.23, and the deferred
per-order cases are unchanged.

These checks all passed:

- 35/35 ruling tests;
- 496/496 suite tests;
- acceptance 24/24, with 37/37 faults caught;
- the mutation sweep, 269/269 caught;
- historical replays 63/63, with all 6 baseline result files identical;
- the release check;
- all four fallback mutations.

v0.24.2 is not certified. Amendment 6 needs its text corrected, and the review found case C11.
Stage G's rebase waits for a reviewed v0.24.3.

## Rulings (Sal, 19 December 2026)

1. **Per-order check.** §§ 6.2–6.3 of Amendment 6 are rewritten so that they say the per-order
   check is unchanged pending a separate ruling. `case_3687.py` and `per_order_check_case.py`
   record its current outcomes. They are not adopted as rule.
2. **C11.** v0.24.3 makes the remainder check wait for re-settlement. Suppose every order that
   could be referred on a loss has just been referred for disagreeing on its ceiling. The orders
   left on that loss are then not referred in the same pass. They are checked again after the
   survivors are settled without the referred orders.

The rulings from earlier today stand unchanged:

- Every governed order's ceiling binds the group limit.
- A solo-zero order neither starts nor joins a disagreement while a positive-solo-debit order is
  present.
- If no member of a group has positive solo debit, the whole group is referred.

## C11: why the change

P1 and Q1 (ceiling 1) hold supply alone. T (ceiling 2) disagrees with them, so all three are
referred. A and A2 hold back nothing alone. Their only debit on L comes from P1's and Q1's holds.

v0.24.2 checks A and A2 against the limit in the same pass, on a joint settlement that still
includes P1 and Q1. It refers both for "combined debits". Settled without P1, Q1 and T, both
apply.

| Version | A and A2 |
|---|---|
| v0.23 | applied |
| v0.24 | all five referred for disagreement |
| v0.24.1 and v0.24.2 | all five referred; A and A2 for "combined debits" |
| v0.24.3 | applied |

## Required changes

1. **Code** (`stage_f/orders.py`, one word; see `defer_remainder.diff`):

   ```
   -            active_rest = [(n, use) for n, use in active if n not in split] or rest
   +            active_rest = [(n, use) for n, use in active if n not in split]
   ```

   The whole-group fallback (`or group` on `active`) is unchanged. Bump `MODEL_VERSION` to
   `stage_f_v0.24.3` and update its assertion in `tests/stage_f_v021_checks.py`. Make no other
   engine change.

2. **Add `test_v0243_remainder.py`** (included) to the permanent gate. It holds:
   - C11;
   - C11's first joint decision, which must be `{T, P1, Q1}` only;
   - C10b, C12 and C13 from the review, pinned as regressions.

   It fails twice on v0.24.2 (both C11 tests) and passes with the change.

3. **Rewrite two shipped tests.** Only these two break under the change.
   - `test_group_guard.test_only_zero_remains_after_split`: the expected referral set becomes
     `'ab'`, not `'abcd'`. c and d wait for re-settlement.
   - `test_amendment6.test_C10`: the first joint decision becomes `{'w','z'}`. The second, after
     re-settlement, is `{'c','c2'}`. Its final result and reasons are unchanged.

4. **Mutation checker.** In `check_amendment6_mutations.py`, the "omit rest fallback" edit no
   longer applies. It currently crashes, because ` or rest` is gone. Replace it with the reverse
   edit, which puts `or rest` back. That edit must be caught by C11 and by the C10
   first-decision probe.

   Keep these mutations:
   - the `or group` mutations, including the two-loss path through C4;
   - the "limit over `active_rest`" mutation (B1).

   `active_rest` can now be empty, so make sure C5 and C9 catch the B1 mutation by an assertion,
   not only by a `min()` of an empty list. `plant_bugs.py` does not touch the changed line.

5. **Amendment 6 text.** Use the proposed text below. Sal approves the final wording.

6. **Minor fixes:**
   - `check_release.py` should run the permanent gate (`check_v0242.py`, or its v0.24.3 successor),
     or the release notes should say why not.
   - `test_amendment6.test_pre_settlement_replay` should settle a non-empty set, so that the group
     check actually runs.

## Checks run on the change

I applied the change to a copy of v0.24.2.

- C11 applies A and A2.
- C1–C10 and C4b give identical final results.
- 4,000 random settlements are identical to v0.24.2.
- `solver_properties.py`: 4,000 settlements, 0 violations.
- `eff_ceiling_props.py`: 0 breaches in 4,297 settlements.
- `check_variable_limits.py` (seed 7) passes.
- The five suites, switch audit and release check: see `checks_on_change.txt`.

The full mutation sweep and the replays are left for the v0.24.3 release and its review.

## Proposed Amendment 6 text (for Sal's approval)

This replaces the current file. It fixes four problems found in review:

- "exceeds" contradicts the equality rule;
- "physical debit" leaves out displacement;
- §§ 6.2–6.3 decided the deferred per-order question;
- the text was not framed as an exception, had no adoption header, and cited reviewer labels.

It also records the C11 ruling.

> # Stage F Gate v1.3, Amendment 6 (adopted [date])
>
> *Approved by Sal. `Stage_F_Gate_v1_3.md` and its Amendments 1–5 are unchanged except where this
> amendment says "notwithstanding". Built in v0.24.3. Records Sal's rulings of 19 December 2026
> on group referral.*
>
> **6.1 Who is referred when a group reaches a limit.** Notwithstanding the last sentence of
> Amendment 4 § 3.3, when the cumulative use of a loss would not stay strictly below its group
> limit (`used + combined >= limit`), only the orders with a positive solo debit against that loss
> are referred. An order's solo debit is the supply it withholds, plus any verified claim it
> displaces, when it is settled alone. An order whose solo debit is zero is a *solo-zero order*.
>
> **6.2 Every ceiling still binds.** The combined total counts every remaining order's use,
> including any positive joint share a solo-zero order carries. The group limit is the lowest
> effective ceiling of every remaining order, including a lower retained protection.
>
> **6.3 Disagreement.** Notwithstanding Gate v1.3 § 3 (Rule B) and Amendment 4 § 3.1, a solo-zero
> order neither starts nor joins a disagreement over a loss's effective ceiling while an order
> with a positive solo debit against that loss is present. An order with a positive solo debit
> stays eligible for referral even when overlap reduces its joint counted debit to zero.
>
> **6.4 Fallback and order of checks.** If no order in a loss group has a positive solo debit,
> every member is treated under 6.1 and 6.3 as if it had one. The group is then referred
> together if it reaches the limit, and its members may disagree as ordinary orders. If every
> order eligible for referral on a loss is referred for disagreement, the orders left on that loss
> are not referred in the same pass. They are checked again after the survivors are settled
> without the referred orders. The automatic division governs wherever no lawful instruction
> remains. Orders on other losses are not affected.
>
> **6.5 Per-order check unchanged.** This amendment changes group referral only. The per-order
> check judges each order's full physical cost in the joint context of the active orders. It is
> unchanged pending a separate ruling. `case_3687.py` and `per_order_check_case.py` record its
> current outcomes. This amendment does not adopt them as rule.
>
> *Worked cases are in `review_0241/cases.py`, `test_amendment6.py` and
> `test_v0243_remainder.py`. They illustrate this amendment and do not extend it.*

## Files

- `README.md`: this handoff.
- `defer_remainder.diff`: the one-word code change.
- `test_v0243_remainder.py`: the new tests. Run them from the release root with
  `python3 -B -m unittest -v test_v0243_remainder`.
- `checks_on_change.txt`: the suite, audit and release-check results on the changed copy.
