# From promise to proof

What Covenant v4.9 promises, what working code does about it, and what is still missing.

**In short:** of the 22 promises below, 4 are working in one component, 11 are partial, and 7 are principles with no code yet. The strongest coverage is for preserving a stopped agent, letting it refuse, and blocking copies that nobody has paid for. Recognizing a possible mind, giving it an Advocate, and limiting self-modification are still principles only.

## How to read this

| Status | Meaning |
| --- | --- |
| **Working** | Code does this within one component, and an automatic test proves it there |
| **Partial** | Code does some of it. The last column says what is missing |
| **Principle** | No published code does this |

**The components are separate programs.** "Working" means working inside that component, not across a whole system. None of them has been used to govern real AI agents.

- **Pilot:** `runtime_pilot`, a local runtime with a simple counter tool
- **Gateway:** `mcp_control_plane`, which checks agents' tool requests (experimental)
- **Stage G:** `earthling_covenant_stage_g_v0_5`, which divides a shared supply among groups
- **Simulation:** `earthling_covenant_v2_7`

## Basic protection

| The Covenant says | Status | What the code does | Proof | What is missing |
| --- | --- | --- | --- | --- |
| Continuity must be material, not a label | **Partial** | Pilot pays for preservation only when a saved state exists and matches its fingerprint | `test_no_checkpoint_means_nothing_is_paid`, `test_mismatched_or_stale_digest_is_refused` | Covers saved software state only. Nothing here provides what a human being needs to live |
| Protection does not depend on being productive | **Partial** | Pilot protects a stopped agent the same way whether it finished, paused, refused, left or was halted | `test_how_an_actor_stopped_never_changes_its_protection` | Covers agents already admitted, not everyone who may be vulnerable |
| Shared resources should not leave anyone below the floor | **Partial** | Stage G puts preservation first and will not authorize a harvest below the stock floor. The simulation tests the idea under stress | `test_random_orders_never_deliver_less_than_the_automatic_division`, `test_no_authorized_harvest_ever_crosses_the_floor`, simulation Tables 1-5 | It does not always succeed. With low incomes and no support, everyone in the simulation ends below the floor |
| An unpaid debt is never grounds for deletion | **Partial** | Pilot records a shortfall and keeps the agent. The debt itself never allows deletion | `test_arrears_never_make_deletion_easier` | Once the prepaid bond runs out, deletion after a funded notice and review becomes possible. It was not before |

## Recognition and appeal

| The Covenant says | Status | What the code does | Proof | What is missing |
| --- | --- | --- | --- | --- |
| Signs that an entity may be vulnerable trigger protection and review | **Principle** | | | Any way to raise, record or review such signs |
| An independent Advocate speaks for an entity that cannot | **Principle** | | | The role does not exist in any component |
| Any denial of standing can be appealed to a separate board | **Partial** | Stage G allows appeals about shared resources, before reviewers who did not make the decision | `test_a_supported_appeal_lifts_the_refusal`, `test_06_underlying_refusal_remains_appealable_by_id` | Covers resource claims, not standing. The claimant must file, so nothing is automatic |
| Nobody judges their own case | **Partial** | Stage G bars people with a stake, or who made the decision, from reviewing it | `test_nobody_closes_the_referral_of_their_own_order`, `test_everyone_behind_an_exception_is_barred_from_its_review` | Covers resource decisions. Relies on conflicts being declared truthfully |

## Copies and forks

| The Covenant says | Status | What the code does | Proof | What is missing |
| --- | --- | --- | --- | --- |
| A new copy's continuity can be paid for in advance | **Working** | Pilot sets aside a continuity bond from the family's shared account | `test_lineage_and_pre_activation` | |
| An unfunded copy is not activated | **Working** | Pilot refuses it before any record of it exists | `test_lineage_and_pre_activation` | |
| Biological offspring and unintended minds are exempt | **Principle** | | | No component can tell these cases apart |
| An unfunded copy that is already active may be placed in latent quarantine | **Principle** | | | The paused state, the appointed Advocate and the dated reviews. Existing "quarantine" features are different: the Gateway's refuses one request, and Stage G's holds back suspicious claims |
| If the creator cannot pay, the commons pays and records the debt | **Partial** | Pilot pays from a shared pool once the bond runs out, and records any shortfall | `test_bond_then_commons_then_arrears` | The creator does not owe the cost as a debt |
| A family in debt may not activate more copies | **Principle** | | | The Pilot checks only whether the next bond can be paid |

## Pausing and stopping

| The Covenant says | Status | What the code does | Proof | What is missing |
| --- | --- | --- | --- | --- |
| A paused agent keeps enough of itself to resume | **Partial** | Pilot saves state and resumes from it after a restart | `test_fresh_runtime_restores_from_checkpoint_and_runs_once` | A review, with the agent's Advocate, of whether enough was saved |
| Protections continue through the pause | **Partial** | Pilot allows deletion only with a reason, a second reviewer and a waiting period. A later, shorter policy cannot cut a promised notice | `test_deletion_needs_independent_reviewer_and_grounds`, `test_announced_deadline_survives_shorter_policy_on_restart` | Reviewer independence means a separate password, which does not prove a separate person |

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

1. **Recognition and the Advocate.** Much of the Covenant depends on someone being able to speak for an entity that cannot.
2. **Latent quarantine,** including who owes the cost.
3. **Limits on self-modification** and on operators who alter an agent.
4. **Connecting the components,** so that a protection in one holds in the others.

## Checking the proof

Every test named here runs automatically on each pull request and each change to `main` (see `.github/workflows`). A passing test shows the code does what the test checks. It does not prove the Covenant right, or that the code would hold in real use.

*Prepared on December 30, 2026 by an AI reviewer (Claude) for Covenant v4.9. Update it whenever the Covenant or the code changes.*
