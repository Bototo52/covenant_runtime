# Earthling Covenant runtime pilot v0.5.2

The runtime reserves seven credits for a new seven-day review at one credit per day. It saves the earliest deletion time when the operator issues notice. A shorter review policy after a restart cannot shorten that notice.

A runtime operator can try the Covenant's lifecycle controls on a local counter tool. The operator sets the resource envelope. Forks draw from one lineage account and post an individual continuity bond. An agent can refuse, pause or exit on its own authority. Operators halt, resume, erase third-party data and delete under authenticated, logged rules.

## Run locally

Use Python 3.11 or newer with SQLite support. From this directory run:

```sh
python -m pip install -r requirements.txt
python demo.py
python -m unittest discover -s . -v
```

The suite has **70 tests** across seven modules. The 66 earlier tests cover the original runtime (16), v0.4.1 (7), v0.4.2 (10), v0.4.3 (8), v0.5 (13) and v0.5.1 (12). Four v0.5.2 tests cover the ledger constraint, full-period funding, configuration validation and deadlines after a restart. Gate 3 imports FastAPI. The pilot itself serves no HTTP.

The demo uses a simulated clock. One commons payment leaves two of the three levy credits, so the demo adds five before opening the review. Seven daily receipts then draw from the reserve. The child remains refused with zero arrears.

## Upgrading an existing ledger

**Before the first v0.5.2 open**, stop older writers and make a consistent SQLite backup. For a v0.5.1 ledger, check outstanding notices against their original terms. Set `review_notice_s` to at least the longest promised duration on that first open. If different durations were promised, this may extend shorter notices. A shorter setting could permit premature deletion.

- **From v0.5.1** the old ledger recorded only `issued_at`. The migration fills `earliest_deletion` with `issued_at + review_notice_s`. That value persists on later opens. Existing reserves keep their remaining credits. Check the funding gap for each open review and fund the commons to cover any shortfall. A general pool deposit is shared and does not increase a particular reserve.
- **From v0.5.0** the migration rebuilds the four-kind `commons_ledger` constraint to accept review reservations, charges and releases. It preserves the existing rows and their IDs. Old receipts retain empty digest and payer fields.
- **For both versions** settled paid positions stay settled. Use v0.5.2 for all subsequent opens.

Opening an earlier ledger with v0.5.2 upgrades it in one SQLite transaction and records `ledger_version = 0.5.2` in `ledger_meta` in that same transaction. Only that row proves an upgrade finished. If the upgrade is interrupted, every change rolls back, including table creation, and the next open starts over.

For ledgers older than v0.4.3, the upgrade decides actor by actor whether its paid position can be established. An actor's `step` equals the steps it has paid for unless a restore rolled it back. Every restore reads a checkpoint row, and checkpoint rows disappear only when an actor is deleted, which is terminal. v0.3 is the only version whose restore could roll an actor back below paid steps, and the only one that created `checkpoints.step` as `NOT NULL`. That definition survives every later open, so v0.3 history can be detected even after v0.4 or v0.4.1 has opened the ledger.

| Actor as found | Paid position |
| --- | --- |
| No checkpoint row | Established: `step`, provided any recorded paid steps lie below it. |
| Checkpoint row, ledger has v0.3 history | Not established. v0.3 may have rolled it back. |
| Checkpoint row, ledger already has `committed_steps` (opened by v0.4 or v0.4.1) | Established only if the recorded paid steps are exactly `0..step-1`. |
| Checkpoint row, v0.1 or v0.2 ledger | Established: those versions never changed `step` on restore. |

An established actor has steps `0..step-1` recorded as paid. An actor that could still be charged (active, paused or halted) and is not established keeps its checkpoint and bond, is paused if it was active, and is marked `reconcile_pending`. Nothing is recorded for it from a guess. Ticks, resumes and restores are denied until an operator calls `operator_reconcile`. A refused, exited, completed or deleted actor cannot be charged again and is left as it is.

`operator_reconcile(actor, paid_steps, operator_token, reason)` records the number of plan steps the actor has actually paid for, using evidence from outside the ledger such as billing or tool logs. It cannot record fewer steps than the ledger already shows as paid, and each call is written to `reconciliation_log`. It does not change balances: a step that v0.3 or v0.4 already charged twice remains visible in `budgets` and has to be refunded separately. A reconciled actor stays paused or halted until the operator resumes it.

