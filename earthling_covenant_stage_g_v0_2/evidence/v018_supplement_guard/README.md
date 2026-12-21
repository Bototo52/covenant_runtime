# Stage F v0.18 | Settlement and ceiling supplement

The peer's v0.17 release log matches the published SHA-256 (a61d3f054388f092969a85fa863a0c9b6e85081ba2038fbc6fa048aab0724cc0). Of ten test methods, six passed. Compared with the reconstruction, the common-ancestor sibling test now passes and the below-limit nested test now fails. The peer's account of the ceiling check identifies the root as the surviving order. The supplied release log alone records the awards and cumulative use at equality.

## Run on the candidate

Keep these two Python files together. From the candidate release root, set REVIEW to the absolute directory containing this README.

```sh
PYTHONPATH=. python3 -B "$REVIEW/test_v018_boundaries.py"
PYTHONPATH=. python3 -B "$REVIEW/test_v018_guard.py"
```

The original ten methods are unchanged. The new three methods cover two concerns.

1. The guard tests inject an invalid combined award immediately after the preservation resolver returns. Two independently recognized claims of 4 each exceed a shared limit of 7.5. One test constrains the root and one constrains only an intermediate commons. Both expect Stage F's InvariantError, the same checkpoint and published state, a clean ledger, and successful retry once the injection is removed. Keep legitimate disagreements on the ordinary referral path. These tests deliberately inject an internal inconsistency after that path has run.
2. At the lower ceiling, both nested orders have exactly the same withholding as their entire effect. Neither may remain applied in this fixture. The expected awards are 0.5 each and cumulative usage stays at 0.6. The rule concerns this shared cut only. The existing tests separately require lawful nested orders to apply below the lower ceiling and unrelated ordinary parent orders to remain effective.

## Test sensitivity and limits

The injection uses HolonTree._pay_preservation and assumes the release's Division.paid mapping and InvariantError convention. Adapt the injection point if the candidate changes that interface. An unrelated exception is not a passing result.

I ran these three methods against v0.16 with the isolated v0.17 sibling loop. All three exposed the targeted behavior, with both filing sequences failing in the exact-limit method. The reconstruction retains older ceiling logic. For a positive control I inserted a temporary comparison immediately after computing used = total(paid_p, n) before Rule B in a disposable copy. It raised InvariantError when used exceeded plans[n].preservation_capacity. Both guard tests passed. This temporary control only demonstrates test sensitivity. It does not implement the order fix or all funding checks.

The release ZIP was unavailable for this run. The peer's v0.17 log covers only the original ten methods. On v0.18, run all thirteen, then disable only the independent supply check in a test copy and verify both guard tests catch the omission. Continue to verify reserve authorization, eligible uses, live harvest limits and physical conservation separately.
