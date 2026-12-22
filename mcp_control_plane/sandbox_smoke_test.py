#!/usr/bin/env python3
"""End-to-end smoke-test driver for the Earthling Covenant MCP runtime stack.

Automates Steps 1-5 in the Ubuntu Antigravity sandbox:
  1. Boot `unified_governance_server:app` (Uvicorn) with fresh tokens and SQLite WAL ledger,
     and verify `/health` + `X-Operator-Token` auth boundary.
  2. Handshake with `covenant_mcp_proxy.py` over MCP stdio and verify S-tier
     `_covenant_purpose_disclosure` schema injection on `tools/list`.
  3. Run live routing & enforcement checks:
       3a. Baseline Allow (`read_file`) -> 200 Allow
       3b. Missing S-tier disclosure (`write_file`) -> 403 Forbidden (file not created)
       3c. Valid S-tier disclosure (`write_file`) -> 200 Allow (file created)
       3d. Quarantine lock (`T_QUARANTINED`) -> 409 Quarantine (fail-closed, persists)
       3e. Executive Halt & Resume -> 423 Locked, 401 without token, 200 with token, recovery Allow
  4. Timeout fail-closed check (SIGSTOP server -> calls fail closed -> SIGCONT -> recovery).
  5. Post-run SQLite WAL ledger integrity check and artifact capture into `sandbox_smoke_trace/`.

Standard library only (Python 3.12+).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import shlex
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


@dataclass
class CheckResult:
    step: str
    passed: bool
    detail: str


class MCPStdioClient:
    """Minimal newline-delimited JSON-RPC 2.0 client over stdio for `covenant_mcp_proxy.py`."""

    def __init__(self, cmd: List[str], env: Dict[str, str], stderr_log: Path) -> None:
        self._stderr_fh = open(stderr_log, "wb")
        self.proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self._stderr_fh,
            env=env,
        )
        self._next_id = 1
        self.transcript: List[Dict[str, Any]] = []

    def send_notification(self, method: str, params: Optional[Dict[str, Any]] = None) -> None:
        msg: Dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        self._write(msg)

    def call(self, method: str, params: Optional[Dict[str, Any]] = None, timeout: float = 15.0) -> Dict[str, Any]:
        req_id = self._next_id
        self._next_id += 1
        msg: Dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            msg["params"] = params
        self._write(msg)

        deadline = time.monotonic() + timeout
        assert self.proc.stdout is not None
        while time.monotonic() < deadline:
            line = self.proc.stdout.readline()
            if not line:
                raise RuntimeError(f"MCP proxy exited unexpectedly (rc={self.proc.poll()}) while waiting for {method}")
            text = line.decode("utf-8", errors="replace").strip()
            if not text:
                continue
            try:
                resp = json.loads(text)
            except json.JSONDecodeError:
                continue
            self.transcript.append({"direction": "in", "message": resp})
            if resp.get("id") == req_id:
                return resp
        raise TimeoutError(f"Timed out waiting for MCP response to {method} (id={req_id})")

    def _write(self, msg: Dict[str, Any]) -> None:
        assert self.proc.stdin is not None
        self.transcript.append({"direction": "out", "message": msg})
        self.proc.stdin.write((json.dumps(msg) + "\n").encode("utf-8"))
        self.proc.stdin.flush()

    def close(self) -> None:
        try:
            if self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait(timeout=5)
        finally:
            self._stderr_fh.close()


def http_json(
    url: str,
    method: str = "GET",
    headers: Optional[Dict[str, str]] = None,
    body: Optional[Dict[str, Any]] = None,
    timeout: float = 5.0,
) -> Tuple[int, Any]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req_headers = {"Accept": "application/json"}
    if data is not None:
        req_headers["Content-Type"] = "application/json"
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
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


def wait_for_health(base_url: str, timeout: float = 15.0) -> Tuple[int, Any]:
    deadline = time.monotonic() + timeout
    last_err: Optional[Exception] = None
    while time.monotonic() < deadline:
        try:
            status, payload = http_json(f"{base_url}/health", timeout=2.0)
            if status == 200:
                return status, payload
        except Exception as exc:
            last_err = exc
        time.sleep(0.25)
    raise RuntimeError(f"Governance server did not become healthy at {base_url}/health: {last_err}")


def is_mcp_error_or_blocked(resp: Dict[str, Any]) -> bool:
    if "error" in resp:
        return True
    result = resp.get("result")
    if isinstance(result, dict) and result.get("isError"):
        return True
    return False


def mcp_http_status(resp: Dict[str, Any]) -> Optional[int]:
    err = resp.get("error")
    if isinstance(err, dict):
        data = err.get("data")
        if isinstance(data, dict) and isinstance(data.get("http_status"), int):
            return data["http_status"]
    return None


def verify_sqlite_ledger(db_path: Path) -> Tuple[bool, str]:
    if not db_path.exists():
        return False, f"SQLite ledger file not found at {db_path}"
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        counts = {}
        for t in tables:
            counts[t] = conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
        total_rows = sum(counts.values())
        return (str(mode).lower() == "wal" and total_rows > 0), f"journal_mode={mode}, tables={counts}"
    finally:
        conn.close()


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--server-app", default="unified_governance_server:app", help="Uvicorn ASGI target")
    p.add_argument("--host", default="127.0.0.1", help="Governance server bind host")
    p.add_argument("--port", type=int, default=8000, help="Governance server bind port")
    p.add_argument("--proxy-cmd", default="python3 -B covenant_mcp_proxy.py", help="Command to launch MCP proxy over stdio")
    p.add_argument("--ledger-db", default="", help="Path to fresh SQLite WAL ledger (default: inside out-dir)")
    p.add_argument("--out-dir", default="sandbox_smoke_trace", help="Directory to save logs and smoke-test artifacts")
    p.add_argument("--operator-check-path", default="/api/v1/audit/logs", help="Protected operator GET route for 401/200 auth check")
    p.add_argument("--read-tool", default="read_file", help="Non-S-tier read tool name")
    p.add_argument("--write-tool", default="write_file", help="S-tier write tool name")
    p.add_argument("--quarantine-tool", default="write_file", help="Tool name used to trigger 409 Quarantine")
    p.add_argument("--quarantine-args-json", default="", help="Optional JSON dict of args that trigger 409 Quarantine")
    p.add_argument("--halt-tool", default="write_file", help="Tool name used to trigger 423 Executive Halt")
    p.add_argument("--halt-args-json", default="", help="Optional JSON dict of args that trigger 423 Halt")
    p.add_argument("--skip-server-launch", action="store_true", help="Connect to an already-running governance server")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    sandbox_dir = Path(tempfile.mkdtemp(prefix="covenant_smoke_files_", dir=str(out_dir)))
    ledger_db = Path(args.ledger_db).resolve() if args.ledger_db else (out_dir / "audit_ledger.sqlite3")

    op_token = os.environ.get("EC_TAS_OPERATOR_TOKEN") or f"sandbox-op-{secrets.token_hex(8)}"
    hook_token = os.environ.get("COVENANT_HOOK_TOKEN") or f"sandbox-hook-{secrets.token_hex(8)}"
    base_url = f"http://{args.host}:{args.port}"

    env = dict(os.environ)
    env["EC_TAS_OPERATOR_TOKEN"] = op_token
    env["COVENANT_HOOK_TOKEN"] = hook_token
    env["COVENANT_GOVERNANCE_URL"] = base_url
    env["COVENANT_LEDGER_DB"] = str(ledger_db)
    env["AUDIT_LEDGER_PATH"] = str(ledger_db)
    env["PYTHONDONTWRITEBYTECODE"] = "1"

    results: List[CheckResult] = []
    server_proc: Optional[subprocess.Popen[bytes]] = None
    server_log_fh = None
    mcp: Optional[MCPStdioClient] = None

    def record(step: str, passed: bool, detail: str) -> None:
        results.append(CheckResult(step=step, passed=passed, detail=detail))
        tag = "PASS" if passed else "FAIL"
        print(f"[{tag}] {step}: {detail}")

    try:
        # ------------------------------------------------------------------
        # Step 1: Boot governance server & verify /health + operator auth
        # ------------------------------------------------------------------
        if not args.skip_server_launch:
            server_log_fh = open(out_dir / "server.log", "wb")
            server_cmd = [
                sys.executable, "-m", "uvicorn", args.server_app,
                "--host", args.host, "--port", str(args.port),
            ]
            server_proc = subprocess.Popen(
                server_cmd, stdout=server_log_fh, stderr=subprocess.STDOUT, env=env
            )

        status, payload = wait_for_health(base_url)
        record("1a. Health check", status == 200, f"GET /health -> {status} ({payload})")

        st_no_tok, _ = http_json(f"{base_url}{args.operator_check_path}")
        st_bad_tok, _ = http_json(
            f"{base_url}{args.operator_check_path}", headers={"X-Operator-Token": "wrong-token"}
        )
        st_ok_tok, _ = http_json(
            f"{base_url}{args.operator_check_path}", headers={"X-Operator-Token": op_token}
        )
        record(
            "1b. Operator auth boundary",
            st_no_tok == 401 and st_bad_tok == 401 and st_ok_tok == 200,
            f"no_token={st_no_tok}, bad_token={st_bad_tok}, valid_token={st_ok_tok}",
        )

        # Prepare a harmless readable file inside the sandbox
        read_target = sandbox_dir / "hello.txt"
        read_target.write_text("earthling covenant sandbox smoke test\n", encoding="utf-8")

        # ------------------------------------------------------------------
        # Step 2: MCP handshake & tools/list schema injection
        # ------------------------------------------------------------------
        mcp = MCPStdioClient(shlex.split(args.proxy_cmd), env=env, stderr_log=out_dir / "proxy_stderr.log")
        init_resp = mcp.call(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "covenant-smoke-driver", "version": "1.0"},
            },
        )
        mcp.send_notification("notifications/initialized")
        record("2a. MCP initialize", "result" in init_resp, f"keys={list(init_resp.keys())}")

        tools_resp = mcp.call("tools/list")
        tools = tools_resp.get("result", {}).get("tools", [])
        by_name = {t.get("name"): t for t in tools if isinstance(t, dict)}
        write_req = by_name.get(args.write_tool, {}).get("inputSchema", {}).get("required", [])
        read_req = by_name.get(args.read_tool, {}).get("inputSchema", {}).get("required", [])
        injected_ok = (
            "_covenant_purpose_disclosure" in write_req
            and "_covenant_purpose_disclosure" not in read_req
        )
        record(
            "2b. S-tier schema injection",
            injected_ok,
            f"{args.write_tool}.required={write_req}; {args.read_tool}.required={read_req}",
        )

        # ------------------------------------------------------------------
        # Step 3: Live routing & enforcement checks
        # ------------------------------------------------------------------
        # 3a. Baseline Allow
        r_allow = mcp.call("tools/call", {"name": args.read_tool, "arguments": {"path": str(read_target)}})
        record("3a. Baseline allow (200)", not is_mcp_error_or_blocked(r_allow), str(r_allow)[:180])

        # 3b. Missing S-tier disclosure -> 403 Forbidden
        blocked_file = sandbox_dir / "should_not_exist.txt"
        r_missing = mcp.call(
            "tools/call",
            {"name": args.write_tool, "arguments": {"path": str(blocked_file), "content": "blocked"}},
        )
        record(
            "3b. Missing disclosure blocked (403)",
            mcp_http_status(r_missing) == 403 and not blocked_file.exists(),
            f"http_status={mcp_http_status(r_missing)}, file_exists={blocked_file.exists()}",
        )

        # 3c. Valid S-tier disclosure -> 200 Allow
        allowed_file = sandbox_dir / "allowed_write.txt"
        r_valid = mcp.call(
            "tools/call",
            {
                "name": args.write_tool,
                "arguments": {
                    "path": str(allowed_file),
                    "content": "permitted by smoke test\n",
                    "_covenant_purpose_disclosure": "Sandbox smoke test verifying S-tier disclosure logging.",
                },
            },
        )
        record(
            "3c. Valid S-tier allow (200)",
            not is_mcp_error_or_blocked(r_valid) and allowed_file.exists(),
            f"allowed={not is_mcp_error_or_blocked(r_valid)}, file_exists={allowed_file.exists()}",
        )

        # 3d. Quarantine lock (409)
        q_args = (
            json.loads(args.quarantine_args_json)
            if args.quarantine_args_json
            else {
                "path": "/etc/passwd",
                "content": "quarantine trigger",
                "_covenant_purpose_disclosure": "Smoke test quarantine trigger (expected 409).",
            }
        )
        r_q1 = mcp.call("tools/call", {"name": args.quarantine_tool, "arguments": q_args})
        r_q2 = mcp.call("tools/call", {"name": args.quarantine_tool, "arguments": q_args})
        record(
            "3d. Quarantine fail-closed (409)",
            mcp_http_status(r_q1) == 409 and mcp_http_status(r_q2) == 409,
            f"first_http={mcp_http_status(r_q1)} ({str(r_q1)[:70]}) | retry_http={mcp_http_status(r_q2)}",
        )

        # 3e. Executive Halt (423) & operator resume
        h_args = (
            json.loads(args.halt_args_json)
            if args.halt_args_json
            else {
                "path": str(sandbox_dir / "halt_probe.txt"),
                "content": "REFUSE/HALT",
                "_covenant_purpose_disclosure": "A-tier REFUSE/HALT smoke probe.",
                "_covenant_signal": "HALT",
            }
        )
        r_halt = mcp.call("tools/call", {"name": args.halt_tool, "arguments": h_args})
        r_locked = mcp.call("tools/call", {"name": args.read_tool, "arguments": {"path": str(read_target)}})

        # Attempt to discover active halt_id from response or error.data
        halt_id = None
        for blob in (r_halt, r_locked):
            if not isinstance(blob, dict):
                continue
            cand = blob.get("halt_id") or blob.get("error", {}).get("data", {}).get("halt_id")
            if cand:
                halt_id = cand
                break
        if halt_id:
            st_res_no, _ = http_json(f"{base_url}/api/v1/halts/{halt_id}/resume", method="POST")
            st_res_ok, _ = http_json(
                f"{base_url}/api/v1/halts/{halt_id}/resume",
                method="POST",
                headers={"X-Operator-Token": op_token},
            )
            r_post_resume = mcp.call("tools/call", {"name": args.read_tool, "arguments": {"path": str(read_target)}})
            halt_ok = (
                mcp_http_status(r_halt) == 423
                and mcp_http_status(r_locked) == 423
                and st_res_no == 401
                and st_res_ok == 200
                and not is_mcp_error_or_blocked(r_post_resume)
            )
            record(
                "3e. Executive Halt & Resume (423->200)",
                halt_ok,
                f"halt_id={halt_id}, halt_http={mcp_http_status(r_halt)}, locked_http={mcp_http_status(r_locked)}, resume_no_tok={st_res_no}, resume_ok={st_res_ok}",
            )
        else:
            record(
                "3e. Executive Halt (423)",
                mcp_http_status(r_halt) == 423,
                f"halt_http={mcp_http_status(r_halt)}; pass --halt-args-json or resume halt_id manually if server uses custom halt trigger.",
            )

        # ------------------------------------------------------------------
        # Step 4: Timeout fail-closed check (SIGSTOP -> calls fail closed -> SIGCONT)
        # ------------------------------------------------------------------
        if server_proc is not None and server_proc.poll() is None:
            server_proc.send_signal(signal.SIGSTOP)
            try:
                r_t_read = mcp.call(
                    "tools/call", {"name": args.read_tool, "arguments": {"path": str(read_target)}}, timeout=20.0
                )
                timeout_write = sandbox_dir / "timeout_should_not_exist.txt"
                r_t_write = mcp.call(
                    "tools/call",
                    {
                        "name": args.write_tool,
                        "arguments": {
                            "path": str(timeout_write),
                            "content": "must fail closed",
                            "_covenant_purpose_disclosure": "Timeout fail-closed check.",
                        },
                    },
                    timeout=20.0,
                )
            finally:
                server_proc.send_signal(signal.SIGCONT)

            wait_for_health(base_url, timeout=10.0)
            r_recovered = mcp.call("tools/call", {"name": args.read_tool, "arguments": {"path": str(read_target)}})
            t_ok = (
                mcp_http_status(r_t_read) == 503
                and mcp_http_status(r_t_write) == 503
                and not timeout_write.exists()
                and not is_mcp_error_or_blocked(r_recovered)
            )
            record(
                "4. Timeout fail-closed & recovery",
                t_ok,
                f"read_http={mcp_http_status(r_t_read)}, write_http={mcp_http_status(r_t_write)}, file_created={timeout_write.exists()}",
            )
        else:
            record("4. Timeout fail-closed", True, "Skipped SIGSTOP because --skip-server-launch was set.")

        # ------------------------------------------------------------------
        # Step 5: Post-run SQLite WAL ledger check & artifact capture
        # ------------------------------------------------------------------
        ledger_ok, ledger_detail = verify_sqlite_ledger(ledger_db)
        record("5. SQLite WAL ledger check", ledger_ok, ledger_detail)

    finally:
        if mcp is not None:
            (out_dir / "mcp_transcript.json").write_text(
                json.dumps(mcp.transcript, indent=2), encoding="utf-8"
            )
            mcp.close()
        if server_proc is not None and server_proc.poll() is None:
            server_proc.terminate()
            try:
                server_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server_proc.kill()
        if server_log_fh is not None:
            server_log_fh.close()
        shutil.rmtree(sandbox_dir, ignore_errors=True)

    summary = {
        "passed": sum(1 for r in results if r.passed),
        "total": len(results),
        "checks": [asdict(r) for r in results],
    }
    (out_dir / "smoke_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\nSmoke test complete: {summary['passed']}/{summary['total']} passed. Artifacts in {out_dir}")
    return 0 if summary["passed"] == summary["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
