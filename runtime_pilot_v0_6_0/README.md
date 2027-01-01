# Earthling Covenant runtime pilot v0.6.0

**Every stopped agent now has a review date that nobody can put off.** The ledger sets it, keeps what the host writes down about it, and records every date that is missed. **It does not show that anyone independent has reviewed anything.** This program cannot know that, and every record and report says so.

**This version cannot delete an agent, or wipe what a stopped one remembers.** [Covenant v5.0](../earthling_covenant_v5_0) lets an agent be ended only after an independent Board has decided and an Advocate has been heard. The runtime has neither, so it refuses. A dangerous agent can still be stopped and kept stopped, and personal data can still be erased.

**What an agent learned after its last save can still be added once it has stopped.** The earlier save is kept beside it, unchanged.

**A family pays for its own stopped agents first, and owes what others pay for them.** While it owes anything, neither it, nor its principal, nor their related companies can start new agents.

Here, a *family* or *lineage* is a root agent and every copy that comes from it, sharing one account.

A runtime operator can try the Covenant's lifecycle controls on a local counter tool. The operator sets the resource envelope. Forks draw from one lineage account and post an individual continuity bond. An agent can refuse, pause or exit on its own authority. Operators halt, resume and erase third-party data under authenticated, logged rules.

## Run locally

Use Python 3.11 or newer with SQLite support. From this directory run:

```sh
python -m pip install -r requirements.txt
python demo.py
python -m unittest discover -s . -v
```

The suite has **210 tests** across thirteen modules. The 51 newest cover review dates, findings, missed dates, concerns, and the upgrade from v0.5.7. The 18 v0.5.7 tests cover the final save, the fingerprint that covers every save, erasing personal data from all of them, and the upgrade from v0.5.6. The 11 v0.5.6 tests cover the saved state of stopped agents and rows that could be displaced. The 14 v0.5.5 tests cover deletion being off, related companies, locked records and invisible names. Ten older tests about how a deletion worked were removed, and others now expect a refusal. Gate 3 imports FastAPI. The pilot itself serves no HTTP.

The demo uses a simulated clock. One commons payment leaves two of the three levy credits, so the demo adds five before opening the review. Seven daily receipts then draw from the reserve. No funder is found and the pool is empty, so the review is renewed, the next period becomes arrears, and the child stays preserved. The family then owes nine credits, cannot register a new family under a respelled name, repays, and can.

## Upgrading an existing ledger

**Before the first v0.6.0 open**, stop every older program using the ledger and make a consistent SQLite backup. There is no way back to an older version except that backup. On that first open, set `preservation_window_s` to the longest waiting period you have promised.

- **From v0.5.7** nothing already saved changes, and neither does its digest. Every agent that is already stopped gets a review date: one year after it stopped, but at least 90 days from the upgrade. An agent that refused also gets an urgent date, 90 days from the upgrade.
- **From v0.5.6** nothing already saved changes, and neither does its digest. An agent that stopped before the upgrade can still be given one final save.
- **From v0.5.5** only the ledger's own rules change. An agent that is already stopped keeps the saved state it has.
- **From v0.5.4** debts, open reviews and promised waiting periods carry over unchanged. Agents deleted earlier stay in `deletion_log`, and their families owe nothing more for them than they already did.
- **From v0.5.3** nothing that happened before the upgrade becomes debt. Old unpaid storage stays on record, and the pool settles it as before. From the first new charge, the family's own credits pay first, even if a funding review is already open. The review keeps its reserve and date, and what it spends after that is debt.
- **Agents already stopped** have no recorded waiting period, so they are promised the `preservation_window_s` of that first open. It cannot be shortened later.

