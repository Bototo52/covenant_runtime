#!/usr/bin/env python3
"""Live adversarial verification suite for the hardened Earthling Covenant MCP candidate.

Exercises real Uvicorn + covenant_mcp_proxy.py + upstream_mcp.py processes (no mocks):
  ADV-1: Stale TCP-backlog drain (SIGSTOP/SIGCONT) & expired deadline_ts fail-closed
  ADV-2: Quarantine (409) path canonicalization bypass probes + non-restricted control
  ADV-3: Fail-closed COVENANT_HOOK_TOKEN auth (unset token & invalid token)
  ADV-4: Strict JSON-RPC 2.0 envelope compliance (no top-level halt_id leak)
  ADV-5: S-tier disclosure edge cases + live /api/v1/audit/verify & log filtering
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from sandbox_smoke_test import MCPStdioClient, http_json, is_mcp_error_or_blocked, wait_for_health


@dataclass
class CheckResult:
    name: str
    passed: bool
    detail: str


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

    host = "127.0.0.1"
    port_main = 8010
    port_notok = 8011
    base_main = f"http://{host}:{port_main}"
    base_notok = f"http://{host}:{port_notok}"

    op_token = f"adv-op-{secrets.token_hex(8)}"
    hook_token = f"adv-hook-{secrets.token_hex(8)}"
    ledger_main = out_dir / "adv_main_ledger.sqlite3"
    ledger_notok = out_dir / "adv_notok_ledger.sqlite3"

    env_main = dict(os.environ)
    env_main.update(
        {
            "EC_TAS_OPERATOR_TOKEN": op_token,
            "COVENANT_HOOK_TOKEN": hook_token,
            "COVENANT_GOVERNANCE_URL": base_main,
            "COVENANT_LEDGER_DB": str(ledger_main),
            "AUDIT_LEDGER_PATH": str(ledger_main),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
    )

    env_notok = dict(os.environ)
    env_notok.pop("COVENANT_HOOK_TOKEN", None)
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
    mcp_main: Optional[MCPStdioClient] = None
    mcp_notok: Optional[MCPStdioClient] = None

    try:
        # Boot main hardened server
        srv_main, fh_main = _start_server(host, port_main, env_main, out_dir / "server_main.log")
        wait_for_health(base_main)

        # Boot MCP proxy connected to main server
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

        # Direct expired deadline_ts probe with HALT content (must 408 and NOT trigger a halt or audit row)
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
        st_stale, body_stale = http_json(
            f"{base_main}/api/v1/hooks/evaluate",
            method="POST",
            headers={"X-Hook-Token": hook_token},
            body=stale_payload,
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

        # Negative control: non-restricted paths must NOT false-positive (both sandbox and root-prefix boundary)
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
        st_root_ctrl, body_root_ctrl = http_json(
            f"{base_main}/api/v1/hooks/evaluate",
            method="POST",
            headers={"X-Hook-Token": hook_token},
            body={
                "tool_name": "read_file",
                "arguments": {"path": "/etc_safe/probe.txt"},
                "action_digest": hashlib.sha256(b"root-prefix-boundary-control").hexdigest(),
                "tier": "N",
                "deadline_ts": time.time() + 5.0,
            },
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
                and st_q_logs == 200
                and isinstance(body_q, dict)
                and body_q.get("count") == 9
            ),
            f"verify_no_tok={st_v_no}, verify={body_v}, q409_count={body_q.get('count') if isinstance(body_q, dict) else body_q}",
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
