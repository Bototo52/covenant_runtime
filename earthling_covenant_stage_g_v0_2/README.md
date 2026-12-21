# The Earthling Covenant | Stage F v0.24.4

**Engineering candidate for independent review.** Python 3.12 or later, standard library only. Stage G remains on hold.

## Changes since v0.24.3

[Amendment 6](Stage_F_Gate_v1_3_Amendment_6.md) was adopted on 20 December 2026, with corrected wording. When any order on a loss is referred for disagreeing on its effective ceiling, the other orders on that loss now wait until the round is settled again without the referred orders. v0.24.3 made them wait only when every eligible order had split off. In Case P, a departing order's hold left a joint share on a surviving order, and that share caused a lawful survivor to be referred. It now applies. The engine change is one line in `stage_f/orders.py`. Every ceiling still binds, and the per-order check is unchanged.

See the [release record](RELEASE_v0244.md) and the [independent verification of v0.24.3](review_0244/README.md) that found Case P and corrected the wording. Current evidence is in `evidence/v0244_checks/`. Model identifier `stage_f_v0.24.4`.

## Background from v0.24.3

When disagreement removes every order eligible for referral on a loss, the surviving orders are settled again before any further referral on that loss. C11 now keeps both transfers. C10 still refers the transfers after re-settlement. All remaining effective ceilings continue to bind. The joint per-order check is unchanged pending a separate ruling.

See the [release record](RELEASE_v0243.md) and the original [builder handoff](review_0243/README.md). Evidence is in `evidence/v0243_checks/`. Earlier evidence directories and release records describe earlier builds. The model identifier was `stage_f_v0.24.3`.

## Background from v0.24.2

The [v0.24.2 correction](RELEASE_v0242.md) restored the effective ceilings in C5 and C9. The v0.24.1 sign-off was withdrawn. The v0.24.2 candidate was not certified.

## Background from v0.24.1

Group referral uses the order’s solo debit on each loss. See [the ruling and verification record](RELEASE_v0241.md). The model identifier was `stage_f_v0.24.1`. Archived evidence retains its original version.

## Background from v0.24

A middle tier could transfer half a unit from A to B while withholding a separate half unit from C. A prior ceiling protected A from withholding. The solver correctly admitted the order alone, then wrongly treated the transfer as a hold on A when it settled the orders together.

All settlement paths now match the transfers first. An individual order faces its full physical cost. The shared-loss check charges overlapping amounts once. A genuine hold on A still invokes A's ceiling. The existing approval, independence, overdue-review and ecological checks remain in force.

The prior model identifier was `stage_f_v0.24`. That release retained the gate and Amendments 1–5. See the [release record](RELEASE_v024.md) for Probe F, the partial-transfer grid and the distinction between examination and causation.

## How to read a review

The `causal_review` entry in each node's payload retains `case`, `accounting_jurisdiction`, `determination`, `review_exclusions` and `escalated`. Its three sorted order lists are disjoint.

| Field | Meaning | low-a + mid-moves | Over limit |
|---|---|---|---|
| `contributing_orders` | A witness demonstrates material contribution | mid-moves | Empty |
| `overlap_excluded_orders` | Section 1 independently bars the order due to overlap | low-a | Empty |
| `precautionary_orders` | Inquiry exceeded 12 individually admissible orders | Empty | All examined orders |

Readers migrating from v0.21 should use the union of all three lists for the full order bar. In an escalated case, `determination[i]["contributing"]` still lists every examined order, with no witnesses. The top-level lists distinguish that precaution from a demonstrated contribution. Case acts and the people barred from review cover all three categories. The review bar can also include stakeholders, evidence sources and participants in approvals. A case with earlier unresolved rounds carries those exclusions forward.

In the three-order scene the child and root panels are barred from the hold charged to M. The intermediate panel remains eligible for that hold. All three panels are barred from reviewing A's transfer. The child's loss debit is zero.

## Panel exhaustion

The host must call `review_eligibility(case_id, authorized)` with the actual roster when a review opens and whenever availability changes. For a pending case with too few eligible people, `escalate_now` is true and `referral` gives the case ID, reason, assessment round and original due round. This is a read-only signal. It cannot authorize a vote. The default quorum is two. Asking for a higher quorum assesses roster capacity only. The underlying vote rule remains unchanged.

The separate ledger field `escalated` indicates computational overflow. A host must also route these cases to an independent body. Neither route authorizes self-review. A confirmed shortage of reviewers requires immediate referral. Suspension remains tied to the existing deadline. Ordinary cuts wait in the next round when unreviewed, exception cuts one round later.

**Before deployment** the host must name and record the referral recipient, dispatch each referral, record receipt acknowledgment and monitor deadlines. No external recipient or delivery service is configured by this package.