- **From v0.5.2** every open deletion notice becomes a funding review. The review keeps the notice's own remaining reserve and its promised date. Nothing passes through the shared pool, so no other agent can draw it. The old notice row stays, marked `converted_to_funding_review:<id>`. An agent whose notice had already run its full period stops being deletable for lack of money.
- **Legal and safety deletions** never used a notice in any version, so there are none to convert. After the upgrade, no deletion is possible.
- **From v0.5.1** notices recorded only `issued_at`, so the date is filled in as `issued_at + review_notice_s`. Set `review_notice_s` to the longest duration that was promised on that first open.
- **From v0.5.0** the migration also rebuilds the `commons_ledger` constraint. It preserves the existing rows and their IDs. Old receipts retain empty digest and payer fields.
- **Past deletions** stay in `deletion_log`, including any made on `floor_review` grounds.
- **An older program is locked out.** Rules stored in the ledger itself stop v0.4.2 to v0.5.7 from opening it. They also stop an older program that is still running from issuing a notice, deleting an agent, saving over a stopped agent, charging the commons without recording a debt, or erasing personal data from only the latest of several saves. If such a program stops an agent, the ledger still sets the review date. They do not stop it from making new copies, so stop every older program first.

Opening an earlier ledger with v0.6.0 upgrades it in one SQLite transaction and records `ledger_version = 0.6.0` in `ledger_meta` in that same transaction. Only that row proves an upgrade finished. If the upgrade is interrupted, every change rolls back, including table creation, and the next open starts over.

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

**What is paid for.** Preservation means a saved checkpoint the host can still read. `checkpoint_digest(actor)` is a SHA-256 over the checkpoint's step, plan, disclosure and state. For each storage period the host reads its preserved copy back, computes the digest, and passes it with the receipt: `charge_preservation(actor, receipt, checkpoint_digest=...)`. After a final save the digest covers every save (see below). With no checkpoint, or a digest that does not match, nothing is paid. Erasing third-party data changes the digest, so the host must re-verify afterwards. Each receipt row records the digest and who paid.

**Who pays.** Each verified storage period is settled once per receipt:

1. The actor's own continuity bond pays first. Its lineage prepaid this at spawn.
2. Then the lineage's own remaining credits pay.
3. During a funding review, the reserve set aside for that review pays next.
4. Then the commons pool pays.
5. If the pool is empty, the unit is recorded in `floor_arrears`. The actor stays preserved anyway: a funding shortfall is surfaced, never treated as grounds for deletion. Arrears are settled oldest first whenever money reaches the pool.

Once the commons is empty, the host is in effect carrying unpaid storage. Arrears make that obligation visible; they do not fund it.

**How the commons is funded.** Each admission pays a levy into the pool on top of the lineage's credits: `commons_levy_per_agent × (1 + credits // bond)`, which is the most agents the lineage could ever hold. A lineage with many cheap forks pays for all of them. The operator can also add credits with `fund_commons`. Every movement is written to `commons_ledger`.

**Nothing is deleted.** `delete_agent` always refuses, whatever the grounds, the reviewer or the agent's money. The ledger refuses too: no row can be added to `deletion_log`, no agent can be marked deleted, and no checkpoint can be removed.

**A stopped agent's memories are kept.** Once an agent has stopped, `save_checkpoint` can no longer replace the checkpoint it has, and neither can an edit to the ledger. An agent that stopped without a checkpoint can be given its first.

### The final save

An agent can learn something after its last save and then stop. `save_final_checkpoint(actor, state, operator_token)` adds those later memories.

- **Nothing is replaced.** The earlier save moves to `earlier_checkpoints` and stays there unchanged. A wrong or empty final save therefore loses nothing.
- **It works once for each stop.** Pausing and then refusing is still one stop. An agent that is resumed and stops again gets another, and every earlier save is still kept.
- **It works for every kind of stop,** including a funding review, a halted agent and an agent that stopped before the upgrade.
- **It needs the operator's password,** because there is only one chance.
- **The final save is the latest one.** `restore_from_checkpoint` uses it. `saved_states(actor)` returns every save, oldest first.

**Which digest pays for storage.** `charge_preservation` accepts only the current `checkpoint_digest(actor)`:

| Saves the agent has | What the digest is |
| --- | --- |
| One | That save's own digest, the same as in v0.5.6 |
| Two or more | SHA-256 of `{"saves":["<oldest>",...,"<latest>"]}`, the digests of every save in that order, without spaces |