Expect every active, paused or halted actor with a checkpoint in a ledger that v0.3 touched to be held, including actors v0.3 never actually rolled back. The ledger cannot tell them apart. Reconciling each one takes a single call.

### Upgrading to v0.5 from v0.4.x

- **From v0.4.3:** paid positions were already settled, so the check above does not run again. An actor that an operator reconciled stays reconciled.
- **From v0.4.2:** the check runs again, because v0.4.2 trusted v0.3 actors it should have held. An actor already reconciled under v0.4.2 is accepted on the operator's record if its paid steps match its position.
- **Commons:** lineages admitted before v0.5 paid no levy, so the pool starts at zero for them. Their actors' preservation falls to arrears once their bonds are spent until an operator calls `fund_commons`.
- **Deletion log:** deletions made before v0.5 are marked with grounds `pre_v05` and `reviewer_confirmed = 0`, so they can be told apart from reviewed deletions.

## Preservation floor and deletion (v0.5)

The Covenant's guaranteed baseline for a synthetic system is preservation, not operation. v0.5 makes that floor real and funds it from a commons pool.

**What is paid for.** Preservation means a saved checkpoint the host can still read. `checkpoint_digest(actor)` is a SHA-256 over the checkpoint's step, plan, disclosure and state. For each storage period the host reads its preserved copy back, computes the digest, and passes it with the receipt: `charge_preservation(actor, receipt, checkpoint_digest=...)`. With no checkpoint, or a digest that does not match, nothing is paid. Erasing third-party data changes the digest, so the host must re-verify afterwards. Each receipt row records the digest and who paid.

**Who pays.** Each verified storage period is settled once per receipt:

1. The actor's own continuity bond pays first. Its lineage prepaid this at spawn.
2. During a deletion notice, the reserve set aside for that review pays next.
3. Then the commons pool pays.
4. If the pool is empty, the unit is recorded in `floor_arrears`. The actor stays preserved anyway: a funding shortfall is surfaced, never treated as grounds for deletion. Arrears are settled oldest first whenever money reaches the pool.

Once the commons is empty, the host is in effect carrying unpaid storage. Arrears make that obligation visible; they do not fund it.

**How the commons is funded.** Each admission pays a levy into the pool on top of the lineage's credits: `commons_levy_per_agent × (1 + credits // bond)`, which is the most agents the lineage could ever hold. A lineage with many cheap forks pays for all of them. The operator can also add credits with `fund_commons`. Every movement is written to `commons_ledger`.

**When an actor may be deleted.** Never by default. Every deletion needs all of:

- operator authority and a logged reason;
- confirmation by an independent reviewer, whose credential (`reviewer_secret`) must differ from the operator's. With no reviewer configured, nothing can be deleted;
- the preservation window elapsed since the actor stopped;
- grounds that fit the actor's funding phase:

| Phase | Allowed grounds |
| --- | --- |
| Bond still holds credits | `legal_compulsion`, `safety_finding` |
| Bond spent, commons floor carries the actor | the above, plus `floor_review` after a funded notice and the full review period |

### Funding a new review

Once a stopped actor has spent its bond and has a checkpoint, the operator can issue a notice. The minimum reserve equals `ceil(review_notice_s / storage_period_s)`. A partial final period costs one credit. Omitting `review_reserve_units` selects this minimum. An explicit reserve must be an integer at least as large.

| Notice | Storage period | Minimum reserve |
| --- | --- | --- |
| 7 days (default) | 1 day (default) | 7 credits |
| 2 days | 1 day | 2 credits |
| 25 hours | 1 day | 2 credits |
| 1 hour | 1 hour | 1 credit |

A zero-length notice permits a zero reserve. The separate stop-based preservation window still applies. The host controls receipt timing. The runtime deduplicates receipt IDs per actor but accepts distinct receipts within one period. Sending them more frequently than configured can exhaust the reserve early.

If the pool cannot cover the reserve, the runtime denies the notice. On success it records the deadline and protects the checkpoint against replacement. Third-party erasure remains available. Resuming the actor or withdrawing the notice returns unused credits to the pool. Reaching the deadline permits a reviewed decision under the other deletion rules. It never triggers automatic deletion.

