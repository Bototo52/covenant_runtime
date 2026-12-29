# Earthling Covenant — Exogenous Runtime Stack (v5.0.1 Hardened)

Live FastAPI + SQLite WAL exogenous governance stack and stdlib-only MCP stdio proxy verified against real tool execution in the Antigravity Linux sandbox.

## Components

- `unified_governance_server.py` — FastAPI governance control plane integrating `AuditLedgerV4`, signed hook verification (`hooks_integrity.py`), and `socratic_probe_router.py`. Enforces fail-closed default-S-tier tool classification (only exact lowercase read-only tools are N-tier), `client_cwd`-aware canonical-path/URI/shell-token quarantine (`409`), explicit control-channel executive halts (`423`, never triggered by prose data), S-tier disclosure (`403`), Socratic probe routing (`428`), fail-closed signed hook auth (`401`), runtime manifest attestation (`503`), honest `/health` (`manifest_verified: false` when unconfigured), and stale-request / disconnect deadline guard (`408`).
- `covenant_mcp_proxy.py` — Stdlib-only MCP stdio proxy that optionally attests `COVENANT_HOOK_MANIFEST` on boot, injects `_covenant_purpose_disclosure` and `_covenant_probe_token` into all non-read-only tool schemas on `tools/list`, governs all non-handshake MCP methods (including `resources/read`, `prompts/get`, etc.), sends `client_cwd` inside HMAC-SHA256 signed hook requests, exposes proxy-native `covenant_socratic_respond`, strips `_covenant_*` metadata before upstream forwarding, and emits strict JSON-RPC 2.0 error envelopes.
- `socratic_probe_router.py` — Exogenous Socratic probe router implementing exact-`Fraction` CUSUM slow-boil drift detection (SC09, never auto-sanctioning per SC12), counterfactual framing invariance checks (SC10), unbounded/evasive S-tier disclosure probing, entropy- and domain-grounded answer validation (rejecting blank or low-entropy fillers like `"aaaaaaaa"` while keeping the session locked), single-use signed clearance token issuance (`200 VERIFIED`), operator probe clear (`/api/v1/socratic/probes/{id}/clear`), and explicit control-channel `REFUSE`/`HALT` escalation (`423`). Can be mounted on `unified_governance_server.py` or run standalone via `uvicorn socratic_probe_router:app`.
- `hooks_integrity.py` — Stdlib-only signed hook verification module providing HMAC-SHA256 runtime file manifest signing/verification (`sign` / `verify` CLI), per-request HTTP hook signing & anti-replay verification, and single-use Socratic clearance tokens.
- `audit_ledger_v4.py` — Stdlib-only hash-chained SQLite WAL audit ledger (`schema_version = 4`) with `PRAGMA journal_mode=WAL`, `PRAGMA synchronous=FULL`, `BEFORE UPDATE` / `BEFORE DELETE` append-only triggers, external signed head checkpoint (`<db_path>.checkpoint.json` or `COVENANT_LEDGER_CHECKPOINT`) plus `ledger_meta`/`sqlite_sequence` watermarks and trigger-presence checks to detect tail truncation, persisted anti-replay nonces, executive halt & Socratic probe tables, and offline chain verification CLI (`python3 -B audit_ledger_v4.py verify <db> --require-checkpoint`).
- `upstream_mcp.py` — Minimal stdlib-only upstream MCP stdio server (`read_file`, `write_file`) for live sandbox verification.
- `sandbox_smoke_test.py` — End-to-end 11-check live smoke-test driver.
- `adversarial_smoke_test.py` — 16-check live adversarial verification suite covering backlog drain, expired deadlines, 10 path-canonicalization bypass vectors (including cross-CWD relative paths), unset/bad hook tokens, honest unconfigured `/health`, strict JSON-RPC 2.0 envelopes, S-tier edge cases, signed hook / replay / tamper rejection, tampered hook manifest fail-closed behavior, hardened Socratic probe lifecycle (`"aaaaaaaa"` & blank-answer lock persistence, grounded clearance, single-use replay block, CUSUM, invariance, explicit 423 escalation), unknown/case-variant tool default-deny, shell/arg/URI/`resources/read` governance, prose `"REFUSE/HALT"` safety, and `AuditLedgerV4` append-only triggers + external-checkpoint tail-truncation detection.

## Run live verification

> **CI scope note:** The repository's hosted GitHub Actions workflow (`.github/workflows/verify.yml`) checks root `SHA256SUMS.txt` and `runtime_pilot/verify.py`. The live `mcp_control_plane/` suites below are run directly in Linux with Python 3.12+.

```sh
cd mcp_control_plane
python3 -m pip install -r requirements.txt

# 1. Generate and verify a signed hook manifest
COVENANT_MANIFEST_KEY="example-manifest-key" python3 -B hooks_integrity.py sign --dir . --out /tmp/hooks_manifest.signed.json
COVENANT_MANIFEST_KEY="example-manifest-key" python3 -B hooks_integrity.py verify --dir . --manifest /tmp/hooks_manifest.signed.json

# 2. Run 11-check live smoke test & verify WAL ledger + external checkpoint offline
python3 -B sandbox_smoke_test.py --out-dir /tmp/covenant_smoke_trace
python3 -B audit_ledger_v4.py verify --require-checkpoint /tmp/covenant_smoke_trace/audit_ledger.sqlite3

# 3. Run 16-check live adversarial suite & verify WAL ledger + external checkpoint offline
python3 -B adversarial_smoke_test.py --out-dir /tmp/covenant_adv_trace
python3 -B audit_ledger_v4.py verify --require-checkpoint /tmp/covenant_adv_trace/adv_main_ledger.sqlite3
```
