# Earthling Covenant — Exogenous Runtime Stack (v5.0.1 Experimental Pre-Release)

Live FastAPI + SQLite WAL exogenous governance control plane and stdlib-only MCP stdio proxy verified against real tool execution in the Antigravity Linux sandbox.

> **Scope & maturity:** `v5.0.1` is an **experimental pre-release** governance control plane and tamper-evident audit layer. Do not rely on it alone as a standalone OS security boundary — deploy it alongside container/OS filesystem and network isolation and configure the prerequisites listed under [Known Limits & Deployment Prerequisites](#known-limits--deployment-prerequisites).

## Components

- `policy_registry.py` — Unified, fail-closed declarative register of **approved tools**, **declared argument schemas**, **explicit risk levels**, and **per-agent signing keys** (loadable via `COVENANT_POLICY_REGISTRY` JSON or `COVENANT_AGENT_KEYS`, with built-in safe defaults):
  - **Unregistered tools refused (`403 T_UNREGISTERED_TOOL`):** unknown tools (e.g. `terminal`, `open_archive`, `Write_File`) are denied fail-closed on both `/api/v1/hooks/evaluate` and `/api/v1/socratic/probe`.
  - **Undeclared arguments refused (`403 T_UNDECLARED_ARGUMENT`):** every registered tool declares exact `allowed_fields`, `path_fields`, `base_dir_fields`, and `prose_fields`; standard MCP `_meta` objects and `_covenant_*` governance headers are permitted while undeclared keys (`archive_path`, `file_path`, `cwd` on `read_file`) are denied fail-closed.
  - **Explicit risk levels:** `N` (read-only & routine MCP listings/completions/cancellations, including `mcp:completion/complete`), `S` (bounded mutations requiring `_covenant_purpose_disclosure`), `H` (high-risk tools such as `send_payment`, `delete_file`, `delete_directory` that **always** require explicit human operator approval via `/api/v1/socratic/probes/{id}/approve`, regardless of stated purpose), and `FORBIDDEN` (`run_shell`, `execute_command`, disabled by default).
  - **Cryptographic agent identity:** server derives canonical `agent_id` strictly from the verifying signing key (`COVENANT_AGENT_KEYS` or `key:<sha256[:16]>`), never trusting self-chosen `X-Hook-Key-Id` headers or `session_id` names.
- `unified_governance_server.py` — FastAPI governance control plane integrating `policy_registry.py`, `AuditLedgerV4`, signed hook verification (`hooks_integrity.py`), and `socratic_probe_router.py`:
  - **Server-authoritative request fingerprinting (`400 T_ACTION_DIGEST_MISMATCH`):** computes `action_digest` on the server directly from `(tool_name, arguments)` (excluding only `_covenant_probe_token`) and refuses any client-supplied mismatch so an approval for one request cannot be reused on a different payload.
  - **Folder allowlisting & URI scheme quarantine (`409 T_QUARANTINED`):** rejects non-`file:` URI schemes (such as `http://169.254.169.254/...` and `fs:///...`), non-local `file://otherhost/...` authorities, and `file://` URIs carrying query (`?`) or fragment (`#`) suffixes; allows only configured `COVENANT_ALLOWED_ROOTS` folders while always denying `/etc`, `/root`, `/proc`, `/sys`, and **all protected governance/ledger files** (server code directory, SQLite DB + `-wal`/`-shm`, `.checkpoint.json`, `.intent.json`, `.lock`, manifest, policy registry).
  - **Control-channel-only executive halts (`423`):** triggered only by explicit `_covenant_signal` / `signal` in `{"REFUSE", "HALT"}`, never by prose content (e.g. saving this README containing `REFUSE/HALT`).
  - **Honest `/health` reporting:** reports `manifest_verified: false` when `manifest_configured: false`.
  - **Operator endpoints:** `GET /api/v1/policy/registry`, `GET /api/v1/hooks/integrity`, `POST /api/v1/audit/recover`, `GET /api/v1/socratic/probes/{id}`, `POST /api/v1/socratic/probes/{id}/approve`, `POST /api/v1/socratic/probes/{id}/clear`, `POST /api/v1/halts/{id}/resume`, `GET /api/v1/audit/logs`, `GET /api/v1/audit/verify`.
- `covenant_mcp_proxy.py` — Stdlib-only MCP stdio proxy with optional startup `COVENANT_HOOK_MANIFEST` attestation (exit `78` on failure), policy-registry schema injection, governance of all non-handshake MCP methods (`tools/call`, `resources/read`, `resources/list`, `prompts/list`, `completion/complete`, `notifications/cancelled`, etc.), malformed non-object `arguments` validation (`-32602` Invalid Params without crashing), signed `client_cwd` propagation, proxy-native `covenant_socratic_respond`, and strict JSON-RPC 2.0 envelopes.
- `socratic_probe_router.py` — Exogenous Socratic probe router (exact-`Fraction` CUSUM SC09/SC12, counterfactual invariance SC10, unbounded disclosure routing, `H`-tier mandatory human approval, full `request_payload` visibility on operator GET/approve/audit records, atomic race-safe single-use clearance consumption, and strict agent-key-only probe ownership returning `403 T_PROBE_OWNER_MISMATCH` if another agent attempts to answer).
  - **Trust model:** Automated Socratic probing on S-tier tools is a **structured speed bump and cryptographic audit record**, not semantic proof of benign intent. High-risk (`H`-tier) tools always require human operator approval; set `COVENANT_SOCRATIC_REQUIRE_OPERATOR=1` to require human approval on S-tier probes too.
- `hooks_integrity.py` — Stdlib-only HMAC-SHA256 runtime manifest attestation (covering all 7 modules including `policy_registry.py`), multi-key per-request HTTP signing & anti-replay verification, and single-use Socratic clearance tokens.
- `audit_ledger_v4.py` — Stdlib-only hash-chained SQLite WAL audit ledger (`schema_version = 4`) with `BEFORE UPDATE` / `BEFORE DELETE` append-only triggers, linearizable thread+`flock` writes, **2-phase signed write-ahead intent (`<db>.intent.json`)** that stays armed until both primary and mirror checkpoints flush (so honest crashes before either primary or mirror checkpoint recover cleanly while tampering/deletions fail closed), **missing-checkpoint fail-closed guard**, unsigned-checkpoint rejection when a signing key is set, optional off-directory mirror (`COVENANT_LEDGER_CHECKPOINT_MIRROR`), and **operator-only logged recovery** (`POST /api/v1/audit/recover` / `python3 -B audit_ledger_v4.py recover <db> --reason "..."`) that compares against the last signed checkpoint/mirror, records exact `missing_entries` & `expected_checkpoint_seq` in `OPERATOR_RECOVERY`, and causes `verify` to persistently report `data_loss_recorded` and `missing_entries_recorded`.
- `upstream_mcp.py`, `sandbox_smoke_test.py` (11 live checks), `adversarial_smoke_test.py` (20 live checks).

## Known Limits & Deployment Prerequisites

1. **Unconfigured `COVENANT_ALLOWED_ROOTS` trusts `client_cwd`:** When `COVENANT_ALLOWED_ROOTS` is unset, the server defaults to allowing `[client_cwd, system temp dir]`. A client holding a valid signing key can therefore claim an arbitrary folder such as `/var` as its `client_cwd` and read files under `/var/log` (outside the hardcoded `/etc`, `/root`, `/proc`, `/sys`, and protected-governance blocks). **Always set `COVENANT_ALLOWED_ROOTS` explicitly** to your workspace path(s) in any real deployment.
2. **Without an off-host mirror, whole-file rollback is undetected:** If an attacker with full filesystem write access replaces both the SQLite ledger and its local `.checkpoint.json` together with an older consistent snapshot (deleting newer entries from both), offline verification still passes unless an external/off-host signed mirror (`COVENANT_LEDGER_CHECKPOINT_MIRROR` or out-of-band checkpoint store) is configured outside the attacker's write boundary.
3. **Without separate per-agent keys, all agents share one identity:** If `COVENANT_AGENT_KEYS` (or per-agent keys in `COVENANT_POLICY_REGISTRY`) is not configured and every agent uses the single fallback `COVENANT_HOOK_SIGNING_KEY`, the server maps all clients to the same key-derived `agent_id` — meaning one agent locking itself stops every client sharing that key. Provision distinct keys per agent for multi-agent isolation.
4. **Upgrading from v5.0.0 ledgers:** `v5.0.1` refuses to append to a non-empty ledger created by `v5.0.0` (which has no signed external checkpoint) until an operator runs `recover` once (`POST /api/v1/audit/recover` or `python3 -B audit_ledger_v4.py recover <db> --reason "..."`). Recovery re-anchors the checkpoint and succeeds, and permanently marks the ledger (`data_loss_recorded: true`) as having had no prior signed checkpoint before the recovery point.
5. **Privacy & permanent audit payloads:** The ledger and probe tables store the full sanitized contents of requests that require a probe or human approval (so operators can review what they are approving), and ledger rows are append-only and meant to be permanent. **Do not pass passwords, API keys, secrets, or sensitive personal data in governed tool arguments.**
6. **Control plane, not an OS sandbox:** `v5.0.1` enforces tool/argument registration, path/URI policy, human approval gates, and hash-chained auditing at the MCP boundary. Upstream tools themselves must still be constrained by OS/container isolation (least-privilege UID, read-only mounts, network egress filters, and shell disabled by default).

## Run live verification

> **CI scope note:** Hosted GitHub Actions (`.github/workflows/verify_packages.yml`) runs `sandbox_smoke_test.py`, `adversarial_smoke_test.py` and checkpoint verification of their saved ledgers on every pull request and every change to `main`. Before v5.0.1 was released, these suites were run locally only.

```sh
cd mcp_control_plane
python3 -m pip install -r requirements.txt

# 1. Generate and verify a signed hook manifest (all 7 runtime modules)
COVENANT_MANIFEST_KEY="example-manifest-key" python3 -B hooks_integrity.py sign --dir . --out /tmp/hooks_manifest.signed.json
COVENANT_MANIFEST_KEY="example-manifest-key" python3 -B hooks_integrity.py verify --dir . --manifest /tmp/hooks_manifest.signed.json

# 2. Run 11-check live smoke test & verify WAL ledger + external checkpoint offline
python3 -B sandbox_smoke_test.py --out-dir /tmp/covenant_smoke_trace
python3 -B audit_ledger_v4.py verify --require-checkpoint /tmp/covenant_smoke_trace/audit_ledger.sqlite3

# 3. Run 20-check live adversarial suite & verify WAL ledger + external checkpoint offline
python3 -B adversarial_smoke_test.py --out-dir /tmp/covenant_adv_trace
python3 -B audit_ledger_v4.py verify --require-checkpoint /tmp/covenant_adv_trace/adv_main_ledger.sqlite3
```
