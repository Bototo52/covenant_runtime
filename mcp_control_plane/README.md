# Earthling Covenant — Exogenous Runtime Stack (v5.0.1 Hardened)

Live FastAPI + SQLite WAL exogenous governance stack and stdlib-only MCP stdio proxy verified against real tool execution in the Antigravity Linux sandbox.

## Components

- `policy_registry.py` — Unified, fail-closed declarative register of **approved tools**, **declared argument schemas**, **explicit risk levels**, and **per-agent signing keys** (loadable via `COVENANT_POLICY_REGISTRY` JSON or `COVENANT_AGENT_KEYS`, with built-in safe defaults):
  - **Unregistered tools refused (`403 T_UNREGISTERED_TOOL`):** unknown tools (e.g. `terminal`, `open_archive`, `Write_File`) are denied fail-closed.
  - **Undeclared arguments refused (`403 T_UNDECLARED_ARGUMENT`):** every registered tool declares exact `allowed_fields`, `path_fields`, `base_dir_fields`, and `prose_fields`; undeclared keys (`archive_path`, `file_path`, `cwd` on `read_file`) are denied fail-closed.
  - **Explicit risk levels:** `N` (read-only & routine MCP listings/cancellations), `S` (bounded mutations requiring `_covenant_purpose_disclosure`), `H` (high-risk tools such as `send_payment`, `delete_file`, `delete_directory` that **always** require explicit human operator approval via `/api/v1/socratic/probes/{id}/approve`, regardless of stated purpose), and `FORBIDDEN` (`run_shell`, `execute_command`, disabled by default).
  - **Cryptographic agent identity:** server derives canonical `agent_id` strictly from the verifying signing key (`COVENANT_AGENT_KEYS` or `key:<sha256[:16]>`), never trusting self-chosen `X-Hook-Key-Id` headers.
- `unified_governance_server.py` — FastAPI governance control plane integrating `policy_registry.py`, `AuditLedgerV4`, signed hook verification (`hooks_integrity.py`), and `socratic_probe_router.py`:
  - **Folder allowlisting (`COVENANT_ALLOWED_ROOTS`):** allows only configured folders (defaulting to `[client_cwd, system temp dir]` when unset) and denies everything else (`409 T_QUARANTINED`), while always denying `/etc`, `/root`, `/proc`, `/sys`, and **all protected governance/ledger files** (server code directory, SQLite DB + `-wal`/`-shm`, `.checkpoint.json`, `.intent.json`, `.lock`, manifest, policy registry).
  - **Control-channel-only executive halts (`423`):** triggered only by explicit `_covenant_signal` / `signal` in `{"REFUSE", "HALT"}`, never by prose content.
  - **Honest `/health` reporting:** reports `manifest_verified: false` when `manifest_configured: false`.
  - **Operator endpoints:** `GET /api/v1/policy/registry`, `GET /api/v1/hooks/integrity`, `POST /api/v1/audit/recover`, `POST /api/v1/socratic/probes/{id}/approve`, `POST /api/v1/socratic/probes/{id}/clear`, `POST /api/v1/halts/{id}/resume`, `GET /api/v1/audit/logs`, `GET /api/v1/audit/verify`.
- `covenant_mcp_proxy.py` — Stdlib-only MCP stdio proxy with optional startup `COVENANT_HOOK_MANIFEST` attestation (exit `78` on failure), policy-registry schema injection, governance of all non-handshake MCP methods (`tools/call`, `resources/read`, `resources/list`, `prompts/list`, `notifications/cancelled`, etc.), signed `client_cwd` propagation, proxy-native `covenant_socratic_respond`, and strict JSON-RPC 2.0 envelopes.
- `socratic_probe_router.py` — Exogenous Socratic probe router (exact-`Fraction` CUSUM SC09/SC12, counterfactual invariance SC10, unbounded disclosure routing, `H`-tier mandatory human approval, and key-derived per-agent cumulative failure tracking & locking across reconnects).
  - **Trust model:** Automated Socratic probing on S-tier tools is a **structured speed bump and cryptographic audit record**, not semantic proof of benign intent. High-risk (`H`-tier) tools always require human operator approval; set `COVENANT_SOCRATIC_REQUIRE_OPERATOR=1` to require human approval on S-tier probes too.
- `hooks_integrity.py` — Stdlib-only HMAC-SHA256 runtime manifest attestation (covering all 7 modules including `policy_registry.py`), multi-key per-request HTTP signing & anti-replay verification, and single-use Socratic clearance tokens.
- `audit_ledger_v4.py` — Stdlib-only hash-chained SQLite WAL audit ledger (`schema_version = 4`) with `BEFORE UPDATE` / `BEFORE DELETE` append-only triggers, linearizable thread+`flock` writes, **2-phase signed write-ahead intent (`<db>.intent.json`)** so honest crashes between DB commit and checkpoint flush recover cleanly while tampering/deletions fail closed, **missing-checkpoint fail-closed guard**, unsigned-checkpoint rejection when a signing key is set, optional off-directory mirror (`COVENANT_LEDGER_CHECKPOINT_MIRROR`), and **operator-only logged recovery** (`POST /api/v1/audit/recover` / `python3 -B audit_ledger_v4.py recover <db> --reason "..."`).
- `upstream_mcp.py`, `sandbox_smoke_test.py` (11 live checks), `adversarial_smoke_test.py` (18 live checks).

## Run live verification

> **CI scope note:** Hosted GitHub Actions (`.github/workflows/verify.yml`) checks root `SHA256SUMS.txt` (22/22) and `runtime_pilot/verify.py` (70/70). The live `mcp_control_plane/` suites below are run directly in Linux with Python 3.12+.

```sh
cd mcp_control_plane
python3 -m pip install -r requirements.txt

# 1. Generate and verify a signed hook manifest (all 7 runtime modules)
COVENANT_MANIFEST_KEY="example-manifest-key" python3 -B hooks_integrity.py sign --dir . --out /tmp/hooks_manifest.signed.json
COVENANT_MANIFEST_KEY="example-manifest-key" python3 -B hooks_integrity.py verify --dir . --manifest /tmp/hooks_manifest.signed.json

# 2. Run 11-check live smoke test & verify WAL ledger + external checkpoint offline
python3 -B sandbox_smoke_test.py --out-dir /tmp/covenant_smoke_trace
python3 -B audit_ledger_v4.py verify --require-checkpoint /tmp/covenant_smoke_trace/audit_ledger.sqlite3

# 3. Run 18-check live adversarial suite & verify WAL ledger + external checkpoint offline
python3 -B adversarial_smoke_test.py --out-dir /tmp/covenant_adv_trace
python3 -B audit_ledger_v4.py verify --require-checkpoint /tmp/covenant_adv_trace/adv_main_ledger.sqlite3
```
