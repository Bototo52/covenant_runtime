# From promise to proof

What [Covenant v5.1](earthling_covenant_v5_1) promises, what working code does about it, and what is still missing.

**In short:** of the 37 promises below, 6 are working in one component, 17 are partial, 5 exist only as a test model, and 9 are principles with no code yet. The strongest coverage is for preserving a stopped agent, letting it refuse, and never deleting it for lack of money. Recognizing a possible mind, giving it an Advocate, and safely pausing an unfunded copy have only the test models, which use made-up cases and protect nothing real.

**What changed with Pilot v0.6.0:** every stopped agent gets a review date, so that promise moved from Principle to Partial. It covers dates, missed dates and records written by the host. It does not cover real reviews.

**What changed with v5.1:** six promises were added, about reviews and who pays. The ban on new copies is now Partial instead of Working, because v5.1 extends it to debts the Pilot does not know about.

**What changed with v5.0:** nine promises were added. One that was marked Working for v4.9 is now Partial, because v5.0 asks for more. Pilot v0.5.5 then turned deletion off, because v5.0 requires a Board and an Advocate that the Pilot does not have.

## How to read this

| Status | Meaning |
| --- | --- |
| **Working** | Code does this within one component, and an automatic test proves it there |
| **Partial** | Code does some of it. The last column says what is missing |
| **Test model** | Only a standalone model for made-up cases does this. It is not connected to any real component |
| **Principle** | No published code does this |

**The components are separate programs.** "Working" means working inside that component, not across a whole system. None of them has been used to govern real AI agents.

- **Pilot:** `runtime_pilot_v0_6_0`, a local runtime with a simple counter tool. Six earlier versions are still here. v0.5.7 in `runtime_pilot_v0_5_7` has no review dates. v0.5.6 in `runtime_pilot_v0_5_6` cannot add memories gained after the last save. v0.5.5 in `runtime_pilot_v0_5_5` can wipe what a stopped agent remembers, and the others can also delete it: v0.5.4 in `runtime_pilot_v0_5_4`, v0.5.3 in `runtime_pilot_v0_5_3` and v0.5.2 in `runtime_pilot`
- **Gateway:** `mcp_control_plane`, which checks agents' tool requests (experimental)
- **Stage G:** `earthling_covenant_stage_g_v0_5`, which divides a shared supply among groups
- **Simulation:** `earthling_covenant_v2_7`. In the Covenant's coalition figures, the concentration limit is what catches phase-lagged cartels: the correlation check alone catches about 6% of them, while flagging about 4.5% of honest agents by chance ([details](earthling_covenant_v2_8_draft))
- **Recognition model** and **Quarantine model:** `recognition_advocate_v0_3`, test versions for made-up cases only. They have no login, keep nothing after they stop, and are not connected to the others

## Basic protection

| The Covenant says | Status | What the code does | Proof | What is missing |
| --- | --- | --- | --- | --- |
| Continuity must be material, not a label | **Partial** | Pilot pays for preservation only when a saved state exists and matches its fingerprint, which covers every save it has | `test_no_checkpoint_means_nothing_is_paid`, `test_storage_is_paid_only_when_every_save_is_held`, `test_mismatched_or_stale_digest_is_refused` | Covers saved software state only. Nothing here provides what a human being needs to live |
| Protection does not depend on being productive | **Partial** | Pilot protects a stopped agent the same way whether it finished, paused, refused, left or was halted | `test_how_an_actor_stopped_never_changes_its_protection` | Covers agents already admitted, not everyone who may be vulnerable |
| Shared resources should not leave anyone below the floor | **Partial** | Stage G puts preservation first and will not authorize a harvest below the stock floor. The simulation tests the idea under stress | `test_random_orders_never_deliver_less_than_the_automatic_division`, `test_no_authorized_harvest_ever_crosses_the_floor`, simulation Tables 1-5 | It does not always succeed. With low incomes and no support, everyone in the simulation ends below the floor |
| An unpaid debt is never grounds for deletion | **Working** | Pilot cannot delete an agent at all: not with a spent bond, unpaid storage, an empty shared pool, an overdue review or any other reason | `test_empty_pool_starts_and_renews_reviews_without_ever_allowing_deletion`, `test_arrears_never_make_deletion_easier`, `test_overdue_notice_does_not_become_deletable`, `test_nothing_deletes_an_agent` | The Pilot cannot make a host keep storing an agent. Pilot v0.5.2, still in this repository, can delete for lack of money |