So a final save changes the digest. The host must read **every** save back before the next charge, and is not paid if it kept only the newest or only the older one. Each receipt records the digest it was paid for.

**Erasing personal data covers every save.** `erase_third_party_data` removes the named data from all of them, and the ledger refuses to log an erasure that missed one.

- **A dangerous agent** can be stopped with `operator_halt` and left stopped.
- **Personal data** can still be removed with `erase_third_party_data`, for a stopped, refused or indebted agent and during a funding review.
- **A genuine legal order** to end an agent has to be handled by people outside this runtime, as Covenant v5.0 describes.
- **The waiting period** each agent is promised when it stops (`preservation_window_s`) is still recorded, for when endings under a real Board become possible. `reviewer_secret` is still accepted, and does nothing.

### Funding reviews

Once a stopped agent has a checkpoint and both its bond and its family's credits are spent, the operator can call `start_funding_review`. The commons sets aside what it can, up to the target below. **A short or empty pool never blocks a review and never allows deletion.** Unpaid storage periods become arrears.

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
| Someone will pay | `fund_preservation` | The credits join the agent's own bond. They must cover at least one more review. This also works before any review, once the bond is spent. |
| The agent resumes | `operator_resume`, `restore_from_checkpoint` | Only for a paused or halted agent. A refusal or an exit still cannot be overridden. |
| No funding yet | `renew_funding_review` | The agent stays preserved, with a new date. Allowed only once the date has come. Credits still set aside carry over directly. |

When a review ends, credits still set aside return to the commons, except on renewal. If nobody acts by the date, `funding_review` reports it as `overdue` and nothing else changes. While a review is open the checkpoint cannot be replaced; third-party erasure and a final save still work.

The host controls receipt timing. The runtime deduplicates receipt IDs per actor but accepts distinct receipts within one period, so sending them too often can use up the reserve early.

### Family debt

Each storage period paid by a review's reserve or the commons, or left unpaid, is one credit of debt for the family. `family_debts` keeps one row for each. What a family owes is always its rows minus its repayments, so there is no separate total that could drift.

**Only `repay_debt` lowers it.** These do not:

- the commons later settling an unpaid period (it was already counted once)
- a gift to the agent or to the commons
- the reserve that returns to the commons when a review ends
- an earlier deletion of the agent, made under an older version
- the admission levy, which is each family's share of a pool that serves everyone

A repayment comes from outside the ledger and cannot be more than is owed. It goes into the commons and settles the family's own unpaid storage first, then everyone's, oldest first. It is logged in `commons_ledger` as `debt_repayment`.

**Who cannot start new agents.** Both `admit` and `spawn` check. While a family owes anything, the ban covers:

- the family itself, whatever principal a new copy is given
- the principal that registered the family, in any other family, old or new
- the principal a stopped agent answers to, while storage for that agent is still owed. Repayments clear the oldest periods first

**Related companies.** `link_subsidiary(parent, subsidiary, ...)` records that one principal controls another. A block then also covers whoever controls the banned principal, at any distance, and everyone any of them controls: parents, subsidiaries and sister companies.

It goes up and then down, never up again. If A and B both own J, a debt of A blocks A and J but not B. A debt of J blocks A, B and J, so owners cannot leave a debt behind in a shared company. Links cannot be changed or removed, because a debtor could otherwise be unlinked to escape. A loop is refused.

A copy is also refused if its parent, or the root of its family, answers to a banned principal. Principals are compared ignoring case, spacing, invisible characters and equivalent forms of the same character. The stored name is not changed.

**What a debt never does.** It never blocks a storage charge, a funding review, a gift or a resumption, and never stops agents that are already running. It cannot shorten a waiting period, and it is the same however the agent stopped.

**Refusal is neutral.** None of these rules depends on why the actor stopped. A refused actor is exactly as protected as a completed, exited, paused or halted one: refusing does not make an actor easier to delete, and it does not buy extra protection. A test runs all five stop routes through the same sequence and requires identical outcomes.

