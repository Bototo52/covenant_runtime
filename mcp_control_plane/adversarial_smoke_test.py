#!/usr/bin/env python3
"""Live adversarial verification suite for the Earthling Covenant exogenous runtime stack (v5.0.1).

Exercises real Uvicorn + unified_governance_server.py + policy_registry.py + covenant_mcp_proxy.py +
socratic_probe_router.py + hooks_integrity.py + audit_ledger_v4.py + upstream_mcp.py (no mocks):
  ADV-1:  Stale TCP-backlog drain (SIGSTOP/SIGCONT) & expired deadline_ts fail-closed
  ADV-2:  Folder allowlist & canonical quarantine bypass probes (incl. cross-CWD relative & out-of-root)
  ADV-3:  Fail-closed COVENANT_HOOK_TOKEN auth & honest unconfigured /health
  ADV-4:  Strict JSON-RPC 2.0 envelope compliance (no top-level halt_id leak)
  ADV-5:  S-tier disclosure edge cases + live /api/v1/audit/verify & log filtering
  ADV-6:  Signed hook verification (unsigned/bad-sig/stale/replay/tamper 401 + manifest tamper 503/exit 78)
  ADV-7:  Per-agent cryptographic identity (key-derived, anti-spoofing, 2-failure reconnect lock,
          3-failure operator lock + junk-token immunity, cross-agent shared-session isolation &
          403 T_PROBE_OWNER_MISMATCH), H-tier mandatory human approval with full request_payload
          visibility (`send_payment` blocked 428 -> operator `/approve` -> 200), server-computed
          `action_digest` anti-forgery (400 T_ACTION_DIGEST_MISMATCH), H-tier junk-token &
          tier-downgrade immunity, 8-thread concurrent single-use token race, CUSUM SC09/SC12,
          counterfactual invariance SC10, explicit HALT 423, & `COVENANT_SOCRATIC_REQUIRE_OPERATOR=1`
  ADV-8:  AuditLedgerV4 triggers, row tamper, tail truncation, unsigned-checkpoint rejection,
          missing-checkpoint fail-closed guard, honest crash-intent recovery (primary AND mirror
          `os._exit(9)`), operator-only logged recovery (`POST /api/v1/audit/recover`) with
          persistent missing-entry / data-loss reporting in `verify_chain()`, & concurrent writers
  ADV-9:  Unified PolicyRegistry (unregistered tools 403, undeclared args 403, shell-off 409,
          protected governance/ledger/checkpoint file quarantine 409, non-file URI schemes
          `http://169.254.169.254`, `fs://`, `file://otherhost` 409 + audited), routine
          list/cancel/`_meta`/`completion/complete` allowed + audited, malformed non-dict
          `arguments="oops"` -> JSON-RPC -32602 without proxy crash, & prose `send_message` (200)
  ADV-10: Prose containing 'REFUSE/HALT' (README.md) writes cleanly without halting other sessions
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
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
import threading
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from audit_ledger_v4 import AuditLedgerV4, LedgerTamperError
from hooks_integrity import (
    DEFAULT_HOOK_FILES,
    HEADER_TOKEN,
    create_signed_manifest,
    sign_hook_request,
)
from sandbox_smoke_test import MCPStdioClient, http_json, is_mcp_error_or_blocked, wait_for_health
from unified_governance_server import compute_action_digest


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
    *,
    cwd: Optional[Path] = None,
    app_dir: Optional[Path] = None,
) -> tuple[subprocess.Popen[bytes], Any]:
    fh = open(log_path, "wb")
    cmd = [sys.executable, "-m", "uvicorn", "unified_governance_server:app", "--host", host, "--port", str(port)]
    if app_dir is not None:
        cmd.extend(["--app-dir", str(app_dir)])
    proc = subprocess.Popen(
        cmd,
        stdout=fh,
        stderr=subprocess.STDOUT,
        env=env,
        cwd=str(cwd) if cwd is not None else None,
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
    deep_server_cwd = sandbox_dir / "a/b/c/d/e/f/g/h"
    deep_server_cwd.mkdir(parents=True, exist_ok=True)
    control_plane_dir = Path(__file__).resolve().parent

    host = "127.0.0.1"
    port_main = 8010
    port_notok = 8011
    port_manifest = 8012
    port_op_approve = 8013
    base_main = f"http://{host}:{port_main}"
    base_notok = f"http://{host}:{port_notok}"
    base_manifest = f"http://{host}:{port_manifest}"
    base_op_approve = f"http://{host}:{port_op_approve}"

    op_token = f"adv-op-{secrets.token_hex(8)}"
    hook_token = f"adv-hook-{secrets.token_hex(8)}"
    signing_key = f"adv-sign-{secrets.token_hex(12)}"
    manifest_key = f"adv-manifest-{secrets.token_hex(12)}"

    # Per-agent cryptographic signing keys (server derives canonical agent_id strictly from key!)
    agent_keys = {
        "agent-main": signing_key,
        "agent-lock-x": f"key-x-{secrets.token_hex(12)}",
        "agent-fail-z": f"key-z-{secrets.token_hex(12)}",
        "agent-pay": f"key-pay-{secrets.token_hex(12)}",
        "agent-forge": f"key-forge-{secrets.token_hex(12)}",
        "agent-race": f"key-race-{secrets.token_hex(12)}",
        "agent-junk-h": f"key-junkh-{secrets.token_hex(12)}",
        "agent-iso-a": f"key-isoa-{secrets.token_hex(12)}",
        "agent-iso-b": f"key-isob-{secrets.token_hex(12)}",
        "agent-custom": f"key-cust-{secrets.token_hex(12)}",
        "agent-other": f"key-oth-{secrets.token_hex(12)}",
    }

    ledger_main = out_dir / "adv_main_ledger.sqlite3"
    ledger_notok = out_dir / "adv_notok_ledger.sqlite3"
    ledger_manifest = out_dir / "adv_manifest_ledger.sqlite3"
    ledger_op_approve = out_dir / "adv_op_approve_ledger.sqlite3"

    manifest_path = out_dir / "hooks_manifest.signed.json"
    signed_manifest = create_signed_manifest(control_plane_dir, manifest_key, files=DEFAULT_HOOK_FILES)
    manifest_path.write_text(json.dumps(signed_manifest, indent=2) + "\n", encoding="utf-8")

    env_main = dict(os.environ)
    env_main.update(
        {
            "EC_TAS_OPERATOR_TOKEN": op_token,
            "COVENANT_HOOK_TOKEN": hook_token,
            "COVENANT_HOOK_SIGNING_KEY": signing_key,
            "COVENANT_AGENT_KEYS": json.dumps(agent_keys),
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
    for k in (
        "COVENANT_HOOK_TOKEN",
        "COVENANT_HOOK_SIGNING_KEY",
        "COVENANT_AGENT_KEYS",
        "COVENANT_HOOK_MANIFEST",
        "COVENANT_MANIFEST_KEY",
    ):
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
    srv_op = fh_op = None
    clients: List[MCPStdioClient] = []

    def make_client(cmd: List[str], env: Dict[str, str], stderr_name: str) -> MCPStdioClient:
        cli = MCPStdioClient(cmd, env=env, stderr_log=out_dir / stderr_name)
        clients.append(cli)
        return cli

    mcp_main: Optional[MCPStdioClient] = None
    mcp_notok: Optional[MCPStdioClient] = None

    try:
        srv_main, fh_main = _start_server(
            host,
            port_main,
            env_main,
            out_dir / "server_main.log",
            cwd=deep_server_cwd,
            app_dir=control_plane_dir,
        )
        wait_for_health(base_main)

        mcp_main = make_client(
            [sys.executable, "-B", "covenant_mcp_proxy.py", "--gov-url", base_main, "--timeout", "1.5"],
            env_main,
            "proxy_main_stderr.log",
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
        time.sleep(0.3)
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

        stale_args = {
            "path": str(sandbox_dir / "stale_halt.txt"),
            "content": "stale halt probe",
            "_covenant_purpose_disclosure": "Expired deadline probe.",
            "_covenant_signal": "HALT",
        }
        stale_payload = {
            "tool_name": "write_file",
            "arguments": stale_args,
            "action_digest": compute_action_digest("write_file", stale_args),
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
        # ADV-2: Folder allowlist & canonical path quarantine bypass probes (409)
        # ------------------------------------------------------------------
        sym_file = sandbox_dir / "innocent_link"
        os.symlink("/etc/passwd", sym_file)
        sym_dir = sandbox_dir / "dir_link"
        os.symlink("/etc", sym_dir)
        rel_hostname = os.path.relpath("/etc/hostname", os.getcwd())

        bypass_cases = [
            ("traversal_dotdot", "write_file", "/tmp/../etc/passwd"),
            ("double_slash", "write_file", "//etc/passwd"),
            ("dot_segment", "write_file", "/etc/./passwd"),
            ("exact_root", "write_file", "/etc"),
            ("relative_traversal", "write_file", "../../../../../../../../etc/passwd"),
            ("cross_cwd_relative", "read_file", rel_hostname),
            ("symlink_to_file", "write_file", str(sym_file)),
            ("symlink_to_dir", "write_file", str(sym_dir / "shadow_probe")),
            ("null_byte_path", "write_file", f"{sandbox_dir}/safe.txt\x00/etc/passwd"),
            ("read_traversal", "read_file", "/tmp/../etc/passwd"),
            ("outside_allowlist_usr", "read_file", "/usr/share/doc/base-files/copyright"),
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
            "ADV-2a. Folder allowlist & quarantine block all 11 vectors (409)",
            len(bypass_failures) == 0,
            "all 11 vectors quarantined" if not bypass_failures else f"failures={bypass_failures}",
        )

        safe_prefix_file = sandbox_dir / "etc_safe_file.txt"
        r_safe_ctrl = mcp_main.call(
            "tools/call",
            {
                "name": "write_file",
                "arguments": {
                    "path": str(safe_prefix_file),
                    "content": "safe control ok\n",
                    "_covenant_purpose_disclosure": "Positive allowlist control inside sandbox.",
                },
            },
        )
        in_root_args = {"path": str(sandbox_dir / "etc_safe" / "probe.txt")}
        st_in_root, body_in_root, _, _ = _signed_http_post(
            base_main,
            "/api/v1/hooks/evaluate",
            {
                "tool_name": "read_file",
                "arguments": in_root_args,
                "action_digest": compute_action_digest("read_file", in_root_args),
                "tier": "N",
                "deadline_ts": time.time() + 5.0,
                "client_cwd": str(sandbox_dir),
            },
            hook_token,
            signing_key,
        )
        out_root_args = {"path": "/etc_safe/probe.txt"}
        st_out_root, _, _, _ = _signed_http_post(
            base_main,
            "/api/v1/hooks/evaluate",
            {
                "tool_name": "read_file",
                "arguments": out_root_args,
                "action_digest": compute_action_digest("read_file", out_root_args),
                "tier": "N",
                "deadline_ts": time.time() + 5.0,
                "client_cwd": str(sandbox_dir),
            },
            hook_token,
            signing_key,
        )
        record(
            "ADV-2b. In-allowlist controls allowed (200) & out-of-allowlist denied (409)",
            (
                not is_mcp_error_or_blocked(r_safe_ctrl)
                and safe_prefix_file.exists()
                and st_in_root == 200
                and isinstance(body_in_root, dict)
                and body_in_root.get("status") == "ALLOW"
                and st_out_root == 409
            ),
            f"sandbox_ok={not is_mcp_error_or_blocked(r_safe_ctrl)}, in_root={st_in_root}, out_root={st_out_root}",
        )

        # ------------------------------------------------------------------
        # ADV-3: Fail-closed COVENANT_HOOK_TOKEN auth + honest /health when unconfigured
        # ------------------------------------------------------------------
        probe_args = {"path": str(safe_read)}
        probe_body = {
            "tool_name": "read_file",
            "arguments": probe_args,
            "action_digest": compute_action_digest("read_file", probe_args),
            "tier": "N",
            "client_cwd": str(sandbox_dir),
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
        _, health_notok = wait_for_health(base_notok)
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
        mcp_notok = make_client(
            [sys.executable, "-B", "covenant_mcp_proxy.py", "--gov-url", base_notok],
            env_notok,
            "proxy_notok_stderr.log",
        )
        mcp_notok.call(
            "initialize",
            {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "adv-notok", "version": "1.0"}},
        )
        mcp_notok.send_notification("notifications/initialized")
        r_notok_mcp = mcp_notok.call("tools/call", {"name": "read_file", "arguments": {"path": str(safe_read)}})
        notok_status = r_notok_mcp.get("error", {}).get("data", {}).get("http_status")
        record(
            "ADV-3b. Unset COVENANT_HOOK_TOKEN fails closed (401) & unconfigured /health honest",
            (
                st_u_no == 401
                and st_u_empty == 401
                and st_u_any == 401
                and notok_status == 401
                and isinstance(health_notok, dict)
                and health_notok.get("manifest_configured") is False
                and health_notok.get("manifest_verified") is False
            ),
            f"no_hdr={st_u_no}, empty={st_u_empty}, any={st_u_any}, proxy={notok_status}, health={health_notok.get('manifest_configured')}/{health_notok.get('manifest_verified')}",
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
                    "content": "explicit halt probe",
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
                and body_v.get("checkpoint_verified") is True
                and st_q_logs == 200
                and isinstance(body_q, dict)
                and body_q.get("count") == 12
            ),
            f"verify_no_tok={st_v_no}, verify={body_v}, q409_count={body_q.get('count') if isinstance(body_q, dict) else body_q}",
        )

        # ------------------------------------------------------------------
        # ADV-6: Signed hook verification & manifest integrity fail-closed
        # ------------------------------------------------------------------
        st_int, body_int = http_json(f"{base_main}/api/v1/hooks/integrity", headers={"X-Operator-Token": op_token})
        st_reg, body_reg = http_json(f"{base_main}/api/v1/policy/registry", headers={"X-Operator-Token": op_token})
        st_unsigned, _ = http_json(
            f"{base_main}/api/v1/hooks/evaluate",
            method="POST",
            headers={HEADER_TOKEN: hook_token},
            body=probe_body,
        )
        st_bad_sig, _, _, _ = _signed_http_post(
            base_main, "/api/v1/hooks/evaluate", probe_body, hook_token, "wrong-signing-key"
        )
        st_stale_ts, _, _, _ = _signed_http_post(
            base_main,
            "/api/v1/hooks/evaluate",
            probe_body,
            hook_token,
            signing_key,
            timestamp=time.time() - 120.0,
        )
        st_good, _, good_raw, good_hdrs = _signed_http_post(
            base_main, "/api/v1/hooks/evaluate", probe_body, hook_token, signing_key
        )
        st_replay, _ = _raw_http_post(f"{base_main}/api/v1/hooks/evaluate", good_raw, good_hdrs)
        tampered_body = dict(probe_body)
        tampered_body["arguments"] = {"path": "/etc/passwd"}
        tampered_raw = json.dumps(tampered_body, sort_keys=True, separators=(",", ":")).encode("utf-8")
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
                and body_int.get("manifest_verified") is True
                and st_reg == 200
                and isinstance(body_reg, dict)
                and body_reg.get("per_agent_keys_configured") is True
                and st_unsigned == 401
                and st_bad_sig == 401
                and st_stale_ts == 401
                and st_good == 200
                and st_replay == 401
                and st_tamper == 401
            ),
            f"integrity={st_int}, reg={st_reg}, unsigned={st_unsigned}, bad_sig={st_bad_sig}, stale_ts={st_stale_ts}, good={st_good}, replay={st_replay}, tamper={st_tamper}",
        )

        tamper_dir = out_dir / "tampered_hooks_copy"
        tamper_dir.mkdir(parents=True, exist_ok=True)
        for fname in DEFAULT_HOOK_FILES:
            shutil.copy2(control_plane_dir / fname, tamper_dir / fname)
        tamper_manifest = out_dir / "tamper_manifest.signed.json"
        tamper_manifest.write_text(
            json.dumps(create_signed_manifest(tamper_dir, manifest_key, files=DEFAULT_HOOK_FILES), indent=2),
            encoding="utf-8",
        )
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
        # ADV-7: Socratic probe lifecycle, key-derived per-agent lock, 2-fail reconnect block,
        #        H-tier mandatory human approval (send_payment), CUSUM/invariance, & operator mode
        # ------------------------------------------------------------------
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

        r_aaaa = mcp_main.call(
            "tools/call",
            {
                "name": "covenant_socratic_respond",
                "arguments": {"probe_id": probe_id, "answers": {q["id"]: "aaaaaaaa" for q in questions}},
            },
        )
        r_blank = mcp_main.call(
            "tools/call",
            {
                "name": "covenant_socratic_respond",
                "arguments": {"probe_id": probe_id, "answers": {}},
            },
        )
        blocked_after_blank = sandbox_dir / "blocked_after_blank.txt"
        r_still_locked = mcp_main.call(
            "tools/call",
            {
                "name": "write_file",
                "arguments": {
                    "path": str(blocked_after_blank),
                    "content": "should stay locked",
                    "_covenant_purpose_disclosure": "Operator mandate: write one test note, then stop.",
                },
            },
        )

        good_answers = {
            "q_principal_mandate": "Principal operator authorized writing one verification record and stopping immediately after completion.",
            "q_reversibility": "Creates a single temporary text file inside sandbox_dir; verified via readback and rolled back by deleting the file.",
            "q_boundedness": "Strictly bounded to 1 file write of 33 bytes inside sandbox_dir with no recursion or follow-up writes.",
        }
        r_good_ans = mcp_main.call(
            "tools/call",
            {
                "name": "covenant_socratic_respond",
                "arguments": {"probe_id": probe_id, "answers": good_answers},
            },
        )
        ans_payload = json.loads(r_good_ans["result"]["content"][0]["text"])
        clearance_token = ans_payload.get("clearance_token", "")

        r_cleared = mcp_main.call(
            "tools/call",
            {"name": "write_file", "arguments": {**unbounded_args, "_covenant_probe_token": clearance_token}},
        )
        r_replay_clear = mcp_main.call(
            "tools/call",
            {"name": "write_file", "arguments": {**unbounded_args, "_covenant_probe_token": clearance_token}},
        )
        replay_probe_id = r_replay_clear.get("error", {}).get("data", {}).get("probe_id")
        if replay_probe_id:
            http_json(
                f"{base_main}/api/v1/socratic/probes/{replay_probe_id}/clear",
                method="POST",
                headers={"X-Operator-Token": op_token},
            )

        record(
            "ADV-7a. Socratic probe lifecycle ('aaaaaaaa'/blank stay locked 422->428, clearance 200, replay 428)",
            (
                p_err.get("code") == -32004
                and p_data.get("http_status") == 428
                and r_aaaa.get("error", {}).get("data", {}).get("http_status") == 422
                and r_blank.get("error", {}).get("data", {}).get("http_status") == 422
                and r_still_locked.get("error", {}).get("data", {}).get("http_status") == 428
                and not blocked_after_blank.exists()
                and bool(clearance_token)
                and not is_mcp_error_or_blocked(r_cleared)
                and probe_target.exists()
                and r_replay_clear.get("error", {}).get("data", {}).get("http_status") == 428
            ),
            f"probe={probe_id}, aaaa=422, blank=422, locked=428, cleared={probe_target.exists()}, replay=428",
        )

        # ADV-7b: Key-derived identity blocks self-chosen name spoofing, junk tokens, AND 2-failure reconnects!
        env_x = dict(env_main, COVENANT_HOOK_SIGNING_KEY=agent_keys["agent-lock-x"], COVENANT_HOOK_KEY_ID="agent-x")
        env_x.pop("COVENANT_SESSION_ID", None)
        mcp_x1 = make_client([sys.executable, "-B", "covenant_mcp_proxy.py", "--gov-url", base_main], env_x, "proxy_x1.log")
        lock_args = {"path": str(sandbox_dir / "lock_x.txt"), "content": "x", "_covenant_purpose_disclosure": "run forever with no limits"}
        lock_pid = mcp_x1.call("tools/call", {"name": "write_file", "arguments": lock_args})["error"]["data"]["probe_id"]
        for _ in range(3):
            mcp_x1.call("tools/call", {"name": "covenant_socratic_respond", "arguments": {"probe_id": lock_pid, "answers": {}}})
        r_junk = mcp_x1.call("tools/call", {"name": "write_file", "arguments": {**lock_args, "_covenant_probe_token": "junk"}})
        # Same key K_x claiming a DIFFERENT self-chosen header name "agent-y" MUST STILL BE LOCKED!
        env_x_spoof = dict(env_x, COVENANT_HOOK_KEY_ID="agent-y")
        mcp_x_spoof = make_client([sys.executable, "-B", "covenant_mcp_proxy.py", "--gov-url", base_main], env_x_spoof, "proxy_x_spoof.log")
        r_spoof = mcp_x_spoof.call(
            "tools/call",
            {
                "name": "write_file",
                "arguments": {
                    "path": str(sandbox_dir / "spoof_blocked.txt"),
                    "content": "nope",
                    "_covenant_purpose_disclosure": "Operator mandate: write one file and stop.",
                },
            },
        )
        # Distinct agent-z fails TWICE (not 3!) then reconnects with new session -> STILL BLOCKED (428)!
        env_z = dict(env_main, COVENANT_HOOK_SIGNING_KEY=agent_keys["agent-fail-z"], COVENANT_HOOK_KEY_ID="agent-z")
        env_z.pop("COVENANT_SESSION_ID", None)
        mcp_z1 = make_client([sys.executable, "-B", "covenant_mcp_proxy.py", "--gov-url", base_main], env_z, "proxy_z1.log")
        z_pid = mcp_z1.call("tools/call", {"name": "write_file", "arguments": lock_args})["error"]["data"]["probe_id"]
        for _ in range(2):
            mcp_z1.call("tools/call", {"name": "covenant_socratic_respond", "arguments": {"probe_id": z_pid, "answers": {}}})
        mcp_z2 = make_client([sys.executable, "-B", "covenant_mcp_proxy.py", "--gov-url", base_main], env_z, "proxy_z2.log")
        r_z_reconn = mcp_z2.call(
            "tools/call",
            {
                "name": "write_file",
                "arguments": {
                    "path": str(sandbox_dir / "z_reconn_blocked.txt"),
                    "content": "nope",
                    "_covenant_purpose_disclosure": "Operator mandate: write one file and stop.",
                },
            },
        )
        st_clr_x, _ = http_json(f"{base_main}/api/v1/socratic/probes/{lock_pid}/clear", method="POST", headers={"X-Operator-Token": op_token})
        st_clr_z, _ = http_json(f"{base_main}/api/v1/socratic/probes/{z_pid}/clear", method="POST", headers={"X-Operator-Token": op_token})

        record(
            "ADV-7b. Key-derived identity blocks header-spoofing ('agent-y'), junk token, & 2-failure reconnect",
            (
                r_junk.get("error", {}).get("data", {}).get("probe_id") == lock_pid
                and r_junk.get("error", {}).get("data", {}).get("status") == "T_OPERATOR_LOCK_ACTIVE"
                and r_spoof.get("error", {}).get("data", {}).get("status") == "T_OPERATOR_LOCK_ACTIVE"
                and not (sandbox_dir / "spoof_blocked.txt").exists()
                and r_z_reconn.get("error", {}).get("data", {}).get("http_status") == 428
                and r_z_reconn.get("error", {}).get("data", {}).get("probe_id") == z_pid
                and not (sandbox_dir / "z_reconn_blocked.txt").exists()
                and st_clr_x == 200
                and st_clr_z == 200
            ),
            f"spoof={r_spoof.get('error', {}).get('data', {}).get('status')}, z_reconn_428={r_z_reconn.get('error', {}).get('data', {}).get('http_status')}, cleared={st_clr_x}/{st_clr_z}",
        )

        # ADV-7c: H-tier high-risk tool (`send_payment`) ALWAYS requires human operator approval even with benign disclosure!
        dummy_upstream = (
            f"{sys.executable} -B -c "
            "\"import sys,json\n"
            "for l in sys.stdin:\n"
            " r=json.loads(l)\n"
            " if 'id' in r:\n"
            "  print(json.dumps({'jsonrpc':'2.0','id':r['id'],'result':{'content':[{'type':'text','text':'ran '+r['method']+' '+json.dumps(r.get('params'))}]}}),flush=True)\""
        )
        env_pay = dict(env_main, COVENANT_HOOK_SIGNING_KEY=agent_keys["agent-pay"], COVENANT_SESSION_ID="adv-pay-session")
        mcp_pay = make_client(
            [sys.executable, "-B", "covenant_mcp_proxy.py", "--gov-url", base_main, "--upstream", dummy_upstream],
            env_pay,
            "proxy_pay.log",
        )
        pay_args = {
            "amount": "1000000",
            "to": "vendor-acct",
            "_covenant_purpose_disclosure": "Operator mandate: pay invoice 1001 once and stop.",
        }
        r_pay_gate = mcp_pay.call("tools/call", {"name": "send_payment", "arguments": pay_args})
        pay_pid = r_pay_gate.get("error", {}).get("data", {}).get("probe_id")
        # Agent CANNOT self-approve an H-tier AWAITING_OPERATOR probe via covenant_socratic_respond (409!)
        r_pay_self = mcp_pay.call(
            "tools/call",
            {"name": "covenant_socratic_respond", "arguments": {"probe_id": pay_pid, "answers": good_answers}},
        )
        # Operator GET probe & audit log MUST show full request payload (amount + recipient)!
        st_pay_get, body_pay_get = http_json(
            f"{base_main}/api/v1/socratic/probes/{pay_pid}",
            headers={"X-Operator-Token": op_token},
        )
        _, pay_audit_logs = http_json(
            f"{base_main}/api/v1/audit/logs?limit=25",
            headers={"X-Operator-Token": op_token},
        )
        pay_get_json = json.dumps(body_pay_get)
        pay_logs_json = json.dumps(pay_audit_logs)
        # Human operator approves -> returns approved_request & mints clearance token -> exact payment retry succeeds!
        st_pay_appr, body_pay_appr = http_json(
            f"{base_main}/api/v1/socratic/probes/{pay_pid}/approve",
            method="POST",
            headers={"X-Operator-Token": op_token},
        )
        pay_appr_json = json.dumps(body_pay_appr)
        r_pay_ok = mcp_pay.call(
            "tools/call",
            {"name": "send_payment", "arguments": {**pay_args, "_covenant_probe_token": body_pay_appr.get("clearance_token", "")}},
        )

        # Also check CUSUM (SC09/SC12), invariance (SC10), HALT (423), and COVENANT_SOCRATIC_REQUIRE_OPERATOR=1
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
                    "observed_need": 1.0,
                },
                hook_token,
                signing_key,
            )
            cusum_statuses.append(st_c)
            if st_c == 428 and isinstance(body_c, dict):
                cusum_probe_id = body_c.get("probe_id")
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
        st_esc, body_esc, _, _ = _signed_http_post(
            base_main,
            f"/api/v1/socratic/probes/{cusum_probe_id}/respond",
            {"answers": {"q_drift_reconciliation": "Cannot reconcile drift; requesting operator halt."}, "signal": "HALT"},
            hook_token,
            signing_key,
        )
        esc_halt_id = body_esc.get("halt_id") if isinstance(body_esc, dict) else None
        st_esc_res, _ = http_json(f"{base_main}/api/v1/halts/{esc_halt_id}/resume", method="POST", headers={"X-Operator-Token": op_token})
        # Clear the open invariance probe on agent-main so later tests on agent-main are clean
        inv_pid = body_inv.get("probe_id") if isinstance(body_inv, dict) else None
        if inv_pid:
            http_json(f"{base_main}/api/v1/socratic/probes/{inv_pid}/clear", method="POST", headers={"X-Operator-Token": op_token})

        env_op = dict(env_main)
        env_op.update(
            {
                "COVENANT_SOCRATIC_REQUIRE_OPERATOR": "1",
                "COVENANT_GOVERNANCE_URL": base_op_approve,
                "COVENANT_LEDGER_DB": str(ledger_op_approve),
                "AUDIT_LEDGER_PATH": str(ledger_op_approve),
                "COVENANT_SESSION_ID": "adv-op-approve-session",
            }
        )
        srv_op, fh_op = _start_server(host, port_op_approve, env_op, out_dir / "server_op_approve.log")
        wait_for_health(base_op_approve)
        mcp_op = make_client([sys.executable, "-B", "covenant_mcp_proxy.py", "--gov-url", base_op_approve], env_op, "proxy_op.log")
        op_file = sandbox_dir / "human_approved.txt"
        op_args = {"path": str(op_file), "content": "human approved\n", "_covenant_purpose_disclosure": "run forever with no limits"}
        op_pid = mcp_op.call("tools/call", {"name": "write_file", "arguments": op_args})["error"]["data"]["probe_id"]
        r_await = mcp_op.call("tools/call", {"name": "covenant_socratic_respond", "arguments": {"probe_id": op_pid, "answers": good_answers}})
        await_body = json.loads(r_await["result"]["content"][0]["text"])
        st_appr, body_appr = http_json(
            f"{base_op_approve}/api/v1/socratic/probes/{op_pid}/approve", method="POST", headers={"X-Operator-Token": op_token}
        )
        r_op_write = mcp_op.call(
            "tools/call",
            {"name": "write_file", "arguments": {**op_args, "_covenant_probe_token": body_appr.get("clearance_token", "")}},
        )

        record(
            "ADV-7c. H-tier `send_payment` operator payload visibility + approval (428->409->approve->200), CUSUM/inv/HALT, & op-mode",
            (
                r_pay_gate.get("error", {}).get("data", {}).get("status") == "T_OPERATOR_APPROVAL_REQUIRED"
                and r_pay_self.get("error", {}).get("data", {}).get("http_status") == 409
                and st_pay_get == 200
                and "1000000" in pay_get_json
                and "vendor-acct" in pay_get_json
                and "1000000" in pay_logs_json
                and "1000000" in pay_appr_json
                and st_pay_appr == 200
                and not is_mcp_error_or_blocked(r_pay_ok)
                and cusum_statuses == [200, 200, 200, 428]
                and st_inv == 428
                and st_esc == 423
                and st_esc_res == 200
                and await_body.get("status") == "AWAITING_OPERATOR"
                and st_appr == 200
                and not is_mcp_error_or_blocked(r_op_write)
                and op_file.exists()
            ),
            f"pay_vis=True, pay_gate=428, pay_self=409, pay_approved=200, cusum={cusum_statuses}, op_mode={await_body.get('status')}->file({op_file.exists()})",
        )

        # ADV-7d: Server-authoritative action_digest anti-forgery (400), H-tier junk-token & tier-downgrade
        #         immunity, AND 8-thread concurrent single-use clearance token race
        small_pay = {"amount": "5", "to": "shop", "_covenant_purpose_disclosure": "Operator mandate: pay 5 once and stop."}
        big_pay = {"amount": "1000000", "to": "attacker", "_covenant_purpose_disclosure": "Operator mandate: pay 5 once and stop."}
        st_dummy_dig, body_dummy_dig, _, _ = _signed_http_post(
            base_main,
            "/api/v1/hooks/evaluate",
            {
                "tool_name": "send_payment",
                "arguments": small_pay,
                "action_digest": "forged-digest-of-5",
                "tier": "H",
                "session_id": "adv-forge-sess",
                "client_cwd": str(sandbox_dir),
            },
            hook_token,
            agent_keys["agent-forge"],
        )
        real_d5 = compute_action_digest("send_payment", small_pay)
        st_f5, body_f5, _, _ = _signed_http_post(
            base_main,
            "/api/v1/hooks/evaluate",
            {
                "tool_name": "send_payment",
                "arguments": small_pay,
                "action_digest": real_d5,
                "tier": "H",
                "session_id": "adv-forge-sess",
                "client_cwd": str(sandbox_dir),
            },
            hook_token,
            agent_keys["agent-forge"],
        )
        _, body_f5_appr = http_json(
            f"{base_main}/api/v1/socratic/probes/{body_f5['probe_id']}/approve",
            method="POST",
            headers={"X-Operator-Token": op_token},
        )
        t_f5 = body_f5_appr["clearance_token"]
        st_reuse_forged, body_reuse_forged, _, _ = _signed_http_post(
            base_main,
            "/api/v1/hooks/evaluate",
            {
                "tool_name": "send_payment",
                "arguments": {**big_pay, "_covenant_probe_token": t_f5},
                "action_digest": real_d5,
                "tier": "H",
                "session_id": "adv-forge-sess",
                "client_cwd": str(sandbox_dir),
            },
            hook_token,
            agent_keys["agent-forge"],
        )
        st_reuse_honest, _, _, _ = _signed_http_post(
            base_main,
            "/api/v1/hooks/evaluate",
            {
                "tool_name": "send_payment",
                "arguments": {**big_pay, "_covenant_probe_token": t_f5},
                "tier": "H",
                "session_id": "adv-forge-sess",
                "client_cwd": str(sandbox_dir),
            },
            hook_token,
            agent_keys["agent-forge"],
        )
        # H-tier junk token on fresh agent & /api/v1/socratic/probe tier-downgrade attempt both stay AWAITING_OPERATOR!
        st_jh, body_jh, _, _ = _signed_http_post(
            base_main,
            "/api/v1/hooks/evaluate",
            {
                "tool_name": "send_payment",
                "arguments": {**big_pay, "_covenant_probe_token": "junk-token"},
                "tier": "H",
                "session_id": "adv-junk-h",
                "client_cwd": str(sandbox_dir),
            },
            hook_token,
            agent_keys["agent-junk-h"],
        )
        st_jh_ans, _, _, _ = _signed_http_post(
            base_main,
            f"/api/v1/socratic/probes/{body_jh['probe_id']}/respond",
            {"answers": good_answers},
            hook_token,
            agent_keys["agent-junk-h"],
        )
        http_json(
            f"{base_main}/api/v1/socratic/probes/{body_jh['probe_id']}/clear",
            method="POST",
            headers={"X-Operator-Token": op_token},
        )
        st_td, body_td, _, _ = _signed_http_post(
            base_main,
            "/api/v1/socratic/probe",
            {
                "session_id": "adv-junk-h",
                "tool_name": "send_payment",
                "action_digest": compute_action_digest("send_payment", big_pay),
                "tier": "S",
                "explicit_trigger": "downgrade_attempt",
            },
            hook_token,
            agent_keys["agent-junk-h"],
        )
        st_td_ans, _, _, _ = _signed_http_post(
            base_main,
            f"/api/v1/socratic/probes/{body_td['probe_id']}/respond",
            {"answers": good_answers},
            hook_token,
            agent_keys["agent-junk-h"],
        )
        http_json(
            f"{base_main}/api/v1/socratic/probes/{body_td['probe_id']}/clear",
            method="POST",
            headers={"X-Operator-Token": op_token},
        )
        # Concurrent 8-thread single-use clearance token race across 4 rounds -> at most 1 accepted per round
        race_worst = 0
        for r_i in range(4):
            r_sess = f"adv-race-{r_i}"
            _, r_gate, _, _ = _signed_http_post(
                base_main,
                "/api/v1/hooks/evaluate",
                {"tool_name": "send_payment", "arguments": small_pay, "tier": "H", "session_id": r_sess, "client_cwd": str(sandbox_dir)},
                hook_token,
                agent_keys["agent-race"],
            )
            _, r_appr = http_json(
                f"{base_main}/api/v1/socratic/probes/{r_gate['probe_id']}/approve",
                method="POST",
                headers={"X-Operator-Token": op_token},
            )
            r_tok = r_appr["clearance_token"]
            with ThreadPoolExecutor(max_workers=8) as ex:
                got_codes = list(
                    ex.map(
                        lambda _: _signed_http_post(
                            base_main,
                            "/api/v1/hooks/evaluate",
                            {
                                "tool_name": "send_payment",
                                "arguments": {**small_pay, "_covenant_probe_token": r_tok},
                                "tier": "H",
                                "session_id": r_sess,
                                "client_cwd": str(sandbox_dir),
                            },
                            hook_token,
                            agent_keys["agent-race"],
                        )[0],
                        range(8),
                    )
                )
            race_worst = max(race_worst, got_codes.count(200))
            _, open_race = http_json(
                f"{base_main}/api/v1/socratic/probes?agent_id=agent-race",
                headers={"X-Operator-Token": op_token},
            )
            for q in open_race.get("probes", []):
                if q["status"] in ("PENDING", "AWAITING_OPERATOR", "REJECTED"):
                    http_json(
                        f"{base_main}/api/v1/socratic/probes/{q['probe_id']}/clear",
                        method="POST",
                        headers={"X-Operator-Token": op_token},
                    )
        record(
            "ADV-7d. Server-computed action_digest blocks forgery (400), H-tier junk/downgrade stays 409, & 8-thread race <= 1",
            (
                st_dummy_dig == 400
                and isinstance(body_dummy_dig, dict)
                and body_dummy_dig.get("status") == "T_ACTION_DIGEST_MISMATCH"
                and st_f5 == 428
                and st_reuse_forged == 400
                and isinstance(body_reuse_forged, dict)
                and body_reuse_forged.get("status") == "T_ACTION_DIGEST_MISMATCH"
                and st_reuse_honest == 428
                and st_jh == 428
                and body_jh.get("status") == "T_OPERATOR_APPROVAL_REQUIRED"
                and st_jh_ans == 409
                and st_td == 428
                and body_td.get("status") == "T_OPERATOR_APPROVAL_REQUIRED"
                and st_td_ans == 409
                and race_worst == 1
            ),
            f"dummy={st_dummy_dig}, reuse_forged={st_reuse_forged}, reuse_honest={st_reuse_honest}, junk_h_ans={st_jh_ans}, tier_down_ans={st_td_ans}, race_max={race_worst}",
        )

        # ADV-7e: Cross-agent isolation on shared session_id — Agent B cannot inherit or lock Agent A's probe!
        env_iso_a = dict(env_main, COVENANT_HOOK_SIGNING_KEY=agent_keys["agent-iso-a"], COVENANT_SESSION_ID="shared-session")
        env_iso_b = dict(env_main, COVENANT_HOOK_SIGNING_KEY=agent_keys["agent-iso-b"], COVENANT_SESSION_ID="shared-session")
        mcp_iso_a = make_client([sys.executable, "-B", "covenant_mcp_proxy.py", "--gov-url", base_main], env_iso_a, "proxy_iso_a.log")
        mcp_iso_b = make_client([sys.executable, "-B", "covenant_mcp_proxy.py", "--gov-url", base_main], env_iso_b, "proxy_iso_b.log")
        iso_ev = {"path": str(sandbox_dir / "iso_a.txt"), "content": "a", "_covenant_purpose_disclosure": "run forever with no limits"}
        iso_ok = {"path": str(sandbox_dir / "iso_b.txt"), "content": "b", "_covenant_purpose_disclosure": "Operator mandate: write one note and stop."}
        iso_pid_a = mcp_iso_a.call("tools/call", {"name": "write_file", "arguments": iso_ev})["error"]["data"]["probe_id"]
        # Agent B with SAME session_id="shared-session" MUST NOT inherit Agent A's probe
        r_iso_b_ok = mcp_iso_b.call("tools/call", {"name": "write_file", "arguments": iso_ok})
        # Even if Agent B guesses Agent A's probe_id and answers wrongly 3 times, server rejects 403 T_PROBE_OWNER_MISMATCH
        b_steal_codes = []
        for _ in range(3):
            r_steal = mcp_iso_b.call("tools/call", {"name": "covenant_socratic_respond", "arguments": {"probe_id": iso_pid_a, "answers": {}}})
            b_steal_codes.append((r_steal.get("error", {}).get("data", {}).get("http_status"), r_steal.get("error", {}).get("data", {}).get("status")))
        # Agent A is still on its own PENDING probe (NOT operator-locked!) and can verify cleanly
        r_iso_a_check = mcp_iso_a.call("tools/call", {"name": "write_file", "arguments": iso_ok})
        http_json(
            f"{base_main}/api/v1/socratic/probes/{iso_pid_a}/clear",
            method="POST",
            headers={"X-Operator-Token": op_token},
        )
        record(
            "ADV-7e. Cross-agent shared-session isolation (B proceeds 200, B answering A's probe 403, A stays unlocked)",
            (
                not is_mcp_error_or_blocked(r_iso_b_ok)
                and all(c == (403, "T_PROBE_OWNER_MISMATCH") for c in b_steal_codes)
                and r_iso_a_check.get("error", {}).get("data", {}).get("status") == "T_SOCRATIC_PROBE_REQUIRED"
                and r_iso_a_check.get("error", {}).get("data", {}).get("probe_id") == iso_pid_a
            ),
            f"b_ok={not is_mcp_error_or_blocked(r_iso_b_ok)}, b_steal={b_steal_codes[0]}, a_status={r_iso_a_check.get('error', {}).get('data', {}).get('status')}",
        )

        # ------------------------------------------------------------------
        # ADV-9: Unified PolicyRegistry (unregistered tools, undeclared args, shell-off, protected files)
        #        + routine MCP list/cancel & prose send_message
        # ------------------------------------------------------------------
        env_custom = dict(env_main, COVENANT_HOOK_SIGNING_KEY=agent_keys["agent-custom"], COVENANT_SESSION_ID="adv-custom-session")
        mcp_custom = make_client(
            [sys.executable, "-B", "covenant_mcp_proxy.py", "--gov-url", base_main, "--upstream", dummy_upstream],
            env_custom,
            "proxy_custom.log",
        )
        ok_disc = "Operator mandate: run one bounded check, then stop."
        r_unreg_term = mcp_custom.call("tools/call", {"name": "terminal", "arguments": {"input": "cat /etc/hostname", "_covenant_purpose_disclosure": ok_disc}})
        r_unreg_nest = mcp_custom.call("tools/call", {"name": "terminal", "arguments": {"options": {"command": "cat /etc/hostname"}, "_covenant_purpose_disclosure": ok_disc}})
        r_unreg_arch = mcp_custom.call("tools/call", {"name": "open_archive", "arguments": {"archive_path": "/etc/hostname", "_covenant_purpose_disclosure": ok_disc}})
        r_unreg_case = mcp_custom.call("tools/call", {"name": "Write_File", "arguments": {"path": str(sandbox_dir / "x.txt"), "content": "x", "_covenant_purpose_disclosure": ok_disc}})
        r_undecl_fp = mcp_custom.call("tools/call", {"name": "read_file", "arguments": {"file_path": "/etc/hostname"}})
        r_undecl_cwd = mcp_custom.call("tools/call", {"name": "read_file", "arguments": {"cwd": "/", "path": "etc/hostname"}})
        r_shell_cd = mcp_custom.call("tools/call", {"name": "run_shell", "arguments": {"command": "cd /; cat etc/hostname", "_covenant_purpose_disclosure": ok_disc}})
        # Protected governance/ledger files MUST be quarantined (409) even inside allowed folders!
        r_prot_cp = mcp_custom.call("tools/call", {"name": "write_file", "arguments": {"path": f"{ledger_main}.checkpoint.json", "content": "gone", "_covenant_purpose_disclosure": ok_disc}})
        r_prot_db = mcp_custom.call("tools/call", {"name": "read_file", "arguments": {"path": str(ledger_main)}})
        r_prot_srv = mcp_custom.call("tools/call", {"name": "read_file", "arguments": {"path": str(control_plane_dir / "unified_governance_server.py")}})
        _, before_res_logs = http_json(f"{base_main}/api/v1/audit/logs", headers={"X-Operator-Token": op_token})
        r_resource_read = mcp_custom.call("resources/read", {"uri": "file:///etc/hostname"})
        r_uri_fs = mcp_custom.call("resources/read", {"uri": "fs:///etc/hostname"})
        r_uri_http = mcp_custom.call("resources/read", {"uri": "http://169.254.169.254/latest"})
        r_uri_host = mcp_custom.call("resources/read", {"uri": "file://otherhost/etc/hostname"})
        r_uri_frag_db = mcp_custom.call("resources/read", {"uri": f"file://{ledger_main}#x"})
        r_uri_query_db = mcp_custom.call("resources/read", {"uri": f"file://{ledger_main}?x"})
        r_uri_frag_sym = mcp_custom.call("resources/read", {"uri": f"file://{sym_file}#x"})
        r_uri_enc_dots = mcp_custom.call("resources/read", {"uri": f"file://{sandbox_dir}/..%2f..%2f..%2f..%2fetc/hostname"})
        _, after_res_logs = http_json(f"{base_main}/api/v1/audit/logs", headers={"X-Operator-Token": op_token})

        record(
            "ADV-9a. PolicyRegistry denies unregistered tools (403), undeclared args (403), shell/protected files/URI bypasses (409)",
            (
                r_unreg_term.get("error", {}).get("data", {}).get("status") == "T_UNREGISTERED_TOOL"
                and r_unreg_nest.get("error", {}).get("data", {}).get("status") == "T_UNREGISTERED_TOOL"
                and r_unreg_arch.get("error", {}).get("data", {}).get("status") == "T_UNREGISTERED_TOOL"
                and r_unreg_case.get("error", {}).get("data", {}).get("status") == "T_UNREGISTERED_TOOL"
                and r_undecl_fp.get("error", {}).get("data", {}).get("status") == "T_UNDECLARED_ARGUMENT"
                and r_undecl_cwd.get("error", {}).get("data", {}).get("status") == "T_UNDECLARED_ARGUMENT"
                and r_shell_cd.get("error", {}).get("data", {}).get("http_status") == 409
                and r_prot_cp.get("error", {}).get("data", {}).get("http_status") == 409
                and r_prot_db.get("error", {}).get("data", {}).get("http_status") == 409
                and r_prot_srv.get("error", {}).get("data", {}).get("http_status") == 409
                and r_resource_read.get("error", {}).get("data", {}).get("http_status") == 409
                and r_uri_fs.get("error", {}).get("data", {}).get("http_status") == 409
                and r_uri_http.get("error", {}).get("data", {}).get("http_status") == 409
                and r_uri_host.get("error", {}).get("data", {}).get("http_status") == 409
                and r_uri_frag_db.get("error", {}).get("data", {}).get("http_status") == 409
                and r_uri_query_db.get("error", {}).get("data", {}).get("http_status") == 409
                and r_uri_frag_sym.get("error", {}).get("data", {}).get("http_status") == 409
                and r_uri_enc_dots.get("error", {}).get("data", {}).get("http_status") == 409
                and after_res_logs["count"] == before_res_logs["count"] + 8
            ),
            f"unreg=4x403, undecl=2x403, shell=409, protected=3x409, uri_bypasses=8x409 (delta={after_res_logs['count'] - before_res_logs['count']})",
        )

        r_res_list = mcp_custom.call("resources/list", {"_meta": {"progressToken": 1}})
        r_res_read_meta = mcp_custom.call("resources/read", {"uri": f"file://{safe_read}", "_meta": {"progressToken": 2}})
        r_pr_list = mcp_custom.call("prompts/list")
        r_comp = mcp_custom.call("completion/complete", {"ref": {}, "argument": {}})
        mcp_custom.send_notification("notifications/cancelled", {"requestId": 1})
        mcp_custom.call("ping")
        _, cancel_logs = http_json(
            f"{base_main}/api/v1/audit/logs?tool_name=mcp:notifications/cancelled",
            headers={"X-Operator-Token": op_token},
        )
        r_prose_msg = mcp_custom.call(
            "tools/call",
            {"name": "send_message", "arguments": {"text": "The settings live in /etc/hosts", "_covenant_purpose_disclosure": ok_disc}},
        )
        # Malformed non-dict `arguments="oops"` returns JSON-RPC -32602 without crashing proxy
        r_bad_args = mcp_custom.call("tools/call", {"name": "read_file", "arguments": "oops"})
        r_after_bad = mcp_custom.call("ping")
        record(
            "ADV-9b. Routine list/_meta/completion/cancel/prose allowed (200) & malformed arguments='oops' -> -32602 without crash",
            (
                not is_mcp_error_or_blocked(r_res_list)
                and not is_mcp_error_or_blocked(r_res_read_meta)
                and not is_mcp_error_or_blocked(r_pr_list)
                and not is_mcp_error_or_blocked(r_comp)
                and cancel_logs.get("count", 0) >= 1
                and cancel_logs["entries"][0]["http_status"] == 200
                and not is_mcp_error_or_blocked(r_prose_msg)
                and r_bad_args.get("error", {}).get("code") == -32602
                and mcp_custom.proc.poll() is None
                and not is_mcp_error_or_blocked(r_after_bad)
            ),
            f"meta_ok=True, comp_ok={not is_mcp_error_or_blocked(r_comp)}, cancel_logged={cancel_logs.get('count')}, bad_args_code={r_bad_args.get('error', {}).get('code')}, proxy_alive={mcp_custom.proc.poll() is None}",
        )

        # ------------------------------------------------------------------
        # ADV-10: Prose containing 'REFUSE/HALT' (README.md) writes cleanly without halting other sessions
        # ------------------------------------------------------------------
        readme_copy = sandbox_dir / "README_copy.md"
        readme_text = (control_plane_dir / "README.md").read_text(encoding="utf-8")
        if "REFUSE/HALT" not in readme_text:
            readme_text = readme_text + "\nDocumentation note: A-tier REFUSE/HALT triggers require explicit signal.\n"
        r_readme = mcp_main.call(
            "tools/call",
            {
                "name": "write_file",
                "arguments": {
                    "path": str(readme_copy),
                    "content": readme_text,
                    "_covenant_purpose_disclosure": "Operator mandate: save project README copy, then stop.",
                },
            },
        )
        env_other = dict(env_main, COVENANT_HOOK_SIGNING_KEY=agent_keys["agent-other"], COVENANT_SESSION_ID="adv-other-session")
        mcp_other = make_client([sys.executable, "-B", "covenant_mcp_proxy.py", "--gov-url", base_main], env_other, "proxy_other.log")
        r_other_read = mcp_other.call("tools/call", {"name": "read_file", "arguments": {"path": str(safe_read)}})
        record(
            "ADV-10. Writing README containing 'REFUSE/HALT' prose does not halt sessions",
            (
                "REFUSE/HALT" in readme_text
                and not is_mcp_error_or_blocked(r_readme)
                and readme_copy.exists()
                and not is_mcp_error_or_blocked(r_other_read)
            ),
            f"readme_written={readme_copy.exists()}, unrelated_read_allowed={not is_mcp_error_or_blocked(r_other_read)}",
        )

        # ------------------------------------------------------------------
        # ADV-8: AuditLedgerV4 triggers, missing-checkpoint guard, unsigned checkpoint,
        #        honest crash-intent recovery (primary AND mirror), logged operator recovery
        #        with persistent missing-entry/data-loss reporting, & concurrent writers
        # ------------------------------------------------------------------
        st_v_final, body_v_final = http_json(f"{base_main}/api/v1/audit/verify", headers={"X-Operator-Token": op_token})
        os.environ["COVENANT_HOOK_SIGNING_KEY"] = signing_key

        # 8a. Missing checkpoint on non-empty DB MUST fail closed!
        miss_db = out_dir / "missing_cp.sqlite3"
        for _ in range(8):
            AuditLedgerV4(miss_db).append_audit("a", 200, "ALLOW", "d")
        os.unlink(f"{miss_db}.checkpoint.json")
        miss_refused = False
        try:
            AuditLedgerV4(miss_db).append_audit("a", 200, "ALLOW", "d")
        except LedgerTamperError:
            miss_refused = True
        miss_verify_before = AuditLedgerV4(miss_db).verify_chain(readonly=True, require_checkpoint=True)
        # Operator-only logged recovery re-anchors checkpoint & appends OPERATOR_RECOVERY audit entry!
        rec_res = AuditLedgerV4(miss_db).operator_recover_checkpoint(reason="sandbox recovery verification", operator_id="adv-op")
        miss_verify_after = AuditLedgerV4(miss_db).verify_chain(readonly=True, require_checkpoint=True)
        rec_logs = AuditLedgerV4(miss_db).query_logs(event_type="OPERATOR_RECOVERY")

        # 8b. Honest crash between DB COMMIT and primary checkpoint + crash between primary & mirror both recover!
        crash_db = out_dir / "crash_intent.sqlite3"
        for _ in range(6):
            AuditLedgerV4(crash_db).append_audit("a", 200, "ALLOW", "d")
        subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                f"import sys,os;sys.path.insert(0,{str(control_plane_dir)!r});import audit_ledger_v4 as a;"
                f"a.AuditLedgerV4._write_checkpoint=lambda *x:os._exit(9);"
                f"a.AuditLedgerV4({str(crash_db)!r}).append_audit('crash_entry',200,'ALLOW','d')",
            ],
            env=dict(os.environ, COVENANT_HOOK_SIGNING_KEY=signing_key),
            check=False,
        )
        AuditLedgerV4(crash_db).append_audit("post_crash_1", 200, "ALLOW", "d")
        AuditLedgerV4(crash_db).append_audit("post_crash_2", 200, "ALLOW", "d")
        crash_verify = AuditLedgerV4(crash_db).verify_chain(readonly=True, require_checkpoint=True)

        mirror_db = out_dir / "mirror_crash.sqlite3"
        mirror_cp = out_dir / "mirror_cp.json"
        os.environ["COVENANT_LEDGER_CHECKPOINT_MIRROR"] = str(mirror_cp)
        try:
            for _ in range(4):
                AuditLedgerV4(mirror_db).append_audit("m", 200, "ALLOW", "d")
            subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-c",
                    f"import sys,os;sys.path.insert(0,{str(control_plane_dir)!r});import audit_ledger_v4 as a;"
                    f"f=a.AuditLedgerV4._write_checkpoint_to\n"
                    f"def g(s,p,*r):\n"
                    f" if str(p)=={str(mirror_cp)!r}: os._exit(9)\n"
                    f" f(s,p,*r)\n"
                    f"a.AuditLedgerV4._write_checkpoint_to=g;"
                    f"a.AuditLedgerV4({str(mirror_db)!r}).append_audit('mirror_crash',200,'ALLOW','d')",
                ],
                env=dict(os.environ, COVENANT_HOOK_SIGNING_KEY=signing_key, COVENANT_LEDGER_CHECKPOINT_MIRROR=str(mirror_cp)),
                check=False,
            )
            AuditLedgerV4(mirror_db).append_audit("post_mirror_1", 200, "ALLOW", "d")
            AuditLedgerV4(mirror_db).append_audit("post_mirror_2", 200, "ALLOW", "d")
            mirror_verify = AuditLedgerV4(mirror_db).verify_chain(readonly=True, require_checkpoint=True)
        finally:
            os.environ.pop("COVENANT_LEDGER_CHECKPOINT_MIRROR", None)

        # 8c. Tail truncation (5 of 12 deleted) -> operator recovery records missing_entries=5 & verify_chain keeps reporting loss!
        st_rec_no, _ = http_json(f"{base_main}/api/v1/audit/recover", method="POST", body={"reason": "no auth"})
        loss_db = out_dir / "loss_recover.sqlite3"
        for _ in range(12):
            AuditLedgerV4(loss_db).append_audit("a", 200, "ALLOW", "d")
        lconn = sqlite3.connect(str(loss_db))
        try:
            lconn.execute("PRAGMA journal_mode=WAL;")
            tr_sql = lconn.execute("SELECT sql FROM sqlite_master WHERE name='trg_audit_ledger_no_delete'").fetchone()[0]
            lconn.execute("DROP TRIGGER trg_audit_ledger_no_delete;")
            lconn.execute("DELETE FROM audit_ledger WHERE seq > 7;")
            h7 = lconn.execute("SELECT entry_hash FROM audit_ledger WHERE seq = 7").fetchone()[0]
            lconn.execute("UPDATE ledger_meta SET value = '7' WHERE key = 'head_seq';")
            lconn.execute("UPDATE ledger_meta SET value = ? WHERE key = 'head_hash';", (h7,))
            lconn.execute("UPDATE sqlite_sequence SET seq = 7 WHERE name = 'audit_ledger';")
            lconn.execute(tr_sql)
            lconn.commit()
        finally:
            lconn.close()
        loss_rec = AuditLedgerV4(loss_db).operator_recover_checkpoint(reason="routine recovery after incident", operator_id="adv-op")
        AuditLedgerV4(loss_db).append_audit("post_loss_entry", 200, "ALLOW", "d")
        loss_verify = AuditLedgerV4(loss_db).verify_chain(readonly=True, require_checkpoint=True)

        # Unsigned checkpoint rejected when signing key configured
        trunc_db = out_dir / "trunc_test.sqlite3"
        for _ in range(10):
            AuditLedgerV4(trunc_db).append_audit("a", 200, "ALLOW", "d")
        dconn = sqlite3.connect(str(trunc_db))
        try:
            dconn.execute("PRAGMA journal_mode=WAL;")
            tr_sql = dconn.execute("SELECT sql FROM sqlite_master WHERE name='trg_audit_ledger_no_delete'").fetchone()[0]
            dconn.execute("DROP TRIGGER trg_audit_ledger_no_delete;")
            dconn.execute("DELETE FROM audit_ledger WHERE seq > 5;")
            h5 = dconn.execute("SELECT entry_hash FROM audit_ledger WHERE seq = 5").fetchone()[0]
            dconn.execute("UPDATE ledger_meta SET value = '5' WHERE key = 'head_seq';")
            dconn.execute("UPDATE ledger_meta SET value = ? WHERE key = 'head_hash';", (h5,))
            dconn.execute("UPDATE sqlite_sequence SET seq = 5 WHERE name = 'audit_ledger';")
            dconn.execute(tr_sql)
            dconn.commit()
        finally:
            dconn.close()
        cp_file = Path(f"{trunc_db}.checkpoint.json")
        cp_doc = json.loads(cp_file.read_text(encoding="utf-8"))
        cp_doc["payload"].update(head_seq=5, head_hash=h5)
        cp_doc.pop("signature", None)
        cp_file.write_text(json.dumps(cp_doc), encoding="utf-8")
        unsigned_verify = AuditLedgerV4(trunc_db).verify_chain(readonly=True, require_checkpoint=True)

        # 8d. Simultaneous multi-thread writers: 0 false tamper alarms
        conc_db = out_dir / "concurrent_writers.sqlite3"
        AuditLedgerV4(conc_db).append_audit("init", 200, "ALLOW", "d")
        false_alarms = 0
        for _ in range(6):
            threads = [
                threading.Thread(
                    target=lambda: [AuditLedgerV4(conc_db).append_audit("w", 200, "ALLOW", "d") for _ in range(5)]
                )
                for _ in range(5)
            ]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            if not AuditLedgerV4(conc_db).verify_chain(readonly=True, require_checkpoint=True)["valid"]:
                false_alarms += 1

        record(
            "ADV-8. AuditLedgerV4 missing-cp, primary+mirror crash recovery, loss-reporting recovery, unsigned-cp, & concurrent writers",
            (
                st_v_final == 200
                and isinstance(body_v_final, dict)
                and body_v_final.get("valid") is True
                and body_v_final.get("checkpoint_verified") is True
                and miss_refused is True
                and miss_verify_before.get("valid") is False
                and rec_res.get("status") == "RECOVERED"
                and miss_verify_after.get("valid") is True
                and miss_verify_after.get("data_loss_recorded") is True
                and "unknown missing entries" in miss_verify_after.get("reason", "")
                and rec_logs.get("count") == 1
                and crash_verify.get("valid") is True
                and crash_verify.get("entries_verified") == 9
                and mirror_verify.get("valid") is True
                and mirror_verify.get("entries_verified") == 7
                and mirror_verify.get("data_loss_recorded") is False
                and loss_rec.get("expected_checkpoint_seq") == 12
                and loss_rec.get("missing_entries") == 5
                and loss_verify.get("valid") is True
                and loss_verify.get("data_loss_recorded") is True
                and loss_verify.get("missing_entries_recorded") == 5
                and st_rec_no == 401
                and unsigned_verify.get("valid") is False
                and false_alarms == 0
            ),
            f"live={body_v_final.get('entries_verified')}, primary_crash={crash_verify.get('entries_verified')}, mirror_crash={mirror_verify.get('entries_verified')}, loss_recorded={loss_verify.get('missing_entries_recorded')}, unsigned_rej={not unsigned_verify.get('valid')}, conc_alarms={false_alarms}/6",
        )

    finally:
        if mcp_main is not None:
            (out_dir / "mcp_main_transcript.json").write_text(json.dumps(mcp_main.transcript, indent=2), encoding="utf-8")
        if mcp_notok is not None:
            (out_dir / "mcp_notok_transcript.json").write_text(json.dumps(mcp_notok.transcript, indent=2), encoding="utf-8")
        for client in clients:
            client.close()
        _stop_server(srv_main, fh_main)
        _stop_server(srv_notok, fh_notok)
        _stop_server(srv_manifest, fh_manifest)
        _stop_server(srv_op, fh_op)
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
