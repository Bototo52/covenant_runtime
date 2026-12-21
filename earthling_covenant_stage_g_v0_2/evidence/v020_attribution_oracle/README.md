# Reading the bundled attribution evidence

The release adds the unedited strict checker, the v0.20 fixtures and the fresh v0.19 log to the original kit below. The kit's discussion describes its historical inputs. The strict checker is the release criterion. See the main README for the replay commands.

| Input pair | Strict result | Report |
|---|---|---|
| v020.csv and v020.txt | 0/72 grid and 0/8 nested failed, exit 0 | strict_v020.txt |
| option_a_v019.csv and live_v018.txt | 30/72 and 3/8 failed, exit 1 | strict_historical.txt |
| option_a_v019.csv and replayed_v019.txt | 30/72 and 1/8 failed, exit 1 | strict_v019.txt |

The new v0.19 replay produced a grid byte-identical to option_a_v019.csv. Only the all-three-orders nested case failed on that archive. The supplied brief's four failing nested rows did not reproduce with these fixtures.

---

# Stage F v0.20 attribution checks

**Recommendation for Amendment 5 §2**  
Use physical accounting at every constrained tier. Keep the ordinary order's standalone result as evidence about its effect and the independence of reviewers. Give that comparison no additional numerical weight in settlement. Continue to exclude all participants who jointly caused the overlapping reduction, including participants whose order receives a zero debit. Preserve each order's own review deadline.

## Evidence and scope

All 27 internal hashes of the supplied independent review matched. The separate report was identical. The release available to this check was v0.18. The v0.19 results below come from the peer's saved grid and nested output. No claim is made here about a fresh v0.19 release run. No production code is included.

I reproduced the peer's v0.18 grid byte-for-byte. The same 72 settings, awards and extraction occur in the supplied v0.19 CSV. A closed-form reconstruction of the fixture matches all the payment and extraction fields. In v0.19, withheld supply, exception cost and L also match on all 72. The parent transfer differs on 30 rows, 28 high and 2 low. Ten rows record a positive parent transfer when B gained zero. All 72 recorded transfers equal the standalone-parent calculation.

The saved nested run reports a separate issue. The 1/6 charge to L appears when the root order on C is added even though the intermediate branch still spends all 4/3. That run omits the M balance and C's transfer attribution.

## Ruling proposed for this fixture

1. Start with the matched automatic allocation. Measure the actual reduction to each person. Record amounts transferred to others and amounts withheld against authorized exceptions exactly once. Match each transferred unit to a distinct recipient gain on a feasible supply path. Verify both sides before committing.
2. In the nested fixture, preserve the demonstrated intermediate transfer of 1/6 from A to B when the ordinary intermediate order still applies, the local awards remain unchanged and no extra supply enters that branch. This is an explicit attribution choice. Identical final awards alone cannot identify which claimant funded B.
3. With all three orders effective and the reported awards unchanged, A's transfer is 1/6, L is zero and C's cut of 1/6 accounts for the remaining non-extraction. Verify that M authorizes that hold and has enough headroom before charging it. If it does not, refer the conflicting decisions and recompute under the ordinary rules. A bookkeeping entry cannot authorize withholding. The live check targets the unchanged-award branch. An intentional referral requires a separate test of its authority and resulting awards.
4. Do not infer a general loss charge from unused capacity. This fixture has no pre-existing slack, reserve movements or displacement of verified by unconfirmed continuity. Keep Gate v1.3 Decision 1 for displacement, with overlapping units counted once. For ambiguous sources, specify a matching rule and test it against filing permutations, renaming, and inserting a neutral tier.

## Additional evidence

All eight combinations of the child, intermediate and root orders are in live_v018.txt. On v0.18, the root order alone pays B 5/6 by reducing C. The intermediate order alone pays B 5/6 by reducing A. In combination with the child order, the v0.18 records attribute B's single 1/6 gain twice. A separate observation in the review shows that removing the child order can change which other orders are referred. Inspect these interactions in the target release. This package makes no claim about the missing v0.19 M and C fields.

## Run

Use the following commands inside this directory with Python 3.12 or later.

    python3 -B test_check.py
    python3 -B check.py --csv expected.csv
    python3 -B check.py --csv option_a_v019.csv

The controls and expected grid should exit 0. The saved peer grid should exit 1 with exactly 30 mismatches. Run against a new release from its root, with KIT pointing to this extracted directory.

    PYTHONPATH=. python3 -B "$KIT/check.py" --live

The live run checks 72 settings and logs all eight nested combinations. It checks the ledger audit on all eight and tests detailed attribution on the two overlapping child and intermediate combinations. It uses the release's public fixtures and does not verify panel independence, ceilings, rollback or the other release gates. Retain the peer's four checks, including the isolated operating-source test. Package a fresh full mutation log.

## Calculation and provenance

The model is specific to the review grid. Set x to the smaller of the child's hold and the parent's holder request. Total paid T is the greater of hold + 3/4 and x + r. Divide T − x − r in proportion to the remaining claims hold − x and 2 − r, respecting the receiver cap of 1. The transfer is B's award less 3/4. Withholding equals 3/2 less T. The standalone comparison removes the exception and fills both demands of 2 from 3/2 with the same receiver cap. These formulas were reconstructed after seeing the supplied grid. They are regression expectations, not a proof of optimality.

The peer supplied probe_option_a.py and outputs/option_a_v019.csv, included unchanged. The nested fixture is adapted from the peer's probe_option_a_above.py to expose M, C and the root exception cost. The remaining scripts and expected values are supplemental. The checker requires each setting once and both orders to apply. It ignores the peer's diagnostic label when scoring.