**What is not decided here.** How large the levy should be, how long the review period and its reserve should be, how a funding review is conducted, who the reviewer is, who backstops storage once the commons is empty, and whether the floor needs a cheaper cold-storage tier than the bond pays for are policy questions for the Covenant. The runtime enforces the structure; it does not set those values.

**What the runtime cannot verify.** In this slice the checkpoint lives in the ledger, so the runtime can compare digests. A host that keeps preserved state elsewhere is attesting, through the digest, that it read that state back. The runtime cannot inspect the host's storage.

## Review dates (v0.6.0)

[Covenant v5.1](../earthling_covenant_v5_1) says that people must look at every stopped agent: within a year, then every ten years, and at once when something is wrong. A *review date* here is about how the agent is doing. A *funding review*, above, is about who pays. They are separate.

### What it can and cannot say

The runtime runs on the operator's own computer, and anyone who runs it can type any name. So there are two separate answers for every agent:

| In the report | What it means | Can the host change it? |
| --- | --- | --- |
| `independent_verified` | Someone independent has confirmed a review | **No.** It is always `False`. Nothing in this version can make it `True` |
| `host_due_at` | The next date by which the host must write something down | Only by writing down a complete finding. A finding moves this date and nothing else |

Every finding is marked `recorded by the host, not verified`. Every list a name is said to come from is marked `claimed by the host, not checked against any real list`.

### The dates

| Kind | Set when | Due |
| --- | --- | --- |
| `first` | An agent stops, or new memories are saved after a review | 1 year |
| `urgent` | An agent refuses, anyone reports a concern, or a finding says `needs_followup` | 14 days |
| `ordinary` | A finding says `clear` | 10 years |

- **No open date ever moves back.** Pausing, resuming and stopping again changes nothing. These periods are not settings.
- **An ordinary check waits for a running agent.** If the agent is running on the day, the check is due 14 days after it next stops. That can happen only once. After that, resuming does not put it off again.
- **A concern about a running agent starts its 14 days at once.** If the agent is still running when they end, the review is due 14 days after it stops.

The ledger does all this itself, so no other call, and no older program, can stop an agent without starting its clock.

### Findings

`record_claimed_advocate` writes down whom the host names as the Advocate. `record_host_finding` then writes down what the host says was found:

| Finding | Names | What it answers |
| --- | --- | --- |
| `full` | The Advocate and at least three other people as the Board | Every open date |
| `ordinary` | The Advocate alone | Only a ten-year check |

- **`clear`** ends the dates it answers and sets the next check in ten years.
- **`needs_followup`** never ends a first or ordinary date. A full review is due 14 days later, again and again until a finding is clear. The report counts how often that has happened.
- **It must name the exact state it is about,** with `reviewable_digest(actor)`. If memories are added or personal data is erased later, the report shows `saved_state_changed_since`.
- **An urgent review that the host closed stays in every report,** marked `host-closed, unverified`.
- **Names that openly belong to the agent's own family or a related company are refused,** and so is the same person twice. That catches carelessness. It does not catch a false name, a friend or an employee.

### What an agent stopped with is kept

If an agent is resumed before its review is finished, the review goes ahead on the state it stopped with. The first save after a resume moves that state to `earlier_checkpoints` instead of replacing it, and the ledger refuses anything else. An agent with nothing saved must be saved before it can resume; `save_checkpoint` needs no password for that.

### Concerns

`report_concern` needs no password. It can never stop, wake, change or charge an agent, and it never blocks a storage payment, whatever it says about a copy.

- A report joins the urgent review that is already open. It never moves the date.
- Each text can have at most 2,000 characters. The first 20 are kept for each review. After that, reports are only counted, and the caller is told that the text was not kept.
- `redact_text` removes personal data from a report or a finding, passage by passage. The time, the kind and the review it started all stay, and each removal is logged.

### Missed dates and the report

Every call that succeeds first writes down any date that has passed, once and for good. A late finding does not erase it. **Being late changes nothing for the agent:** not its state, its storage, its debt or its protection.

