# Empirical Validation & Reference Implementation Report (V2.7 / EC-TAS v1.5)

*Versioned technical specification and benchmark report. Every table below is generated programmatically from `covenant_commons_v2_7.py` (V2.7) and wrapped bit-for-bit by `ec_tas_server.py` (EC-TAS v1.5).*

---

## 1. Evidence Status & Interpretive Scope

* **Independent Reproduction Status:** All four `v2.4.1` benchmark tables and 28 model/server tests were independently reproduced. An independent rerun of `v2.6` reproduced all seven benchmark tables (Tables 1–7) and passed all 27 engine-level tests. On December 30, 2026 an AI reviewer (Claude) reproduced all eight `v2.7` tables byte for byte and passed all 36 server tests, including the 8 HTTP tests.
* **Server Status:** `EC-TAS v1.5` is for local demonstration only. It has no access controls, and its known issues are listed in `README.md`.
* **Restoration-Dominated Regime:** In the baseline calibration ($N = 50, c = 1.5, K = 1000, r = 0.15, \alpha = 0.20$), maximum natural logistic regrowth ($rK/4 = 37.5$ units/step) sits below aggregate population need ($N \cdot c = 75.0$ units/step) and $\alpha = 0.20 > r = 0.15$. Steady-state outcomes therefore depend on restoration finance rather than allocation rules alone.

---

## 2. Canonical Simulation Benchmarks (`python3 covenant_commons_v2_7.py`)

*All runs use 20 paired seeds (`seeds 0..19`), $N = 50$ initial agents, $T = 400$ steps, $K = 1000$, $S_0 = 800$, $r = 0.15$, $\alpha = 0.20$, $h_{\min} = 10.0$, $c = 1.5$.*

### Tables 1–7
Tables 1–7 remain bit-for-bit identical to V2.6 (with `enable_harm_audit=False` by default); full stdout provenance is captured in `canonical_output_v2_7.txt`.

### Table 8 — Relational Impact (Harm) Audit & Heterogeneity Trade-Off ($\zeta = 0.12, F_{\max} = 65$, 20 Seeds)

| Scenario | TPR | Total FPR | Reg Dep% | Cartel Share% |
| :--- | :---: | :---: | :---: | :---: |
| Control (Uniform) \| `harm_mult = 1.25` | n/a | 4.8% | 0.0% | n/a |
| `threshold_game` (5) \| `harm_mult = 1.25` | 100.0% | 4.3% | 0.0% | 18.0% |
| `split_cartel` (25, 4x) \| `harm_mult = 1.25` | 100.0% | 4.5% | 0.0% | 24.7% |
| Control Hetero ($\sigma = 0.4$) \| `harm_mult = 1.25` | n/a | 18.3% | 0.6% | n/a |
| Control Hetero ($\sigma = 0.4$) \| `harm_mult = 1.50` | n/a | 8.4% | 1.1% | n/a |
| Control Hetero ($\sigma = 0.6$) \| `harm_mult = 1.25` | n/a | 26.8% | 2.1% | n/a |
| Control Hetero ($\sigma = 0.6$) \| `harm_mult = 1.50` | n/a | 14.5% | 4.6% | n/a |

*Finding:* Referencing excess surplus draw against headcount rather than the bid median lifts `split_cartel` TPR from `12.7%` to `100.0%` (cutting cartel reserve share from `66.4%` to `24.7%`) and `threshold_game` TPR from `74.9%` to `100.0%` with zero FPR penalty on uniform controls (`4.8%`). Under persistent regular-agent income heterogeneity ($\sigma = 0.4\text{–}0.6$), `harm_mult = 1.25` functions as a progressive surplus cap—flagging higher-income regular agents while reducing baseline deprivation.

---

## 3. Exact Reproducibility Provenance

```bash
python3 covenant_commons_v2_7.py
pytest -v test_ec_tas_server.py
```
