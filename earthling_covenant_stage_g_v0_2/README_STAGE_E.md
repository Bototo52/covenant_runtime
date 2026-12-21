# The Earthling Covenant — Stage E Reference Package (v0.3)

Standalone, standard-library-only Python 3.12+ reference implementation and verification suite for **Stage E (v0.3)** — dynamic capacity, ecological limits, deposit-safe SE06 emergency resolution, matched physical extraction accounting (SE08), and continuous-survival 4-regime environmental counterfactuals (SE11) — built on top of the unmodified verified Stage A (`v0.2.1`), Stage B (`v1.0`), Stage C (`v0.4`), and Stage D (`v0.3`) stack.

## What's New in v0.3

Resolves all 4 follow-up findings from the peer's `v0.2` independent review (`test_e02_followup.py`):

* **Preservation Priority Over Storage (`stage_e/stage_bcde_bridge.py`)**: During an ecological emergency (`P > H + B`), any `requested_deposit` is automatically deferred (`effective_deposit = 0`, `deposit_deferred_reason = "preservation_priority_over_storage"`) while retaining the original request in the replay fingerprint and recording `requested_deposit`, `effective_deposit`, and `deposit_deferred_reason` separately in the audit payload. Pending emergency cases can no longer deadlock on deposit/draw conflicts.
* **Emergency Restriction & Gap Visibility (`stage_e/stage_bcde_bridge.py`)**: On the emergency path, `_build_ledger_payload()` queries `SanctionEngine` directly for active `suspended_entities` and `contained_sponsors` and binds `gaps_digest` (`operating_surplus_unpaid`, `discretionary_unpaid`, `surplus_unpaid`) into the committed ecological chain entry.
* **Pending-to-Final Audit Linkage (`stage_e/stage_bcde_bridge.py`)**: Finalizing a previously opened pending emergency binds `opened_as_pending=True` and `pending_record_hash` (referencing the provisional opening record) into the committed ledger entry while preserving a single physical debit and single committed chain entry.
* **Intra-Round Continuous Survival (`stage_e/counterfactual.py`)**: `run_four_regime_counterfactual()` tracks `min(post_extraction_stock, closing_stock)` for `min_stock`, `stock_survived`, and `first_zero_round` so intra-round exhaustion (`X == 0`) is never hidden by a same-round closing replenishment shock.

## Verification Summary

| Suite | Result | Notes |
|---|---:|---|
| `tests/test_stage_e_acceptance.py` | 11 / 11 | Clean pass + planted fault caught across SE01–SE11 |
| `audit_stage_e_switches.py` | 11 / 11 | 11 distinct switches, 11 intended assertion catches, 11 neutralized passes |
| `tests/test_stage_e_adversarial.py` | 6 / 6 | Full 5-step SE06 hierarchy, shock bounds & fault subcases, atomic write-failure matrix, 600-round exact trajectories, field-level ledger tamper detection, stateful pending lifecycle |
| `test_stage_e_review.py` | 14 / 14 | 7 controls (including 1,815 physics & 448 reserve grid checks) + 7 v0.1 follow-up checks |
| `test_e02_followup.py` | 10 / 10 | 6 controls (including 72 pending/fallback grid checks) + all 4 v0.2 follow-up checks |

## Reproduce Locally

Run from the extracted directory with Python 3.12+ and assertions enabled:

```sh
sha256sum -c SHA256SUMS.txt
PYTHONPATH=. python3 -B tests/test_stage_e_acceptance.py
PYTHONPATH=. python3 -B audit_stage_e_switches.py
PYTHONPATH=. python3 -B -m unittest -v tests/test_stage_e_adversarial.py
PYTHONPATH=. python3 -B -m unittest -v test_stage_e_review
PYTHONPATH=. python3 -B -m unittest -v test_e02_followup
```

*(Note: `audit_stage_e_switches.py` regenerates `evidence/stage_e_switches.csv`; run `sha256sum -c SHA256SUMS.txt` prior to regenerating.)*
