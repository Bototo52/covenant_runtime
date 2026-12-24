# Stage G v0.2 | Certified Host Persistence & External Referral Control (Rebased on Stage F v0.25)

**Status — Certified & frozen (21 December 2026).** Independently verified by Grok (21 December 2026) with zero blocking findings. Built over certified Stage F v0.25 (`Stage_F_v025.zip`, SHA-256 `a0fc2fa7433c3fcc02a36b56fdc5f7e58fa7da110d1f69b555084859c1f719f9`). Zero Stage A–F v0.25 files were modified.

## Changes since Stage G v0.1

1. **Rebased onto certified Stage F v0.25:** Incorporates Amendment 6 (Case P partial-split deferral, `v0.24.4`) and Amendment 7 (Artifact A mixed-cut causal inquiry in `stage_f/coupling.py` + Artifact B prospective Gate v1.3 §1 debit specification).
2. **Checkpoint recovery after failed write (`stage_g/storage.py`, `stage_g/recovery.py`):** `write_checkpoint()` cleans up partial `.tmp` sidecars on write/replace failure and fsyncs the parent directory after `os.replace()`. `recover_host()` removes any stale `.tmp` sidecar before reconciling.
3. **External anchoring for post-round decision journals (`stage_g/storage.py`, `stage_g/recovery.py`):** The external sidecar now anchors `audit_seq` and `audit_head_hash` on round commits and all post-round decision writes (`persist_side_state`, `update_referral`, `record_acknowledgment`, `append_audit`). `recover_host()` fails closed with `RecoveryError` on DB rollback or head-hash mismatch while permitting safe forward catch-up.
4. **Non-blocking cold boot during transport outages (`stage_g/host.py`):** `StageGHost.open()` catches boot-time transport exceptions on `host.boot_dispatch_error` and completes startup with durable `PENDING_DISPATCH` referrals preserved in the outbox for retry.
5. **Release packaging & GitHub hygiene:** Added `LICENSE` (MIT), `.gitattributes` (`* -text` to protect all 54 CSVs and manifests from cross-platform line-ending conversion), and updated `check_stage_g_release.py` to validate against `Stage_F_v025.zip` and `test_peer_cases.py`.

## Compatibility Note (`HOST_MODEL_VERSION`)

`HOST_MODEL_VERSION` in `stage_g/codec.py` intentionally remains `"stage_g_v0.1"` because it participates directly in `host_audit` entry hashing and persisted store metadata. Keeping it unchanged preserves backward compatibility with existing Stage G v0.1 databases and audit chains.

## Reproduce

```sh
export PYTHONPATH=.
export PYTHONDONTWRITEBYTECODE=1
python3 -B check_stage_g_release.py ../Stage_F_v025.zip
python3 -B tests/test_stage_g_acceptance.py
python3 -B audit_stage_g_switches.py
python3 -B -m unittest -v tests.test_stage_g_host_blockers tests.test_stage_g_codec tests.test_stage_g_storage_recovery tests.test_stage_g_host tests.test_stage_g_acceptance test_ruling1 test_spec
```

## Deferred to Stage G v0.3
- `SG06` (versioned topology handoff), `SG07` (continuing independence and anti-griefing source rules), and `SG08` (bounded-uncertainty regrowth and external replenishment on `70@100`).
- Stage F Amendment 6 §6.5 (per-order refusal scope ruling).
