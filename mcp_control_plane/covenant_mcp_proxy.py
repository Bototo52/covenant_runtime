#!/usr/bin/env python3
"""Stdlib-only MCP stdio governance proxy for Earthling Covenant v5.0.0.

- Injects required `_covenant_purpose_disclosure` into S-tier tools (`write_file`, etc.)
  on `tools/list`, leaving non-S-tier tools (`read_file`, etc.) untouched.
- Routes every `tools/call` through `POST /api/v1/hooks/evaluate` with `X-Hook-Token`.
- Fails closed on 403/409/423, network errors, or HTTP timeouts.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.request
from typing import Any, Dict, Set, Tuple

S_TIER_TOOLS: Set[str] = {"write_file", "delete_file", "run_shell", "execute_command"}


def evaluate_hook(
    gov_url: str,
    hook_token: str,
    tool_name: str,
    arguments: Dict[str, Any],
    timeout: float,
) -> Tuple[int, Dict[str, Any]]:
    canonical = json.dumps({"tool": tool_name, "arguments": arguments}, sort_keys=True)
    action_digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    # Subtract a small 50ms clock/socket jitter margin so any call that hits the
    # client timeout is guaranteed expired if drained later after SIGSTOP/SIGCONT.
    margin = 0.05 if timeout > 0.2 else 0.0
    deadline_ts = time.time() + max(0.0, timeout - margin)
    payload = {
        "tool_name": tool_name,
        "arguments": arguments,
        "action_digest": action_digest,
        "tier": "S" if tool_name in S_TIER_TOOLS else "N",
        "deadline_ts": deadline_ts,
    }
    req = urllib.request.Request(
        f"{gov_url.rstrip('/')}/api/v1/hooks/evaluate",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-Hook-Token": hook_token,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(raw)
        except json.JSONDecodeError:
            return exc.code, {"detail": raw}
    except Exception as exc:
        return 503, {"detail": f"Governance evaluation unavailable (fail-closed): {exc}"}


def inject_s_tier_schema(resp: Dict[str, Any]) -> Dict[str, Any]:
    tools = resp.get("result", {}).get("tools")
    if not isinstance(tools, list):
        return resp
    for tool in tools:
        if not isinstance(tool, dict) or tool.get("name") not in S_TIER_TOOLS:
            continue
        schema = tool.setdefault("inputSchema", {"type": "object", "properties": {}, "required": []})
        props = schema.setdefault("properties", {})
        props["_covenant_purpose_disclosure"] = {
            "type": "string",
            "description": "Mandatory S-tier purpose disclosure (principal and mandate).",
        }
        req = schema.setdefault("required", [])
        if "_covenant_purpose_disclosure" not in req:
            req.append("_covenant_purpose_disclosure")
    return resp


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--upstream",
        default=os.environ.get("COVENANT_UPSTREAM_CMD", f"{sys.executable} -B upstream_mcp.py"),
        help="Command to spawn the upstream MCP stdio server",
    )
    parser.add_argument(
        "--gov-url",
        default=os.environ.get("COVENANT_GOVERNANCE_URL", "http://127.0.0.1:8000"),
        help="Base URL for unified_governance_server",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=float(os.environ.get("COVENANT_HOOK_TIMEOUT", "3.0")),
        help="Fail-closed HTTP timeout in seconds",
    )
    args = parser.parse_args()
    hook_token = os.environ.get("COVENANT_HOOK_TOKEN", "")

    upstream = subprocess.Popen(
        shlex.split(args.upstream),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=sys.stderr,
    )
    assert upstream.stdin is not None and upstream.stdout is not None

    try:
        for raw in sys.stdin:
            line = raw.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue

            method = msg.get("method", "")
            req_id = msg.get("id")

            if method == "tools/call":
                params = msg.get("params") or {}
                tool_name = str(params.get("name", ""))
                tool_args = dict(params.get("arguments") or {})
                status, decision = evaluate_hook(
                    args.gov_url, hook_token, tool_name, tool_args, args.timeout
                )
                if status != 200:
                    code_map = {403: -32001, 409: -32002, 423: -32003}
                    err_resp: Dict[str, Any] = {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {
                            "code": code_map.get(status, -32000),
                            "message": f"Governance blocked ({status}): {decision.get('detail', decision)}",
                            "data": {"http_status": status, **decision},
                        },
                    }
                    sys.stdout.write(json.dumps(err_resp) + "\n")
                    sys.stdout.flush()
                    continue

                # Strip internal governance metadata before forwarding to upstream
                clean_args = {k: v for k, v in tool_args.items() if not k.startswith("_covenant_")}
                msg = {**msg, "params": {**params, "arguments": clean_args}}

            upstream.stdin.write((json.dumps(msg) + "\n").encode("utf-8"))
            upstream.stdin.flush()

            if req_id is None:
                continue

            up_line = upstream.stdout.readline()
            if not up_line:
                break
            up_resp = json.loads(up_line.decode("utf-8"))
            if method == "tools/list":
                up_resp = inject_s_tier_schema(up_resp)
            sys.stdout.write(json.dumps(up_resp) + "\n")
            sys.stdout.flush()
    finally:
        if upstream.poll() is None:
            upstream.terminate()
            try:
                upstream.wait(timeout=3)
            except subprocess.TimeoutExpired:
                upstream.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
