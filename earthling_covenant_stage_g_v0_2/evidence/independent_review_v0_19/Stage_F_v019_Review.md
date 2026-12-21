# Stage F v0.19: Independent Review

**Reviewer:** Claude · **Date:** 18 December 2026
**Release:** `earthling_covenant_stage_f_v0_19.zip`, SHA-256 `57a28e6b25f151724c1eab04467e49d043d371579762ec67ab00a44faa7119e2`, 558,586 bytes
**Recommendation:** hold certification. Stage G stays on hold.

## Independence

I built v0.18, and v0.19 is built on top of it. I had no part in the v0.19 changes. So:

- my checks of the four v0.19 changes are independent;
- anything that rests on v0.18 code is not independent, and I mark it where it comes up.

Every result below comes from an unmodified copy of the release that matches its own manifest, unless I name a scratch copy.

## Verdict in brief

Three of the four v0.19 changes hold up under independent testing:

- tree-wide loss resolution;
- the non-preservation safeguard;
- the cross-review bar.

The fourth change, parent reassignment Option A (Amendment 5 §2), corrects the case it was written for. It does not correct the general case:

- **Inexact accounting.** In 30 of 72 parent-and-child settings, the claimant's cut is not accounted for exactly once:
  - 28 settings charge part of the cut twice;
  - 2 settings leave part of it charged to nobody.
- **Switches off.** Option A stops applying when an unrelated exception order sits above the parent. The phantom loss charge that v0.18 had then comes back.

What does not change:

- No round extracts more than it is authorized to.
- Payments are identical to v0.18 in every setting I tested.
- The failures are in attribution only: what the loss register is charged, and which order answers for a cut.

Attribution still matters:

- **Overcharge.** Loss ceilings and review routing are built on these numbers. An overcharge uses up loss ceiling that was never spent, which can block a later exception that would have been lawful.
- **Undercharge.** Deprivation that is charged to no order is deprivation that no panel answers for.

Two smaller findings:

- v0.19's own operating-claim test does not exercise the new safeguard. The safeguard is covered by other tests.
- The bundled mutation log was not produced by a v0.19 run. My own full run confirms its total.

## What I ran

| Check | Result |
|---|---|
| Manifest | 251/251 files match. No unlisted or missing files. |
| Acceptance | 24/24 cases pass. 37/37 fault switches caught, 37 neutralized, 0 unused. |
| Unit suites | 420 pass: authority 64, independence 165, governance 47, interactions 117, adversarial 27. Stage E unittest: 7 pass. |
| Release checks | `stage_f_v019_checks` 6 pass; `stage_f_v018_checks` 9 pass. |
| Standalone scripts | All pass: amendment2 17, review_clock 6, gate_v12_decisions 8, order_accounting 2, v05_followup 8, v06_interactions 11. E02 follow-up and Stage E review exit 0. |
| Earlier review kits | v0.14, v0.15 and v0.16 pass. Their grids, series and comparison files regenerate byte-identical. The v0.2 review shows 12 pass plus its documented failure. |
| v0.17 and v0.18 material | Boundaries 10, guard 3, second opinion 8 and v0.17 kit 9 all pass; `check_grid` reports 0 failures. |
| Peer's v0.18 review kit | 8 + 4 + 3 tests pass. `grid.py`: 144 rows, 0 mismatches, CSV byte-identical to the bundled copy. `cross_review.py`: both barred panels are refused and the independent panel is accepted. |
| Generated trees | `random_orders` at 3,000 trees: 0 broken. There were also 3,000 competition searches; in 321 of them more than one branch wanted extra supply (209 referred, 112 fit). 5,476 orders asked beyond the automatic total. The README ran 200. |
| Generated histories | `random_roles` at 4,000 histories: 0 broken. The README ran 500. |
| Ecology | `run_stage_f_experiments.py` regenerates `stage_f_counterfactual.csv` and `.txt` byte-identical. |
| Planted bugs | Full sweep of `plant_bugs.py`: 230/230 noticed, 215 by assertions and 15 by errors, in 34 min 46 s. |

My workspace runs Python 3.13. The release asks for 3.12 or later.

Two rows are not independent, because I wrote what they run in v0.18:

- `stage_f_v018_checks`;
- the competition search and invariants 9 and 10 in `random_orders`.

The peer's kit and my new probes cover the same ground independently.

## Finding 1: Option A accounting is exact only in some settings (blocking)

**Setup.** `probe_option_a.py` uses the same fixture as v0.19's own `ParentReassignment` test:

- A's holder and B's receiver each need 2.
- Each normally receives 3/4 from a root that can supply 3/2.
- A's exception holds the holder at `hold`, charged to loss L.
- The root's ordinary order gives `h` to the holder and `r` to the receiver.

The grid covers hold ∈ {1/4, 3/8, 1/2, 5/8} and h, r in eighths, with h + r ≤ 3/2 and r ≥ 3/4. That makes 72 settings, and both orders apply in all of them.

**The test.** Amendment 5 says each unit of deprivation is accounted for once. So the holder's cut should equal the parent's reallocation cut plus the exception's cost.