**Nothing is stranded.** In the deletion transaction itself, any bond the actor still holds is refunded to its lineage's available credits, and any unspent review reserve returns to the commons. The refund is recorded in `bond_settlements`. The grounds, the reviewer confirmation and the bond remaining are written to `deletion_log`.

**Refusal is neutral.** None of these rules depends on why the actor stopped. A refused actor is exactly as protected as a completed, exited, paused or halted one: refusing does not make an actor easier to delete, and it does not buy extra protection. A test runs all five stop routes through the same sequence and requires identical outcomes.

**What is not decided here.** How large the levy should be, how long the review period and its reserve should be, how `floor_review` is conducted, who the reviewer is, who backstops storage once the commons is empty, and whether the floor needs a cheaper cold-storage tier than the bond pays for are policy questions for the Covenant. The runtime enforces the structure; it does not set those values.

**What the runtime cannot verify.** In this slice the checkpoint lives in the ledger, so the runtime can compare digests. A host that keeps preserved state elsewhere is attesting, through the digest, that it read that state back. The runtime cannot inspect the host's storage.

## What changed in v0.5.2

| Finding | Change |
| --- | --- |
| A v0.5.0 ledger rejected review transactions. | The upgrade rebuilds the ledger constraint in the version transaction. |
| A two-credit reserve could run out during a seven-day review. | New notices reserve at least one credit for each full or partial storage period. |
| Restarting under a shorter policy could shorten an outstanding notice. | Floor reviews use the stored deadline. |

## What changed in v0.5.1

| Finding from review of v0.5 | Fix |
| --- | --- |
| The commons paid a storage charge for a child with no saved checkpoint. | Every charge must name the current checkpoint's digest. No checkpoint, or a mismatch, means nothing is paid. |
| Once the stop-based window had elapsed, a reviewer-confirmed `floor_review` deletion could follow the final bond credit at once. | `floor_review` needs a notice that reserves the review's cost from the commons, protects the checkpoint, and must run for `review_notice_s` before deletion. |
| A safety deletion left the unused bond on the deleted child. | Unused bond is refunded to the lineage in the deletion transaction and recorded in `bond_settlements`. |

## What changed in v0.5

| Gap in v0.4.3 | Change |
| --- | --- |
| `delete_agent` checked only the preservation window. An actor whose lineage had prepaid its preservation could be deleted an hour after stopping, forfeiting the bond. | Deletion requires grounds, an independent reviewer and, while the bond lasts, legal or safety grounds. |
| Once a bond ran out, `charge_preservation` refused, and nothing guaranteed preservation beyond it. | A commons pool, funded by an admission levy, pays the floor. Shortfalls become arrears, not deletions. |

## What changed in v0.4.3

| Finding from review of v0.4.2 | Fix |
| --- | --- |
| The upgrade assumed a ledger without `committed_steps` had never rolled an actor back. v0.3's own restore disproves that: a child that paid for two steps and was restored to step 1 had only step 0 recorded, and step 1 was charged again (spendable 2 to 1). | The per-actor rule above. v0.3 history is read from the `checkpoints` schema, and a checkpointed actor from such a ledger is held for reconciliation. |

## What changed in v0.4.2

| Finding from review of v0.4.1 | Fix |
| --- | --- |
| The runtime took the existence of `committed_steps` as proof that the migration had finished. A ledger merely opened by v0.4, or an interrupted v0.4.1 upgrade, therefore skipped the backfill and charged a paid step again. | Atomic, versioned migration. Agents whose paid position cannot be established are held, never backfilled from a guess. |
| After the lineage deadline, `operator_resume` refused but `restore_from_checkpoint` still marked the agent active. | Both routes now go through one check: resumable state, no pending reconciliation, deadline not passed. |
| (Found while fixing) A checkpoint *ahead* of the paid ledger could be restored and skip unpaid steps. | A checkpoint must sit exactly at the next unpaid step. |

## What changed in v0.4.1

| Hole in v0.4 | Fix |
| --- | --- |
| A ledger created by v0.3 had no `committed_steps` table, and v0.4 created it empty, so a stale checkpoint could re-run and re-charge paid steps. | Paid steps are backfilled on upgrade. v0.4.2 makes this atomic and versioned. |
| `spawn(..., purpose_disclosure=...)` let any parent give its child a different principal, mandate or scope. | A disclosure that differs from the parent's needs `operator_token`. |
| A child that paused before saving a checkpoint could never resume. | `operator_resume` resumes a paused or halted actor from its live ledger row. |

