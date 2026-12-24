# SG08 RC3 | Lane 1 confirmation

24 December 2026 · Python 3.12.16 · Assertions enabled

**B11 is resolved in the tested cases.** RC3 restores the reserve-last comparison while preserving the primary Stage F policy. The evidence applies to the submitted ZIP identified below. This is implementation review. Final v0.5 certification remains with a fresh reviewer outside the SG08 development and review process.

| Archive | SHA-256 |
|---|---|
| Stage G v0.5 SG08 RC3 | e50e6cc8640de89140a82317c832f53ccce0223bc2fdec297d65caa440abdeb1 |
| Stage G v0.5 SG08 RC2 | 862980c7cf74ccfc90bdc4c2cbdd929b73f4644172faf5265982d9690db82dd8 |
| Certified Stage G v0.4 | a07fa867fd514748147a6ea759e71803e9e50b6d3c7bb034cacaa02ca2741ceb |

## Recommendation

Advance this exact RC3 ZIP to fresh independent certification. I found no outstanding release blocker in the tested scope. No RC4 or source edits are recommended on this evidence.

The full unmodified RC3 host completed 600 rounds and matched all 1,800 Stage F ledger payloads against the saved certified v0.4 trajectory from the earlier Lane 1 run. The complete serialized outputs were byte-identical with SHA-256 697e6f1fb68d4c39bb6f0b1f16ee6f8ee087b11d615e60c8432282c6811767d3. The first zero occurred at round 100 and the first shortfall at 105. There were 496 short rounds and 1,984 unmet preservation units. Closing stock and reserve were both zero.

## What changed

Five files changed from RC2. The sole production change was stage_g/ecology.py. The other changes were the SG08 tests, contract, release notes and Stage G manifest. The planner now checks full sustainable demand before drawing reserves under RESERVE_LAST, with the active conservative bound and quarantine enforced. The telemetry path excludes that full-demand branch from Rule A. The implementation matches the previous Lane 1 patch apart from a comment.

## B11 confirmation

The two-round host probe starts with stock 60, reserve 2 and demand 2. A shock of −70 in round one takes live stock to zero. Every row paid two in the first round. Reopening and replay were verified.

| Policy | Regrowth multiplier | First live extraction | Reserve remaining | Round 2 paid |
|---|---|---:|---:|---:|
| RESERVE_LAST | Unconfigured | 2 | 2 | 2 |
| RESERVE_LAST | 1 | 2 | 2 | 2 |
| RESERVE_LAST | 2/5 | 2 | 2 | 2 |
| STAGE_F | Unconfigured, 1 or 2/5 | 0 | 0 | 0 |

The six-policy grid passed all 4,704 unconfigured and 4,704 explicit identity cases against the frozen planner. All 144 discrepancies from RC2 disappeared. The grid also checked telemetry against the selected plan and frozen growth function in 23,520 configurations. These counts overlap.

An additional Lane 1 probe used exact rational offsets of 10⁻¹² around the demand-to-growth threshold and the maximum flow. With no ordinary allowance and enough reserve, 384 cases selected live supply, 480 selected reserve and 864 quarantined cases used reserve. All 1,728 matched expectations, including equality.

**Negative control.** In a disposable copy I replaced RC3's ecology.py with RC2's version. The permanent B11 test then failed on the shock assertion, observing zero second-round payment instead of two. The failure in results/mutation.log is intentional. No change was made to the submitted ZIP.

## Other checks

| Check | Result |
|---|---|
| Release verifier | 947 lower-layer entries and 66 Stage G entries verified |
| Frozen Stage A–F | 948/948 byte-identical against Stage F v0.25 |
| Stage F peer cases | 6/6 |
| Stage G unit tests | 81/81 |
| Fault audit | 26 cases, 72 detected and 72 neutralized, zero unused |
| Independent RC1 regressions | 9/9 including failed ballots and missing physical maps |
| Competing writers and immediate retry | 3/3 |
| Immediate SG07 action after interrupted committed handoff | Passed |
| Certified v0.2, v0.3 and v0.4 upgrades | All passed including interrupted initialization, repeat open, replay and next settlement |

RC1 pilot data with round accounting failed closed with the documented ecology digest mismatch. The traceback in results/pilot1.log is expected. One RC2 pilot database opened cleanly. The pilot checks do not extend the supported upgrade policy.

## Package hygiene

CRC checks passed across 1,015 files. The scan found no ZIP comments, member extra fields, cache or database artifacts, email matches or private-key headers. Three unchanged historical evidence files retain local paths. No changed file matched the local-path scan against either RC2 or certified v0.4. Ordinary ZIP timestamps remain. The scan covers the submitted files and ZIP metadata, excluding repository history. Preserve the frozen evidence.

## Reproduction

Use an empty workspace. Set RC, V4 and FZIP to absolute paths for the RC3 root, certified Stage G v0.4 root and Stage F v0.25 archive. Run from the extracted review directory. The roots contain stage_g. Use Python with assertions enabled.

```sh
sha256sum -c SHA256SUMS.txt
(cd "$RC" && python3 -B check_stage_g_release.py "$FZIP")
(cd "$RC" && python3 -B -m unittest -v tests/test_stage_g_*.py)
(cd "$RC" && python3 -B audit_stage_g_switches.py)
for t in SG08_RC1_Lane1_Regression continuity probe reserve grid boundaries
do
    PYTHONPATH="$RC" python3 -B "$t.py"
done
python3 -B reproduce_parity.py --save-v4 "$V4"
python3 -B reproduce_parity.py --save-sg08 "$RC"
python3 -B reproduce_parity.py --compare-saved "$RC"
cmp gate1_v4_baseline.json gate1_sg08_candidate.json
```

For migration.py use a fresh directory per version. Invoke the script with the old root and create, then with RC3 and upgrade. For each prerelease pilot run rc1_store.py in a new directory with PYTHONPATH pointing at the older candidate, then again there with RC3. For hygiene.py pass the earlier ZIP then the RC3 ZIP. For the negative control run tests.test_stage_g_sg08.TestStageGSG08.test_12_b11_reserve_last_ordering_shock_and_differential_grid through unittest in the disposable copy described above. Logs omit the scratch directory prefix.
