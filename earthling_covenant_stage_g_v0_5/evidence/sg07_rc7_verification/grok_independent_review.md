# Independent Review — Stage G v0.4 SG07 RC7

**Date:** 24 December 2026  
**Reviewer:** Grok (Independent Verification & Adversarial Review)  
**Independence statement:** Did not participate in the design, implementation, or Lane 1 review of SG07 RC7.

## Archive Integrity
- Candidate archive: `earthling_covenant_stage_g_v0_4_sg07_rc7.zip`
- Verified SHA-256: `57cda49f9837a21cd66e6270fe0117c8adabb42ea46f8e09a5c9064591951faa`
- `check_stage_g_release.py`:
  - `SHA256SUMS.txt` 947 OK
  - `SHA256SUMS_stage_g.txt` 33 OK
  - Stage F peer cases 6/6 OK
  - Stage G v0.4 release checks passed
- Stage A–F files remain byte-identical to the certified baseline.

## Independent Checks (Python 3.10, assertions enabled, `PYTHONPATH=.`)

| Check | Result |
|---|---|
| Stage G unit & acceptance suite (including SG06 + SG07) | **69/69 OK** |
| Switch audit (`audit_stage_g_switches.py`) | **22 cases, 57/57** planted faults caught by intended checks, 57 neutralized, 0 unused |
| Lane 1 ballot preservation (`checks/ballots.py`) | Original ballots preserved across revalidation + restart; grant ID unchanged |
| Lane 1 multiple revalidation (`checks/multiple.py`) | Exact claimed outcomes: M1 3/4 used, M4 3/4 used, M7 0 (`invalidated_conflict`), M9 3/4 used |

## B8 — Ballot Preservation
Confirmed in code and behavior:
- `EmergencyBallotRecord` is frozen and appended on every revalidation.
- `original_yes_voters` / `original_no_voters` remain immutable.
- `sweep_continuing_independence` evaluates quorum and strict majority exclusively against the latest ballot (`ballot_history[-1]`).
- Historical ballots survive restart, unsuccessful votes, reduced caps, and transaction replay.
- A former voter acquiring a stake does not invalidate a later revalidated panel; a current voter losing independence does.

No additional blocking discrepancies observed within the tested scope.

## Certification Decision
**RC7 is clear for cold independent certification.**

Lane 1 results are reproduced, B8 is resolved, Stage A–F integrity is preserved, and the full Stage G suite (including the new SG07 coverage) passes. Historical metadata findings remain a separate publication consideration and do not affect technical clearance.
