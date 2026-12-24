# Earthling Covenant | Stage G v0.4 — SG07 Certified Host Release

**Status:** Certified & frozen (24 December 2026)  
**Certified basis:** RC7 (`earthling_covenant_stage_g_v0_4_sg07_rc7.zip`, SHA-256 `57cda49f9837a21cd66e6270fe0117c8adabb42ea46f8e09a5c9064591951faa`).  
**Scope:** `SG07` Continuing Independence & Anti-Griefing Source Controls (`stage_g/` only). `SG08` remains out of scope.  
**Frozen lower layer:** Unmodified Stage A–F v0.25 (947 files verified byte-identical via `SHA256SUMS.txt` and against certified Stage G v0.3).  
**Compatibility:** `HOST_MODEL_VERSION` in `stage_g/codec.py` remains `"stage_g_v0.1"`; SG07 uses `sg07_schema_version = "sg07_v1"` with one-time idempotent migration for legacy v0.2/v0.3 SQLite stores.  
**Finalization rule:** Zero code, test, or Stage A–F files were modified relative to RC7; only `RELEASE_stage_g_v04.md`, `Stage_G_SG07_Contract_v04.md`, `evidence/sg07_rc7_verification/**`, and `SHA256SUMS_stage_g.txt` were updated or added.

## Reviews
- **Lane 1 (design & implementation lineage):** Completed pre-code adversarial design review and RC1–RC7 iterative verification, driving B1–B8 to closure and confirming RC7 green across 69/69 Stage G tests, 57/57 planted faults, 81/81 external regression scenarios (`77` prior + `4` multi-revalidation), v0.2/v0.3 migration controls, and byte-identical fresh Git checkout (`evidence/sg07_rc7_verification/lane1_confirmation/`).
- **Grok (cold independent certification):** Did not participate in SG07 design, build, or Lane 1 review; independently verified RC7 (`57cda49f9837a21cd66e6270fe0117c8adabb42ea46f8e09a5c9064591951faa`) on Python 3.10 across 947 + 33 manifest checks, 6/6 Stage F peer cases, 69/69 Stage G tests, 57/57 planted faults caught and neutralized, `checks/ballots.py`, and `checks/multiple.py`, clearing RC7 for certification with zero blocking findings (`evidence/sg07_rc7_verification/grok_independent_review.md`).

## Summary of Certified SG07 Capabilities (`stage_g/` Only)
- **Host-only deterministic runtime overlays (`stage_g/independence.py`):** `sg07_effective_context` enforces continuing independence across `SharedAuthority.effective`, `SharedAuthority.viability`, and `SanctionEngine.is_sanction_active` without mutating or deleting canonical Stage F logs (`record_terms()`) or Stage D sanction chains.
- **Shared prospective transition & clock-order invariance (B1, B2, B3):** `apply_prospective_sg07_step()` runs identical continuing-independence sweeps and dual-trigger deadline transitions (`current_round > due_before_round` OR `48h`/`+24h` elapsed hours, independent of `advance_clock` vs. `run_round` invocation order and recipient availability) across `run_round()`, `preview_topology_handoff()`, and `compute_projected_settlement()`, with monotonic `provisional_ended` termination.
- **Per-authority closure & continuing strict-majority merits voting:** Shared lineage cases close only when every lapsed authority has been independently superseded; coercive sanctions, overturns, and emergency preservation require fixed pre-vote rosters, accepted appointments (`PanelAppointment`), quorum (`>= 2`), and strict majority (`yes > no`).
- **Emergency preservation bounds (B4, B5, B6, B7, B8):**
  - Default `emergency_roster = ()` fails closed; when configured, deterministic roster declaration-order tie-break applies with configurable `emergency_cap_fraction` in `(0, 1]`, authorized only at hard stop for `last_committed_round + 1`.
  - **B4 (Identifier independence):** Freezes effective pre-lapse entitlement as the minimum across all required shared authorities on the beneficiary's path (`recognized_by_all`), invariant to node naming, registration order, single- vs. multi-authority lapse, and partial resolutions.
  - **B5 & B6 (Authorization fidelity & obligation-specific accounting):** Binds beneficiary, obligation, `authorized_decision_ids`, `authority_scope`, cap, and interval; deterministic ordinary-first, proportional-emergency-marginal attribution (`compute_emergency_grant_attributions`) marks grants `"used"` only on positive obligation-specific attribution.
  - **B7 (Unified scope continuity across SG06 handoffs):** `emergency_grant_scope_valid()` governs preview, validation, delivery, and attribution identically; topology changes affecting bound scope invalidate grants (`invalidated_scope_change`) until explicit independent `revalidate_emergency_preservation()`.
  - **B8 (Append-only ballot history):** `EmergencyBallotRecord` preserves immutable initial issuance and every revalidation ballot (`yes`, `no`, `recused`, scope, cap, timestamp) in `ballot_history` and `host_audit`, while delivery continuing-independence checks evaluate strictly against `ballot_history[-1]`.
- **Anti-griefing source controls, write-path closure & legacy migration:** Purpose- and payload-bound `SourceAttestation`, reciprocal active/scheduled source-vs-panel conflict checks, governance inventory reconciliation blocking unexplained direct mutations outside typed `StageGHost` wrappers, audit-anchored SG07 table digests, and one-time `legacy_unverified` migration from `v0.2`/`v0.3` stores.

## Verification Summary
- `check_stage_g_release.py`: `SHA256SUMS.txt` **947 OK**, `SHA256SUMS_stage_g.txt` **62 OK**, Stage F peer cases **6/6 OK**.
- `audit_stage_g_switches.py`: **22** gate cases, **57/57** planted faults caught by intended checks, **57** neutralized passes, **0** unused switches.
- `unittest`: **69/69** Stage G tests passing (including `SG01`–`SG07` and `70@100` ecological non-regression).
- External regression checks: **81/81** scenarios passing across 10 scripts + `v0.2` and `v0.3` migration controls.

## Known Scope Limits & Publication Notes
- `SG08` (bounded-uncertainty regrowth envelope and formal external replenishment accounting) remains out of scope for `v0.4`.
- Duplicate-threat registration under distinct evidence documents (`README.md:148`) remains deferred; optional `threat_key` on `SourceAttestation` is informational only.
- Historical frozen Stage A–F evidence retains earlier review metadata untouched so all 948 frozen baseline files remain byte-identical to certified Stage F v0.25 and Stage G v0.3; zero personal names or local paths appear in Stage G v0.4 implementation, contract, release note, or `evidence/sg07_rc7_verification/`.
