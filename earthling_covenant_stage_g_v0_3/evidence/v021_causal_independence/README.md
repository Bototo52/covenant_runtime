# Causal independence evidence (v0.21)

| File | What it shows |
|---|---|
| `eight_cases.py`, `eight_cases.txt` | For each of the eight order combinations: awards, loss charges, the three ledger records for every review, which panels are barred, and the pair of settlements behind each finding. |
| `random_causal.txt` | Output of `tests/random_causal.py 3000`: every causal finding in the standard random trees, checked against whole rounds prepared again with fewer orders on file. |
| `compare_with_v020.py`, `compare_with_v020.txt` | v0.21 against v0.20 on the same 3,000 trees: every award, transfer, hold, exception cost and loss balance in every round. |
| `random_trees_v020.json`, `random_trees_v021.json` | The per-tree hashes the comparison used. The v0.20 file was produced by running the same script from the root of the unmodified v0.20 release. |

Run the scripts from the package root with `PYTHONPATH=.`. See the main README for the commands.