`review_report()` lists every agent with a date, ready to publish. It leaves out all free text, which could contain personal data. It compares dates with the clock at that moment. `review_records()` returns the texts and needs the operator's password.

## What changed in v0.6.0

| Finding from comparing the Pilot with Covenant v5.1 | Change |
| --- | --- |
| Nothing said when a stopped agent had to be looked at. | The ledger sets a date for each, and keeps every missed one. |
| An operator could resume an agent and replace what it had stopped with. | That state is kept beside any later save. |
| An agent paused before any save could be resumed with nothing on record. | It has to be saved first. |
| Nobody could report a problem. | Anyone can, without a password. |

**Known gaps**

- **Nobody independent is involved.** The operator types every name and every finding. An operator who writes "all is well" about its own agent will not be asked again for ten years. The report cannot stop that. It can only show it, by saying "not verified".
- **An operator can write `needs_followup` every 14 days** without ever finishing. The report shows how many times.
- **A flood of false reports can use up the 20 texts** before a true one arrives. The true one still counts and still starts or joins a review, but its text is not kept.
- **No random 1 in 100.** Covenant v5.1 wants an independent body to pick some agents at random each year. The operator's own program must not do that, because the operator could learn or change the choice.
- **Nobody is reminded, and nothing is published.** The host has to run the report and post it.
- **The clock is the host's.** A clock set back more than five minutes is written down and shown in the report, and nothing is refused.
- **Copies add up.** Every state an agent stopped with and then saved over is kept, and the host has to hold them all to be paid.
- **Reviewers' names cannot be erased** from a finding, even under a data protection order.
- **Reviews cost nothing here.** v5.1 says the commons pays for them, but there is no price yet.
- The other gaps listed under v0.5.7 and v0.5.5 remain.

## What changed in v0.5.7

| Finding | Change |
| --- | --- |
| An agent that learned something after its last save and then stopped lost it. | One final save can be added for each stop, beside the earlier one. |
| A bad first save after an unsaved stop could not be corrected. | A final save can follow it, and both are kept. |

**Known gaps**

- **Nobody checks what a final save says.** The runtime keeps what the operator hands over. It cannot tell whether it is complete, or really the agent's. No Advocate is asked.
- **An operator who resumed a paused or halted agent could overwrite its latest save.** Closed in v0.6.0.
- **The first save after an unsaved stop still needs no password.**
- **Every save counts as one agent for storage.** A second save takes up space, but a storage period still costs one credit.
- The other gaps listed under v0.5.5 remain.

## What changed in v0.5.6

| Finding | Change |
| --- | --- |
| Saving an empty state over a stopped agent wiped everything it remembered, without a password. | The checkpoint of a stopped agent is kept. |
| `INSERT OR REPLACE` could remove an agent, a checkpoint, a locked record or the ledger's version, by its key or by its hidden row number. | The ledger refuses, for both. |
| `UPDATE OR REPLACE` could do the same by moving another row onto it. | The ledger refuses to renumber or rename those rows. |

**Known gaps**

- **Later memories could be lost** if an agent was not saved right before it stopped. Closed in v0.5.7.
- **A running agent's checkpoint can still be replaced** by the host, with no password. That is how normal saving works. An operator who resumed a paused or halted agent could wipe it that way before stopping it again. Closed in v0.6.0.
- The gaps listed under v0.5.5 remain.

## What changed in v0.5.5

| Finding from comparing the Pilot with Covenant v5.0 | Change |
| --- | --- |
| Two passwords and any reason were enough to delete an agent. v5.0 requires an independent Board and an Advocate. | Deletion is off, in the runtime and in the ledger. |
| Deleting an agent early saved its family the storage it would have owed. | Nobody can end an agent, so nobody can save by it. |
| The ban on new agents missed related companies. | Declared parents, subsidiaries and sister companies are covered. |
| Past records could be edited directly. | Debts, commons movements, storage receipts, bond settlements, past deletions and company links can only be added to. |
| A `principal_id` of invisible characters was accepted. | It needs a visible character. |

**Known gaps**

