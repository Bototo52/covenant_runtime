# Proposed v0.18 boundary tests · run on the actual v0.17 release

The proposed tests (`test_v018_boundaries.py`, SHA-256 `bbefcb64…824cad`) ran on the unmodified release (`e2d8d57a…180dba`, 158/158 manifest entries before and after) with Python 3.13.18. All 3 supplement files match their manifest. The supplement cites the complete review kit as `ee6962c8…181f`, which matches the archive delivered.

**10 methods. 6 pass and 4 fail, the same count as the reconstruction, but not the same 4.** The funding results are identical. Two ceiling results flip, as the supplement warned they might, because the reconstruction keeps v0.16's ceiling logic.

| Method | Reconstruction | Actual v0.17 | Why on v0.17 |
|---|---|---|---|
| `test_single_order_controls` | pass | pass | |
| `test_authorized_reserve_covers_gap` | pass | pass | 7.5 harvested plus 0.5 authorized reserve draw |
| `test_ordinary_no_negative_refill` | 2 errors | 2 errors | Negative Rule B refill: `ValueError: consumption, draw, and deposit must be non-negative` |
| `test_short_no_overdraft` | 2 failures | 2 failures | 8 paid against an authorized 7.5 |
| `test_ordinary_parent_alone_redistributes` | pass | pass | |
| `test_compatible_orders_under_parent` | pass | pass | |
| `test_independent_raise_removes_old_limit` | pass | pass | |
| `test_parent_cannot_hide_mixed_siblings` | 2 failures | **pass** | v0.17 groups every exception on a loss across the whole subtree, so siblings under a parent order are still referred |
| `test_nested_below_lower_limit` | pass | **fail** | v0.17 refers nested orders whose ceilings differ (review Finding 2). A and B get 0.5 each and use stays at 0.4, against the expected 0.6 and 0 with use at 0.8 |
| `test_nested_limit_reached` | 2 failures | 2 failures | See below |

## The exact-limit case on v0.17

After 0.6 of prior use, another shared 0.6 would bring the loss to exactly 1.2. Mid's order reaches its own ceiling first and is set aside alone. Root's order is then checked alone against its ceiling of 2. It stays applied and reimposes the same cut: A receives 0.4, B receives 0, and use reaches 1.2. A trace of v0.17's ceiling check shows the two steps in that order.

The adjacent case shows the inversion. With 0.4 of prior use and another 0.4, use would reach 0.8, under both ceilings, yet v0.17 refers both orders for disagreeing. So the released rule is more protective when there is room and less protective when the lower limit binds. Proposed wording 3 corrects both, and these two tests between them pin it down.

## Notes for the implementer

* **Keep sibling referral under a common ancestor.** `test_parent_cannot_hide_mixed_siblings` passes on v0.17 only because v0.17 groups by loss across the whole subtree. If v0.18 narrows that grouping to stop referring nested pairs, it must still refer siblings that sit under a parent order. A parent order makes them part of one subtree. It does not make them nested.
* **Count authorized reserve as available supply.** `test_authorized_reserve_covers_gap` requires both orders to stand when an authorized reserve draw covers the gap. The shared-supply check must test against the full authorized supply (ordinary, exception and authorized reserve draw), or it will refer orders that fit.
* **Pin the exact-limit outcome.** `test_nested_limit_reached` asserts payments and use but not which orders applied. Asserting that root's order does not withhold A's and B's preservation again would make the reason explicit.
* **Test the final guard directly.** As the supplement says, inject an over-budget plan between order resolution and settlement, confirm the round is refused with the opening checkpoint unchanged, and add a planted fault that removes the guard.

## Reproduce

```sh
PYTHONPATH=. python3 -B "$REVIEW/test_v018_boundaries.py"     # compare with v017_release_log.txt
```

| File | SHA-256 |
|---|---|
| `v017_release_log.txt` | `a61d3f054388f092969a85fa863a0c9b6e85081ba2038fbc6fa048aab0724cc0` |
