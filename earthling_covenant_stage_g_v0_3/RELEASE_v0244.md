# Stage F v0.24.4 • Builder release for independent review

**Stage G remains on hold. Stage F is not certified.** Amendment 6 was adopted on 20 December 2026 and is built here. Since Amendment 4 ("verified by a reviewer independent of its implementation") and every certification hold after it, the project has required independent verification before certification. The same reviewer verified v0.24.3, found Case P and built this release, so its verification of v0.24.4 is builder evidence, not the independent review.

## Rulings (Sal, 20 December 2026)

1. **Amendment 6 wording.** The corrected wording from the v0.24.3 verification (`review_0244/`) is adopted:
   - §6.1 defines solo debit by Gate v1.3 § 1, not "withholds, plus … displaces";
   - "(Rule B)" is removed from §6.3, so the amendment no longer reads as overriding Amendment 4 § 4;
   - Gate v1.3 § 3 is added to the "notwithstanding" targets of 6.1 and 6.3, scoped to the set-aside each section changes;
   - sparing an order from referral relaxes no review exclusion under Amendment 5.
2. **Partial splits.** The re-settlement wait applies whenever any order on a loss is referred for disagreement, not only when every eligible order is. §6.4 now reads: "If any order on a loss is referred for disagreement, the orders left on that loss are not referred in the same pass."

## What changed

The only engine change is one line in `stage_f/orders.py`, in `_over_budget`:

```
-            active_rest = [(n, use) for n, use in active if n not in split]
+            active_rest = [] if split else [(n, use) for n, use in active if n not in split]
```

When a split exists on a loss, no survivor on that loss is referred for combined debits in that pass. `_resolve` drops the split orders and settles again, so the survivors meet the group check against fresh shares. Each such pass removes at least one order, so the loop still ends. The whole-group fallback (`or group`), the group limit over every remaining order and the joint per-order check are unchanged. `MODEL_VERSION` is `stage_f_v0.24.4`.

| Case | v0.24.3 | v0.24.4 |
|---|---|---|
| P | `root/h0` and `root/h2` disagree; `root/h2/h3` referred for "combined debits" because survivor `root/h0/h1` carried 1/4 from `root/h0`'s hold | only `root/h0` and `root/h2` referred; `root/h0/h1` and `root/h2/h3` apply; L uses 3/4 against a lowest limit of 3/2 |
| C1–C13, C4b, C6b, 3687, per-order example | as pinned | identical |

Other files:

- `test_v0244_partial_split.py`: Case P as an explicit fixture, three tests. Two fail on v0.24.3 and all pass here. They are added to the permanent gate (`check_v0244.py`, now 43 tests). `check_v0243.py` and `check_v0242.py` remain as entry points to it.
- `check_amendment6_mutations.py`: four edits instead of three. "Restore same-pass referral" now puts back the v0.24.2 line and is caught by C10, both C11 tests and both Case P tests. The new edit, "defer only when every eligible order splits", puts back the v0.24.3 line and is caught by both Case P tests. No earlier pinned case distinguishes the two rules. The B1 edit is still caught by assertion failures in C5 and C9, not by a `min()` of an empty list.
- `plant_bugs.py`: the "mixed ceilings leave one sibling in force" mutation matches source text that contains the changed line. Only its match pattern is updated. Its replacement and what it tests are unchanged, and all 269 edits still plant.
- `check_release.py`: the baseline is now `Stage_F_v0243.zip`. With it, every v0.24.3 file must be byte-identical except the ten listed in `CHANGED`. Four of those are checked edit by edit: `orders.py` (the one line), `plant_bugs.py` (the one pattern), `ledger.py` and `tests/stage_f_v021_checks.py` (version only). Additions are limited to four named files, `review_0244/` and `evidence/v0244_checks/`. The verifier also checks that the adopted Amendment 6 and the Case P tests are present, and verifies `review_0244/SHA256SUMS.txt`.
- `compare_v0244.py`: differential against an extracted v0.24.3 tree.
- `review_0244/`: the independent verification of v0.24.3, unchanged, with its own manifest.

