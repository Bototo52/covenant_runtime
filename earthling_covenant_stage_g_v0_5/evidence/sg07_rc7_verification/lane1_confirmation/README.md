# SG07 RC7 | Lane 1 confirmation

24 December 2026 · Python 3.12.16 · Ready for cold independent review

Reviewed the supplied earthling_covenant_stage_g_v0_4_sg07_rc7.zip directly. SHA-256 `57cda49f9837a21cd66e6270fe0117c8adabb42ea46f8e09a5c9064591951faa`. No RC6 rebuild. The 12 changed paths in diff.txt are relative to the prior Lane 1 reconstruction. No candidate files were modified. This reviewer participated in SG07 design. Final certification remains independent.

## B8 disposition

The original diagnostic now retains the initial approval by M1 and M2 and dissent by M3. Both audit events carry ballot information. The new multiple.py check exercises two consecutive scope changes, two successful revalidations, an unsuccessful tied ballot, a reduction in cap from 1 to 3/4, cold boot and idempotent replay. The three recorded dissenters remain M3, M6 and M9. The failed attempt did not change the latest valid history. Exactly two successful revalidation events were present after replay.

| New stakeholder at delivery | Role | Paid | Result |
|---|---|---:|---|
| M1 | Original approver | 3/4 | Used |
| M4 | First replacement approver | 3/4 | Used |
| M7 | Current approver | 0 | Invalidated for conflict |
| M9 | Current dissenter | 3/4 | Used |

No blocking discrepancy found in the tested scope. The current panel controls payment while prior ballots remain available for review.

## Reproduction

Keep these files outside the candidate. Invoke each script with Python 3.12 and assertions enabled. Give the extracted directory containing stage_g and tests. The original scripts retain their historical filenames and some earlier version labels.

```sh
python3 -B checks/ballots.py /path/to/RC7
python3 -B checks/multiple.py /path/to/RC7
```

The same invocation applies to the eight previous regression scripts. Their 77 scenarios comprise handoff 8, partial 20, obligation 4, amounts 16, transfer 2, updated_boundaries 9, settlement_checks 10 and SG07_RC3_Clock_Order 8. All passed. The original ballots.py is an observational diagnostic. The new multiple.py asserts outcomes.

For upgrade.py use a fresh empty directory for each version. Run with the old package path and create, then RC7 and upgrade. The v0.2 GitHub-ready and v0.3 controls each migrated one active recognition and settled after a second open. These narrow tests do not establish general compatibility or restore any historical ballots already missing from older data.

Shipped checks from the candidate directory with PYTHONPATH set to that directory:

```sh
python3 -B check_stage_g_release.py /path/to/Stage_F_v025.zip
python3 -B audit_stage_g_switches.py
python3 -B -m unittest -v tests.test_stage_g_host_blockers tests.test_stage_g_codec tests.test_stage_g_storage_recovery tests.test_stage_g_host tests.test_stage_g_acceptance tests.test_stage_g_sg06 tests.test_stage_g_sg07
```

The two manifests verified. All 948 frozen files matched Stage F v0.25 and Stage G v0.3. Six peer cases, 69 Stage G tests and 57 intended fault detections with 57 neutralizations passed. A local nested Git checkout preserved all 982 files byte for byte and passed the release checker. Historical evidence still includes 41 first-name references and eight home-directory paths. Targeted pattern checks found no surname, email address or common credential format. Public attribution remains a separate publication decision.