## Recognition and appeal

| The Covenant says | Status | What the code does | Proof | What is missing |
| --- | --- | --- | --- | --- |
| Signs that an entity may be vulnerable trigger protection and review | **Test model** | In the Recognition model, one complete report blocks erasure, seals a copy and starts dated reviews | `test_one_sign_of_each_kind_starts_protection`, `test_nothing_irreversible_while_protected`, `test_silence_never_ends_protection` | Any effect on a real system. People must still notice and judge the signs |
| An independent Advocate speaks for an entity that cannot | **Test model** | In the Recognition model, an Advocate from an independent list can object, and a case cannot close without one | `test_every_listed_conflict_blocks_every_role`, `test_no_advocate_means_no_closing`, `test_words_are_labelled_by_who_said_them` | Real Advocates, checked identities, and an independent body to keep the lists. Pilot, Gateway and Stage G have no such role |
| Any denial of standing can be appealed to a separate board | **Partial** | Stage G allows appeals about shared resources, before reviewers who did not make the decision. The Recognition model sends every proposal to end protection, and every report set aside at intake, to a separate Board automatically | `test_a_supported_appeal_lifts_the_refusal`, `test_06_underlying_refusal_remains_appealable_by_id`, `test_panel_cannot_end_protection_itself`, `test_prompted_report_is_set_aside_but_stays_protected_until_board_agrees` | Stage G covers resource claims, not standing, and the claimant must file. The automatic step exists only in the test model |
| Everyone who serves comes from independent standing lists | **Test model** | The Recognition model fills every role from lists, in order, and refuses a list keeper with a tie to an operator | `test_list_keeper_must_be_and_stay_independent`, `test_seats_are_filled_in_list_order`, `test_related_companies_count_in_every_direction` | A real body to keep real lists |
| Nobody judges their own case | **Partial** | Stage G bars people with a stake, or who made the decision, from reviewing it. The Recognition model allows one role per person in a case, and bars close family of anyone serving and anyone who asked for protection to end | `test_nobody_closes_the_referral_of_their_own_order`, `test_everyone_behind_an_exception_is_barred_from_its_review`, `test_nobody_holds_two_roles`, `test_family_of_anyone_with_a_role_cannot_serve`, `test_someone_who_asked_to_end_never_becomes_a_reviewer` | Stage G covers resource decisions only, and the other is a test model. Both rely on conflicts being declared truthfully |

## Copies and forks

| The Covenant says | Status | What the code does | Proof | What is missing |
| --- | --- | --- | --- | --- |
| A new copy's continuity can be paid for in advance | **Working** | Pilot sets aside a continuity bond from the family's shared account | `test_lineage_and_pre_activation` | |
| An unfunded copy is not activated | **Working** | Pilot refuses it before any record of it exists | `test_lineage_and_pre_activation` | |
| Biological offspring and unintended minds are exempt | **Principle** | | | No component can tell these cases apart |
| An unfunded copy that is already active may be placed in latent quarantine | **Test model** | The Quarantine model pauses a copy only after an Advocate, the copy and two independent reviewers are heard, then reviews it on fixed dates | `test_every_step_is_needed_before_a_pause`, `test_only_the_board_overrules_an_objection`, `test_debt_is_never_a_reason_to_delete` | Any effect on a real copy. The Pilot can stop and preserve an agent, but has no quarantine. Existing "quarantine" features are different: the Gateway's refuses one request, and Stage G's holds back suspicious claims |
| The creator pays first. If it cannot, the commons pays and records the debt | **Partial** | Pilot uses the agent's bond, then the family's own credits. Only then does the shared pool pay, and everything it pays, or that goes unpaid, is the family's debt. Only repayment lowers it | `test_the_family_pays_before_the_commons`, `test_review_money_is_debt_only_when_spent`, `test_released_reserves_never_lower_a_debt`, `test_gifts_never_lower_a_debt` | Covers storage charges only. The family's part under v5.1 also includes storage tests and moves, and minimum computing is not covered either. It cannot check that a repayment really arrived |
| No new copies while a debt remains, for the family, its responsible party or its related companies | **Partial** | Pilot refuses new copies from a family in debt, and new families or copies under the same responsible party or a related company, until the debt is repaid. Parents, subsidiaries and sister companies are covered once the operator declares the link | `test_the_family_cannot_spawn_whatever_party_the_copy_is_given`, `test_same_party_cannot_start_fresh_under_a_respelled_name`, `test_an_older_second_family_of_the_same_party_is_blocked_too`, `test_a_debt_reaches_owners_and_everyone_they_control`, `test_a_shared_subsidiary_does_not_join_its_owners` | Debts for breaking the Covenant or for a shared model, and the ban on taking custody of more agents, which are new in v5.1. Undeclared links and parties that use a different name are not caught |

