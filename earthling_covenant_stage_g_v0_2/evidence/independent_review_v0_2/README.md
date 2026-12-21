# Earthling Covenant | Independent review of Stage F v0.2

**Disposition — return the implementation for correction before sign-off.** Retain frozen gate v1.1 and the current pilot parameters. The published parent-stock arithmetic reproduces. The full tree admits conflicting decisions that cancel all feasible preservation, among other issues. The review leaves the supplied archive unchanged.

## What reproduced

The reviewed ZIP has SHA-256 `d6f521cc769504955fd4db281a0535be7f504177c3ff81ea0dea44b95b72c843`. All 61 manifest entries match. The 36 inherited files match the independent Stage E v0.3 archive, accounting for its renamed README.

| Check | Observed |
|---|---|
| Shipped blocking suite | 17/17 clean cases and 26/26 intended fault catches |
| Shipped adversarial tests | 27 passed |
| Switch audit | 26 caught, 26 passed when neutralized |
| Shipped source mutations | 20/20 noticed. The script counts any nonzero test exit. |
| Shipped counterfactual table | Regenerated CSV matched the shipped digest |
| Independent arithmetic | 186 schedules × 8 arms × 14 numeric or event fields matched at published precision |
| Additional mutations | Both escaped the shipped acceptance, adversarial and switch checks. Both failed their new focused checks. |

The model in oracle.py imports no Stage code. It constructs the schedules independently and solves each linear growth inequality directly. It compares fractions after formatting numeric fields to the published nine decimal places. For the time back to target it follows the archive convention of starting one round after the final loss. The script does not independently validate the shock digest. All runs use the same parent opening stock of 100, initial reserve of 16, and aggregate P, operating and discretionary needs of 4 each. The 186 schedules are deterministic examples. They provide no estimate of real-world failure probabilities. No v0.1 archive was available for a byte comparison.

Across all 186, Stage F had less unmet preservation than Stage E in 164 and tied in 22. A gap occurred in 20 versus 165 schedules. Both reached zero in one. A below-floor observation occurred in 48 versus 47. An external loss can take stock below the floor even with compliant harvest. Mean operating plus surplus service was 2,015.83 versus 2,059.14. The parent-only experiment does not exercise competing orders, contested recognition or ledger publication.

## First changes to require

These checks run against unmodified v0.2 with all fault switches off. review.py uses the shipped fixture builders for valid trees and review inputs. Their expected outcomes are independently specified. Locations below refer to the extracted v0.2 package.

### 1. Settle panel orders together before committing

**nested_orders** — In a root → middle → two-leaf tree, each leaf needs 2. The root starts at 21, the middle at 25, both with zero reserve. Without orders, the root supplies 1 and each leaf receives 1/2. The round-one losses 11/4 and 7/2 restore those same opening stocks. For round two the middle panel assigns 1 to A and 0 to B. The root does the opposite. Both orders pass individually. The tree reports both applied and pays (0, 0), despite one usable unit. The fault occurs in stage_f/coupling.py lines 409–423. Componentwise minima of valid orders need not form a valid joint allocation.

**Proposed default for this conflict.** Validate the combined allocation across all binding stocks and all indivisibility constraints before settlement. If the intersection strands all feasible preservation, record the conflict, refer it for independent review and use that round's preauthorized proportional or indivisible fallback. Require (1/2, 1/2) in this divisible fixture, a single debit and the same result on retry. Keep decisions and objections visible. This fallback is a policy recommendation for conflicting orders.

**old_order** — The round-one temporary shortage closes in round two. A new shortage opens in round three. An order covering rounds 2–4 for the first case is applied to the new case. A gets 2 and B gets 0. Without the old order, each would get 59/38. The date window is still open, but the authorizing case has closed. Match the active case ID as well as the node and dates in _active_order. Permanently retire closed-case orders.

**alternate_conflict** — A claimant excluded as a direct voter counts as an alternate alongside one independent voter. The order passes. In issue_panel_order, filter actual voters after substitution and exclude all affected participants, even if their allocation is omitted. Reject the example for lack of a second eligible reviewer.

### 2. Preserve the scope of shared recognition

**assignment_binding** — A has a recognized archive assignment with verified need 4 and no floor, plus an unrecognized translation assignment with floor 4. B has a recognized operating floor of 4. At capacity 4 the baseline is (0, 4). Reusing A's archive obligation with a changed assignment field pays (2, 2) without further review. In stage_f/recognition.py the authority stores the claimant, class and obligation, then obtains the assignment from the later document. Bind recognition to the approved assignment and commitment, and require prospective review to change that binding. Retain a positive control for a genuinely approved transfer.

**rejected_first** — An unsupported filing by A leaves the duty occupied in _effective. B then submits independently supported evidence for the same duty. The authority refuses B because it considers A the recorded owner. The refusal states that B may appeal, but appeal() raises “nothing to appeal for this claimant and obligation”. Separate refused decisions from recognized ownership. Allow appeal by refusal ID, and arbitrate genuinely disputed ownership without double payment.

**future_appeal** — After approval of 2 in round 1 and an increase to 3 effective in round 5, querying round 2 yields 0. Store effective history or disallow future-dated decisions before publication. This matters for advance scheduling and reconstruction. The example is not a claim that an already committed round was rewritten.

### 3. Make each decision auditable

