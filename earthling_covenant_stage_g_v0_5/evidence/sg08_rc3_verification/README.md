# Stage G v0.5 (SG08) — RC3 Verification Evidence Bundle

**Certified basis:** `earthling_covenant_stage_g_v0_5_sg08_rc3.zip`  
**Certified basis SHA-256:** `e50e6cc8640de89140a82317c832f53ccce0223bc2fdec297d65caa440abdeb1`  
**Baseline:** Certified Stage G v0.4 (`earthling_covenant_stage_g_v0_4_github_ready.zip`, SHA-256 `a07fa867fd514748147a6ea759e71803e9e50b6d3c7bb034cacaa02ca2741ceb`)  
**Certification date:** 24 December 2026

## Contents
- `grok_independent_review.md` — Grok's RC3 certification review (Python 3.10, 81/81 Stage G tests, 72/72 planted faults caught & neutralized, B11 permanent regression + negative control, 947 + 66 manifests, 6/6 Stage F peer cases, zero blocking findings), including an explicit **Provenance Footnote** disclosing Grok's prior independent verification of the pre-RC1 Revision 5 feasibility proof (`8f0ea601...9285`).
- `lane1_confirmation/` — Complete 32-file Lane 1 RC3 confirmation bundle (`SG08_RC3_Lane1_Confirmation.zip`, SHA-256 `62b56af92620279f08fe93808dbb9fa916fd59b075a063b8c6ea92e0b44ecd74`; internal `SHA256SUMS.txt` 31/31 OK; Python 3.12.16, 81/81 tests, 72/72 switches, full 600-round `70@100` host parity & 1,800/1,800 Stage F ledger payloads byte-identical to `v0.4`, 4,704 + 4,704 identity grid, 23,520 telemetry checks, 1,728 ±10^-12 boundary checks, genuine `v0.2`/`v0.3`/`v0.4` migrations, B11 negative control, and hygiene checks).

## Review-Lineage Disclosure
- **Lane 1** conducted the pre-RC1 adversarial design review, iterative feasibility reviews (Revisions 1–5, contributing the candidate anchor patch), and RC1–RC3 implementation reviews (contributing review-aid patches for B9/B10/sync and B11), confirming RC3 clean with no blockers.
- **Grok** previously verified the pre-RC1 Revision 5 feasibility proof (`SG08_Revision5_Feasibility_Proof.zip`, SHA-256 `8f0ea6011aa36ac22001248da2ec9c0b06b0945077e0b3b9d1dd8c0ce5e19285`) and subsequently verified RC3 (`e50e6cc8640de89140a82317c832f53ccce0223bc2fdec297d65caa440abdeb1`) independently of RC1–RC3 implementation, patch authoring, and Lane 1 review. This does not represent a strictly zero-prior-contact review across the entire SG08 pre-RC1-to-release history.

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
  tests.test_stage_g_sg07 \
  tests.test_stage_g_sg08
```
