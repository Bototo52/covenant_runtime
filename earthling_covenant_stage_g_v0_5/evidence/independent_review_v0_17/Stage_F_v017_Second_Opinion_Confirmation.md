# Stage F v0.17 · second opinion confirmed on the release

**Every result in the second opinion reproduces on the actual v0.17 release.** The second opinion worked from a v0.16 reconstruction and asked for confirmation against the real archive. These outputs supply it, and they also cover the implementing peer's first step for v0.18: reproduce both scenarios on the exact v0.17 archive and record the raw outputs.

## What was run

| Item | Identity |
|---|---|
| Release | `earthling_covenant_stage_f_v0_17.zip`, SHA-256 `e2d8d57abc836041364041d62399f2304692f72beb6c73e2751e42614a180dba`, unmodified. 158/158 manifest entries verified before and after the runs. |
| Second opinion | 17/17 files match its `SHA256SUMS.txt`. Report `Stage_F_v017_Second_Opinion.md` is `44d02095…960a9c`, `test_shared_supply.py` is `e4cc687c…931f43`, `check_grid.py` is `f6759519…fa4071`. |
| This kit | The 16 original files are unchanged. The second opinion records the kit archive as `7718b9c4…801031`. |
| Interpreter | Python 3.13.18. The second opinion used 3.12.16. |

## Results

| Check | On the real v0.17 release | Compared with the second opinion's saved output |
|---|---|---|
| `test_shared_supply.py --trace` | Both pairs commit 8 against an authorized 7.5: at the root, and at the intermediate tier with C's unrelated order also applied. Conservation passes, the ledger is clean and retries are idempotent. | Byte-identical to `high_stock_trace.txt` |
| `test_shared_supply.py` | 8 tests, 5 failures: the flow-cap pair in both filing orders, the intermediate tier in both orders, and the small excess. | Same tests and assertion values as `high_stock_checks.txt`. Only Python 3.13's traceback caret lines and file paths differ. |
| `check_grid.py` | 23 fitting and 25 conflicting settings. All 25 conflicts fail in both filing orders, 50 failed runs in all, each `InvariantError: harvest crossed the ecological floor`. | Byte-identical to `paired_grid.txt` |
| This kit's `test_v017.py` | SharedSlack: 4 of 6 fail. NestedCeilingScope: 1 of 3 fails. | As reported in the review |

The second opinion's saved `loop.csv`, `actual16.csv` and `loop_trace.txt` are byte-identical to this kit's `slack_grid.csv`, `slack_grid_sequential.csv` and `slack.txt`. That is why its reconstruction matched: its loop replacement reproduces the release's behavior on these inputs.

## A correction to the review's recommendation

The review proposed setting aside every top-level order whose subtree draws more than its automatic total. In a scratch copy (not shipped, so not reproducible from this kit), that rule passed the paired grid with no failures and 6 of the second opinion's 8 test methods. It failed the intermediate-tier case in both filing orders. When A and B oversubscribed mid's commons, it also set aside C's order, although C draws only on the root and the root had ample supply. The second opinion's rule is the right one: for each oversubscribed commons, set aside and refer only the orders competing for extra supply there, then recheck every tier. Build v0.18 to that wording.

## The ceiling question

The second opinion's interpretation settles the case the review left open. For nested orders that cover the same withholding, count the overlap once and test it against every applicable effective limit. The lowest one binds: at 1.2, mid's limit stops the shared withholding, and root cannot use its ceiling of 2 to reimpose that cut. It also adds that a common ancestor order must not hide a ceiling disagreement between its branches. Both need wording in the gate. If adopted, `NestedCeilingScope` stays as written and needs two more cases: the cut at exactly the lower ceiling, and mixed-ceiling siblings under a common ancestor order.

## Not run

`replay.py` needs the v0.16 archive. It is no longer needed for this question, because the checks it replays now run directly on v0.17.

## Reproduce

From the release root, with R as this kit's folder and SO as the extracted second opinion folder:

```sh
PYTHONPATH=. python3 -B "$SO/test_shared_supply.py" --trace | diff - "$R/confirmation_trace.txt"
PYTHONPATH=. python3 -B "$SO/test_shared_supply.py"          # compare with confirmation_checks.txt
PYTHONPATH=.:$R python3 -B "$SO/check_grid.py" | diff - "$R/confirmation_paired.txt"
PYTHONPATH=.:$R python3 -B "$R/test_v017.py" SharedSlack NestedCeilingScope
(cd "$R" && sha256sum -c SHA256SUMS_confirmation.txt)
```

Workspace paths in the saved logs are shortened to `<release>`, `<kit>` and `<second_opinion>`.