| | v0.18 | v0.19 |
|---|---|---|
| Settings where the cut is accounted once | 0 / 72 | 42 / 72 |
| Kept back equals actual non-extraction | 52 / 72 | 72 / 72 |
| Loss charge equals the exception's cost | 72 / 72 | 72 / 72 |
| Payments and extraction | — | identical to v0.18 in all 72 |

Of the 30 settings that still fail:

- 28 charge too much, by between 1/44 and 5/24 of a 3/4 entitlement;
- 2 charge too little, by 1/24 and by 25/552.

**Examples.**

| hold, h, r | holder gets | receiver gets | extraction | cut | parent's realloc share | exception cost | error |
|---|---|---|---|---|---|---|---|
| 1/4, 0, 3/4 | 1/24 | 23/24 | 1 | 17/24 | 1/4 | 1/2 | +1/24 |
| 1/4, 1/4, 3/4 | 1/4 | 3/4 | 1 | 1/2 | 5/24 | 1/2 | +5/24 |
| 5/8, 1/4, 3/4 | 3/8 | 1 | 11/8 | 3/8 | 5/24 | 1/8 | −1/24 |

**Cause.** The two shares are measured on different bases:

- The exception's cost is physical: supply actually left in the commons. v0.19 now gets that right in all 72 settings.
- The parent's share is counterfactual: what the parent's order would have cut if it stood alone (`ord_result`).

Nothing makes those two add up to the actual cut. In this fixture every unit of the holder's cut either went to the receiver or stayed unextracted. I confirmed that in all 72 settings: cut = receiver's gain + non-extraction. v0.19's reallocation share equals the receiver's gain in exactly the 42 settings that come out right.

**The text needs a ruling.** Amendment 5 §2 itself mixes the two bases. It describes the parent's share as the reduction its order "would produce … without the child's exception". It then says "any actual non-extraction" stays separately accounted. Both readings are in the text. The code follows both at once.

The three settings tested in the release are (1/2, 1/2, 1), (1/2, 5/8, 7/8) and (1/2, 3/4, 3/4). All three are among the 42 exact settings.

The release's own ledger audit (`problems()`) reports nothing in any of the 72 settings, so nothing in the engine flags these errors today.

The README says: "Partial splits account for each share once without double-counting". That does not hold in general.

## Finding 2: Option A applies only at the top of a branch (blocking)

`probe_option_a_above.py` builds a three-level tree:

- root → mid → A and B;
- root → C.

Every claimant needs 2 and normally receives 2/3. Three orders are involved:

- A's exception holds a at 1/2, charged to loss L.
- Mid's ordinary order gives a 1/2 and b 5/6. On its own it moves 1/6 from a to b, which is the same cut as A's exception.
- An optional exception at the root holds c at 1/2, charged to a different loss M. It lists a at 2/3, which is a's automatic share, so it does not cut a.

| Orders | a, b, c | kept back at A | L charged | Reallocation cut recorded for a |
|---|---|---|---|---|
| A's exception + mid's order | 1/2, 5/6, 2/3 | 0 | 0 | 1/6, by mid-moves |
| A's exception + mid's order + root's exception on c | 1/2, 5/6, 1/2 | 1/6 | 1/6 | 8/75, by mid-moves and root-holds-c |

In the second row:

- mid extracts its full 4/3, so nothing was kept back at A;
- L is still charged 1/6 anyway;
- the reallocation cut is 8/75, which adds to the 1/6 exception charge and so counts part of a's cut twice;
- it also names the root's order, which did not cut a.

**Cause.** In `Orders._together`, Option A runs only when `live and top not in live`, which means only when the ordinary order is the top of its solved branch. Any exception higher up turns it off.

On v0.18 the same case gives kept back 1/6, L 1/6, and a reallocation cut of 1/6 naming both orders. So v0.19 corrects the case without the higher order and leaves the other case unchanged.

**Side observation.** I did not investigate this one. Without A's exception, mid's order and the root's exception are both set aside, each as delivering "less than either would alone". With A's exception added, all three orders apply. v0.18 behaves the same way.

## Finding 3: v0.19's operating-claim test does not test the safeguard

`SourceEligibilityOperating` patches every call to `proportional_fill`. That also changes the preservation fill, and the round is then refused by an older check: "tree allocation and Stage B-D settlement disagree".

Because of that, the test still passes with the new eligibility check removed. I confirmed this on a scratch copy where the check was the only change (`outputs/guard_removed.diff`). With or without the check, both rounds are refused by that older message (`release_test_refusal.py`).

`probe_operating.py` uses the same fixture but changes only the operating fill, paying B 1 from a commons with no ordinary supply:

| Build | Root | Mid |
|---|---|---|
| v0.19 | refused: "non-preservation service 1 exceeds ordinary allowance 0", checkpoint unchanged | same |
| v0.19 with the check removed | settles: B gets 1, harvest 1 | same |
| v0.18 | settles: B gets 1, harvest 1 | same |

So the safeguard is real and it is what refuses this round. The tests in the peer's v0.18 kit also catch its removal. `test_v019_review.OperatingSource` is a test that checks it directly; I suggest replacing or supplementing the release's test with it.

