# The Earthling Covenant — Stage F v0.25 & Stage G v0.2

**Status:** Certified & frozen baseline (21 December 2026).  
**Runtime:** Python 3.12+ (standard library only; zero external dependencies).  
**License:** MIT (`LICENSE`).

This folder and guide cover the certified **Stage G v0.2** durable host release built over unmodified, certified **Stage F v0.25** (Stages A–F). Both baselines cleared independent verification (Grok, 21 December 2026) with zero blocking findings.

> **Which status is current?** The `README.md` inside `earthling_covenant_stage_g_v0_2/` is historical. It describes Stage F v0.24.4 as an engineering candidate with Stage G on hold. It is kept unchanged because it is part of the checksummed release. For the current status, see [RELEASE_stage_g_v02.md](earthling_covenant_stage_g_v0_2/RELEASE_stage_g_v02.md).

---

## Repository Layout

The certified release package sits alongside Covenant Runtime v0.5.2 and is preserved byte-for-byte inside `earthling_covenant_stage_g_v0_2/` so its SHA-256 manifests and release checker can be verified directly from a fresh Git clone without interference from `.git/` or cross-platform line-ending conversions (protected by the package's own `.gitattributes`).

```text
.
├── STAGE_G.md                         # Stage G overview & verification guide (this file)
└── earthling_covenant_stage_g_v0_2/   # Unmodified certified release (969 files)
    ├── stage_a_kernel_v0_2_1.py       # Stage A kernel
    ├── stage_b/ … stage_e/            # Allocation, evidence vault, appeals, ecology
    ├── stage_f/                       # Stage F v0.25 constitutional governance engine
    ├── stage_g/                       # Stage G v0.2 durable host & referral controller
    ├── tests/                         # Unit, integration, acceptance & blocker suites
    ├── evidence/                      # Reproducible verification logs & oracle fixtures
    ├── RELEASE_stage_g_v02.md         # Stage G v0.2 release notes
    ├── SHA256SUMS.txt                 # Certified Stage F v0.25 manifest (947 entries)
    └── SHA256SUMS_stage_g.txt         # Certified Stage G v0.2 manifest (20 entries)
```

---

## Verification

```bash
cd earthling_covenant_stage_g_v0_2
export PYTHONPATH=.
export PYTHONDONTWRITEBYTECODE=1

# 1. Verify both SHA-256 manifests (967 entries) and 6/6 Stage F peer cases
python3 -B check_stage_g_release.py

# 2. Run Stage G unit, integration, and host-blocker suites (25/25)
python3 -B -m unittest -v \
  tests.test_stage_g_host_blockers \
  tests.test_stage_g_codec \
  tests.test_stage_g_storage_recovery \
  tests.test_stage_g_host \
  tests.test_stage_g_acceptance

# 3. Run Stage G blocking acceptance (11/11 clean, 13/13 planted faults caught)
python3 -B tests/test_stage_g_acceptance.py

# 4. Run Stage G switch audit (13/13 intended catches, 0 unused switches)
python3 -B audit_stage_g_switches.py

# 5. Run Stage F v0.25 Amendment 7 tests (8/8)
python3 -B -m unittest -v test_ruling1 test_spec
```

Optionally, compare against the certified Stage F archive byte for byte:

```bash
python3 -B check_stage_g_release.py /path/to/Stage_F_v025.zip
```