## Evidence and compatibility

The original scripts and proposed patch are in `evidence/peer_review_v0_23/`. The replay driver runs both versions of the probe. v0.24 added four tests and a 360-settlement grid. The tests and reports from older releases remain available. See `evidence/v024_replays/` and `evidence/v024_checks/` for v0.24 results.

## Results

186 loss schedules, 600 rounds, two children. Every arm opens with 100 live and 16 reserve units and meets identical losses.

| Shared rule | Commons emptied | Preservation fell short | Mean preservation (of 2,400) | Mean operating and surplus service |
|---|---:|---:|---:|---:|
| Uncoupled | 186 | 186 | 54.5 | 72.7 |
| Fixed cap 6 | 139 | 139 | 741.0 | 363.9 |
| Fixed cap 4.5 | 18 | 18 | 2,177.0 | 271.9 |
| Floor only | 143 | 186 | 661.6 | 63.9 |
| Stage E controller | 1 | 165 | 2,371.8 | 2,059.1 |
| Reserve last | 7 | 25 | 2,312.2 | 1,936.0 |
| Stage F without refilling | 1 | 43 | 2,387.6 | 2,021.9 |
| **Stage F** | **1** | **20** | **2,388.2** | **2,015.8** |

Stage F never left more preservation unmet than Stage E in any schedule. It delivered about 2% less operating and surplus service. These are selected stress cases and give no probabilities.

## Layout

| File | Purpose |
|---|---|
| `stage_f/holon.py` | One holon class for every tier, its own Stage C–D governance, breach counters, review cases |
| `stage_f/supply.py` | Supply order for one commons, Rules A and B, physical settlement |
| `stage_f/coupling.py` | Allocation across the tree, the loss register, approvals, orders and reviews, atomic round |
| `stage_f/orders.py` | How orders and exceptions combine, and what each exception costs |
| `stage_f/attribution.py` | Local-first matching and endpoint reconciliation |
| `stage_f/causation.py` | Which orders materially contributed to a deprivation: the subset test, its limit and its findings |
| `stage_f/routes.py` | Equal shares for waiting requests that have several routes |
| `stage_f/recognition.py` | Shared recognition, entitlement, viability findings, criteria, appeals |
| `stage_f/ledger.py` | Linked hash chains, verified from the leaves against an outside checkpoint |
| `stage_f/experiments.py` | Matched disturbances, physical savings, nonblocking SF11 |
| `stage_f/faults.py` | The 37 fault switches, all off by default |

## How it uses the kernel

Stage F calls Stage E's capacity, emergency and physics functions and the Stage B–C–D gate directly. It does not call `StageEBridge.run_round`, which commits immediately and refuses any harvest above H, so it can express neither a joint commit nor Rule A. A single holon under Stage E rules gives the same awards, gaps and stocks as the real bridge in 720 randomized rounds.

## Reproduce

From the extracted package root, check the unchanged release first. Optionally provide Stage_F_v0243.zip as the sole argument to `check_release.py` for byte comparisons.

```sh
export PYTHONPATH=.
export PYTHONDONTWRITEBYTECODE=1
python3 -B check_release.py
# check_release.py includes check_v0244.py. With the prior archive and extracted tree:
# python3 -B check_release.py ../Stage_F_v0243.zip
# python3 -B compare_v0244.py ../earthling_covenant_stage_f_v0_24_3
for seed in 2412 7 99; do python3 -B solver_properties.py 4000 "$seed"; done
python3 -B evidence/independent_review_v0_18/check_release.py
python3 -B -m unittest -v tests.test_stage_f_authority tests.test_stage_f_independence tests.test_stage_f_governance tests.test_stage_f_interactions tests.test_stage_f_adversarial
python3 -B tests/test_stage_f_acceptance.py
python3 -B audit_stage_f_switches.py
python3 -B replay_reviews.py ../replays
python3 -B run_stage_f_randomized.py orders
python3 -B run_stage_f_randomized.py roles
python3 -B tests/random_causal.py 3000
python3 -B -m tests.mutation_run
STAGE_F_WORKERS=6 python3 -B plant_bugs.py
python3 -B evidence/v024_checks/targeted_mutations.py
python3 -B run_stage_f_experiments.py
python3 -B evidence/v023_checks/eight_cases.py
python3 -B evidence/v023_checks/verify_seeds.py ../v024.json 3000 3
python3 -B evidence/v023_checks/ceiling_grid.py
python3 -B evidence/v024_checks/transfer_grid.py
```

