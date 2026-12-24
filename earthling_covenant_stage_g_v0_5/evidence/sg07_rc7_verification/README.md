# Stage G v0.4 (SG07) — RC7 Verification Evidence Bundle

**Certified basis:** `earthling_covenant_stage_g_v0_4_sg07_rc7.zip`  
**Certified basis SHA-256:** `57cda49f9837a21cd66e6270fe0117c8adabb42ea46f8e09a5c9064591951faa`  
**Certification date:** 24 December 2026

## Contents
- `grok_independent_review.md` — Cold independent certification review by Grok (Python 3.10, 69/69 Stage G tests, 57/57 planted faults caught & neutralized, `ballots.py`, `multiple.py`, 947 + 33 manifests, 6/6 peer cases, zero blocking findings).
- `lane1_confirmation/` — Full Lane 1 RC7 confirmation bundle (Python 3.12.16, 69/69 tests, 57/57 switches, 77/77 prior external scenarios + 4/4 multiple-revalidation scenarios, v0.2 & v0.3 migration controls, fresh Git checkout verification, and executable probes under `lane1_confirmation/checks/`).

## Reproduction (from extracted release root with `PYTHONPATH=.`)
```sh
python3 -B check_stage_g_release.py
python3 -B audit_stage_g_switches.py
python3 -B -m unittest -v \
  tests.test_stage_g_host_blockers \
  tests.test_stage_g_codec \
  tests.test_stage_g_storage_recovery \
  tests.test_stage_g_host \
  tests.test_stage_g_acceptance \
  tests.test_stage_g_sg06 \
  tests.test_stage_g_sg07
```
