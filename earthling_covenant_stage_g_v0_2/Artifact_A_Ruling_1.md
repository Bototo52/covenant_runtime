# Artifact A — Mixed-cut inquiry and claimant review
21 December 2026 · Working implementation for verification · Release engines frozen

## Ruling 1

For every claimant reduced below the automatic preservation award, determine the actual withheld and transferred amounts from the final matched journal. Each positive disposition requires its own causal determination for the entire claimant amount of that disposition. Where both are positive, require both. A partial accounting allowance, zero remaining displacement allowance or overlapping hold cannot suppress either inquiry.

A combined WITHHELD review may carry both determinations when the same governing order and donor already have a review. The existing expedited child REALLOCATION_CUT duty under Amendment 2 survives, including a separately governed transfer. Preserve its governing order IDs, amount, deadline and child ledger entry. Do not create duplicate findings within one review for the same claimant and disposition. Preserve Amendment 5's independent panel, witness, overlap, precaution and escalation protections. A finding creates no spending authority and changes no debit.

## Implementation

The overlay changes only the WITHHELD inquiry request list in stage_f/coupling.py. Existing affected and displaced requests remain. The helper also requests TRANSFERRED for positive journal moves whose governing order and donor are already under this review. This mirrors the pair used by _reallocation_cuts to suppress a separate entry. Inquiry.find obtains the full amount through causation.measure. The branch for separately governed child cuts remains unchanged. No changes to _uses, _account, _resolve, loss usage, award calculations or the individual check are authorized by this ruling.

## Acceptance

Run test_ruling1.py on both frozen baselines and both candidates. The frozen controls must fail specifically for missing full journal determinations. The combined case with an already complete finding must pass. A shortened finding must fail the journal oracle. Test all donors in each of 300 live configurations per version. Compare donor and projection tables byte for byte between versions. Preserve the 42 fully routed controls. Require the same invariant on all 59 solver inputs and preserve the expedited child path in the host suites. Keep ledger delivery, reviewer independence and loss accounting as distinct checks.
