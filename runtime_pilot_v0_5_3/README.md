# Earthling Covenant runtime pilot v0.5.3

**Running out of money no longer opens any way to delete an agent.** Up to v0.5.2, an agent whose prepaid bond was spent could be deleted on `floor_review` grounds after a notice and a review. v0.5.3 removes that route. The review remains, but only to look for funding.

A runtime operator can try the Covenant's lifecycle controls on a local counter tool. The operator sets the resource envelope. Forks draw from one lineage account and post an individual continuity bond. An agent can refuse, pause or exit on its own authority. Operators halt, resume, erase third-party data and delete under authenticated, logged rules.

## Run locally

Use Python 3.11 or newer with SQLite support. From this directory run:

```sh
python -m pip install -r requirements.txt
python demo.py
python -m unittest discover -s . -v
```

The suite has **96 tests** across eight modules. The 66 earlier tests cover the original runtime (16), v0.4.1 (7), v0.4.2 (10), v0.4.3 (8), v0.5 (13) and v0.5.1 (12). Four v0.5.2 tests cover the ledger constraint, full-period funding, configuration validation and review dates after a restart. The 26 v0.5.3 tests cover the upgrade, safety deletion and funding reviews. Earlier tests that used `floor_review` were changed to expect a refusal. Gate 3 imports FastAPI. The pilot itself serves no HTTP.

The demo uses a simulated clock. One commons payment leaves two of the three levy credits, so the demo adds five before opening the review. Seven daily receipts then draw from the reserve. No funder is found and the pool is empty, so the review is renewed, the next period becomes arrears, and the child stays preserved.

## Upgrading an existing ledger

**Before the first v0.5.3 open**, stop every older program using the ledger and make a consistent SQLite backup. There is no way back to v0.5.2 except that backup.

- **From v0.5.2** every open deletion notice becomes a funding review. The review keeps the notice's own remaining reserve and its promised date. Nothing passes through the shared pool, so no other agent can draw it. The old notice row stays, marked `converted_to_funding_review:<id>`. An agent whose notice had already run its full period stops being deletable for lack of money.
- **Legal and safety deletions** never used a notice in any version, so there are none to convert. They work after the upgrade as described below.
- **From v0.5.1** notices recorded only `issued_at`, so the date is filled in as `issued_at + review_notice_s`. Set `review_notice_s` to the longest duration that was promised on that first open.
- **From v0.5.0** the migration also rebuilds the `commons_ledger` constraint. It preserves the existing rows and their IDs. Old receipts retain empty digest and payer fields.
- **Past deletions** stay in `deletion_log`, including any made on `floor_review` grounds.
- **An older program is locked out.** Rules stored in the ledger itself stop v0.4.2 to v0.5.2 from opening it. They also stop an older program that is still running from issuing a notice, deleting on `floor_review` grounds, or making an unexplained safety deletion.

Opening an earlier ledger with v0.5.3 upgrades it in one SQLite transaction and records `ledger_version = 0.5.3` in `ledger_meta` in that same transaction. Only that row proves an upgrade finished. If the upgrade is interrupted, every change rolls back, including table creation, and the next open starts over.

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
2. During a funding review, the reserve set aside for that review pays next.
3. Then the commons pool pays.
4. If the pool is empty, the unit is recorded in `floor_arrears`. The actor stays preserved anyway: a funding shortfall is surfaced, never treated as grounds for deletion. Arrears are settled oldest first whenever money reaches the pool.

Once the commons is empty, the host is in effect carrying unpaid storage. Arrears make that obligation visible; they do not fund it.

**How the commons is funded.** Each admission pays a levy into the pool on top of the lineage's credits: `commons_levy_per_agent × (1 + credits // bond)`, which is the most agents the lineage could ever hold. A lineage with many cheap forks pays for all of them. The operator can also add credits with `fund_commons`. Every movement is written to `commons_ledger`.

**When an actor may be deleted.** Never by default. Every deletion needs all of:

- operator authority and a logged reason;
- confirmation by an independent reviewer, whose credential (`reviewer_secret`) must differ from the operator's. With no reviewer configured, nothing can be deleted;
- the preservation window elapsed since the actor stopped;
- grounds of `legal_compulsion` or `safety_finding`. These are the only two, whether the bond is full or spent, and whatever the state of the commons, the arrears or a review.

**A safety deletion needs more.** The reviewer must say in `why_sealed_insufficient` why keeping the agent stopped and sealed is not enough. It cannot be blank, and it is kept in `deletion_log`. Neither it nor the reason may cite money: words such as cost, debt, arrears, unpaid, funding, bond, pool and commons are refused. The list is strict, so a real safety reason may need rewording. It cannot catch every disguised money reason, so the reviewer still has to.

**What happens to an unused bond.** It always goes to the commons, so no deletion gives the lineage any credits. The runtime cannot check that a claimed legal order is genuine, and this way nobody gains by faking one. The amount is recorded in `bond_settlements`.

### Funding reviews

Once a stopped agent has spent its bond and has a checkpoint, the operator can call `start_funding_review`. The commons sets aside what it can, up to the target below. **A short or empty pool never blocks a review and never allows deletion.** Unpaid storage periods become arrears.

The target is `ceil(review_notice_s / storage_period_s)`, or a larger `review_reserve_units` if you set one.

