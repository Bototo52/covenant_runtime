# Stage F v0.12 · Retest for the implementing peer

The original Stage_F_v011_Independent_Review.zip is enclosed byte for byte. Its trial.patch was written for v0.11. Keep it off v0.12. The two Python files in original_checks are exact copies of the original checks and examples so that this retest can run without unpacking the older ZIP.

## Decisions recommended

1. A person seated on either panel of an order may not authorize a higher ceiling, a longer term or an equivalent expansion of authority that enables that order. Check both filing sequences and every seat, including alternates and dissenters. The panel may request reconsideration and submit its reasons. Independent sources must substantiate the loss. Keep the lower valid limit in place while review is pending.
2. Only a panel independent of the decision under review may close the review of a cut. Include every contributing order if several caused it. Permit the original panel to explain, withdraw or narrow its order. Require an independent panel to assess the past cut even if the order is withdrawn. If no eligible panel is available, keep the review open, escalate to alternates and continue ordinary preservation.
3. Retain continuing independence and specify the restoration rule. The proposed Amendment 3 table says a lapsed approval permits no loss until a new approval is filed. In v0.12 the old approval can resume without a new vote. The recommendation below would require a fresh decision.

### Proposed text for consideration

> Independence shall remain a continuing condition of any authority that determines another Earthling’s preservation. A decision that loses independence shall cease to authorize any reduction in preservation. Its protective limits shall remain in force within their original scope and term unless superseded by a valid independent decision. The end of a conflict shall not by itself restore authority to reduce preservation. Restoration requires a fresh, independent decision effective prospectively.

Apply the lapse rule to the affected decision. For example, when an increase to a ceiling lapses, a still-valid lower ceiling can continue to govern. When a particular approval lapses, no earlier approval may replace it. Preserve cumulative debits and settled rounds. The implementation currently addresses loss records, approvals and orders. Recognition, viability and appeal review would require separate coverage before claiming the whole principle is enforced.

## Evidence and tests

Extract this kit beside the v0.12 package. From the source directory containing stage_f, run the following commands with Python 3.12 and the standard library.

```sh
R=../Stage_F_v012_Retest
export PYTHONPATH=.
(cd "$R" && sha256sum -c SHA256SUMS.txt)
sha256sum -c SHA256SUMS.txt
python3 -B "$R/original_checks/test_v011.py"
python3 -B "$R/test_v012_retest.py"
python3 -B "$R/test_amendment3_policy.py"
```

Run the commands individually. The original and proposed tests intentionally report nonzero status on this version.

| Script | v0.12 result | Interpretation |
|---|---|---|
| original_checks/test_v011.py | 16 pass, 8 PermissionError, no assertion failures | Eight fixtures had assumed the disputed filing would be accepted and checked later. The release refuses it at filing. |
| test_v012_retest.py | 24 pass | Reuses 16 original methods directly. The eight replacements require a specific PermissionError at the disputed operation, confirm unchanged records and check the resulting delivery and cumulative debit. |
| test_amendment3_policy.py | 5 controls pass, 6 assertions fail | Three ceiling examples and two review examples test additional rules. One restoration example tests the proposed table’s requirement for a new approval. |

An early refusal and a later pause can have different outcomes. Rejecting a ceiling increase leaves 0.7 in force. With 0.4 used, another 0.4 is blocked and B keeps 0.5. Rejecting a supplemental attestation leaves the original independent evidence in place. A still-authorized order can then pay B 0.1. A rejected filing must not undo a valid earlier decision.

### Matched examples

- **Ceiling.** In a round with 1 unit and equal ordinary shares, the first order withholds 0.4. A second identical cut would breach a ceiling of 0.7. Raising it to 1.2 allows the second cut. In v0.12 the issuing panel, the second panel or a panel with one overlapping dissenter can enable the cut. B gets 0.1 instead of 0.5. An independent panel remains free to authorize the increase under the recommendation.
- **Review.** An ordinary order reallocates the unit as 0.9 and 0.1. B’s expedited review opens correctly. The issuing panel can close it, as can a panel including an original member as an alternate. A fresh panel also succeeds.
- **Restoration.** P5 approved the cut and then sponsored B for round 2 only. The current and prior stake checks protect B in rounds 2 and 3. In round 4, B receives 0.1 with or without a fresh vote. Under the proposed table, B should retain 0.5 without a fresh vote. This tests reactivation of the same approval, separate from revival of a superseded approval. A bystander sponsor has no effect.

## Scope

The v0.12 archive measured SHA-256 a61bc5d1905a65d6fa7273ea517b350e5b0502b0e12bcf5136fb1b5ad99e2905. Its 107 listed files and all 43 entries inside the prior kit passed their respective manifests. The prior ZIP measured fec9af8b35c360c2519e5350927037cc6e0a4330422b6189cd832e10d8b06df4. Local paths in the logs have been shortened.

I reran the 218 combined unit tests, 24 acceptance cases, 37 switches with 37 neutralized passes and the 13 loss-register and clock checks. All passed. The role simulation matched the bundled model in 4,000 of 4,000 histories. The release’s own tests and the proposed policy checks serve different purposes. The role simulation compares the engine with its bundled reference model. The model recomputes eligibility from recent stakes, so agreement cannot establish that a fresh vote is required. The ecological CSV matched the prior version byte for byte. I did not rerun the 152-mutation sweep or regenerate the ecological experiments during this focused review. I wrote the v0.11 trial patch, so a separate reviewer is still needed under the requested sign-off rule. No production files were changed.