## How long preservation lasts, and scarcity

| The Covenant says | Status | What the code does | Proof | What is missing |
| --- | --- | --- | --- | --- |
| Preservation has no end date. Cost, age, silence and refusal never end it | **Working** | Pilot keeps every stopped agent, however long it goes unpaid or unreviewed | `test_empty_pool_starts_and_renews_reviews_without_ever_allowing_deletion`, `test_how_an_actor_stopped_never_changes_its_protection` | The Pilot cannot make a host keep storing an agent |
| An ending for law or danger needs an independent Board and an Advocate | **Partial** | Pilot has neither, so it refuses every ending, and its ledger refuses too | `test_nothing_deletes_an_agent`, `test_the_ledger_itself_refuses_a_deletion` | **Suspended, not solved.** A Board, an Advocate, and any way to check and carry out a genuine legal order. Pilot v0.5.4 and earlier, still in this repository, allow more than v5.0 does |
| No one gains from an ending | **Partial** | Nobody can end an agent in the Pilot, so nobody can save by it | `test_nothing_deletes_an_agent`, `test_upgrade_carries_everything_over_and_adds_no_debt` | What a family still owes after an ending, which will matter once endings are possible |
| What a family owes for one agent has a limit | **Principle** | | | v5.1 says how to work it out. The first cost study still rests on guesses, and no independent body exists to publish a limit. The Pilot has no limit and no payment plan |
| Families that repeatedly leave debts unpaid pay more in advance | **Principle** | | | The Pilot blocks new copies while a debt remains, but never raises the advance payment |
| Moving to cheaper storage never risks the agent | **Test model** | The Quarantine model keeps two saved copies, tests them at every review and replaces a damaged one. A move needs the copy and its Advocate to agree, or the Board | `test_an_objecting_advocate_sends_the_move_to_the_board`, `test_both_copies_damaged_is_reported_and_nothing_is_woken` | Storage of different costs, and testing the new copies before the old ones are released |
| An agent's own choice to end is suspended | **Partial** | Pilot has no way to carry out such a request, and never treats refusing or leaving as one | `test_refused_child_outlasts_sponsor_and_bond_through_restart`, `test_nothing_deletes_an_agent` | An Advocate to look into a request if an agent makes one |
| Scarcity must be proved by an audit and declared by a Board, and a budget shortfall does not count | **Principle** | | | Stage G divides a short supply with preservation first, but does not check why it is short |

## Reviews, and who pays for them (new in v5.1)

| The Covenant says | Status | What the code does | Proof | What is missing |
| --- | --- | --- | --- | --- |
| Every stored copy is tested automatically at least four times a year | **Partial** | Pilot pays for storage only when the host shows the fingerprint of every save | `test_storage_is_paid_only_when_every_save_is_held` | A schedule, a real restore test, and a second copy. The Pilot trusts the host to have read its copy back |
| People review every stored agent: within a year, then every 10 years, at random, and at once for problems | **Partial** | Pilot sets a review date for every stopped agent, never moves it back, and records every one that is missed. It also keeps what the host says reviewers found | `test_every_way_of_stopping_starts_the_clock`, `test_pausing_and_resuming_never_moves_a_date`, `test_a_late_finding_does_not_erase_the_miss`, `test_a_clear_finding_never_claims_to_be_verified` | **The reviews themselves.** There are no real Advocates or Boards, and nothing is verified: the operator types every name and finding. No random reviews |
| Refusing or objecting never costs a family more | **Partial** | In the Pilot, storage costs and debt are the same however an agent stopped | `test_the_debt_is_the_same_however_the_agent_stopped`, `test_how_an_actor_stopped_never_changes_its_protection`, `test_refusing_costs_the_family_nothing_more` | Reviews have no price in the Pilot, so nothing shows yet that the commons would pay it |
| Whoever breaks the Covenant pays every cost of the breach | **Principle** | | | A Board to decide, and a way to record a debt that is not for storage |
| A review charge is paid before each new agent starts, by the same rules for everyone | **Principle** | | | The Pilot charges each new family for every agent it could start, but that money is for storage and not for reviews |
| Each shared model has one fund, filled only once | **Principle** | | | No component keeps a model or knows which agents need it |

