# Earthling Covenant — Exogenous Runtime Stack (v5.0.0 Hardened)

Live FastAPI + SQLite WAL exogenous governance stack and stdlib-only MCP stdio proxy verified against real tool execution in the Antigravity Linux sandbox.

## Components

- `unified_governance_server.py` — FastAPI governance control plane integrating `AuditLedgerV4`, signed hook verification (`hooks_integrity.py`), and `socratic_probe_router.py`, enforcing executive halts (`423`), canonical-path quarantine (`409`), S-tier disclosure (`403`), Socratic probe routing (`428`), fail-closed signed hook auth (`401`), runtime manifest attestation (`503`), and stale-request / disconnect deadline guard (`408`).
- `covenant_mcp_proxy.py` — Stdlib-only MCP stdio proxy that optionally attests `COVENANT_HOOK_MANIFEST` on boot, injects `_covenant_purpose_disclosure` and `_covenant_probe_token` into S-tier tool schemas on `tools/list`, exposes proxy-native `covenant_socratic_respond`, cryptographically signs every hook and Socratic request (HMAC-SHA256 + timestamp + 128-bit nonce), strips `_covenant_*` metadata before upstream forwarding, and emits strict JSON-RPC 2.0 error envelopes.
- `socratic_probe_router.py` — Exogenous Socratic probe router implementing exact-`Fraction` CUSUM slow-boil drift detection (SC09, never auto-sanctioning per SC12), counterfactual framing invariance checks (SC10), unbounded/evasive S-tier disclosure probing, single-use signed clearance token issuance (`200 VERIFIED`), inadequate-response rejection (`422`), and `REFUSE/HALT` escalation (`423`). Can be mounted on `unified_governance_server.py` or run standalone via `uvicorn socratic_probe_router:app`.
- `hooks_integrity.py` — Stdlib-only signed hook verification module providing HMAC-SHA256 runtime file manifest signing/verification (`sign` / `verify` CLI), per-request HTTP hook signing & anti-replay verification, and single-use Socratic clearance tokens.
- `audit_ledger_v4.py` — Stdlib-only hash-chained SQLite WAL audit ledger (`schema_version = 4`) with `PRAGMA journal_mode=WAL`, `PRAGMA synchronous=FULL`, `BEFORE UPDATE` / `BEFORE DELETE` append-only triggers, persisted anti-replay nonces, executive halt & Socratic probe tables, and offline chain verification CLI (`python3 -B audit_ledger_v4.py verify <db>`).
- `upstream_mcp.py` — Minimal stdlib-only upstream MCP stdio server (`read_file`, `write_file`) for live sandbox verification.
- `sandbox_smoke_test.py` — End-to-end 11-check live smoke-test driver.
- `adversarial_smoke_test.py` — 14-check live adversarial verification suite covering backlog drain, expired deadlines, 9 path-canonicalization bypass vectors, unset/bad hook tokens, strict JSON-RPC 2.0 envelopes, S-tier edge cases, signed hook / replay / tamper rejection, tampered hook manifest fail-closed behavior, full Socratic probe lifecycle (428 -> 422 -> clearance -> replay block + CUSUM + invariance + 423 escalation), and AuditLedgerV4 append-only triggers & offline tamper detection.

## Run live verification

```sh
cd mcp_control_plane
python3 -m pip install -r requirements.txt

# 1. Generate and verify a signed hook manifest
COVENANT_MANIFEST_KEY="example-manifest-key" python3 -B hooks_integrity.py sign --dir . --out /tmp/hooks_manifest.signed.json
COVENANT_MANIFEST_KEY="example-manifest-key" python3 -B hooks_integrity.py verify --dir . --manifest /tmp/hooks_manifest.signed.json

# 2. Run 11-check live smoke test & verify WAL ledger offline
python3 -B sandbox_smoke_test.py --out-dir /tmp/covenant_smoke_trace
python3 -B audit_ledger_v4.py verify /tmp/covenant_smoke_trace/audit_ledger.sqlite3

# 3. Run 14-check live adversarial suite & verify WAL ledger offline
python3 -B adversarial_smoke_test.py --out-dir /tmp/covenant_adv_trace
python3 -B audit_ledger_v4.py verify /tmp/covenant_adv_trace/adv_main_ledger.sqlite3
```
