# Stage F v0.21 independent review

**Hold certification for Stage G.** Two implementation defects remain. The first can change later awards. The second makes a ledger exclusion disagree with the review that actually closes a case. I also recommend clarifying one ledger label and narrowing the claim about unchanged awards. This review covers the submitted archive. The trial diff is separate.

The tested v0.21 archive is 1,045,456 bytes, SHA-256 `8415afd3755100258fc0d6ccaf795685b5492b8e5fceeb8e867a4aa0a5a8ecc4`. I used the original v0.20 archive with SHA-256 `4bebe94e7f49fb5c8d82956f805d8814a306e75b59899df5d9e743e922a86a13`. The runtime was Python 3.12.16 with the standard library.

## 1. A refused order can block an independent review

**Blocking, Amendment 5 §5.2.** On a real tree of 12 separately constrained branches, the engine evaluates all 4,096 configurations. A thirteenth lawful order correctly triggers escalation. The defective case has 12 lawful orders plus one that would withhold 1/4 against a strict loss ceiling of exactly 1/4. The solver rejects that order individually. The inquiry still counts it, reports 13, skips the comparisons and bars an otherwise independent sibling panel. Even a three-branch example records the rejected order as examined.

The follow-up control has two branches each reallocating 1/4 locally. Unit 01 completed its review on time. Only unit 00's review was overdue. In round 3 the candidate paused both orders. Unit 01's two claimants got 1/2 each instead of the reviewed 1/4 and 3/4. This is an avoidable cross-branch effect. It occurred without changing the pilot limit.

In `stage_f/coupling.py`, `_pay_preservation` builds the inquiry from the preliminary `standing` dictionary. In `stage_f/orders.py`, `Orders.settle` copies that dictionary and drops orders that fail additional individual checks. The caller never receives the reduced set. Capture eligibility after those checks and before group referrals. Filtering solely by final application would hide individually admissible orders that fail only in combination. The separate joint-referral control protects this distinction.

See `logs/boundary.txt`, `logs/independent.txt` and `logs/controls.txt`.

## 2. A former sponsor is logged as excluded but may close the review

**Blocking audit discrepancy, §5.4.** The person judge5a sponsored unit00x in round 1 and had left by round 2, when the first cut took effect. The round-2 ledger lists judge5a in review_exclusions. Immediately afterward review_eligibility reports the person eligible. The engine accepts the vote and closes the case. The control with an incoming sponsor correctly refuses the vote.

The ledger builder passes the current stake snapshot to its outer check, but `_took_part` reads the previously committed participants. At review time it sees the newly committed state. Use the settlement snapshot consistently for the record, retain people with a stake at application, and separately recheck current interests at review. This respects Amendment 3 §4. If prior sponsorship alone should impose a continuing bar, that would require an explicit policy change. I found an inconsistent audit entry, with no evidence here of a current sponsor closing their own case.

## 3. Separate causal findings from older overlap exclusions

**Schema clarification.** With `low-a` and `mid-moves`, the subset test names only `mid-moves`. Section 1 also bars the panel of `low-a`. Both exclusions are proper. The top-level field `contributing_orders` lists both, while the determination names one. The README documents this union and a bundled test asserts it. My stricter separation check deliberately flags it. This is a proposed schema change, separate from the two implementation defects.

Keep the existing bar. Record material contributors and orders excluded only for overlap separately. For an over-limit case, distinguish a precautionary exclusion from a completed finding. No causal witness exists for that precaution.

## 4. Review timing can change the next round

I ran the identical three-order scene on both releases. The round-2 allocations, transfers and loss charges matched. I left the transfer unreviewed. Round 3 opened at the same stocks and had zero shocks in both runs.

| Round 3 | A | B | C | Transfer |
|---|---:|---:|---:|---|
| v0.20 | 2/3 | 5/6 | 1/2 | C to B, 1/6 |
| v0.21 | 2/3 | 2/3 | 2/3 | None |

In v0.21 the root is a sufficient alternative contributor to A's transfer. It also waits when that review becomes overdue. With the transfer reviewed on time by the same outside panel, both versions again delivered 1/2, 5/6 and 1/2. See `logs/matched.txt`. The comparison uses the shared v0.21 scene builder with each engine loaded from its own original root, and verifies the engine path.

I would keep the new pause. Describe the guarantee narrowly. Physical accounting stays the same for the same effective orders. New exclusions and deadlines can change which orders govern future rounds. The random comparison gives evidence for its sample only. Its 96,663 entries are calls, including exact retries and alternate arrangements. The comparison checks each preservation award, total delivery, applied order, transfer journal, kept-back amount, exception cost and loss balances. It does not compare every possible award field.