## Builder evidence (`evidence/v0244_checks/`)

Run on this build with Python 3.13 and assertions enabled. "Same as v0.24.3" means the output is identical to the independent v0.24.3 run in `review_0244/logs/`, apart from timings.

| Check | Result |
|---|---|
| Case P tests on unmodified v0.24.3 (`baseline.txt`) | 2 expected failures, both referral tests; the ceiling test passes |
| Permanent gate (`standing.txt`) | 43/43, including the three Case P tests; both reviewer sweeps 0 breaches (4,297 and 4,252); case 708; variable limits PASS ×3 |
| Amendment 6 mutations (`newmut.txt`) | 4/4 caught by assertion failures |
| Five suites (`unit.txt`) | 496/496, same as v0.24.3 |
| Acceptance and switch audit | 24/24 cases, 37/37 intended catches, 37/37 neutralized controls; both regenerated CSVs byte-identical |
| Historical replays | 63 OK, 6 baseline CSVs identical |
| Inherited mutation sweep (`mutations.csv`) | 269/269 detected, 22 error stops; every edit has the same first detection and stop kind as v0.24.3 |
| Targeted mutations (v0.24) | 9 caught, same as v0.24.3 |
| Ecology | 186 schedules, same table as v0.24.3 |
| Solver properties, seeds 2412, 7, 99 | 0 violations ×3, same as v0.24.3 |
| Random campaigns | 3,000 order trees and 4,000 role histories, 0 broken, same statistics as v0.24.3 |
| Causal review | 5,585 findings over 3,000 trees, 0 failures, same as v0.24.3 |
| Grids | 1,800 ceiling and 360 transfer cases, 0 mismatches |
| Differential against v0.24.3 (`compare.txt`) | reviewer cases identical; 12,000 single-ceiling settlements identical; of 36,000 mixed-ceiling settlements, 35,999 identical, and the one that differs is Case P, where v0.24.4 also applies the survivor |
| Release verifier with the v0.24.3 baseline (`release.txt`) | passed: only the ten specified files differ, edit by edit |
| v0.18 release checker (`v018_release.txt`) | passed on the regenerated manifest |

The differential cannot establish equivalence on every tree. It shows that the change has no effect on the inherited campaigns and only the intended effect where they reach it.

## Questions for the independent reviewer

1. Check §6.4's new sentence against `_over_budget`. "Any order on a loss is referred for disagreement" corresponds to a non-empty `split`, which is computed among the eligible orders (6.3). In the fallback case (6.4, first sentence) every member is eligible.
2. Coverage. Random trees rarely produce a disagreement with survivors: in 36,000 mixed-ceiling trees, 1,151 group passes had a split, 101 had survivors and 50 had eligible survivors. Case P is the only random tree where the rules differ. A targeted generator of sibling disagreements would test the change harder than the inherited campaigns.
3. The per-order check (`single_over`) still judges each order in the joint context of the active orders. Amendment 6.5 leaves it to a separate ruling, and this release does not change it.

## Reproduction

Python 3.12 or later with assertions enabled. Run from the extracted root, with `Stage_F_v0243.zip` and its extracted directory alongside:

```sh
python3 -B check_release.py ../Stage_F_v0243.zip
python3 -B compare_v0244.py ../earthling_covenant_stage_f_v0_24_3
```

The README lists the longer campaigns.

## Provenance

| Input | SHA-256 |
|---|---|
| Stage_F_v0243.zip | `2462962fd15571c28ce3e21a0006aef9c9304430362236a81e1d3f215c1aa7fd` |

## Stage G

Keep the current Stage G baseline until an independent reviewer clears v0.24.4 and Sal records certification. The three Stage G host issues listed in `RELEASE_v0243.md` are unchanged. This archive changes no Stage G files.
