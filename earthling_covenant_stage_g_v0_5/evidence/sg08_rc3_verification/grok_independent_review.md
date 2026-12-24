# Independent Certification — Stage G v0.5 SG08 RC3

**Date:** 24 December 2026  
**Reviewer:** Grok (Independent Verification & Adversarial Review)  
**Reviewer's stated RC3 independence:** Did not participate in the design, implementation, or Lane 1 review of SG08 RC3.  
**Pre-RC1 provenance disclosure:** See the **Provenance Footnote** below recording Grok's prior independent verification of the pre-RC1 Revision 5 feasibility proof.

## Archive Integrity
- Candidate archive: `earthling_covenant_stage_g_v0_5_sg08_rc3.zip`
- Verified SHA-256: `e50e6cc8640de89140a82317c832f53ccce0223bc2fdec297d65caa440abdeb1`
- `check_stage_g_release.py`:
  - `SHA256SUMS.txt` 947 OK
  - `SHA256SUMS_stage_g.txt` 66 OK
  - Stage F peer cases 6/6 OK
  - Stage G v0.5 release checks passed
- Frozen Stage A–F baseline remains byte-identical (948/948).

## Independent Checks (Python 3.10, assertions enabled, `PYTHONPATH=.`)

| Check | Result |
|---|---|
| Full Stage G unit suite (`discover tests/test_stage_g*.py`) | **81/81 OK** |
| Switch audit (`audit_stage_g_switches.py`) | **26 cases, 72/72** planted faults caught and neutralized, 0 unused |
| B11 permanent regression (`test_12_b11_reserve_last_ordering_shock_and_differential_grid`) | Passes under RC3 |
| Negative control (RC2 `ecology.py` substituted) | Fails exactly as expected on the shock assertion |

Lane 1 confirmation materials reproduce the same release, test, and mutation outcomes.

## RC3 Fix (B11)
Only `stage_g/ecology.py` changed relative to RC2.  
`plan_supply_under_envelope()` and `compute_rule_a_telemetry()` now preserve `SupplyRule.RESERVE_LAST` ordering ahead of reserve draws when the envelope sustains full demand. Quarantine and `STAGE_F` behavior are unchanged. The 4,704-case identity grid and 23,520 telemetry consistency checks pass.

## Certification Decision
**RC3 is clear for certification as Stage G v0.5.**

B11 is resolved, Stage A–F integrity is preserved, the full Stage G suite (including SG06–SG08) passes, and the planted-fault audit is clean. Direct physical reserve replenishment remains deferred fail-closed, as stated. No blocking findings.

---

## Provenance Footnote (Added at Release Packaging — 24 December 2026)

For complete review-lineage transparency: while Grok did not participate in SG08 specification/design authoring, RC1–RC3 production implementation, patch authoring, or Lane 1's review passes, Grok **did** previously perform an independent verification of the **pre-RC1 Revision 5 feasibility proof** (`SG08_Revision5_Feasibility_Proof.zip`, SHA-256 `8f0ea6011aa36ac22001248da2ec9c0b06b0945077e0b3b9d1dd8c0ce5e19285`, 24 December 2026), issuing a non-blocking feasibility clearance prior to RC1 implementation (re-running `SG08_Lane1_B8_Regression.py` 12/12, `SG08_Lane1_B7_Regression.py` 3/3, and `proof_gate4_planted_faults.py` 12/12, and noting the recommendation to add the 13th planted fault `sg08_skip_transactional_anchor_check`). Grok's RC3 certification above is therefore **independent of RC1–RC3 implementation and Lane 1 review**, but **not** a strictly zero-prior-contact review across the entire SG08 pre-RC1-to-release lifecycle.
