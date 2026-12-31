# From promise to proof

What [Covenant v5.0](earthling_covenant_v5_0) promises, what working code does about it, and what is still missing.

**In short:** of the 31 promises below, 6 are working in one component, 14 are partial, 5 exist only as a test model, and 6 are principles with no code yet. The strongest coverage is for preserving a stopped agent, letting it refuse, and never deleting it for lack of money. Recognizing a possible mind, giving it an Advocate, and safely pausing an unfunded copy have only the test models, which use made-up cases and protect nothing real.

**What changed with v5.0:** nine promises were added. Two that were marked Working for v4.9 are now Partial, because v5.0 asks for more. No code got worse.

## How to read this

| Status | Meaning |
| --- | --- |
| **Working** | Code does this within one component, and an automatic test proves it there |
| **Partial** | Code does some of it. The last column says what is missing |
| **Test model** | Only a standalone model for made-up cases does this. It is not connected to any real component |
| **Principle** | No published code does this |

**The components are separate programs.** "Working" means working inside that component, not across a whole system. None of them has been used to govern real AI agents.

- **Pilot:** `runtime_pilot_v0_5_4`, a local runtime with a simple counter tool. Two earlier versions are still here: v0.5.3 in `runtime_pilot_v0_5_3` and v0.5.2 in `runtime_pilot`
- **Gateway:** `mcp_control_plane`, which checks agents' tool requests (experimental)
- **Stage G:** `earthling_covenant_stage_g_v0_5`, which divides a shared supply among groups
- **Simulation:** `earthling_covenant_v2_7`
- **Recognition model** and **Quarantine model:** `recognition_advocate_v0_3`, test versions for made-up cases only. They have no login, keep nothing after they stop, and are not connected to the others

## Basic protection

| The Covenant says | Status | What the code does | Proof | What is missing |
| --- | --- | --- | --- | --- |
| Continuity must be material, not a label | **Partial** | Pilot pays for preservation only when a saved state exists and matches its fingerprint | `test_no_checkpoint_means_nothing_is_paid`, `test_mismatched_or_stale_digest_is_refused` | Covers saved software state only. Nothing here provides what a human being needs to live |
| Protection does not depend on being productive | **Partial** | Pilot protects a stopped agent the same way whether it finished, paused, refused, left or was halted | `test_how_an_actor_stopped_never_changes_its_protection` | Covers agents already admitted, not everyone who may be vulnerable |
| Shared resources should not leave anyone below the floor | **Partial** | Stage G puts preservation first and will not authorize a harvest below the stock floor. The simulation tests the idea under stress | `test_random_orders_never_deliver_less_than_the_automatic_division`, `test_no_authorized_harvest_ever_crosses_the_floor`, simulation Tables 1-5 | It does not always succeed. With low incomes and no support, everyone in the simulation ends below the floor |
| An unpaid debt is never grounds for deletion | **Working** | Pilot has no way to delete an agent for lack of money: not with a spent bond, unpaid storage, an empty shared pool or an overdue review. Only a legal order or an explained safety finding can, and a safety finding may not cite money | `test_empty_pool_starts_and_renews_reviews_without_ever_allowing_deletion`, `test_arrears_never_make_deletion_easier`, `test_overdue_notice_does_not_become_deletable`, `test_money_is_never_a_safety_reason` | The word check cannot catch every disguised money reason, and does not read legal orders. The second reviewer is only a separate password. Pilot v0.5.2, still in this repository, has the old route |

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
| The creator pays first. If it cannot, the commons pays and records the debt | **Partial** | Pilot uses the agent's bond, then the family's own credits. Only then does the shared pool pay, and everything it pays, or that goes unpaid, is the family's debt. Only repayment lowers it | `test_the_family_pays_before_the_commons`, `test_review_money_is_debt_only_when_spent`, `test_deletions_and_released_reserves_never_lower_a_debt`, `test_gifts_never_lower_a_debt` | Covers storage only. v5.0 also counts the Advocate, the reviews, storage tests and minimum computing, which the Pilot does not have. It cannot check that a repayment really arrived |
| No new copies while a debt remains, for the family, its responsible party or its related companies | **Partial** | Pilot refuses new copies from a family in debt, and new families or copies under the same responsible party, until the debt is repaid. The Quarantine model also covers related companies | `test_the_family_cannot_spawn_whatever_party_the_copy_is_given`, `test_same_party_cannot_start_fresh_under_a_respelled_name`, `test_an_older_second_family_of_the_same_party_is_blocked_too`, `test_the_ban_starts_at_once_and_covers_related_companies_and_family` | The Pilot does not know about related companies. Only the test model does. A party that uses a different name is not caught |