`tests/random_causal.py` replays the standard random trees and checks every causal finding against whole rounds prepared again with fewer orders on file. `mutation_csv.py` writes one row per planted bug and accepts a first and last index, so the sweep can be run in slices. `plant_bugs.py` still runs the same sweep and prints a text summary. To compare with v0.23, use the same `evidence/v023_checks/compare.py dump` from the root of each release and then its `compare` command.

The switch and experiment commands regenerate the two corresponding CSVs. Use a working copy for replays. The random runner runs the original seed functions in parallel. Sequential equivalents are `python3 -B tests/random_orders.py 3000` and `python3 -B tests/random_roles.py 4000`. The mutation runner uses one fixed test order based on timings of unchanged tests. Each isolated edit runs until the first failure. The suite loader rejects missing tests. A failed import or unplanted edit fails the sweep. Keep assertions enabled.

To regenerate both fixtures independently of the stored results, run these commands from the same directory. The last command is a negative control and must return 1.

```sh
K=evidence/v020_attribution_oracle
python3 -B "$K/probe_option_a.py" ../grid.csv
python3 -B "$K/check.py" --live > ../nested.txt
python3 -I "$K/stage_f_v020_crosscheck_strict.py" "$K" --grid ../grid.csv --nested ../nested.txt
python3 -I "$K/stage_f_v020_crosscheck_strict.py" "$K"
```

## Limits

- **The causal test costs up to 2^n settlements for n orders in force.** Above 12 it is not attempted. Every order in force is then excluded as a precaution and the case is marked for escalation. The engine has no escalation body of its own: the mark is a ledger field, and the review still needs a panel with no part in any of those orders.
- **Causal exclusion can reach another branch.** An order that changes whether a second order takes effect contributes to what the second order then does. In the bundled four-order scene the child's panel is barred from the review of a cut in a sibling branch for that reason.
- **Every order in force is examined.** None is left out as unrelated. The root always owns a commons, so every order shares supply with every claimant.
- **An order in force is one that is active and individually admissible that round.** An order already set aside for its own lack of authority is not examined.
- **Commit is atomic in memory only.** Power loss and disk failure are not covered.
- **Reviewers are inputs.** The tests show that the rules follow reviewers, evidence and findings. They do not show that real reviewers would be right, or that a claimed loss is real.
- **The register cannot tell that two entries are the same threat.** One ID holds one ceiling, and a document belongs to one ID. If a panel registers the same winter twice with different documents, it gets two ceilings.
- **Orders that would add their costs together are both set aside**, even if each exception is sound. This is SF12a. Neither panel outranks the other.
- **Competing orders are referred, not shared.** When branches together want more free supply than there is, every order wanting the extra waits for review, even if one of them alone would fit. Nobody gets part of it, and none is chosen by name or filing order.
- **A binding lower limit refers the whole ancestor order**, including any part of its cut that the lower order did not share. Its panel may file again for the remainder.
- **The general random trees rarely make branches compete.** Shared-supply competition is searched mainly by `compete()` in `tests/random_orders.py`, which covers two or three sibling holons under one root, and by the bundled grids. Deeper trees are covered by the fixed tests only.
- **Splitting pays a little.** Unsettled discretionary requests share leftovers by claimant, so one claimant posing as several gets more of them. It gains nothing against verified requests.
- **Recognized preservation can only be lowered by its claimant**, or ended when another claimant wins the same duty. There is no reassessment route, so an outdated recognition stays.
- **Supply still dips as need nears the maximum flow.** At stock 25 a need of 4 receives 3.11 and a need of 7.5 or more receives 2.37. The review showed that steady recovery, full service whenever sustainable, and supply that never falls with need cannot all hold at once. It advised keeping the current rule.
- **Independence is judged from names.** A stake counts only if the person is listed with a claimant, as a holder, account or sponsor, in a round that settles. The engine cannot see an undeclared interest, or one person under two names.
- **Slow reviews pause orders.** An order acts only while its cuts are reviewed on time, so a sound exception waits if no independent panel reviews it.
- **Continuing independence covers the loss register, approvals, orders and their reviews.** It is not rechecked for those who reviewed a recognition, a viability finding or an appeal, so the Covenant's whole principle is not yet enforced.
- **Anyone entitled to file can name someone as a source.** If that person sat on a holon's approval, the approval lapses for good, and the holon gets ordinary preservation until a new one is filed.
- **Decisions bind at the next commit.** An order, review or recognition made after a round appears in the ledger with the following round.
- **Topology is fixed for a run.** Changing membership means starting a new topology version.
- **Regrowth is assumed known.** Rule A needs a cautious estimate where it is not, and supplies something at every stock above the floor only if regrowth at the floor is at least a quarter of the maximum flow.
- **Alignment is not tested.** Children are locally compliant by construction. SF11 is a budget proxy and supports no claim about cognition.
