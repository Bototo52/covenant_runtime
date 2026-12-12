Covenant Runtime v0.5.2 demonstrates SQLite-backed lineage accounting, selective erasure, refusal and funded checkpoint preservation for a local counter.

- Upgrades the v0.5.0 commons ledger in one transaction while retaining its original entries.
- Reserves one credit per full or partial storage period for new review notices. The default seven-day review reserves seven daily credits.
- Stores the earliest floor-review deletion time when notice is issued. Restarting with a shorter policy preserves the original deadline.

**Migration warning** — For v0.5.1 ledgers, set the first upgrade's review duration to honor all outstanding notices. The migration leaves existing reserves unchanged. Account for any funding gap and enforce receipt timing at the host.

The 70 tests and simulated demo cover the standalone runtime. Live tool calls, drift calibration and framework v5.0.0 are outside this release.