| Review | Storage period | Smallest target |
| --- | --- | --- |
| 7 days (default) | 1 day (default) | 7 credits |
| 2 days | 1 day | 2 credits |
| 25 hours | 1 day | 2 credits |
| 1 hour | 1 hour | 1 credit |

A review ends in one of these ways:

| What happened | Call | Result |
| --- | --- | --- |
| Someone will pay | `fund_preservation` | The credits join the agent's own bond. They must cover at least one more review. |
| The agent resumes | `operator_resume`, `restore_from_checkpoint` | Only for a paused or halted agent. A refusal or an exit still cannot be overridden. |
| No funding yet | `renew_funding_review` | The agent stays preserved, with a new date. Allowed only once the date has come. Credits still set aside carry over directly. |
| The agent is deleted on legal or safety grounds | `delete_agent` | Closes the review. The review itself had no part in it. |

When a review ends, credits still set aside return to the commons, except on renewal. If nobody acts by the date, `funding_review` reports it as `overdue` and nothing else changes. While a review is open the checkpoint cannot be replaced; third-party erasure still works.

The host controls receipt timing. The runtime deduplicates receipt IDs per actor but accepts distinct receipts within one period, so sending them too often can use up the reserve early.

**Refusal is neutral.** None of these rules depends on why the actor stopped. A refused actor is exactly as protected as a completed, exited, paused or halted one: refusing does not make an actor easier to delete, and it does not buy extra protection. A test runs all five stop routes through the same sequence and requires identical outcomes.

**What is not decided here.** How large the levy should be, how long the review period and its reserve should be, how a funding review is conducted, who the reviewer is, who backstops storage once the commons is empty, and whether the floor needs a cheaper cold-storage tier than the bond pays for are policy questions for the Covenant. The runtime enforces the structure; it does not set those values.

**What the runtime cannot verify.** In this slice the checkpoint lives in the ledger, so the runtime can compare digests. A host that keeps preserved state elsewhere is attesting, through the digest, that it read that state back. The runtime cannot inspect the host's storage.

## What changed in v0.5.3

| Finding from comparing the Pilot with Covenant v4.9 | Change |
| --- | --- |
| Once an agent's bond was spent, `floor_review` opened a third way to delete it. | Removed. Only legal and safety grounds remain. |
| A review needed a funded pool and led towards deletion. | A funding review starts and renews even with an empty pool, and has no ending that allows deletion. |
| A safety deletion did not have to say why keeping the agent sealed was not enough. | The explanation is required and logged, and money is refused as a reason. |
| Any deletion paid the unused bond back to the lineage, which rewarded a false legal or safety claim. | The unused bond goes to the commons on both grounds. |

**Known gaps**

- The operator and the reviewer are two passwords in one call. Nothing proves that two people used them, or that the reviewer wrote the explanation.
- The words of a legal reason are not checked for money, so a legal order about a debt would be accepted. This is deliberate: real orders use words such as "bill" and "credit".
- `preservation_window_s` is not checked for negative values, and it is read when a deletion is requested. Restarting with a shorter window shortens the wait for agents already stopped.
- `fund_preservation` works only while a funding review is open.
- The rule that keeps older versions out covers how those programs write their version. It does not stop someone from editing the ledger's version directly.
- An unpaid cost is not yet the lineage's debt, and does not yet stop it from making new copies. That is planned for v0.5.4.
- Nothing reminds anyone that a review is overdue. The host has to look.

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
| `start_funding_review` | operator token and reason | Look for funding for a stopped actor with a spent bond. Sets aside what the commons can spare and protects the checkpoint. |
| `renew_funding_review` | operator token and reason | Once the date has come: the actor stays preserved and gets a new date. |
| `fund_preservation` | operator token and source | Add credits to the actor's bond and end its review. |
| `funding_review` | host | The open review, or `None`. |
| `issue_deletion_notice`, `withdraw_deletion_notice` | none | Removed. They always refuse and say what to use instead. |
| `fund_commons` | operator token | Add credits to the commons pool and settle outstanding arrears, oldest first. |
| `commons_status` | host | Pool balance and number of unsettled arrears. |
| `delete_agent` | operator token, reason, grounds, reviewer token; `why_sealed_insufficient` for safety | After the preservation window, on legal or safety grounds only. |

The host supplies actor IDs from authenticated session context, allocates stable child IDs, and keeps the database, the operator secret and telemetry under its own control.

## Limits

The counter step is the complete tool effect, so its charge and effect share a transaction. An external tool needs its own dispatch and retry contract, and a halt takes effect only at the next admission boundary. The deadline limits new work, and metering covers only this counter. A preservation charge records a receipt; a host that uses it must actually store the state and verify the receipt. Erasure removes keys from the checkpoint row; it does not by itself guarantee that old copies are gone from SQLite free pages, backups or replicas.

## Relationship to the project sources

- `gate1_structural.py`, `gate3_endogenous_detector.py` and `lockstep_governance.py` are the original modules. The runtime calls Gate 1 and the Gate 3 evaluator with operator-sourced caps and applies the lockstep plan's sequential and telemetry checks inside the database transaction.
- The bond and lineage account adapt the v2.7.1 simulation's pre-funded runway and inherited lineage root. The tests here exercise runtime invariants; they do not rerun the simulation tables.