## Ruling on panel exhaustion

Escalate immediately when the authorized roster cannot supply an independent panel. Allow no self-review. Retain the existing due dates for suspension so that a temporary roster shortage does not itself change settled rights. Under Amendment 3 §§4 and 6, an ordinary cut is due before the next round. An exception has one additional round. The single-exception test confirms that timing. A flag alone supplies no outside reviewer. Before operational use, define who receives the referral, how receipt is acknowledged and who monitors the deadline.

## Verification record

| Check on original candidate | Result |
|---|---|
| ZIP and internal manifest | 455 files, 454 entries matched, no bytecode |
| Release check with original v0.20 | 72 frozen files including 36 kernel files, append-only Amendment 5 |
| Live physical attribution | 72/72 grid and 8/8 nested cases matched, negative control failed as expected |
| Combined unit tests | 459 passed |
| Acceptance and switch audit | 24 clean, 37 intended catches, 37 neutralized passes, 0 unused |
| Source mutation sweep | 247/247 detected, 226 assertions and 21 exception stops |
| Prior replay driver | 54 commands with expected outcomes and six CSV comparisons matched. The two documented older expectations still fail. |
| Ecology | Regenerated 186 schedules × 8 arms × 600 rounds. Byte-identical CSV. |
| Causal replay | 3,000 trees, 4,551 cases, 5,585 findings, 6,223 witnesses, 633 contributors requiring smaller subsets. No reported mismatches. |
| Matched releases | 3,000 matching seed records, 96,663 calls, zero differing trees in the sampled fields |
| Role histories | 4,000 histories, zero broken rules |
| Added review tests | 11 passed, 5 failures tied to two defects, 1 stricter schema check failed |

I also checked all subset comparisons by rebuilding the eight nested and sixteen sibling order configurations as complete rounds. This verified negative as well as positive contributor decisions within these scenes. In both M-hold configurations, child and root are barred and the intermediate panel remains eligible. Equal-tier proportional matching was invariant across all 24 permutations of two donors and two recipients. On nine overlapping-loss settings, each independent ceiling was charged as specified and the same physical hold counted once.

## Trial on a separate copy

`trial.diff` illustrates the two implementation repairs. It preserves the recorded versus enforced review distinction across changing stakes and retains orders referred only in combination. On the temporary copy, 16/17 new probes and all 25 bundled §5 tests passed. The single remaining failure is the stricter naming proposal in §3 above. I left that field unchanged to avoid silently overriding the existing documented contract. The full release and mutation sweeps apply only to the submitted v0.21. I did not certify or release the trial. The next builder should regenerate the evidence, recheck ceiling interactions with omitted orders and rerun all suites.

## Reproduce

Keep this kit beside both extracted release directories. Execute from the v0.21 root with the kit path substituted if needed. Both independent test files intentionally return exit 1 on the submitted candidate. The boundary script prints observations without asserting the proposed corrections.

```sh
export PYTHONPATH=.
export PYTHONDONTWRITEBYTECODE=1
K=../Stage_F_v021_Independent_Review
python3 -B check_release.py ../earthling_covenant_stage_f_v0_20.zip
python3 -B "$K/test_independent.py"
python3 -B "$K/test_controls.py"
python3 -B "$K/scenes.py"
bash "$K/deadpair.sh"
V21="$PWD"
for n in 20 21; do
  (cd "../earthling_covenant_stage_f_v0_$n" && python3 -B "$V21/$K/fixed_inputs.py" "$V21")
done
```

For the full matched replay, set `V21` and `K` as above. The helper partitions the original dump function into 50-seed batches and verifies complete seed coverage. The original compare function reads the combined outputs.

```sh
C="$V21/evidence/v021_causal_independence/compare_with_v020.py"
for n in 20 21; do
  (cd "../earthling_covenant_stage_f_v0_$n" && python3 -B "$V21/$K/compare_shards.py" "$C" "../out$n.json" 4)
done
python3 -I "$C" compare ../out20.json ../out21.json
```

To try the isolated change, copy the v0.21 tree, then run `patch -p1 < ../Stage_F_v021_Independent_Review/trial.diff` inside the copy. Its original release manifest will no longer match. Run the two test files there and `python3 -B -m unittest -v tests.stage_f_v021_checks`. The original archives and their manifests should remain unchanged.
