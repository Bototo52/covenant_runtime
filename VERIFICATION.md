# Runtime Pilot v0.5.2 · Local verification

Verified on December 12, 2026 with Python 3.12.16, SQLite 3.53.1, FastAPI 0.141.1 and Pydantic 2.13.4.

| Check | Local result |
| --- | --- |
| v0.5.1 baseline with the four proposed tests | 66 passed. One old ledger constraint error and three unsupported storage-period keyword errors. |
| Patched v0.5.2 | 70 of 70 passed with no skips. |
| Demo | Three bond charges and one commons charge left two pool credits. The operator added five. All seven daily charges used the reserve. The child remained refused with zero arrears. |
| Earlier review policy after restart | A new one-hour notice qualified after two hours. The existing seven-day notice remained protected until its original deadline. |

## Migration evidence

The automated constraint regression reconstructs the four-kind v0.5.0 constraint and simulates an interruption before the version commit. The following additional local checks used temporary ledgers created by the archived v0.5.0 runtime and the supplied v0.5.1 runtime. They are separate from the 70 tests.

- For both ledgers, an injected interruption before the version write restored the original SQL dump. Reopening succeeded and preserved all pre-upgrade commons entries. SQLite integrity and foreign key checks passed.
- On the v0.5.0 ledger, three old bond receipts retained empty digest and payer fields. After upgrade, seven daily payments came from the new review reserve with zero arrears. The child remained refused until an explicit, reviewer-confirmed deletion at the deadline.
- On the v0.5.1 ledger, the first open used seven days. The old two-credit reserve remained at two. After reopening with a one-hour policy, the runtime denied deletion one second before the original deadline and allowed it at the deadline.

## Scope

The host must submit one unique storage receipt per billed period. More frequent distinct receipts can exhaust a reserve early. The pilot verifies the checkpoint digest and records payments. It relies on the host to provide storage.

The local checks cover the runtime pilot. Hosted GitHub Actions, the proposed v5.0.0 release and the wider Phase 1 stack were outside this run.

## Standalone repository preparation

The input archive was Earthling_Covenant_Runtime_Pilot_v0.5.2.zip with SHA-256 `e9cdf962ca1f9da77e0e7c92749c540afbb295f039b1ba8901905732be68d127`. All 17 entries in its original manifest verified. The runtime source, demo, dependencies and seven test modules are unchanged. The repository adds a local verifier, release notes and GitHub workflows. Its new manifest covers the standalone repository files other than the manifest itself.

The hosted release gate is recorded by GitHub Actions. A local run does not establish hosted success.
