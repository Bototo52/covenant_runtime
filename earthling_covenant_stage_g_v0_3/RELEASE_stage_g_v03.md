# Earthling Covenant | Stage G v0.3 — SG06 Certified Host Release

**Status:** Certified & frozen (23 December 2026)  
**Certified basis:** RC6 (`earthling_covenant_stage_g_v0_3_sg06_rc6.zip`, SHA-256 `2d0fbb9027bdee57442d002e4e0f031d68989d3a5223633de522d44a832e1a2d`).  
**Scope:** `SG06` Versioned Topology Handoff (acyclic non-root subtree re-parenting across monotonic sealed ledger epochs). `SG07` and `SG08` remain out of scope.  
**Frozen lower layer:** Unmodified Stage A–F v0.25 (947 files verified byte-identical via `SHA256SUMS.txt` and against certified Stage G v0.2).  
**Finalization rule:** Zero code, test, or Stage A–F files were modified relative to RC6; only `RELEASE_stage_g_v03.md`, `Stage_G_SG06_Contract_v03.md`, `evidence/sg06_rc6_probes.py`, `evidence/sg06_rc6_probes_log.txt`, `evidence/sg06_rc6_soak.py`, `evidence/sg06_rc6_soak_log.txt`, and `SHA256SUMS_stage_g.txt` were updated or added.

## Reviews

- **Claude** reviewed RC1–RC6, helped shape the contract and suggested fixes.
- **Grok** reviewed RC6 independently, covering all of SG06, with zero blocking findings.

## Known Limits

- Creating a recognition log outside a handoff can reduce operating support without a warning.
- The protections apply only to changes made through the host.
- Edited amounts in old round reports, or a stock changed together with its stored digest, go undetected, as in v0.2.
- A handoff ends any affected order that is paused for an overdue review, and sends it for independent review.

## Changes in RC6 (Certified Basis)

- **Only `stage_g/host.py` changed in production code between RC5 and RC6:**
  - `StageGHost.ensure_authority(node_id, quorum=None, initial_reviews=())` and `StageGHost.review_recognition()` stage a node's first `SharedAuthority` off-tree, verify via `_check_new_authority_preservation()` that no member already recognized or counted under `node_id` would lose preservation or floor, and refuse with `ValueError` without attaching or persisting a log if anyone would be reduced (rolling back cleanly on persistence errors).
- **Cumulative SG06 additions over Stage G v0.2 (`stage_g/`):**
  - `stage_g/topology.py`: acyclic non-root re-parenting, `effective()` preservation and floor continuity for movers and existing members (including custom obligation IDs), mandatory isolated snapshot-codec dry run with `host_projected_settlement`, strict-majority (`yes > no`, `yes >= quorum`) disjoint authorization via Stage F panel rules, active-order detection (ignoring expired orders, verifying future `still_applies` orders at `first_round`).
  - `stage_g/storage.py` & `stage_g/recovery.py`: epoch-keyed `holon_records (epoch, node_id, seq)`, full `parent_map` per epoch, in-place v0.2 schema upgrade, epoch-relative sidecar anchors in `_anchor_current_journal()`, sealed-epoch Stage F chain verification, `last_state_digest` verification immediately after handoff, audit-anchored `review_bars_digest`, and cross-epoch round/handoff retries.
  - `stage_g/codec.py` & `stage_g/referrals.py`: dedicated `ReferralTrigger.ORDER_SET_ASIDE_REVIEW`, preserved quorum on dynamically created `SharedAuthority`, and referral recipient barring across order/exception panels, underlying losses, approvals, old/new stakeholders, and persisted `review_bars`.
  - `stage_g/faults.py`: 26 planted-fault switches (`SG01`–`SG06`).

## Verification & Bundled Evidence

- **Release check (`check_stage_g_release.py`):** 947 frozen Stage A–F files OK, Stage G manifest OK, Stage F peer cases 6/6 OK.
- **Stage G unit & real-claimant tests (verified on RC6, unchanged in this package):** 41/41 passing across `tests.test_stage_g_host_blockers`, `tests.test_stage_g_codec`, `tests.test_stage_g_storage_recovery`, `tests.test_stage_g_host`, `tests.test_stage_g_acceptance`, and `tests.test_stage_g_sg06`.
- **Planted-fault switch audit (`audit_stage_g_switches.py`, verified on RC6):** 14 cases, 26/26 faults caught by the intended check, 26 neutralized passes, 0 unused switches.
- **Final RC6 probes (`evidence/sg06_rc6_probes.py`, log in `evidence/sg06_rc6_probes_log.txt`):** `rc: 0` (18.8s) covering RC1–RC6 attack cases and confirming the documented known limits (`preservation only, sx also has operating` drops operating `2 -> 0` outside a handoff; `tamper amounts in old report` and `tamper stock + its digest` behave as in v0.2; paused order refuses `still_applies`; legacy `s.rec(existing=False)` bypass outside the host APIs is not covered by `ensure_authority`/`review_recognition`).
- **Final RC6 randomized soak (`evidence/sg06_rc6_soak.py`, log in `evidence/sg06_rc6_soak_log.txt`):** `rc: 0` (59.9s) — seeds `0..24` (`25 histories, 0 failed`: `282` restarts, `57` moves, `10` moves with orders, `57` projections checked, `20` bare logs refused, `7` bare logs ok, `15` first logs, `22` reviews, `21` orders, `8` acks).

## Reproduce

```sh
export PYTHONPATH=.
export PYTHONDONTWRITEBYTECODE=1
python3 -B check_stage_g_release.py
python3 -B audit_stage_g_switches.py
python3 -B -m unittest -v tests.test_stage_g_host_blockers tests.test_stage_g_codec tests.test_stage_g_storage_recovery tests.test_stage_g_host tests.test_stage_g_acceptance tests.test_stage_g_sg06
python3 -B evidence/sg06_rc6_probes.py .
python3 -B evidence/sg06_rc6_soak.py . 0 25
```

## Compatibility Note (`HOST_MODEL_VERSION`)

`HOST_MODEL_VERSION` in `stage_g/codec.py` remains `"stage_g_v0.1"` so existing Stage G v0.1/v0.2 databases and `host_audit` chains stay hash-compatible across upgrades.

## Deferred to Future Gates

- `SG07` (continuing independence and anti-griefing source rules) and `SG08` (bounded-uncertainty regrowth and external replenishment on `70@100`).
- Stage F Amendment 6 §6.5 (per-order refusal scope ruling).