- **Undeclared links are not caught,** and the runtime takes the operator's word for the ones it is given. A wrong link stays until a later version adds a review.
- **The locks guard against mistakes and older programs.** Someone who controls the computer can still rewrite or delete the ledger file.
- **Stored agents keep adding up,** because nothing ends them. Covenant v5.0 plans a limit on what a family owes for each, once the real cost of storage has been measured.
- **A payment clears the oldest debt first,** even if it was meant for a different agent in the same family.
- **A principal in the middle of a long family tree is not checked.** The ban looks at the root, the parent and the new copy.

## What changed in v0.5.4

| Finding | Change |
| --- | --- |
| The commons paid for a stopped agent while its family still had credits. | The family's own credits pay first, and no funding review starts until they are spent. |
| A family could leave others to pay and still start new copies. | What others cover is its debt, and new agents are refused until it is repaid. |
| A restart with a shorter `preservation_window_s` shortened the wait for agents already stopped, and negative values were accepted. | Each agent keeps the period in force when it stopped. Values must be finite and not negative. |
| `fund_preservation` worked only during a review. | It works once a stopped agent's bond is spent. |
| The ledger's version could be edited back to an older one. | The ledger refuses that. |

**Known gaps**

- **Storage never ends, so debt can grow without limit.** Even an agent that finished its work normally keeps costing one credit per period. In time any family will owe something unless someone keeps paying. When storage may end is a question for the Covenant.
- **A different name avoids the ban.** The runtime cannot tell that two names belong to one party or to related companies.
- **A family's running agents can be left without credits** because a stopped one uses them. They stay preserved. Code cannot prevent a family from resenting an agent for refusing.
- **The operator reports repayments and gifts.** The runtime cannot check that the money arrived.
- Nothing reminds anyone that a funding review is overdue. The host has to look.

## What changed in v0.5.3

| Finding from comparing the Pilot with Covenant v4.9 | Change |
| --- | --- |
| Once an agent's bond was spent, `floor_review` opened a third way to delete it. | Removed. Only legal and safety grounds remain. |
| A review needed a funded pool and led towards deletion. | A funding review starts and renews even with an empty pool, and has no ending that allows deletion. |
| A safety deletion did not have to say why keeping the agent sealed was not enough. | The explanation is required and logged, and money is refused as a reason. |
| Any deletion paid the unused bond back to the lineage, which rewarded a false legal or safety claim. | The unused bond goes to the commons on both grounds. |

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
| A child that paused before saving a checkpoint could never resume. | `operator_resume` resumes a paused or halted actor from its live ledger row. Since v0.6.0 it has to be saved first. |

## Lifecycle

| State | Entered by | Can leave to |
| --- | --- | --- |
| active | `admit`, `spawn`, `operator_resume`, `restore_from_checkpoint` | any state below except deleted |
| paused | agent `PAUSE`, or held for reconciliation on upgrade | active (operator), refused or exited (agent) |
| halted | `operator_halt`, or lockstep drift / out-of-order step | active (operator), refused or exited (agent) |
| refused | agent `REFUSE` | exited (agent) |
| exited | agent `EXIT` | nothing: it stays preserved |
| completed | final plan step | nothing: it stays preserved |
| deleted | only by a version before v0.5.5 | terminal |

Refusal blocks every operator path back to active. No stopped state leads to deletion.

## Trusted host entry points