**decision_binding** and **recognition_binding** — Different panel reasons under the same order ID produce identical external checkpoints in two separate runs. So do different evidence digests under the same recognition ID and amount. The hashed payload in stage_f/coupling.py lines 612–643 omits this information. Bind a versioned digest of the full effective decision, scope, eligibility, votes, reasons reference and evidence commitment. Retain sensitive source material separately. Reject edits to any bound field. Stored ledger tampering and omitted decision inputs are distinct checks.

### 4. Resolve two interpretation questions explicitly

**indivisible_partial_recognition** — A service now declared indivisible at 4 with an older recognition of 2 receives 2, reports 2 unrecognized and zero recognized gap. If 4 is the physical minimum, crediting 2 as service is unsafe. Require a newly verified viable minimum or an explicit record of complementary supply covering the balance before authorizing delivery. The gate needs to define what the indivisibility flag covers when the shared amount is reduced.

**partial_flag** — With stock 25, no reserve and P = 4, a temporary case opens with gap 17/19. Every node reports needs_retrospective_review false. A case exists, so an external consumer scanning open cases can still find it. Define one authoritative review queue, a responsible panel, deadline and completion record. A flag-only consumer currently misses the case. These last two findings are proposed acceptance criteria and should be distinguished from the observed zero-delivery conflict.

## Rule A and the incentive to refuse need

At S = 25 and B = 0 the largest self-replacing harvest is 75/19. For every feasible harvest on this low branch, growth is 3(25 − h)/16. Solving G(25 − h) = h gives this exact threshold. The full exception serves that amount in full and leaves opening stock unchanged.

Suppose total supply may never decrease as recognized need increases, with the same opening state. At every larger need it must then deliver at least 75/19. Requiring no stock decline also limits it to at most 75/19. The only possible delivery is exactly 75/19, indefinitely under constant demand, no reserve and no further shocks. **A guarantee of positive recovery in shortage, full service whenever self-replacing, and monotone supply cannot all hold here.** Smoothing the partial formula alone cannot solve the problem.

I tested one alternative that changes the full exception too. Keep ordinary supply and reserves first. Define an exceptional live ceiling independently of demand as the largest floor-safe harvest h within maximum flow with G(S − h) − h ≥ 1. Use zero exceptional capacity if infeasible. Total P service is min(P, B + max(H, ceiling)). This is monotone for fixed S and B. One pilot unit equals K/120 and should scale with the resource. This comparison assumes divisible claims and no other binding inputs.

| Pilot metric | v1.1 | Fixed rise of 1 |
|---|---:|---:|
| S = 25, B = 0, P = 4, first paid | 59/19 | 59/19 |
| Same case, rounds to 60 | 28 | 20 |
| Same case, 60-round cumulative gap | 0.895 | 3.000 |
| S = 25, B = 0, P = 20, rounds to 60 | 19 | 35 |
| 186 schedules with any gap | 20 | 29 |
| 186 schedules reaching zero | 1 | 1 |

The alternative sacrifices some fully sustainable deliveries. Across the schedules v1.1 had lower cumulative unmet need in 28 cases and tied in 158. Retain v1.1 for the pilot, publish approved and denied quantities, and independently review refusals. The alternative is a research comparator. At S = 25 and need 20 the amended pilot gives 45/19. This is available supply. It cannot guarantee a viable payment to an indivisible claimant whose minimum exceeds that supply.

## Discretionary claims

With capacity 6 and two P2 claims, no operating claims and equal discretionary requests of 2, each gets one surplus unit. If A requests 200, A takes 200/101 and B takes 2/101. Preservation is unchanged. This reproduces the documented limitation.

Require a verified upper bound for each shared discretionary request wherever surplus is scarce. Accept reusable, independent attestations of amount and duty, deduplicate across paths and use min(request, supported amount) as the weight. Keep verified above-floor operating demand distinct. Provide reasons, prospective appeals and random reassessment. No shared authority should evaluate a claimant's purpose or beliefs. Test 2 versus 200 against the same attested limit of 2, a genuine increase, aliases and a revoked attestation. Legitimate high demand may still win a larger share. If fairness requires equal opportunity independent of demand, a separate entitlement policy is needed.

## What the existing suites missed

Each isolated source mutation passed all 17 cases, the 26 fault checks, 27 adversarial tests and the switch audit. The new focused checks pass the original and fail their corresponding changed copies.

- **gross_need** changes the Rule A basis from residual to gross demand. With S = 25, reserve 1 and P = 5, live extraction falls from 59/19 to 55/19. Require a reserve debit of 1 and a closing stock of 26.
- **claim_retry** drops the amount of an explicit claim from the input digest. Retrying a committed round with only the document amount changed returns the old result. Reject that retry and preserve the checkpoint.

## Reproduce

Use Python 3.12 with assertions enabled. Extract the supplied Stage F ZIP separately. Run from this review folder with paths adjusted for the original files. The original source is never modified by the following commands.

    python3 -B verify_archive.py /path/to/earthling_covenant_stage_f_v0_2.zip
    python3 -B oracle.py /path/to/earthling_covenant_stage_f_v0_2
    python3 -B review.py /path/to/earthling_covenant_stage_f_v0_2
    python3 -B mutations.py /path/to/earthling_covenant_stage_f_v0_2

The first command accepts the original Stage E v0.3 ZIP as an optional second path. review.py deliberately exits 1 on the released code. The ten FAIL lines are eight regression candidates and two interpretation questions. PASS discretionary confirms the known incentive. Run one check by appending its name. mutations.py writes new logs in this review folder and runs the two isolated changes in temporary directories. Use a working copy if preserving the original review file hashes. Logs of the separate shipped checks are included. For the original six reproduction commands use the Stage F archive's README on a fresh extraction.