## Finding 4: the bundled mutation log is not from a v0.19 run (evidence; resolved by my run)

The README discloses this: the 9 new or changed mutations were replayed one by one, and it says "run plant_bugs.py locally for the full unguided sweep". Even so, `evidence/stage_f_planted_bugs.txt` looks like the output of a full run, and it isn't one:

- **Carried-over lines.** Its first 223 lines match v0.18's log exactly. Only the 7 lines for mutations new in v0.19 were added.
- **Final line.** Its last line ("230/230 planted bugs compiled & verified …") is not the summary that `plant_bugs.py` prints.

(The missing column break on long names, as in "…in reallocationnoticed by…", does come from `plant_bugs.py` itself, so it says nothing about how the file was made.)

I ran the full sweep on an unmodified copy (`outputs/planted_bugs_v019_full.txt`). All 230 were noticed: 215 by assertions and 15 by errors.

My run differs from the bundled log in 7 lines. Six of them only name a different test as the first to notice. The seventh is worth knowing about:

- **"Lower classes paid while short".** v0.18 caught this mutation with an assertion. On v0.19 the new safeguard refuses the round first: "root: non-preservation service 3 exceeds ordinary allowance 15/2". So the safeguard is doing its job.
- **Misleading wording.** In that message, 3 does not exceed 15/2. The refusal actually came from the second condition (service while preservation is short), but the message reports it as an excess.

I suggest giving each condition its own message.

## What holds

**Tree-wide loss resolution.**

- The peer's three-branch grid gives 144 rows with 0 mismatches.
- All tests in the peer's v0.18 review kit pass.
- 3,000 generated trees and 3,000 competition searches show 0 broken rules. In 321 of the searches more than one branch wanted extra supply: 209 were referred and 112 fit.

**Non-preservation safeguard.**

- It refuses operating service paid from exception supply at both the root and an intermediate tier.
- The round stays atomic.
- Removing the check lets the payment through, so the check is what refuses (see Finding 3).
- The separate check on exception harvest is present in the code. I read it but did not test it on its own.

**Cross-review bar.**

- In `probe_bystander.py`, the root's ordinary order names only A and B, yet it cuts C from 1/2 to 3/62. C's own exception holds C at 1/2.
- v0.19 refuses to seat the root's panel on C's review. v0.18 seated it.
- Siblings that share only a loss ID remain eligible to review each other, per the peer's kit.

**Option A, where it applies.**

- The open item from v0.18 (`parent_absorbs_kept_back.py`) now records 0 kept back and 0 loss.
- 42 of the 72 grid settings are exact, against none on v0.18.
- Kept back now always equals actual non-extraction.

**Minor point, not pursued.** `behind()` now lists contributing orders on another order's case. `_review_overdue` treats every listed order as having made the cut. Amendment 5 §1 instead says each decision keeps its own review record and deadline. In practice the continuation is already blocked along the path, so I expect little effect.

## For v0.20

1. **Rule on one basis for §2.** Two options keep the accounting exact by construction:
   - **(a) Physical.** The exception is charged actual non-extraction, as now. The parent's reallocation share is the rest of the claimant's cut: in effect, what actually moved to other claimants.
   - **(b) Counterfactual.** The parent's share is counterfactual, as now. The exception is charged the rest of the cut. The loss register can then differ from what was physically kept back.

   (a) agrees with the "actual non-extraction" clause and with the loss register.
2. **Apply Option A to every ordinary order that has exceptions beneath it,** not only to the top of a solved branch. Attribute a reallocation cut only to orders that actually lowered that claimant.
3. **Make "each claimant's cut equals the sum of its attributed shares" a checked invariant.** Then any path that breaks it is refused, not merely mis-recorded. Add these regression tests:
   - the 72-setting grid;
   - the exception-above case;
   - `test_v019_review.py`.
4. **Replace or supplement `SourceEligibilityOperating`** with a test that alters only the operating fill.
5. **Bundle a log from a real full mutation run.** Remove the stale README limit, "A parent can pass on supply a child's exception keeps back", or reword it to cover what remains.

Whoever builds v0.20, the other reviewer should verify it.

## Kit

| File | What it is |
|---|---|
| `probe_option_a.py` | Finding 1 grid (writes a CSV). |
| `probe_option_a_above.py` | Finding 2. |
| `probe_operating.py` | Finding 3. |
| `probe_bystander.py` | Cross-review bar check. |
| `release_test_refusal.py` | Shows which check refuses the release's own operating test. |
| `test_v019_review.py` | 4 unittest checks. On v0.19, 2 pass (operating, cross-review) and 2 fail (Finding 1 and Finding 2). On v0.18, all 4 fail. |
| `with_v019_fixture.py` | Runs the operating probe and the tests on v0.18 by borrowing v0.19's fixture file. |
| `outputs/` | Every output for v0.19, v0.18, and v0.19 with the check removed (`guard_removed.diff`); the full sweep log; generator summaries. |
| `SHA256SUMS.txt` | Checksums for every file in the kit. |

Run from a release root:

    PYTHONPATH=.:<kit> python3 -B <kit>/test_v019_review.py -v