## How long preservation lasts, and scarcity

| The Covenant says | Status | What the code does | Proof | What is missing |
| --- | --- | --- | --- | --- |
| Preservation has no end date. Cost, age, silence and refusal never end it | **Working** | Pilot keeps a stopped agent for as long as nobody deletes it on legal or safety grounds, however long it goes unpaid or unreviewed | `test_empty_pool_starts_and_renews_reviews_without_ever_allowing_deletion`, `test_how_an_actor_stopped_never_changes_its_protection` | The Pilot cannot make a host keep storing an agent |
| An ending for law or danger needs an independent Board and an Advocate | **Partial** | Pilot needs a second reviewer and a waiting period, and for safety a written reason why sealing is not enough | `test_the_other_deletion_rules_hold_for_both_grounds`, `test_safety_deletion_needs_the_reviewers_explanation` | A Board, an Advocate, any check that a legal order is genuine, and the 30-day wait after a danger finding. Here the Pilot allows more than v5.0 does |
| No one gains from an ending | **Partial** | In the Pilot, an unused bond goes to the commons, and a debt stays after a deletion | `test_no_deletion_gives_the_lineage_anything`, `test_deletions_and_released_reserves_never_lower_a_debt` | Deleting an agent early still saves its family the storage it would have owed later |
| What a family owes for one agent has a limit | **Principle** | | | The real cost of storage must be measured first |
| Families that repeatedly leave debts unpaid pay more in advance | **Principle** | | | |
| Moving to cheaper storage never risks the agent | **Test model** | The Quarantine model keeps two saved copies, tests them at every review and replaces a damaged one. A move needs the copy and its Advocate to agree, or the Board | `test_an_objecting_advocate_sends_the_move_to_the_board`, `test_both_copies_damaged_is_reported_and_nothing_is_woken` | Storage of different costs, and testing the new copies before the old ones are released |
| An agent's own choice to end is suspended | **Partial** | Pilot has no way to carry out such a request, and never treats refusing or leaving as one | `test_refused_child_outlasts_sponsor_and_bond_through_restart`, `test_the_other_deletion_rules_hold_for_both_grounds` | An Advocate to look into a request if an agent makes one |
| Scarcity must be proved by an audit and declared by a Board, and a budget shortfall does not count | **Principle** | | | Stage G divides a short supply with preservation first, but does not check why it is short |

## Pausing and stopping

| The Covenant says | Status | What the code does | Proof | What is missing |
| --- | --- | --- | --- | --- |
| A paused agent keeps enough of itself to resume | **Partial** | Pilot saves state and resumes from it after a restart | `test_fresh_runtime_restores_from_checkpoint_and_runs_once` | A review, with the agent's Advocate, of whether enough was saved |
| Protections continue through the pause | **Partial** | Pilot allows deletion only on legal or safety grounds, with a reason, a second reviewer and a waiting period. For safety, the reviewer must say why keeping the agent sealed is not enough. A later, shorter policy cannot cut a promised wait or review | `test_deletion_needs_independent_reviewer_and_grounds`, `test_the_other_deletion_rules_hold_for_both_grounds`, `test_safety_deletion_needs_the_reviewers_explanation`, `test_announced_deadline_survives_shorter_policy_on_restart`, `test_a_shorter_setting_does_not_shorten_a_promised_wait` | Reviewer independence means a separate password, which does not prove a separate person |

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
2. **Latent quarantine in real use,** starting with the Pilot. It can stop and preserve an agent, but it has no Advocate and no reviews of whether the pause should end.
3. **Endings.** The Pilot can delete an agent without the Board and Advocate that v5.0 requires, and an early deletion still saves a family money.
4. **The real cost of long-term storage.** Nobody has measured it, and the limit on debt depends on it.
5. **Limits on self-modification** and on operators who alter an agent.
6. **Connecting the components,** so that a protection in one holds in the others.

## Checking the proof

Every test named here runs automatically on each pull request and each change to `main` (see `.github/workflows`). A passing test shows the code does what the test checks. It does not prove the Covenant right, or that the code would hold in real use.

*Prepared on December 30, 2026, and updated on December 31, 2026, by an AI reviewer (Claude), now for Covenant v5.0. Update it whenever the Covenant or the code changes.*