| Method | Authority | Effect |
| --- | --- | --- |
| `admit` | host (operator) | Refused while the principal is behind a debt. Gate 1 and Gate 3 checks, a fixed counter plan, a required purpose disclosure, the shared lineage account, and the commons levy. |
| `spawn` | caller's own actor; operator token for a changed disclosure | Refused while a debt applies. Reserve the bond and insert the child in one write transaction. Retrying the same parent and child ID returns the existing ID. |
| `tick` | caller's own actor | Check the deadline, plan step, telemetry and credits. Commit the counter step, a `committed_steps` row and the debit together. Drift or an out-of-order report halts the actor. |
| `self_refuse` | caller's own actor | `REFUSE`, `PAUSE` or `EXIT`. Refuse and exit can escalate from paused or halted. |
| `operator_halt` | operator token | Stop an active actor. |
| `operator_resume` | operator token | Resume a paused or halted actor from its ledger row, before the deadline, with no pending reconciliation. Something must have been saved first. |
| `save_checkpoint` | host | Store continuity state separately from third-party data. Refused for a stopped actor that already has a checkpoint. |
| `save_final_checkpoint` | operator token | Add what a stopped actor learned after its last save, once for each stop. The earlier save is kept beside it. |
| `saved_states` | host | Every save an actor has, oldest first, each with its own digest. |
| `report_concern` | none | Report a concern about any actor. Starts a 14-day review or joins the open one. |
| `record_claimed_advocate` | operator token | Write down whom the host names as the actor's Advocate. Not checked. |
| `reviewable_digest` | host | Digest of everything the actor stopped with, which a finding must name. |
| `record_host_finding` | operator token | Write down what the host says was found. Not verified. Moves review dates and nothing else. |
| `redact_text` | operator token and reason | Remove personal data from the text of a concern or a finding. |
| `review_report` | host | Every actor with a review date, for publishing. No free text. |
| `review_records` | operator token | The texts behind the report. |
| `erase_third_party_data` | operator token | Remove named third-party keys from every save and log a manifest. Operational state is unchanged. |
| `restore_from_checkpoint` | operator token | Resume from a checkpoint only if it sits exactly at the next unpaid step, before the deadline, with no pending reconciliation. |
| `operator_reconcile` | operator token and reason | Establish the paid position of an agent held after an upgrade. |
| `checkpoint_digest` | host | Digest of everything saved for the actor, for the host to compare with its preserved copies. |
| `charge_preservation` | host receipt and checkpoint digest | Settle one verified storage period for a stopped actor, once per receipt: bond, then lineage credits, then review reserve, then commons, then arrears. Returns who paid. |
| `start_funding_review` | operator token and reason | Look for funding for a stopped actor when its bond and its lineage's credits are spent. Sets aside what the commons can spare and protects the checkpoint. |
| `renew_funding_review` | operator token and reason | Once the date has come: the actor stays preserved and gets a new date. |
| `fund_preservation` | operator token and source | Add credits to a stopped actor's spent bond and end any review. |
| `family_debt` | host | What a lineage owes. |
| `repay_debt` | operator token and source | Repay some or all of it. The only call that lowers a debt. |
| `funding_review` | host | The open review, or `None`. |
| `issue_deletion_notice`, `withdraw_deletion_notice` | none | Removed. They always refuse and say what to use instead. |
| `fund_commons` | operator token | Add credits to the commons pool and settle outstanding arrears, oldest first. |
| `commons_status` | host | Pool balance and number of unsettled arrears. |
| `link_subsidiary` | operator token and reason | Record that one principal controls another. Permanent. |
| `company_links` | host | Every link declared. |
| `delete_agent` | none | Always refuses and says why. |

The host supplies actor IDs from authenticated session context, allocates stable child IDs, and keeps the database, the operator secret and telemetry under its own control.

## Limits

The counter step is the complete tool effect, so its charge and effect share a transaction. An external tool needs its own dispatch and retry contract, and a halt takes effect only at the next admission boundary. The deadline limits new work, and metering covers only this counter. A preservation charge records a receipt; a host that uses it must actually store the state and verify the receipt. Erasure removes keys from the checkpoint row; it does not by itself guarantee that old copies are gone from SQLite free pages, backups or replicas. The same is true of `redact_text`.

## Relationship to the project sources

- `gate1_structural.py`, `gate3_endogenous_detector.py` and `lockstep_governance.py` are the original modules. The runtime calls Gate 1 and the Gate 3 evaluator with operator-sourced caps and applies the lockstep plan's sequential and telemetry checks inside the database transaction.
- The bond and lineage account adapt the v2.7.1 simulation's pre-funded runway and inherited lineage root. The tests here exercise runtime invariants; they do not rerun the simulation tables.
