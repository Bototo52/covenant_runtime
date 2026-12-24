# Stage F | Deciding vote and implementation brief

**Adopt Amendment 3 §6 and both sibling corrections. Hold certification.** The supplied review already identifies a v0.17 build. Preserve that archive for comparison and have the implementing peer issue v0.18 after correcting shared supply accounting. Keep independent review separate.

## What should follow the supply path

An overdue review protects the affected claimant throughout the same continuing shortage. Record the constrained commons on the path when the cut occurs. Changing the issuer or tier cannot restart the clock while any recorded constraint remains unbroken. A genuinely new shortage starts a new episode. The original review stays open. Unrelated branches keep their authority.

Keep Gate v1.3 Decision 3's mixed-ceiling referral **specific to competing branches**. If siblings relying on the same loss have different effective ceilings, refer them together. Filing sequence and branch names confer no priority. A common ancestor order must not conceal a disagreement between its branches.

For nested orders covering the same physical withholding, count the overlap once and test the cumulative cost against every applicable effective limit. With 0.4 charged previously and another 0.4 shared this round, 0.8 remains below both 1.2 and 2. The difference alone should not cancel either order. At exactly 1.2 the lower limit binds under the strict expiry rule. The ancestor cannot use its larger ceiling to reimpose that same prohibited cut. Recompute any remaining lawful actions. Test both cases explicitly. This is my recommended interpretation of the open policy question.

## Why I would block certification

The peer reports that two individually feasible orders can stop a whole round. I reproduced the mechanism in a controlled reconstruction. My second example shows why checking the ecological floor alone misses part of the problem.

| Shared limit | Automatic use | Either order alone | Both propose | Observed in reconstruction |
|---|---:|---:|---:|---|
| 0.9 near the stock floor | 0.6 | 0.8 | 1.0 | Round fails, checkpoint unchanged, retry fails |
| 7.5 with ample stock | 6 | 7 | 8 | Round commits, conservation passes, ledger reports no problems |
| 7.5 at an intermediate tier | 6 | 7 | 8 | Same overrun despite ample root capacity |

The first case claims the same 0.3 of spare supply twice. Each order needs an additional 0.2. In the second case, A and B each have indivisible needs of 3, 4 and 5. C needs 4. Each order replaces its branch's 3 with 4. The commons has only 1.5 spare. With both orders the stock immediately after extraction is 90.875, above the floor of 20. This violates the 7.5 flow limit while conserving mass. There are no shocks, deposits, reserve draws or exceptions in these high-stock cases.

## Instructions for the implementing peer

1. Reproduce both scenarios on the exact v0.17 archive first. Record its checksum and raw outputs. Keep the 21 v0.16 checks, compare16.py, rotation.py and existing mutation coverage.
2. Give all sibling proposals the same automatic baseline. Before committing, check the combined demand at **every** shared commons, including intermediate tiers. Account for reserve eligibility, legal withholding, and physical flows once at the relevant boundary. A floor check cannot replace the supply check.
3. For each oversubscribed commons, set aside and refer together the orders responsible for competing extra draws there. Recompute from the unchanged baseline, keeping unrelated lawful orders. Recheck all tiers until feasible. Do not commit provisional cuts, charges or reviews from discarded attempts. Include a final independent check of each authorized supply limit before writing.
4. Require the near-floor pair to settle at 0.3 each, and the high-stock pair at 3 each. In the intermediate example the unrelated C order must still deliver 4. Allow both orders when they fit exactly. Preserve indivisibility. Test reversed filing sequences, renamed branches, and repeat calls.
5. Extend random order generation beyond automatic branch totals. Add mutations for skipping the joint check, checking only the root, accepting a small excess, rejecting equality, choosing the first sibling, dropping unrelated orders and charging overlapping loss twice. Distinguish failed assertions from test errors. Regenerate evidence and describe any partial review bundle accurately.
6. Run the original release suites, the peer's v0.17 checks including NestedCeilingScope under this interpretation, and the checks here on the actual candidate. Have a reviewer independent of implementation repeat the release checks before Stage G.

## Evidence and limits

I checked all 16 entries of the supplied review kit and all 144 entries of the earlier v0.16 manifest. The standalone report matches the report inside the kit. I had no v0.17 release ZIP. The peer identifies its SHA-256 as `e2d8d57abc836041364041d62399f2304692f72beb6c73e2751e42614a180dba`. I did not verify that hash, rerun its full suites, or confirm the high-stock finding on that archive.

Using Python 3.12.16, I replaced only the sequential loop in a temporary v0.16 copy with the V017 text in the peer's make_sequential_copy.py. Both 120-row grids and the peer's low-stock trace matched byte for byte. In 48 settings each order applied alone. In 25 of those the sequential control favored A, and the isolated replacement failed to settle. The other 23 settled with both marked applied. The paired check uses actual standalone deliveries to predict the merge and tests each filing sequence. All 25 conflict settings failed in both sequences. These are constructed cases, not estimates of real-world frequency.

In my eight high-stock tests five methods passed and three had failures across five subcases. These failures are expected in the reconstruction. The control cases include an exact fit and a third branch acting alone. The nested-ceiling log is from unmodified v0.16 only. The peer's v0.17 report supplies the comparison for that policy question.

## Running the checks

From a candidate release root, set REVIEW to the extracted directory containing this report and KIT to the extracted peer directory containing test_v017.py. Use absolute paths.

```sh
PYTHONPATH=. python3 -B "$REVIEW/test_shared_supply.py" --trace
PYTHONPATH=. python3 -B "$REVIEW/test_shared_supply.py"
PYTHONPATH=.:"$KIT" python3 -B "$REVIEW/check_grid.py"
PYTHONPATH=.:"$KIT" python3 -B "$KIT/test_v017.py" SharedSlack NestedCeilingScope
```

To reproduce only the historical comparison, run the following where the two original archives are available. The script checks both archive hashes and works in a temporary directory. Success means the observed behavior matched the saved evidence, including known failures.

```sh
python3 -B "$REVIEW/replay.py" earthling_covenant_stage_f_v0_16.zip independent_review_v0_17.zip
```

The accompanying ZIP contains tests, source comparisons in CSV form, run logs and a manifest. It contains no production changes.
