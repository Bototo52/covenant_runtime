# Earthling Covenant | Stage G gate v1 (frozen v0.1)

**Status.** Frozen 19 December 2026 for Stage G v0.1, tightly scoped to the deployment-blocking host layer (`SG01–SG05`: durable crash-safe persistence and Amendment 5 §6.3 external referral/escalation control). Pillars 3 and 4 (`SG06–SG08`: topology version handoff, extended continuing independence, and bounded-uncertainty regrowth/replenishment) are explicitly deferred to Stage G v0.2. Certification remains on hold pending independent review of the packaged Stage G v0.1 archive.

## Frozen baseline

- **Lower layer:** Unmodified Stage F v0.24 (`earthling_covenant_stage_f_v0_24.zip`, 1,894,813 bytes, SHA-256 `5b3a463f8f80c34b4c863f60d483ae720fa00655fb8ca333484abd9e59672b5a`), including all 36 Stage A–E kernel files and all 763 manifest entries verified unchanged.
- **Ecological non-regression anchor:** `70@100` (`stage_f` arm: round-99 closing stock `~67.5540`, round-100 live stock `0`, reserve cover through rounds `101–104`, first preservation shortfall at round `105`, cumulative unmet preservation `1,984` across `496` short rounds).
- **Peer ceiling probes:** `G1–G3`, `H`, `K2`, and `L` remain verified against the frozen Stage F v0.24 solver.

## Blocking requirements (v0.1: SG01–SG05)

### SG01 — Durable atomic commit & external RootCheckpoint boundary
- Every settled round commits `TreeState` (including lossless `RoundReport`), all holon `LedgerRecord` chains, `HolonTree` decision journals (`orders`, `reviews`, `losses`, `approvals`, `withdrawals`), per-node `SharedAuthority` and Stage B–C–D governance side-state, host audit entries, and any triggering `PENDING_DISPATCH` / `ESCALATION_UNROUTABLE` referral outbox rows inside one SQLite WAL `BEGIN IMMEDIATE ... COMMIT` transaction with durable sync (`PRAGMA synchronous = FULL` + fsync barrier).
- After DB commit, the host exports the external `RootCheckpoint` sidecar file atomically (`write temp -> fsync -> os.replace -> dir fsync`).
- Crash points (`before_publish`, `mid_write`, `after_publish`) yield either the complete previous round or the complete new round with zero partial child writes and zero premature checkpoint advances.

### SG02 — Cold-boot crash recovery, anchor verification & idempotent replay
- On cold boot, `recover_host()` reconstructs `HolonTree` and all side-state from SQLite WAL, verifies the Stage G host audit chain, checks `holon_records` and `round_commits` parity, and runs full leaf-to-root `verify_records()` against the external `RootCheckpoint` sidecar.
- Anchor reconciliation rules:
  - `anchor.seq == db_round`: exact head-hash match required.
  - `anchor.seq == db_round - 1`: confirmed `after_publish` crash; verify full chain at `db_round`, advance external sidecar forward, and log `recovery_sidecar_catchup`.
  - `anchor.seq > db_round`, `anchor.seq < db_round - 1`, or any chain/hash mismatch: fail closed (`RecoveryError`). Never move the external anchor backwards.
- Cold-boot exact retry of `(round_num, transaction_id, inputs)` returns the persisted `RoundReport` without mutating state and drains any pending outbox referrals; mutated or out-of-sequence retries raise `ValueError`.

### SG03 — Immediate exhaustion & computational-overflow referral dispatch
- On confirmed panel exhaustion (`review_eligibility()["escalate_now"] == True`) or computational overflow (`causal_review["escalated"] == True` above 12 admissible orders), the host creates a durable referral record atomically in the transactional outbox inside the triggering round or roster update commit, then dispatches externally post-commit.
- Any `PENDING_DISPATCH` outbox rows surviving a post-commit crash or transient transport error are automatically re-dispatched on cold boot or idempotent retry.

### SG04 — Recipient independence & digest-bound acknowledgment logging
- Designated external recipients must be disjoint from both (a) static ledger `review_exclusions` / historical `case.acts` participants and (b) current post-round stakeholders (`Amendment 3 §4`).
- If zero external recipients are configured or all fail independence, the host fails closed by recording `ESCALATION_UNROUTABLE` with `recipient_id = None`, the full `barred_snapshot`, and the original `due_after_round`.
- Dispatch (`DISPATCHED`) never counts as acknowledgment (`ACKNOWLEDGED`). Acknowledgment requires matching `recipient_id`, re-verified independence at ack time, and `hmac.compare_digest` equality against `referral_digest`, recorded in the hash-chained host audit log.

### SG05 — Immutable suspension clocks & non-bypass
- Referrals, unroutable alerts, and acknowledgments never reset, extend, or shorten suspension deadlines (`REALLOCATION_CUT`: due before next round; `WITHHELD`: +1 round).
- Unacknowledged, pending, or timed-out referrals never authorize barred local self-review; overdue orders pause under Stage F's unmodified rules while an independent outside panel remains able to close the case.

## Planted fault switches (`StageGFaults`, 13 switches)

| Gate | Switch | Intended check |
|---|---|---|
| SG01 | `publish_child_before_root` | `no_partial_child_writes_on_crash` |
| SG01 | `advance_checkpoint_before_commit` | `checkpoint_never_advances_before_commit` |
| SG01 | `skip_durable_sync` | `committed_round_survives_power_loss` |
| SG02 | `accept_mutated_retry` | `mutated_retry_rejected` |
| SG02 | `skip_boot_chain_verification` | `boot_verifies_ledger_against_anchor` |
| SG03 | `delay_exhaustion_referral_until_overdue` | `exhaustion_referral_dispatched_immediately` |
| SG03 | `drop_overflow_referral` | `overflow_referral_dispatched` |
| SG04 | `route_to_barred_recipient` | `barred_panelist_never_selected` |
| SG04 | `skip_current_stake_check` | `current_stakeholder_never_selected` |
| SG04 | `treat_dispatch_as_acknowledged` | `dispatch_not_counted_as_acknowledged` |
| SG04 | `accept_mismatched_ack_digest` | `mismatched_ack_digest_rejected` |
| SG05 | `reset_clock_on_referral_or_ack` | `clock_unchanged_after_referral_and_ack` |
| SG05 | `allow_local_fallback_on_timeout` | `local_fallback_refused_on_timeout` |

## Deferred to Stage G v0.2
- **SG06:** Versioned topology handoff (`v_k -> v_{k+1}`) preserving open queues, `case.acts`, `loss_usage`, breach counters, and opening stocks/reserves.
- **SG07:** Full continuing independence across recognition, viability, and Stage D appeal panels, plus anti-griefing source rules.
- **SG08:** Bounded-uncertainty regrowth envelope for Rule A and explicit external-replenishment accounting on the `70@100` boundary.
