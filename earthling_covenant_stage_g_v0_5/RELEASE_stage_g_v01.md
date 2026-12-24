# Stage G v0.1 | Durable Host Persistence & External Referral Control

**Status — Engineering candidate. Certification remains on hold pending independent review of this archive.** Built over frozen Stage F v0.24 (`earthling_covenant_stage_f_v0_24.zip`, SHA-256 `5b3a463f8f80c34b4c863f60d483ae720fa00655fb8ca333484abd9e59672b5a`). Zero Stage A–F v0.24 files were modified.

## Scope (`Stage_G_Gate_v1.md`, SG01–SG05)

- `stage_g/faults.py`: 13 planted fault switches (`StageGFaults`) mapped 1-to-1 to `SG01–SG05`.
- `stage_g/codec.py`: Lossless canonical JSON codec (`Fraction`, exact `Enum`, `MappingProxyType`, non-string-key dicts, explicit Stage B–G dataclass allowlist, float rejection, zero `pickle`), immutable host records (`ReferralRecord`, `AckRecord`, `HostAuditEntry`), hash-chain verification, and full `HolonTree` + Stage C/D/F side-state snapshot/restore.
- `stage_g/storage.py`: SQLite WAL store, transactional referral outbox, `DurableSync` fsync/power-loss boundary, crash-point hooks (`before_publish`, `mid_write`, `after_publish`), and atomic external `RootCheckpoint` sidecar export.
- `stage_g/recovery.py`: Cold-boot `HolonTree` reconstruction, full leaf-to-root `verify_records()` + host audit chain verification, 1-round `after_publish` sidecar catch-up vs. fail-closed truncation/lag rejection (`RecoveryError`), and idempotent `RoundReport` replay cache (`lookup_replay`).
- `stage_g/referrals.py`: Immediate panel-exhaustion and `>12` computational-overflow referral creation, dual recipient independence (`review_exclusions` + current stakeholders), fail-closed `ESCALATION_UNROUTABLE` handling, digest-bound acknowledgments, and read-only `monitor_deadlines()`.
- `stage_g/host.py`: Unified `StageGHost` orchestrator wrapping unmodified `stage_f.coupling.HolonTree`.

## Verification Record

| Check | Result |
|---|---|
| Stage G blocking acceptance (`tests/test_stage_g_acceptance.py`) | 11/11 clean cases pass (SG01a–SG05b + SG00 `70@100` boundary), 13/13 planted faults caught by the intended check |
| Stage G switch audit (`audit_stage_g_switches.py`) | 11 cases, 13/13 intended catches, 13/13 neutralized passes, 0 unused switches (`evidence/stage_g_switches.csv`) |
| Stage G unit & integration suites | 22/22 passed (`test_stage_g_codec` 7, `test_stage_g_storage_recovery` 9, `test_stage_g_host` 5, `test_stage_g_acceptance` 1) |
| Frozen Stage F v0.24 baseline (`check_stage_g_release.py`) | 763/763 Stage F v0.24 files + `SHA256SUMS.txt` byte-identical to original v0.24 ZIP; 36/36 Stage A–E kernel files intact; 6/6 peer probes (`G1–G3`, `H`, `K2`, `L`) pass |

## Reproduce

```sh
export PYTHONPATH=.
export PYTHONDONTWRITEBYTECODE=1
python3 -B check_stage_g_release.py ../earthling_covenant_stage_f_v0_24.zip
python3 -B tests/test_stage_g_acceptance.py
python3 -B audit_stage_g_switches.py
python3 -B -m unittest -v tests.test_stage_g_codec tests.test_stage_g_storage_recovery tests.test_stage_g_host tests.test_stage_g_acceptance
```

## Deferred to Stage G v0.2
- `SG06` (versioned topology handoff), `SG07` (full continuing independence across recognition/viability/appeals and anti-griefing source rules), and `SG08` (bounded-uncertainty regrowth and external replenishment on `70@100`).
