# Covenant Runtime v0.5.2

Covenant Runtime is a local SQLite pilot for the Earthly Covenant. It demonstrates how an agent can refuse work, retain a checkpoint through selective erasure and restart, and receive storage funding after its own bond runs out.

The example tool increments a counter. Its effect and the corresponding debit share one database transaction. No external agent, tool server or API key is required.

**Also in this repository:** the certified Stage G releases, v0.5 (current), v0.3 and v0.2, built over Stage F v0.25. See [STAGE_G.md](STAGE_G.md).

## Reproduce the checks

From the repository root on Linux with Python 3.11 or 3.12 and SQLite, run

```sh
sha256sum --strict -c SHA256SUMS.txt
python -m venv .venv
. .venv/bin/activate
python -m pip install -r runtime_pilot/requirements.txt
python -B runtime_pilot/verify.py
```

The verifier runs the demo and the 70 unit tests. It requires seven daily payments from the review reserve, zero outstanding arrears and a child that remains refused. It fails on skipped tests, expected failures or an unexpected test count.

For just the demo or the full test listing, run

```sh
cd runtime_pilot
python demo.py
python -m unittest discover -s . -v
```

## Release boundary

| Included in v0.5.2 | Evidence |
| --- | --- |
| Shared lineage budgets and spawn bonds | Local SQLite transactions and concurrent sibling tests |
| Refusal and selective erasure | Checkpoint digest, retained state and restart tests |
| Funded preservation and reviewed deletion | Seven simulated daily receipts and a stored deadline that survives a policy change |
| Local lockstep checks | A counter step outside its declared telemetry tolerance halts without a debit |

The runtime imports the Gate 3 evaluator and lockstep plan types. Their modules also contain HTTP components. This pilot starts no HTTP service. Its local telemetry checks provide no evidence about slow behavioral drift in live agents.

Causal Inheritance belongs in its own repository. The MCP proxy, governance hook, unified server and Socratic router are separate live-integration work. Neither Antigravity calibration nor framework v5.0.0 publication is part of this release.

## Upgrades

**Before opening a v0.5.1 ledger**, read the [migration instructions](runtime_pilot/README.md#upgrading-an-existing-ledger). The first v0.5.2 open backfills deadlines using the configured review duration. It preserves the existing reserve balances. The host must control billing frequency.

## GitHub release

A push to `main` runs [Verify runtime](.github/workflows/verify.yml) on Python 3.11 and 3.12. After it succeeds, run [Publish runtime v0.5.2](.github/workflows/publish.yml) from the Actions tab on `main`. That workflow requires a successful push run of `verify.yml` on the same commit. An existing tag stops publication. A successful publication creates the GitHub release with a source ZIP and SHA-256 checksum.

[Runtime guide](runtime_pilot/README.md) · [Local verification record](VERIFICATION.md) · [Release notes](RELEASE_NOTES.md)
