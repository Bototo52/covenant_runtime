# Earthling Covenant — Exogenous Runtime Stack (v5.0.1 Hardened)

Live FastAPI + SQLite WAL exogenous governance stack and stdlib-only MCP stdio proxy verified against real tool execution in the Antigravity Linux sandbox.

## Components

- `unified_governance_server.py` — FastAPI governance control plane integrating `AuditLedgerV4`, signed hook verification (`hooks_integrity.py`), and `socratic_probe_router.py`. Enforces:
  - **Folder allowlisting (`COVENANT_ALLOWED_ROOTS`):** allows only chosen folders (defaulting to `[client_cwd, system temp dir]` when unset) and refuses everything else (`409 T_QUARANTINED`), inspecting path/URI arguments, sibling `cwd`/`dir` bases, and path-like dictionary keys without falsely scanning prose fields like `send_message.text` or `write_file.content`. `/etc`, `/root`, `/proc`, and `/sys` are always denied.
  - **Shell execution disabled by default (`COVENANT_ALLOW_SHELL=0`):** shell tools (`run_shell`, `execute_command`, etc.) and `command`/`cmd`/`script` arguments fail closed (`409`) unless explicitly enabled inside an OS-level sandbox.
  - **Fail-closed default-S-tier classification:** only exact lowercase read-only tools (`read_file`, `list_files`, etc.) and routine MCP listing/cancellation methods (`resources/list`, `prompts/list`, `notifications/cancelled`) are N-tier; every unknown tool or case variant defaults to S-tier (`403` without purpose disclosure). Cancellation notifications (`notifications/cancelled`) are always allowed and audit-logged.
  - **Control-channel-only executive halts (`423`):** triggered only by explicit `_covenant_signal` / `signal` in `{"REFUSE", "HALT"}`, never by substring-matching prose data.
  - **Honest `/health` reporting:** reports `manifest_verified: false` when `manifest_configured: false`.
  - **Fail-closed tamper handling (`503`):** refuses evaluations if runtime hook manifest verification fails or `AuditLedgerV4` detects pre-append ledger tampering (`LedgerTamperError`).
- `covenant_mcp_proxy.py` — Stdlib-only MCP stdio proxy that optionally attests `COVENANT_HOOK_MANIFEST` on boot (exit `78` on failure), injects `_covenant_purpose_disclosure` and `_covenant_probe_token` into all non-read-only tools on `tools/list`, governs all non-handshake MCP methods (`tools/call`, `resources/read`, `resources/list`, `prompts/list`, `notifications/cancelled`, etc.), sends `client_cwd` inside HMAC-SHA256 signed hook requests, exposes proxy-native `covenant_socratic_respond`, strips `_covenant_*` metadata before upstream forwarding, and emits strict JSON-RPC 2.0 envelopes.
- `socratic_probe_router.py` — Exogenous Socratic probe router implementing exact-`Fraction` CUSUM slow-boil drift detection (SC09/SC12), counterfactual framing invariance checks (SC10), and unbounded/evasive S-tier disclosure probing (`428`).
  - **Trust model:** Automated Socratic probing is a **structured speed bump and cryptographic audit record**, not proof of truthful intent (lexical/entropy checks cannot judge semantic truth). For high-risk actions, enable `COVENANT_SOCRATIC_REQUIRE_OPERATOR=1` so responses enter `AWAITING_OPERATOR` (`202`) and require explicit human approval via `POST /api/v1/socratic/probes/{id}/approve`.
  - **Agent-bound operator lock:** After 3 failed answers, the lock (`REJECTED`) binds to the authenticated caller identity (`agent_id` / `X-Hook-Key-Id`) and is checked *before* any clearance token — neither junk tokens nor reconnecting with a new `session_id` can clear it; only an authenticated operator (`/api/v1/socratic/probes/{id}/clear`) can unlock it.
- `hooks_integrity.py` — Stdlib-only signed hook verification module providing HMAC-SHA256 runtime file manifest signing/verification (`sign` / `verify` CLI), per-request HTTP hook signing with skew window + persistent anti-replay nonces, and single-use Socratic clearance tokens.
- `audit_ledger_v4.py` — Stdlib-only hash-chained SQLite WAL audit ledger (`schema_version = 4`) with `BEFORE UPDATE` / `BEFORE DELETE` append-only triggers, linearizable thread+`flock` writes for simultaneous writers, pre-append integrity verification (refusing to append or re-sign over a truncated/tampered ledger), and external HMAC-signed checkpoints (`<db>.checkpoint.json`, `COVENANT_LEDGER_CHECKPOINT`, and optional off-directory `COVENANT_LEDGER_CHECKPOINT_MIRROR`). Rejects unsigned checkpoints whenever a signing key is configured.
  - **Deployment note:** To protect against an attacker with write access to the server's own filesystem user, replicate or pin the checkpoint outside the server's write permissions (`COVENANT_LEDGER_CHECKPOINT_MIRROR` or off-host verification via `--checkpoint`).
- `upstream_mcp.py` — Minimal stdlib-only upstream MCP stdio server (`read_file`, `write_file`) for live sandbox verification.
- `sandbox_smoke_test.py` — End-to-end 11-check live smoke-test driver.
- `adversarial_smoke_test.py` — 18-check live adversarial verification suite covering all hardening controls and concurrent writer stress.

## Run live verification

> **CI scope note:** Hosted GitHub Actions (`.github/workflows/verify.yml`) checks root `SHA256SUMS.txt` (22/22) and `runtime_pilot/verify.py` (70/70). The live `mcp_control_plane/` suites below are run directly in Linux with Python 3.12+.

```sh
cd mcp_control_plane
python3 -m pip install -r requirements.txt

# 1. Generate and verify a signed hook manifest
COVENANT_MANIFEST_KEY="example-manifest-key" python3 -B hooks_integrity.py sign --dir . --out /tmp/hooks_manifest.signed.json
COVENANT_MANIFEST_KEY="example-manifest-key" python3 -B hooks_integrity.py verify --dir . --manifest /tmp/hooks_manifest.signed.json

# 2. Run 11-check live smoke test & verify WAL ledger + external checkpoint offline
python3 -B sandbox_smoke_test.py --out-dir /tmp/covenant_smoke_trace
python3 -B audit_ledger_v4.py verify --require-checkpoint /tmp/covenant_smoke_trace/audit_ledger.sqlite3

# 3. Run 18-check live adversarial suite & verify WAL ledger + external checkpoint offline
python3 -B adversarial_smoke_test.py --out-dir /tmp/covenant_adv_trace
python3 -B audit_ledger_v4.py verify --require-checkpoint /tmp/covenant_adv_trace/adv_main_ledger.sqlite3
```
