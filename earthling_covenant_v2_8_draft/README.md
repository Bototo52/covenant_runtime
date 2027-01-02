# Draft: a cartel detector that holds up as the population grows, and refers instead of fining

**Draft for review.** The published simulation in [`earthling_covenant_v2_7`](../earthling_covenant_v2_7) is unchanged. All three new options are off by default, and with them off this file prints exactly the published v2.7 results.

## The problem

The correlation check flags an agent when its bids over 10 steps match those of at least one other agent (correlation of 0.85 or more). More agents mean more matches by chance. Flagged agents pay 30% of their income for that step whenever the surplus market is open.

| Agents | Honest agents flagged, v2.7 rule | With the fix |
| --- | --- | --- |
| 50 | 4.7% | 4.7% |
| 200 | 17.1% | 4.5% |
| 800 | 52.9% | 4.5% |
| 2,000 | 84.4% | 4.5% |

No cartel is present, and shared resources grow with the population. Ten seeds at 50 and 200 agents, five at 800, two at 2,000. A separate run with 10 seeds at 2,000 gave 4.57% (95% interval 4.50% to 4.63%).

## The fix

`corr_scale_with_n=True` raises the threshold so that each agent expects as many chance matches as it would among 50 agents: 0.85 at 50, 0.942 at 2,000. It is calculated, not tuned, and assumes honest agents bid independently.

## Audit-only

`corr_audit_only=True` turns a correlation match into a **referral**.

- **What it records:** `audit_referral`, which marks each agent referred at each step.
- **What it triggers:** nothing automatic. No fine, no cap on bids, no stricter test. Apart from the record, the economy runs exactly as if the correlation check were off.
- **What can still penalize:** the concentration limit and the harm audit, on their own evidence.
- **If a captured steward deletes referrals,** the existing watchdog notices, as it does for deleted flags.

Nobody reviews referrals yet. The simulation only records them.

All safeguards on, with the harm audit at 1.25. Ten seeds at 50 agents, two at 2,000:

| 2,000 agents | Honest agents penalized: automatic fine | Audit-only | Cartel penalized, both ways | Cartel's share of reserves: automatic fine | Audit-only |
| --- | --- | --- | --- | --- | --- |
| No cartel | 4.6% | 0% | | | |
| Synchronized, 10% | 4.1% | 0% | 100% | 18.9% | 19.8% |
| Phase-lagged, 10% | 4.5% | 0% | 100% | 18.8% | 19.8% |
| Split, 50% | 4.4% | 0% | 100% | 24.7% | 25.6% |

Honest agents stop being fined, and the cartels keep about one percentage point more. Results at 50 agents are nearly the same.

## Median subtraction: helpful, with a dangerous edge

`corr_subtract_median=True` removes each step's median bid before comparing agents, so a reaction everyone shares cancels out. **It fails badly once a synchronized cartel reaches half the population:** the cartel becomes the median, disappears from view, and honest agents are referred in its place.

| Cartel (2,000 agents, one seed) | Raw bids: cartel / honest referred | Median subtracted: cartel / honest referred |
| --- | --- | --- |
| Synchronized, 10% | 100% / 4.3% | 100% / 3.9% |
| Synchronized, 45% | 100% / 2.7% | 100% / 2.5% |
| Synchronized, 50% | 100% / 2.5% | 100% / **83.9%** |
| Synchronized, 55% | 100% / 2.3% | **7.4% / 98.6%** |
| Split and phase-lagged, 50% | 5.4% / 4.6% | 28.4% / 7.4% |

Ten seeds at 50 agents give the same pattern. Bids alone cannot settle this: a majority moving together looks the same whether it is a cartel or a shared reaction. So median-subtracted referrals should never be used alone, and never to penalize.

At 50 agents it also over-refers very steady bidders. When a tenth of the agents vary a twentieth as much as the rest, 58% of them are referred (3.5% at 2,000 agents).

## Which safeguard catches what

With the other safeguards off, the correlation check catches synchronized cartels and little else, even at 50 agents.

| Cartel | Correlation check alone, 50 agents | What catches it |
| --- | --- | --- |
| Synchronized | 100% | The correlation check |
| Phase-lagged | 6.0% | The concentration limit (100%) |
| Noisy bids | 8.0% | The concentration limit (100%) |
| Split across half the population | 9.8% | The harm audit at 1.25 (100%). At its default of 2.0 it adds nothing |

About 4.5% of honest agents are flagged by chance, so 6% is barely better than guessing.

## Where the fix fails

**It misses small cartels that add noise.** Share of a five-agent synchronized cartel caught by the correlation check alone:

| Private noise in bids | 50 agents | 2,000 agents, with the fix |
| --- | --- | --- |
| 0.004 (the simulation's setting) | 100% | 100% |
| 0.010 | 99.7% | 94.3% |
| 0.015 | 99.0% | 75.3% |
| 0.020 | 91.7% | 38.3% |
| 0.030 | 57.0% | 15.3% |

The old rule looks better at 2,000 agents, but it flags 84% of honest agents too.

**It wrongly flags honest agents who react to the same thing.** This is a separate test with made-up bids, not the simulation:

| Average correlation between honest agents | 50 agents | 2,000 agents | 2,000, step median subtracted | Same, unequal reactions |
| --- | --- | --- | --- | --- |
| 0.0 | 3.6% | 4.7% | 4.6% | 4.4% |
| 0.1 | 7.8% | 11.3% | 4.6% | 4.2% |
| 0.3 | 25.9% | 37.0% | 4.6% | 4.6% |
| 0.5 | 56.0% | 69.5% | 4.6% | 6.1% |
| 0.7 | 86.4% | 91.1% | 4.6% | 11.2% |

Here the 50-agent setting fails as well, so this weakness is older than the fix. Subtracting each step's median bid mostly repairs it, within the limits above. A later run with unequal reactions at 0.7 left 16.6%, so read that figure as roughly 11% to 17%.

**The simulation's own shocks do not cause this cascade.** Four 35% shocks in seven steps moved false flags at 2,000 agents from 5.2% to 6.4% on average, with a worst step of 12.7%. At lower incomes the average hardly moved.

## Other limits

- A 4.5% rate still refers about 90 honest agents per step at 2,000. Audit-only removes the fine, not the reviewers' workload. Requiring repeated matches has not been tested.
- Comparing every pair needs about 32 MB per step at 2,000 agents and 800 MB at 10,000.

## Check it

From this folder, with Python 3.11 or newer:

```sh
sha256sum --strict -c SHA256SUMS.txt
python -m pip install "numpy>=1.26,<3" "pytest>=8,<9"
python -B covenant_commons_v2_8_draft.py | diff - ../earthling_covenant_v2_7/canonical_output_v2_7.txt
python -B -m pytest -q -p no:cacheprovider test_corr_scaling.py
```

`evaluate.py`, `evaluate_full.py`, `stress_checks.py` and `audit_checks.py` take several minutes each. Their saved output is in `results/`.

An AI (Claude) found the problem and wrote the fix. A peer reviewer checked the math and asked for the guards, the stress checks and the cartel-size check.
