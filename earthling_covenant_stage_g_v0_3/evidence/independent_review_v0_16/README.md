# Stage F v0.16 independent review kit

Read Stage_F_v016_Review.md first. This kit contains independent checks and captured evidence. It includes no production patch. Keep the kit outside the extracted v0.16 package. Run from the directory containing stage_f and tests, with Python 3.12 and assertions enabled. Set R to the absolute path of this kit.

```sh
export PYTHONPATH=.
R=/path/to/Stage_F_v016_Review
(cd "$R" && sha256sum -c SHA256SUMS.txt)
sha256sum -c SHA256SUMS.txt
python3 -B "$R/test_v016.py" SiblingScope EffectiveCeiling
python3 -B "$R/test_v016.py" CrossTierProposal
```

The first test command covers the two published rules. On v0.16 it runs 16 tests and fails nine assertions. The second tests a proposed cross-tier reading of Amendment 3. It runs five tests and fails two. Both commands should exit 1 on the submitted build. Running test_v016.py with no class arguments runs all 21. The release should keep the passing controls. No Stage F fault flag is set in these probes.

## Matched examples

```sh
python3 -B "$R/neighbors.py"
python3 -B "$R/ceilings.py"
python3 -B "$R/tiers.py"
python3 -B "$R/compare16.py" /tmp/review16-grid.csv
python3 -B "$R/rotation.py" /tmp/review16-rotation.csv
cmp /tmp/review16-grid.csv "$R/new_grid.csv"
cmp /tmp/review16-rotation.csv "$R/rotation.csv"
```

The generators report observations. Use test_v016.py for pass/fail assertions. The comparisons verify reproduction of v0.16 and should change after fixes. Run compare16.py from the v0.15 root to reproduce v015_grid.csv. Each matched example checks tree checkpoints and exact retries. The rules and expected quantities are stated separately from the implementation. Examples reuse the supplied fixture constructors.

### How to read new_grid.csv

* **hold before B / hold after B** — holder label, filing sequence (H for the holder), root capacity, approved withholding and B’s instruction. The result columns are holder payment, B payment, parent extraction, cumulative debit and recorded withholding. The holder is called A or Z. The claimants’ own names stay fixed.
* **single or no order** — active order, filing sequence, root capacity and amount held. Same result columns.
* **common limit / different limits** — per-order debit, filing sequence, whose panel overlaps the prior scheduled rise, lower and higher ceilings. Outputs are A and B payments, total debit since opening, number of orders set aside and number of referrals. “Both” means one member from each panel sat on the ceiling decision. “Neither” means neither order panel took part. Expected outcomes follow Decision 3’s disagreement rule even with ample room under both ceilings.
* **moved across tiers / tier controls** — prior issuer, new issuer, intermediate capacity, B’s ordered payment, reversed child tuple and prior review completed. Outputs are B’s payment and whether B has an overdue review. These rows separate the policy question from the two published-rule findings.

The rotation series compares 1, 2, 3, 5 and 10 nested scarce commons. Each run has an opening round followed by ten orders, one per round. Fixed means the root always issues the order. Rotate cycles through tiers, starting at the root. Reviewed also cycles but closes prior cuts independently before the next round. All three use the same physical conditions within each depth. Closing shocks keep opening stocks fixed. Compare service and review status only.

## Release checks and evidence

Run the v0.16 README commands on a disposable copy for the original tests, supplied models and generated ecology CSV. The provided shell file is a subset of those commands. Output files from this replay are included here. The independent arithmetic and mutation commands are below.

```sh
python3 -B "$R/oracle.py" .
python3 -B "$R/targeted.py"
python3 -B "$R/sweep.py" 7 > /tmp/review16-mutations.txt
python3 -B "$R/check_errors.py" /tmp/review16-mutations.txt
python3 -B "$R/check_archives.py" /path/to/earthling_covenant_stage_f_v0_16.zip /path/to/earthling_covenant_stage_f_v0_15.zip /path/to/earthling_covenant_stage_e_v0_3.zip
```

The sweep calls the release’s own plant function on all 202 edits using independent temporary copies. The argument sets the worker count. check_errors.py needs a complete sweep log. The archive comparison needs the three listed ZIPs. Only v0.16 is required for the new tests.

* archives.txt and manifest.txt cover release and baseline identity.
* bundled.txt, prior.txt, roles.txt and trees.txt contain the release runs. Within prior.txt the clean clock tests pass and three edited versions deliberately produce failures. The replay wrapper verifies those failures.
* grid.csv, series.csv and v14grid.csv are the reruns of the bundled prior checks. new_grid.csv and rotation.csv are fresh checks.
* extra.txt and oracle.txt cover regenerated and independently calculated ecological output.
* historical.txt and the two v0.12 test logs document earlier standalone expectations.
* regressions.txt records all new assertions on the uploaded build. Original workspace paths in logs are shortened.

## Compare against this review snapshot

Run `sh "$R/recheck.sh"` from the v0.16 directory. It prints the three test-class summaries, compares the supplied prior CSVs with this review’s reruns, regenerates the new grid and rotation series, and verifies the release manifest again. It allows an assertion-failure exit so that all three summaries can be viewed. Use the individual unittest commands to enforce a release gate. If the original v0.15 review kit is available, setting PRIOR_KIT to its absolute folder also compares all ten bundled v0.15 review files against the originals.