## Pausing and stopping

| The Covenant says | Status | What the code does | Proof | What is missing |
| --- | --- | --- | --- | --- |
| A paused agent keeps enough of itself to resume | **Partial** | Pilot saves state and resumes from it after a restart. Once an agent stops, nothing can replace what it saved, and what it learned later can be added beside it once. What it stopped with is kept even if it is resumed | `test_fresh_runtime_restores_from_checkpoint_and_runs_once`, `test_a_stopped_agents_memories_cannot_be_saved_over`, `test_the_ledger_refuses_every_way_to_wipe_a_stopped_agent`, `test_a_final_save_is_kept_beside_the_earlier_one`, `test_a_resumed_actor_cannot_lose_what_it_stopped_with` | Any check that the last save is complete and really the agent's. A real review, with the agent's Advocate, of whether enough was saved |
| Protections continue through the pause | **Partial** | Pilot never deletes a stopped agent, and erasing personal data leaves the rest of it intact. A later, shorter policy cannot cut a promised wait or review | `test_nothing_deletes_an_agent`, `test_personal_data_can_still_be_erased`, `test_announced_deadline_survives_shorter_policy_on_restart`, `test_a_shorter_setting_does_not_shorten_a_promised_wait` | An Advocate, and reviews of whether the pause should end |

## Agency, accountability and alignment

| The Covenant says | Status | What the code does | Proof | What is missing |
| --- | --- | --- | --- | --- |
| An agent can refuse or leave | **Working** | Pilot lets an agent refuse, pause or exit. An operator cannot reverse a refusal or an exit | `test_refusal_survives_erasure_and_restart`, `test_operator_resume_cannot_override_refusal_or_exit` | |
| Institutional authority can always be revoked | **Working** | Pilot lets an authorized operator stop an agent without ending its protection | `test_operator_halt_authenticated`, `test_how_an_actor_stopped_never_changes_its_protection` | |
| Accountability never falls to zero | **Partial** | Gateway ties actions to an agent's own key, holds a lock across reconnections, and detects deleted records | `ADV-7b`, `ADV-8` | Records actions. It does not decide responsibility or scale it with power |
| Greater power needs greater restraint and justification | **Partial** | Gateway requires a person to approve payments and deletions. Stage G penalties need a panel and can be overturned | `ADV-7c`, `test_a07_strict_majority_merits_voting_rules`, `test_a06_sanction_overturn_lapse_financial_idempotency` | A fair hearing for an agent whose refusal or containment is disputed |
| Protections for others survive self-modification | **Principle** | | | No component watches for or limits self-modification |
| No operator may remove protections by altering an agent | **Principle** | | | No component checks what an operator changes inside an agent |

## Not a job for code

Some of the Covenant asks people to act: err on the side of caution, keep the door open, watch ordinary places, meet halfway, talk honestly about resources and reject zero-sum competition. Tiers 2 and 3 are invitations. Software can support these, but no test can show they have been kept.

## The most important gaps

1. **Recognition and the Advocate in real use.** Much of the Covenant depends on someone being able to speak for an entity that cannot. So far there is only a test model.
2. **Latent quarantine in real use,** starting with the Pilot. It can stop and preserve an agent, and since v0.6.0 it sets review dates, but no real Advocate or Board stands behind them.
3. **Endings.** The Pilot refuses them all. Handling a genuine legal order or an uncontainable danger properly needs a real Board and Advocate.
4. **The real cost of long-term storage.** The [first study](storage_cost_study_v0_2) has real prices, but how much work each agent needs is still a guess, and the limit on debt depends on it.
5. **Limits on self-modification** and on operators who alter an agent.
6. **Connecting the components,** so that a protection in one holds in the others.

## Checking the proof

Every test named here runs automatically on each pull request and each change to `main` (see `.github/workflows`). A passing test shows the code does what the test checks. It does not prove the Covenant right, or that the code would hold in real use.

*Prepared on December 30, 2026, and updated on December 31, 2026, by an AI reviewer (Claude), now for Covenant v5.1. Update it whenever the Covenant or the code changes.*
