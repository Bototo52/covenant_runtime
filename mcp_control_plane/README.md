# Earthling Covenant — Live MCP Control Plane Candidate (v5.0.0 Hardened)

Live FastAPI + SQLite WAL governance control plane and stdlib-only MCP stdio proxy verified against real tool execution in the Antigravity sandbox.

## Components

- `unified_governance_server.py` — FastAPI governance control plane with hash-chained SQLite WAL audit ledger, executive halts, canonical-path quarantine (`409`), S-tier disclosure enforcement (`403`), fail-closed `COVENANT_HOOK_TOKEN` auth (`401`), and stale-request / disconnect deadline guard (`408`).
- `covenant_mcp_proxy.py` — Stdlib-only MCP stdio proxy that injects `_covenant_purpose_disclosure` into S-tier tool schemas on `tools/list`, attaches client `deadline_ts` on `tools/call` hook evaluations, strips `_covenant_*` metadata before upstream forwarding, and emits strictly compliant JSON-RPC 2.0 error envelopes.
- `upstream_mcp.py` — Minimal stdlib-only upstream MCP stdio server (`read_file`, `write_file`) for live sandbox verification.
- `sandbox_smoke_test.py` — End-to-end 11-check live smoke-test driver.
- `adversarial_smoke_test.py` — 9-check live adversarial verification suite (backlog drain, expired deadline, 9 path-canonicalization bypass vectors, unset/bad hook token, strict JSON-RPC 2.0 envelopes, and S-tier edge cases).

## Run live verification

```sh
cd mcp_control_plane
python3 -m pip install -r requirements.txt
python3 -B sandbox_smoke_test.py --out-dir /tmp/covenant_smoke_trace
python3 -B adversarial_smoke_test.py
```
