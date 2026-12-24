# The Earthling Covenant: Stage G

**Current release:** Stage G v0.5 (SG08), certified and frozen 24 December 2026.
**Built over:** unmodified, certified Stage F v0.25 (Stages A–F).
**Runtime:** Python 3.12 or later, standard library only.
**License:** MIT (`LICENSE`).

| Release | What it adds | Folder | Status |
|---|---|---|---|
| **v0.5** | SG08: cautious regrowth estimates and outside replenishment of live stock. Includes SG07 (v0.4): continuing independence and anti-griefing | [`earthling_covenant_stage_g_v0_5/`](earthling_covenant_stage_g_v0_5/) | Certified 24 December 2026 |
| v0.3 | SG06: moving a holon to a new parent across sealed ledger epochs | [`earthling_covenant_stage_g_v0_3/`](earthling_covenant_stage_g_v0_3/) | Certified 23 December 2026 |
| v0.2 | SG01–SG05: durable storage, crash recovery and external referrals | [`earthling_covenant_stage_g_v0_2/`](earthling_covenant_stage_g_v0_2/) | Certified 21 December 2026 |

Each folder is a complete, unmodified release with its own checksums. v0.5 upgrades existing v0.2, v0.3 and v0.4 databases in place. Back up a database before upgrading it.

v0.4 has no folder of its own here. Its [release notes](earthling_covenant_stage_g_v0_5/RELEASE_stage_g_v04.md) and [SG07 contract](earthling_covenant_stage_g_v0_5/Stage_G_SG07_Contract_v04.md) are inside the v0.5 folder.

> **Which status is current?** The `README.md` inside each release folder is historical. It describes Stage F v0.24.4 as an engineering candidate with Stage G on hold. It is kept unchanged because it is part of the checksummed Stage F release. For the current status, see the [v0.5 release notes](earthling_covenant_stage_g_v0_5/RELEASE_stage_g_v05.md) and [SG08 contract](earthling_covenant_stage_g_v0_5/Stage_G_SG08_Contract_v05.md), the [v0.3 release notes](earthling_covenant_stage_g_v0_3/RELEASE_stage_g_v03.md) and [SG06 contract](earthling_covenant_stage_g_v0_3/Stage_G_SG06_Contract_v03.md), or the [v0.2 release notes](earthling_covenant_stage_g_v0_2/RELEASE_stage_g_v02.md).

## Reviews of v0.5

As recorded in the release notes:

- **Lane 1** reviewed the design and RC1–RC3, and contributed fixes.
- **Grok** independently verified RC3 with zero blocking findings. It had also verified an earlier feasibility proof, so this was not a review with no prior contact.

The certified basis is RC3 (archive SHA-256 `e50e6cc8640de89140a82317c832f53ccce0223bc2fdec297d65caa440abdeb1`).

## Known limits of v0.5

- Outside replenishment can go to live stock only. Replenishing a physical reserve directly is refused until a separate ruling.
- Databases created with the SG08 RC1 prerelease are refused. Only v0.2, v0.3 and v0.4 databases can be upgraded.

## Verify v0.5

```bash
cd earthling_covenant_stage_g_v0_5
export PYTHONPATH=.
export PYTHONDONTWRITEBYTECODE=1

# 1. Both SHA-256 manifests and 6/6 Stage F peer cases
python3 -B check_stage_g_release.py

# 2. Stage G tests (81/81)
python3 -B -m unittest \
  tests.test_stage_g_host_blockers \
  tests.test_stage_g_codec \
  tests.test_stage_g_storage_recovery \
  tests.test_stage_g_host \
  tests.test_stage_g_acceptance \
  tests.test_stage_g_sg06 \
  tests.test_stage_g_sg07 \
  tests.test_stage_g_sg08

# 3. Switch audit (72/72 intended catches, 0 unused switches)
python3 -B audit_stage_g_switches.py
```

## Reviews of v0.3

- **Claude** reviewed RC1–RC6, helped shape the contract and suggested fixes.
- **Grok** reviewed RC6 independently, covering all of SG06, with zero blocking findings.

The certified code and tests are identical to RC6 (archive SHA-256 `2d0fbb9027bdee57442d002e4e0f031d68989d3a5223633de522d44a832e1a2d`).

## Known limits of v0.3

- Creating a recognition log outside a handoff can reduce operating support without a warning.
- The protections apply only to changes made through the host.
- Edited amounts in old round reports, or a stock changed together with its stored digest, go undetected, as in v0.2.
- A handoff ends any affected order that is paused for an overdue review, and sends it for independent review.

SG07 (continuing independence and anti-griefing) and SG08 (regrowth and replenishment) are not part of v0.3. Both are in v0.5.

## Verify v0.3

```bash
cd earthling_covenant_stage_g_v0_3
export PYTHONPATH=.
export PYTHONDONTWRITEBYTECODE=1

# 1. Both SHA-256 manifests and 6/6 Stage F peer cases
python3 -B check_stage_g_release.py

# 2. Stage G tests (41/41)
python3 -B -m unittest -v \
  tests.test_stage_g_host_blockers \
  tests.test_stage_g_codec \
  tests.test_stage_g_storage_recovery \
  tests.test_stage_g_host \
  tests.test_stage_g_acceptance \
  tests.test_stage_g_sg06

# 3. Blocking acceptance (14/14 clean, 26/26 planted faults caught)
python3 -B tests/test_stage_g_acceptance.py

# 4. Switch audit (26/26 intended catches, 0 unused switches)
python3 -B audit_stage_g_switches.py

# 5. Stage F v0.25 Amendment 7 tests (8/8)
python3 -B -m unittest -v test_ruling1 test_spec

# 6. Randomized handoff histories (25 seeds, about a minute)
python3 -B evidence/sg06_rc6_soak.py . 0 25
```

## Verify v0.2

```bash
cd earthling_covenant_stage_g_v0_2
export PYTHONPATH=.
export PYTHONDONTWRITEBYTECODE=1

python3 -B check_stage_g_release.py
python3 -B -m unittest -v \
  tests.test_stage_g_host_blockers \
  tests.test_stage_g_codec \
  tests.test_stage_g_storage_recovery \
  tests.test_stage_g_host \
  tests.test_stage_g_acceptance          # 25/25
python3 -B tests/test_stage_g_acceptance.py   # 11/11 clean, 13/13 faults caught
python3 -B audit_stage_g_switches.py          # 13/13, 0 unused
python3 -B -m unittest -v test_ruling1 test_spec   # 8/8
```

To compare the Stage F files in any release with the certified archive byte for byte, pass its path: `python3 -B check_stage_g_release.py /path/to/Stage_F_v025.zip`.