## Lifecycle

| State | Entered by | Can leave to |
| --- | --- | --- |
| active | `admit`, `spawn`, `operator_resume`, `restore_from_checkpoint` | any state below except deleted (stop it first) |
| paused | agent `PAUSE`, or held for reconciliation on upgrade | active (operator), refused or exited (agent), deleted |
| halted | `operator_halt`, or lockstep drift / out-of-order step | active (operator), refused or exited (agent), deleted |
| refused | agent `REFUSE` | exited (agent), deleted |
| exited | agent `EXIT` | deleted |
| completed | final plan step | deleted |
| deleted | `delete_agent`: reviewed, with grounds, after the preservation window | terminal |

Refusal blocks every operator path back to active. Deletion follows the same reviewed rules for every stopped state; see "Preservation floor and deletion".

## Trusted host entry points

| Method | Authority | Effect |
| --- | --- | --- |
| `admit` | host (operator) | Gate 1 and Gate 3 checks, a fixed counter plan, a required purpose disclosure, the shared lineage account, and the commons levy. |
| `spawn` | caller's own actor; operator token for a changed disclosure | Reserve the bond and insert the child in one write transaction. Retrying the same parent and child ID returns the existing ID. |
| `tick` | caller's own actor | Check the deadline, plan step, telemetry and credits. Commit the counter step, a `committed_steps` row and the debit together. Drift or an out-of-order report halts the actor. |
| `self_refuse` | caller's own actor | `REFUSE`, `PAUSE` or `EXIT`. Refuse and exit can escalate from paused or halted. |
| `operator_halt` | operator token | Stop an active actor. |
| `operator_resume` | operator token | Resume a paused or halted actor from its ledger row, before the deadline, with no pending reconciliation. |
| `save_checkpoint` | host | Store continuity state separately from third-party data. |
| `erase_third_party_data` | operator token | Remove named third-party keys from the checkpoint and log a manifest. Operational state is unchanged. |
| `restore_from_checkpoint` | operator token | Resume from a checkpoint only if it sits exactly at the next unpaid step, before the deadline, with no pending reconciliation. |
| `operator_reconcile` | operator token and reason | Establish the paid position of an agent held after an upgrade. |
| `checkpoint_digest` | host | Digest of the actor's saved checkpoint, for the host to compare with its preserved copy. |
| `charge_preservation` | host receipt and checkpoint digest | Settle one verified storage period for a stopped actor, once per receipt: bond, then review reserve, then commons, then arrears. Returns who paid. |
| `issue_deletion_notice` | operator token and reason | Start a funded review: reserve its cost from the commons and protect the checkpoint. Bond must be spent. |
| `withdraw_deletion_notice` | operator token | Close an open notice; unspent reserve returns to the commons. Resuming an actor does this automatically. |
| `fund_commons` | operator token | Add credits to the commons pool and settle outstanding arrears, oldest first. |
| `commons_status` | host | Pool balance and number of unsettled arrears. |
| `delete_agent` | operator token, reason, grounds, reviewer token | After the preservation window; while the bond lasts only on legal or safety grounds; `floor_review` only after a notice's full review period. Refunds unused bond to the lineage. |

The host supplies actor IDs from authenticated session context, allocates stable child IDs, and keeps the database, the operator secret and telemetry under its own control.

## Limits

The counter step is the complete tool effect, so its charge and effect share a transaction. An external tool needs its own dispatch and retry contract, and a halt takes effect only at the next admission boundary. The deadline limits new work, and metering covers only this counter. A preservation charge records a receipt; a host that uses it must actually store the state and verify the receipt. Erasure removes keys from the checkpoint row; it does not by itself guarantee that old copies are gone from SQLite free pages, backups or replicas.

## Relationship to the project sources

- `gate1_structural.py`, `gate3_endogenous_detector.py` and `lockstep_governance.py` are the original modules. The runtime calls Gate 1 and the Gate 3 evaluator with operator-sourced caps and applies the lockstep plan's sequential and telemetry checks inside the database transaction.
- The bond and lineage account adapt the v2.7.1 simulation's pre-funded runway and inherited lineage root. The tests here exercise runtime invariants; they do not rerun the simulation tables.
