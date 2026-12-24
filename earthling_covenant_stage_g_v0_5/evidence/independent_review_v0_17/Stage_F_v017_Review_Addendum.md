# Stage F v0.17 review · addendum

The second opinion found a round that extracted 8 units against an authorized 7.5, using a v0.16 reconstruction with the v0.17 loop. It asked for confirmation against the actual release. **Confirmed on the unmodified v0.17 release** (SHA-256 `e2d8d57a…180dba`), with the same numbers.

This changes one sentence of the review. Finding 1 said, "The floor check catches the overdraw, so nothing unsafe is committed." That holds only when the shared commons is near its floor. At high stock, the same sibling interaction can commit a harvest above the commons' authorized supply. The original review and its 16 kit files are unchanged. This addendum and its probe have their own checksum file.

## Three outcomes from one mechanism

All three use Finding 1's shape: two sibling orders, each lawful alone, each moving its holon's preservation from a small all-or-nothing claim to a large one, together claiming the same unused root supply. `probe_high_stock.py` runs the high-stock settings: the root opens at stock 80, above the conservation target of 60, so its authorized supply is the maximum flow of 7.5.

| Root position | Both orders | What the engine does |
|---|---|---|
| Near the floor (stock 20.9, authorized 0.9) | need 1.0 | **Round refused**: `InvariantError: harvest crossed the ecological floor` (Finding 1) |
| High stock, root plan "ordinary" (demand 5 ≤ 7.5) | need 8 | **Round refused**: `ValueError: consumption, draw, and deposit must be non-negative` |
| High stock, root plan "short" (demand 9 > 7.5) | need 8 | **Round settles**, both orders applied, root harvests 8 against 7.5 |

**The silent case.** In the third row, C files claims of 3 and 4, so the root's demand is 9. The automatic division serves a1 1, b1 1 and c1 3, leaving 2.5 unused. Each order adds 1.5. Alone, either brings the root to 6.5. Together they bring it to 8. The root's plan authorizes 7.5 of ordinary harvest, with no reserve draw and no exception. The physical step harvested 8 from live stock and drew nothing from the reserve. That is 0.5 above the maximum flow, the per-round harvest limit. Conservation holds, the ledger verifies and the stock stays far above its floor of 20, so no check objects. When the root holds a reserve of 2, its authorized supply is 8, and the same round stays within it.

**The second refusal.** When the root's plan is "ordinary", Rule B computes the reserve refill as `ordinary − paid` (`stage_f/supply.py`, `refill_amount`). An overdraw makes that negative. The negative deposit is then refused by the ecological step.

## Cause

`HolonTree._prepare` passes each commons' paid preservation to `settle`. `settle` takes whatever the awards add up to and never compares it with the plan's authorized supply. Only conservation and the floor are checked afterward. The second opinion's point stands: physical conservation and compliance with authorized limits are separate properties and need separate checks.

## For v0.18

1. **The shared-supply correction from Finding 1** keeps lawful orders from producing an overdraw.
2. **A separate fail-closed check at settlement.** Before `settle`, refuse the round if any commons' preservation paid exceeds its plan's authorized supply (ordinary, plus authorized exception, plus authorized reserve draw), or if a reserve draw exceeds its authorization. This is defence in depth: it should never fire once item 1 is in place. Add a planted fault that removes it.
3. **Rule B.** Guard `refill_amount` so it can never be negative, or let item 2 refuse first. Either way, test the "ordinary" overdraw path directly.
4. **Tests at both stock levels.** Finding 1's checks ran only near the floor, where the floor check happened to catch the overdraw. Run the same order pairs above the conservation target, assert `preservation_paid ≤ authorized` for every commons, and widen `random_orders.py` to match.

## Reproduce

From the release root, with this kit's folder as R:

```sh
PYTHONPATH=.:$R python3 -B "$R/probe_high_stock.py" > /tmp/high_stock.txt
diff /tmp/high_stock.txt "$R/high_stock.txt"
(cd "$R" && sha256sum -c SHA256SUMS_addendum.txt)
```

The probe uses unmodified production code. It reuses `probe_slack.py` with larger needs and stocks, prints each commons' authorized supply, what it paid and any excess, then runs the "short" variant with and without a root reserve.
