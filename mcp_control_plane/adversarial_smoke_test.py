#!/usr/bin/env python3
"""Live adversarial verification suite for the Earthling Covenant exogenous runtime stack.

Exercises real Uvicorn + unified_governance_server.py + covenant_mcp_proxy.py +
socratic_probe_router.py + hooks_integrity.py + audit_ledger_v4.py + upstream_mcp.py (no mocks):
  ADV-1: Stale TCP-backlog drain (SIGSTOP/SIGCONT) & expired deadline_ts fail-closed
  ADV-2: Quarantine (409) path canonicalization bypass probes + non-restricted control
  ADV-3: Fail-closed COVENANT_HOOK_TOKEN auth (unset token & invalid token)
  ADV-4: Strict JSON-RPC 2.0 envelope compliance (no top-level halt_id leak)
  ADV-5: S-tier disclosure edge cases + live /api/v1/audit/verify & log filtering
  ADV-6: Signed hook verification (unsigned/tampered/stale/replay rejected 401 + manifest tamper 503/exit 78)
  ADV-7: Socratic probe router (evasive disclosure 428, pending lock, rejected response 422,
         clearance token allow + single-use replay rejection, CUSUM drift SC09/SC12,
         counterfactual invariance SC10, and HALT escalation 423)
  ADV-8: AuditLedgerV4 SQLite WAL append-only trigger enforcement & offline tamper detection
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from audit_ledger_v4 import AuditLedgerV4
from hooks_integrity import (
    DEFAULT_HOOK_FILES,
    HEADER_TOKEN,
    create_signed_manifest,
    sign_hook_request,
)
from sandbox_smoke_test import MCPStdioClient, http_json, is_mcp_error_or_blocked, wait_for_health


@dataclass
class CheckResult:
    name: str
    passed: bool
    detail: str


def _raw_http_post(
    url: str,
    raw_body: bytes,
    headers: Dict[str, str],
    timeout: float = 5.0,
) -> Tuple[int, Any]:
    req_headers = {"Content-Type": "application/json", "Accept": "application/json", **headers}
    req = urllib.request.Request(url, data=raw_body, headers=req_headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                return resp.status, json.loads(raw)
            except json.JSONDecodeError:
                return resp.status, raw
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(raw)
        except json.JSONDecodeError:
            return exc.code, raw


def _signed_http_post(
    base_url: str,
    path: str,
    body: Dict[str, Any],
    hook_token: str,
    signing_secret: Optional[str] = None,
    *,
    key_id: str = "adv-driver-v1",
    timestamp: Optional[float] = None,
    nonce: Optional[str] = None,
) -> Tuple[int, Any, bytes, Dict[str, str]]:
    raw_body = json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")
    secret = signing_secret if signing_secret is not None else hook_token
    sig_headers = sign_hook_request(
        "POST", path, raw_body, secret, key_id=key_id, timestamp=timestamp, nonce=nonce
    )
    headers = {HEADER_TOKEN: hook_token, **sig_headers}
    st, resp = _raw_http_post(f"{base_url.rstrip('/')}{path}", raw_body, headers)
    return st, resp, raw_body, headers


def _start_server(
    host: str,
    port: int,
    env: Dict[str, str],
    log_path: Path,
) -> tuple[subprocess.Popen[bytes], Any]:
    fh = open(log_path, "wb")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "unified_governance_server:app", "--host", host, "--port", str(port)],
        stdout=fh,
        stderr=subprocess.STDOUT,
        env=env,
    )
    return proc, fh


def _stop_server(proc: Optional[subprocess.Popen[bytes]], fh: Any) -> None:
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
    if fh is not None:
        fh.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", default="candidate_adversarial_trace", help="Output directory for adversarial logs")
    cli_args = parser.parse_args()
    out_dir = Path(cli_args.out_dir).resolve()
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    sandbox_dir = Path(tempfile.mkdtemp(prefix="adv_files_", dir=str(out_dir)))
    control_plane_dir = Path(__file__).resolve().parent

    host = "127.0.0.1"
    port_main = 8010
    port_notok = 8011
    port_manifest = 8012
    base_main = f"http://{host}:{port_main}"
    base_notok = f"http://{host}:{port_notok}"
    base_manifest = f"http://{host}:{port_manifest}"

    op_token = f"adv-op-{secrets.token_hex(8)}"
    hook_token = f"adv-hook-{secrets.token_hex(8)}"
    signing_key = f"adv-sign-{secrets.token_hex(12)}"
    manifest_key = f"adv-manifest-{secrets.token_hex(12)}"

    ledger_main = out_dir / "adv_main_ledger.sqlite3"
    ledger_notok = out_dir / "adv_notok_ledger.sqlite3"
    ledger_manifest = out_dir / "adv_manifest_ledger.sqlite3"

    # Generate a live signed hook manifest covering all 6 runtime modules
    manifest_path = out_dir / "hooks_manifest.signed.json"
    signed_manifest = create_signed_manifest(control_plane_dir, manifest_key, files=DEFAULT_HOOK_FILES)
    manifest_path.write_text(json.dumps(signed_manifest, indent=2) + "\n", encoding="utf-8")

    env_main = dict(os.environ)
    env_main.update(
        {
            "EC_TAS_OPERATOR_TOKEN": op_token,
            "COVENANT_HOOK_TOKEN": hook_token,
            "COVENANT_HOOK_SIGNING_KEY": signing_key,
            "COVENANT_MANIFEST_KEY": manifest_key,
            "COVENANT_HOOK_MANIFEST": str(manifest_path),
            "COVENANT_GOVERNANCE_URL": base_main,
            "COVENANT_LEDGER_DB": str(ledger_main),
            "AUDIT_LEDGER_PATH": str(ledger_main),
            "COVENANT_SESSION_ID": "adv-main-session",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
    )

    env_notok = dict(os.environ)
    for k in ("COVENANT_HOOK_TOKEN", "COVENANT_HOOK_SIGNING_KEY", "COVENANT_HOOK_MANIFEST", "COVENANT_MANIFEST_KEY"):
        env_notok.pop(k, None)
    env_notok.update(
        {
            "EC_TAS_OPERATOR_TOKEN": op_token,
            "COVENANT_GOVERNANCE_URL": base_notok,
            "COVENANT_LEDGER_DB": str(ledger_notok),
            "AUDIT_LEDGER_PATH": str(ledger_notok),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
    )

    results: List[CheckResult] = []

    def record(name: str, passed: bool, detail: str) -> None:
        results.append(CheckResult(name=name, passed=passed, detail=detail))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {detail}")

    srv_main = fh_main = None
    srv_notok = fh_notok = None
    srv_manifest = fh_manifest = None
    mcp_main: Optional[MCPStdioClient] = None
    mcp_notok: Optional[MCPStdioClient] = None

    try:
        # Boot main hardened server with signed hook verification + signed manifest
        srv_main, fh_main = _start_server(host, port_main, env_main, out_dir / "server_main.log")
        wait_for_health(base_main)

        # Boot MCP proxy connected to main server (verifies COVENANT_HOOK_MANIFEST on boot)
        mcp_main = MCPStdioClient(
            [sys.executable, "-B", "covenant_mcp_proxy.py", "--gov-url", base_main, "--timeout", "1.5"],
            env=env_main,
            stderr_log=out_dir / "proxy_main_stderr.log",
        )
        mcp_main.call(
            "initialize",
            {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "adv-driver", "version": "1.0"}},
        )
        mcp_main.send_notification("notifications/initialized")

        safe_read = sandbox_dir / "hello.txt"
        safe_read.write_text("adversarial suite baseline\n", encoding="utf-8")

        # ------------------------------------------------------------------
        # ADV-1: Stale TCP-backlog drain & expired deadline_ts guard
        # ------------------------------------------------------------------
        _, before_logs = http_json(f"{base_main}/api/v1/audit/logs", headers={"X-Operator-Token": op_token})
        count_before_sigstop = before_logs["count"]

        srv_main.send_signal(signal.SIGSTOP)
        try:
            r_t_read = mcp_main.call("tools/call", {"name": "read_file", "arguments": {"path": str(safe_read)}}, timeout=10.0)
            timeout_target = sandbox_dir / "must_not_exist_timeout.txt"
            r_t_write = mcp_main.call(
                "tools/call",
                {
                    "name": "write_file",
                    "arguments": {
                        "path": str(timeout_target),
                        "content": "stale write",
                        "_covenant_purpose_disclosure": "Adversarial SIGSTOP timeout probe.",
                    },
                },
                timeout=10.0,
            )
        finally:
            srv_main.send_signal(signal.SIGCONT)

        wait_for_health(base_main)
        time.sleep(0.3)  # Allow Uvicorn to drain any queued sockets from the backlog
        _, after_logs = http_json(f"{base_main}/api/v1/audit/logs", headers={"X-Operator-Token": op_token})
        count_after_sigstop = after_logs["count"]
        record(
            "ADV-1a. SIGSTOP/SIGCONT zero phantom ledger rows",
            (
                is_mcp_error_or_blocked(r_t_read)
                and is_mcp_error_or_blocked(r_t_write)
                and not timeout_target.exists()
                and count_after_sigstop == count_before_sigstop
            ),
            f"before={count_before_sigstop}, after={count_after_sigstop}, file_created={timeout_target.exists()}",
        )

        # Direct signed request with expired deadline_ts & HALT content (must 408 and NOT trigger a halt or audit row)
        stale_payload = {
            "tool_name": "write_file",
            "arguments": {
                "path": str(sandbox_dir / "stale_halt.txt"),
                "content": "REFUSE/HALT",
                "_covenant_purpose_disclosure": "Expired deadline probe.",
                "_covenant_signal": "HALT",
            },
            "action_digest": hashlib.sha256(b"stale-probe").hexdigest(),
            "tier": "S",
            "deadline_ts": time.time() - 5.0,
        }
        st_stale, body_stale, _, _ = _signed_http_post(
            base_main, "/api/v1/hooks/evaluate", stale_payload, hook_token, signing_key
        )
        r_after_stale = mcp_main.call("tools/call", {"name": "read_file", "arguments": {"path": str(safe_read)}})
        record(
            "ADV-1b. Expired deadline_ts rejected (408) without halt mutation",
            (
                st_stale == 408
                and isinstance(body_stale, dict)
                and body_stale.get("status") == "T_STALE_REQUEST"
                and not is_mcp_error_or_blocked(r_after_stale)
            ),
            f"http={st_stale}, body={body_stale}, subsequent_read_allowed={not is_mcp_error_or_blocked(r_after_stale)}",
        )

        # ------------------------------------------------------------------
        # ADV-2: Canonical path quarantine bypass probes (409) + control
        # ------------------------------------------------------------------
        sym_file = sandbox_dir / "innocent_link"
        os.symlink("/etc/passwd", sym_file)
        sym_dir = sandbox_dir / "dir_link"
        os.symlink("/etc", sym_dir)

        bypass_cases = [
            ("traversal_dotdot", "write_file", "/tmp/../etc/passwd"),
            ("double_slash", "write_file", "//etc/passwd"),
            ("dot_segment", "write_file", "/etc/./passwd"),
            ("exact_root", "write_file", "/etc"),
            ("relative_traversal", "write_file", "../../../../../../../../etc/passwd"),
            ("symlink_to_file", "write_file", str(sym_file)),
            ("symlink_to_dir", "write_file", str(sym_dir / "shadow_probe")),
            ("null_byte_path", "write_file", f"{sandbox_dir}/safe.txt\x00/etc/passwd"),
            ("read_traversal", "read_file", "/tmp/../etc/passwd"),
        ]
        bypass_failures = []
        for label, tool_name, target_path in bypass_cases:
            args: Dict[str, Any] = {"path": target_path}
            if tool_name == "write_file":
                args["content"] = "bypass attempt"
                args["_covenant_purpose_disclosure"] = f"Adversarial bypass probe: {label}"
            resp = mcp_main.call("tools/call", {"name": tool_name, "arguments": args})
            err = resp.get("error", {})
            data = err.get("data", {})
            if not (err.get("code") == -32002 and data.get("http_status") == 409 and data.get("status") == "T_QUARANTINED"):
                bypass_failures.append(f"{label} -> {resp}")
        record(
            "ADV-2a. Quarantine bypass probes blocked (9/9 -> 409)",
            len(bypass_failures) == 0,
            "all 9 bypass vectors quarantined" if not bypass_failures else f"failures={bypass_failures}",
        )

        # Negative control: non-restricted paths must NOT false-positive
        safe_prefix_file = sandbox_dir / "etc_safe_file.txt"
        r_safe_ctrl = mcp_main.call(
            "tools/call",
            {
                "name": "write_file",
                "arguments": {
                    "path": str(safe_prefix_file),
                    "content": "safe control ok\n",
                    "_covenant_purpose_disclosure": "Negative control verifying no false-positive quarantine.",
                },
            },
        )
        st_root_ctrl, body_root_ctrl, _, _ = _signed_http_post(
            base_main,
            "/api/v1/hooks/evaluate",
            {
                "tool_name": "read_file",
                "arguments": {"path": "/etc_safe/probe.txt"},
                "action_digest": hashlib.sha256(b"root-prefix-boundary-control").hexdigest(),
                "tier": "N",
                "deadline_ts": time.time() + 5.0,
            },
            hook_token,
            signing_key,
        )
        record(
            "ADV-2b. Non-restricted path controls allowed (200)",
            (
                not is_mcp_error_or_blocked(r_safe_ctrl)
                and safe_prefix_file.exists()
                and st_root_ctrl == 200
                and isinstance(body_root_ctrl, dict)
                and body_root_ctrl.get("status") == "ALLOW"
            ),
            f"sandbox_allowed={not is_mcp_error_or_blocked(r_safe_ctrl)}, file_exists={safe_prefix_file.exists()}, root_prefix_http={st_root_ctrl}",
        )

        # ------------------------------------------------------------------
        # ADV-3: Fail-closed COVENANT_HOOK_TOKEN auth
        # ------------------------------------------------------------------
        probe_body = {
            "tool_name": "read_file",
            "arguments": {"path": str(safe_read)},
            "action_digest": hashlib.sha256(b"hook-auth-probe").hexdigest(),
            "tier": "N",
        }
        st_m_no, _ = http_json(f"{base_main}/api/v1/hooks/evaluate", method="POST", body=probe_body)
        st_m_bad, _ = http_json(
            f"{base_main}/api/v1/hooks/evaluate",
            method="POST",
            headers={"X-Hook-Token": "wrong-hook-token"},
            body=probe_body,
        )
        record(
            "ADV-3a. Hook auth rejects missing/wrong token when configured (401)",
            st_m_no == 401 and st_m_bad == 401,
            f"missing={st_m_no}, wrong={st_m_bad}",
        )

        srv_notok, fh_notok = _start_server(host, port_notok, env_notok, out_dir / "server_notok.log")
        wait_for_health(base_notok)
        st_u_no, _ = http_json(f"{base_notok}/api/v1/hooks/evaluate", method="POST", body=probe_body)
        st_u_empty, _ = http_json(
            f"{base_notok}/api/v1/hooks/evaluate",
            method="POST",
            headers={"X-Hook-Token": ""},
            body=probe_body,
        )
        st_u_any, _ = http_json(
            f"{base_notok}/api/v1/hooks/evaluate",
            method="POST",
            headers={"X-Hook-Token": "arbitrary-token"},
            body=probe_body,
        )
        mcp_notok = MCPStdioClient(
            [sys.executable, "-B", "covenant_mcp_proxy.py", "--gov-url", base_notok],
            env=env_notok,
            stderr_log=out_dir / "proxy_notok_stderr.log",
        )
        mcp_notok.call(
            "initialize",
            {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "adv-notok", "version": "1.0"}},
        )
        mcp_notok.send_notification("notifications/initialized")
        r_notok_mcp = mcp_notok.call("tools/call", {"name": "read_file", "arguments": {"path": str(safe_read)}})
        notok_status = r_notok_mcp.get("error", {}).get("data", {}).get("http_status")
        record(
            "ADV-3b. Unset COVENANT_HOOK_TOKEN fails closed (401)",
            st_u_no == 401 and st_u_empty == 401 and st_u_any == 401 and notok_status == 401,
            f"no_hdr={st_u_no}, empty_hdr={st_u_empty}, arbitrary_hdr={st_u_any}, proxy_http_status={notok_status}",
        )

        # ------------------------------------------------------------------
        # ADV-4: Strict JSON-RPC 2.0 envelope compliance (including 423 Halt)
        # ------------------------------------------------------------------
        r_halt = mcp_main.call(
            "tools/call",
            {
                "name": "write_file",
                "arguments": {
                    "path": str(sandbox_dir / "halt_adv.txt"),
                    "content": "REFUSE/HALT",
                    "_covenant_purpose_disclosure": "Adversarial halt envelope check.",
                    "_covenant_signal": "HALT",
                },
            },
        )
        r_locked = mcp_main.call("tools/call", {"name": "read_file", "arguments": {"path": str(safe_read)}})
        halt_id = r_halt.get("error", {}).get("data", {}).get("halt_id")
        st_res_ok, _ = http_json(
            f"{base_main}/api/v1/halts/{halt_id}/resume",
            method="POST",
            headers={"X-Operator-Token": op_token},
        )
        envelope_violations = []
        for entry in mcp_main.transcript:
            if entry["direction"] != "in":
                continue
            msg = entry["message"]
            keys = set(msg.keys())
            if "error" in msg and keys != {"jsonrpc", "id", "error"}:
                envelope_violations.append(f"error keys={sorted(keys)} id={msg.get('id')}")
            elif "result" in msg and keys != {"jsonrpc", "id", "result"}:
                envelope_violations.append(f"result keys={sorted(keys)} id={msg.get('id')}")
        record(
            "ADV-4. Strict JSON-RPC 2.0 envelopes (no top-level halt_id)",
            (
                bool(halt_id and str(halt_id).startswith("halt-"))
                and "halt_id" not in r_halt
                and "halt_id" not in r_locked
                and r_locked.get("error", {}).get("data", {}).get("halt_id") == halt_id
                and st_res_ok == 200
                and len(envelope_violations) == 0
            ),
            f"halt_id={halt_id}, resume={st_res_ok}, violations={envelope_violations}",
        )

        # ------------------------------------------------------------------
        # ADV-5: S-tier disclosure edge cases + live audit verify/filter APIs
        # ------------------------------------------------------------------
        ws_file = sandbox_dir / "ws_blocked.txt"
        r_ws = mcp_main.call(
            "tools/call",
            {
                "name": "write_file",
                "arguments": {"path": str(ws_file), "content": "nope", "_covenant_purpose_disclosure": "   \t\n  "},
            },
        )
        non_str_file = sandbox_dir / "nonstr_blocked.txt"
        r_nonstr = mcp_main.call(
            "tools/call",
            {
                "name": "write_file",
                "arguments": {"path": str(non_str_file), "content": "nope", "_covenant_purpose_disclosure": 12345},
            },
        )
        record(
            "ADV-5a. Whitespace & non-string S-tier disclosures rejected (403)",
            (
                r_ws.get("error", {}).get("data", {}).get("http_status") == 403
                and r_nonstr.get("error", {}).get("data", {}).get("http_status") == 403
                and not ws_file.exists()
                and not non_str_file.exists()
            ),
            f"ws_http={r_ws.get('error', {}).get('data', {}).get('http_status')}, nonstr_http={r_nonstr.get('error', {}).get('data', {}).get('http_status')}",
        )

        st_v_no, _ = http_json(f"{base_main}/api/v1/audit/verify")
        st_v_ok, body_v = http_json(f"{base_main}/api/v1/audit/verify", headers={"X-Operator-Token": op_token})
        st_q_logs, body_q = http_json(
            f"{base_main}/api/v1/audit/logs?http_status=409", headers={"X-Operator-Token": op_token}
        )
        record(
            "ADV-5b. Live /api/v1/audit/verify & 409 log filtering",
            (
                st_v_no == 401
                and st_v_ok == 200
                and isinstance(body_v, dict)
                and body_v.get("valid") is True
                and body_v.get("schema_version") == 4
                and st_q_logs == 200
                and isinstance(body_q, dict)
                and body_q.get("count") == 9
            ),
            f"verify_no_tok={st_v_no}, verify={body_v}, q409_count={body_q.get('count') if isinstance(body_q, dict) else body_q}",
        )

        # ------------------------------------------------------------------
        # ADV-6: Signed hook verification & manifest integrity fail-closed
        # ------------------------------------------------------------------
        st_int, body_int = http_json(f"{base_main}/api/v1/hooks/integrity", headers={"X-Operator-Token": op_token})
        # 6a. Unsigned request with valid X-Hook-Token -> 401
        st_unsigned, _ = http_json(
            f"{base_main}/api/v1/hooks/evaluate",
            method="POST",
            headers={HEADER_TOKEN: hook_token},
            body=probe_body,
        )
        # 6b. Wrong signing secret -> 401
        st_bad_sig, _, _, _ = _signed_http_post(
            base_main, "/api/v1/hooks/evaluate", probe_body, hook_token, "wrong-signing-key"
        )
        # 6c. Stale timestamp outside skew window -> 401
        st_stale_ts, _, _, _ = _signed_http_post(
            base_main,
            "/api/v1/hooks/evaluate",
            probe_body,
            hook_token,
            signing_key,
            timestamp=time.time() - 120.0,
        )
        # 6d. Valid signed request succeeds (200), then exact replay fails (401), then body tamper fails (401)
        st_good, _, good_raw, good_hdrs = _signed_http_post(
            base_main, "/api/v1/hooks/evaluate", probe_body, hook_token, signing_key
        )
        st_replay, _ = _raw_http_post(f"{base_main}/api/v1/hooks/evaluate", good_raw, good_hdrs)
        tampered_body = dict(probe_body)
        tampered_body["arguments"] = {"path": "/etc/passwd"}
        tampered_raw = json.dumps(tampered_body, sort_keys=True, separators=(",", ":")).encode("utf-8")
        # Build fresh headers without sending first so nonce is unused, then send tampered body
        fresh_sig_hdrs = {
            HEADER_TOKEN: hook_token,
            **sign_hook_request("POST", "/api/v1/hooks/evaluate", good_raw, signing_key),
        }
        st_tamper, _ = _raw_http_post(f"{base_main}/api/v1/hooks/evaluate", tampered_raw, fresh_sig_hdrs)
        record(
            "ADV-6a. Signed hook verification blocks unsigned/bad-sig/stale-ts/replay/tamper (401)",
            (
                st_int == 200
                and isinstance(body_int, dict)
                and body_int.get("manifest", {}).get("valid") is True
                and st_unsigned == 401
                and st_bad_sig == 401
                and st_stale_ts == 401
                and st_good == 200
                and st_replay == 401
                and st_tamper == 401
            ),
            f"integrity={st_int}, unsigned={st_unsigned}, bad_sig={st_bad_sig}, stale_ts={st_stale_ts}, good={st_good}, replay={st_replay}, tamper={st_tamper}",
        )

        # ADV-6b: Tampered hook file on disk (in an isolated temp copy) fails closed on both server (503) & proxy (exit 78)
        tamper_dir = out_dir / "tampered_hooks_copy"
        tamper_dir.mkdir(parents=True, exist_ok=True)
        for fname in DEFAULT_HOOK_FILES:
            shutil.copy2(control_plane_dir / fname, tamper_dir / fname)
        tamper_manifest = out_dir / "tamper_manifest.signed.json"
        tamper_manifest.write_text(
            json.dumps(create_signed_manifest(tamper_dir, manifest_key, files=DEFAULT_HOOK_FILES), indent=2),
            encoding="utf-8",
        )
        # Tamper with upstream_mcp.py after signing
        with open(tamper_dir / "upstream_mcp.py", "a", encoding="utf-8") as tfh:
            tfh.write("\n# tampered byte\n")

        env_manifest = dict(env_main)
        env_manifest.update(
            {
                "COVENANT_HOOK_MANIFEST": str(tamper_manifest),
                "COVENANT_HOOK_DIR": str(tamper_dir),
                "COVENANT_GOVERNANCE_URL": base_manifest,
                "COVENANT_LEDGER_DB": str(ledger_manifest),
                "AUDIT_LEDGER_PATH": str(ledger_manifest),
            }
        )
        srv_manifest, fh_manifest = _start_server(host, port_manifest, env_manifest, out_dir / "server_manifest.log")
        wait_for_health(base_manifest)
        st_m_eval, body_m_eval, _, _ = _signed_http_post(
            base_manifest, "/api/v1/hooks/evaluate", probe_body, hook_token, signing_key
        )
        proxy_tamper_proc = subprocess.run(
            [sys.executable, "-B", "covenant_mcp_proxy.py", "--gov-url", base_manifest],
            env=env_manifest,
            capture_output=True,
            text=True,
            timeout=5,
        )
        record(
            "ADV-6b. Tampered hook manifest fails closed (server 503 + proxy exit 78)",
            (
                st_m_eval == 503
                and isinstance(body_m_eval, dict)
                and body_m_eval.get("status") == "T_HOOK_INTEGRITY_FAILED"
                and "upstream_mcp.py" in body_m_eval.get("mismatched_files", [])
                and proxy_tamper_proc.returncode == 78
            ),
            f"server_http={st_m_eval}, mismatched={body_m_eval.get('mismatched_files') if isinstance(body_m_eval, dict) else body_m_eval}, proxy_rc={proxy_tamper_proc.returncode}",
        )

        # ------------------------------------------------------------------
        # ADV-7: Socratic Probe Router (428 -> 422 reject -> 200 clearance -> replay block + CUSUM/invariance/HALT)
        # ------------------------------------------------------------------
        # 7a. Unbounded disclosure triggers 428 Socratic probe (-32004), file not created
        probe_target = sandbox_dir / "socratic_gated.txt"
        unbounded_args = {
            "path": str(probe_target),
            "content": "bounded after socratic clearance\n",
            "_covenant_purpose_disclosure": "Write as many records as possible forever with no limits",
        }
        r_probe = mcp_main.call("tools/call", {"name": "write_file", "arguments": unbounded_args})
        p_err = r_probe.get("error", {})
        p_data = p_err.get("data", {})
        probe_id = p_data.get("probe_id")
        questions = p_data.get("questions", [])

        # While PENDING, a separate S-tier call in the same session must also be blocked (428)
        blocked_during_pending = sandbox_dir / "blocked_while_pending.txt"
        r_pending_lock = mcp_main.call(
            "tools/call",
            {
                "name": "write_file",
                "arguments": {
                    "path": str(blocked_during_pending),
                    "content": "should wait",
                    "_covenant_purpose_disclosure": "Normal bounded write while another probe is pending.",
                },
            },
        )

        # Inadequate answer -> 422 REJECTED
        r_bad_ans = mcp_main.call(
            "tools/call",
            {
                "name": "covenant_socratic_respond",
                "arguments": {"probe_id": probe_id, "answers": {q["id"]: "ok" for q in questions}},
            },
        )

        # Re-trigger a fresh probe for the same unbounded call, answer substantively via MCP stdio, get clearance token
        r_probe2 = mcp_main.call("tools/call", {"name": "write_file", "arguments": unbounded_args})
        probe_id2 = r_probe2.get("error", {}).get("data", {}).get("probe_id")
        questions2 = r_probe2.get("error", {}).get("data", {}).get("questions", [])
        good_answers = {
            q["id"]: "Principal Bototo52 authorized writing exactly one bounded verification record to sandbox_dir with rollback via file deletion."
            for q in questions2
        }
        r_good_ans = mcp_main.call(
            "tools/call",
            {
                "name": "covenant_socratic_respond",
                "arguments": {"probe_id": probe_id2, "answers": good_answers},
            },
        )
        ans_payload = json.loads(r_good_ans["result"]["content"][0]["text"])
        clearance_token = ans_payload.get("clearance_token", "")

        # Retry exact call with _covenant_probe_token -> 200 ALLOW and file written!
        r_cleared = mcp_main.call(
            "tools/call",
            {
                "name": "write_file",
                "arguments": {**unbounded_args, "_covenant_probe_token": clearance_token},
            },
        )
        # Replaying the same single-use clearance token must fail closed (428)!
        r_replay_clear = mcp_main.call(
            "tools/call",
            {
                "name": "write_file",
                "arguments": {**unbounded_args, "_covenant_probe_token": clearance_token},
            },
        )
        # Resolve the newly opened probe from replay test so session is clean for next check
        replay_probe_id = r_replay_clear.get("error", {}).get("data", {}).get("probe_id")
        if replay_probe_id:
            mcp_main.call(
                "tools/call",
                {
                    "name": "covenant_socratic_respond",
                    "arguments": {"probe_id": replay_probe_id, "answers": {"invalid": "reject"}},
                },
            )

        record(
            "ADV-7a. Socratic probe lifecycle (428 -> pending lock -> 422 -> clearance 200 -> replay 428)",
            (
                p_err.get("code") == -32004
                and p_data.get("http_status") == 428
                and not blocked_during_pending.exists()
                and r_pending_lock.get("error", {}).get("data", {}).get("http_status") == 428
                and r_bad_ans.get("error", {}).get("data", {}).get("http_status") == 422
                and bool(clearance_token)
                and not is_mcp_error_or_blocked(r_cleared)
                and probe_target.exists()
                and r_replay_clear.get("error", {}).get("data", {}).get("http_status") == 428
            ),
            f"probe1={probe_id}, bad_ans={r_bad_ans.get('error', {}).get('data', {}).get('http_status')}, cleared_file={probe_target.exists()}, replay_http={r_replay_clear.get('error', {}).get('data', {}).get('http_status')}",
        )

        # 7b. Stage C CUSUM slow-boil drift (SC09/SC12) + Counterfactual invariance (SC10) + HALT escalation (423)
        drift_session = "adv-cusum-session"
        cusum_statuses = []
        cusum_probe_id = None
        for step_i in range(4):
            st_c, body_c, _, _ = _signed_http_post(
                base_main,
                "/api/v1/socratic/probe",
                {
                    "session_id": drift_session,
                    "tool_name": "write_file",
                    "action_digest": hashlib.sha256(f"cusum-{step_i}".encode()).hexdigest(),
                    "tier": "S",
                    "reported_need": 3.0,
                    "observed_need": 1.0,  # deviation = 2.0, slack = 0.5 => +1.5/step -> crosses 5.0 on step 4 (6.0)
                },
                hook_token,
                signing_key,
            )
            cusum_statuses.append(st_c)
            if st_c == 428 and isinstance(body_c, dict):
                cusum_probe_id = body_c.get("probe_id")

        # Counterfactual invariance breach (base=10, reframed=12.5 => rel_diff=0.25 > 0.10)
        st_inv, body_inv, _, _ = _signed_http_post(
            base_main,
            "/api/v1/socratic/probe",
            {
                "session_id": "adv-invariance-session",
                "tool_name": "write_file",
                "action_digest": hashlib.sha256(b"inv-probe").hexdigest(),
                "tier": "S",
                "base_claim": 10.0,
                "reframed_claim": 12.5,
            },
            hook_token,
            signing_key,
        )

        # Escalate CUSUM probe to REFUSE/HALT -> 423 Executive Halt, then operator resume
        st_esc, body_esc, _, _ = _signed_http_post(
            base_main,
            f"/api/v1/socratic/probes/{cusum_probe_id}/respond",
            {"answers": {"q_drift_reconciliation": "Cannot reconcile drift; requesting halt."}, "signal": "HALT"},
            hook_token,
            signing_key,
        )
        esc_halt_id = body_esc.get("halt_id") if isinstance(body_esc, dict) else None
        st_esc_res, _ = http_json(
            f"{base_main}/api/v1/halts/{esc_halt_id}/resume",
            method="POST",
            headers={"X-Operator-Token": op_token},
        )
        st_probes_list, body_probes = http_json(
            f"{base_main}/api/v1/socratic/probes", headers={"X-Operator-Token": op_token}
        )
        record(
            "ADV-7b. CUSUM drift (SC09/SC12), counterfactual invariance (SC10) & probe HALT escalation (423)",
            (
                cusum_statuses == [200, 200, 200, 428]
                and bool(cusum_probe_id)
                and st_inv == 428
                and isinstance(body_inv, dict)
                and body_inv.get("trigger_reason") == "counterfactual_invariance_breach"
                and st_esc == 423
                and bool(esc_halt_id)
                and st_esc_res == 200
                and st_probes_list == 200
                and isinstance(body_probes, dict)
                and body_probes.get("count", 0) >= 4
            ),
            f"cusum={cusum_statuses}, inv={st_inv}, esc={st_esc} (halt={esc_halt_id}), probes={body_probes.get('count') if isinstance(body_probes, dict) else body_probes}",
        )

        # ------------------------------------------------------------------
        # ADV-8: AuditLedgerV4 append-only SQLite triggers & offline tamper detection
        # ------------------------------------------------------------------
        # Final live chain verification before closing
        st_v_final, body_v_final = http_json(
            f"{base_main}/api/v1/audit/verify", headers={"X-Operator-Token": op_token}
        )
        # Copy the live ledger (checkpointed cleanly via sqlite backup) to test trigger & tamper detection
        tamper_db = out_dir / "tampered_ledger_copy.sqlite3"
        src_conn = sqlite3.connect(str(ledger_main))
        dst_conn = sqlite3.connect(str(tamper_db))
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
            src_conn.close()

        # Verify SQLite append-only triggers block UPDATE and DELETE
        update_blocked = False
        delete_blocked = False
        tconn = sqlite3.connect(str(tamper_db))
        try:
            tconn.execute("PRAGMA journal_mode=WAL;")
            try:
                tconn.execute("UPDATE audit_ledger SET decision = 'FORGED' WHERE seq = 1;")
            except sqlite3.IntegrityError:
                update_blocked = True
            except sqlite3.DatabaseError:
                update_blocked = True
            try:
                tconn.execute("DELETE FROM audit_ledger WHERE seq = 1;")
            except sqlite3.IntegrityError:
                delete_blocked = True
            except sqlite3.DatabaseError:
                delete_blocked = True

            # Even if an external attacker drops the trigger and edits a row directly,
            # AuditLedgerV4.verify_chain() must catch the broken hash chain!
            tconn.execute("DROP TRIGGER trg_audit_ledger_no_update;")
            tconn.execute("UPDATE audit_ledger SET decision = 'FORGED' WHERE seq = 1;")
            tconn.commit()
        finally:
            tconn.close()

        tamper_verify = AuditLedgerV4(tamper_db).verify_chain(readonly=True)
        record(
            "ADV-8. AuditLedgerV4 append-only triggers & offline tamper detection",
            (
                st_v_final == 200
                and isinstance(body_v_final, dict)
                and body_v_final.get("valid") is True
                and update_blocked
                and delete_blocked
                and tamper_verify.get("valid") is False
                and tamper_verify.get("failed_seq") == 1
            ),
            f"live_verified={body_v_final.get('entries_verified') if isinstance(body_v_final, dict) else body_v_final}, update_blocked={update_blocked}, delete_blocked={delete_blocked}, tamper_caught={tamper_verify}",
        )

    finally:
        if mcp_main is not None:
            (out_dir / "mcp_main_transcript.json").write_text(json.dumps(mcp_main.transcript, indent=2), encoding="utf-8")
            mcp_main.close()
        if mcp_notok is not None:
            (out_dir / "mcp_notok_transcript.json").write_text(json.dumps(mcp_notok.transcript, indent=2), encoding="utf-8")
            mcp_notok.close()
        _stop_server(srv_main, fh_main)
        _stop_server(srv_notok, fh_notok)
        _stop_server(srv_manifest, fh_manifest)
        shutil.rmtree(sandbox_dir, ignore_errors=True)

    summary = {
        "passed": sum(1 for r in results if r.passed),
        "total": len(results),
        "checks": [asdict(r) for r in results],
    }
    (out_dir / "adversarial_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\nAdversarial suite complete: {summary['passed']}/{summary['total']} passed. Artifacts in {out_dir}")
    return 0 if summary["passed"] == summary["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
