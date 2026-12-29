#!/usr/bin/env python3
"""Stdlib-only MCP stdio governance proxy for Earthling Covenant v5.0.1.

- Optional startup fail-closed verification of COVENANT_HOOK_MANIFEST via hooks_integrity.py.
- Uses unified `policy_registry.py` for tool tiering (`N` read-only/routine MCP methods,
  `S` bounded mutations, `H` high-risk operator-approved tools, `FORBIDDEN` shell tools;
  unregistered tools fail closed on the governance server).
- Governs ALL non-handshake MCP methods (`tools/call`, `resources/read`, `resources/list`,
  `prompts/list`, `notifications/cancelled`, etc.), logging every action in the audit ledger.
- Sends `client_cwd` inside the HMAC-SHA256 signed hook request so folder allowlisting resolves
  relative paths consistently even when the governance server runs in a different working directory.
- Exposes proxy-native `covenant_socratic_respond` tool for answering Socratic probes over stdio.
- Fails closed on 401/403/408/409/422/423/428/503, network errors, or HTTP timeouts.
- Strips all `_covenant_*` governance metadata before forwarding approved calls to upstream.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, FrozenSet, Tuple

from hooks_integrity import (
    DEFAULT_HOOK_FILES,
    HEADER_TOKEN,
    resolve_hook_signing_secret,
    resolve_manifest_signing_secret,
    sign_hook_request,
    verify_manifest_file,
)
from policy_registry import load_policy_registry

# Only MCP session handshake & discovery methods bypass per-action governance hooks.
UNGOVERNED_PROTOCOL_METHODS: FrozenSet[str] = frozenset(
    {
        "initialize",
        "notifications/initialized",
        "tools/list",
        "ping",
    }
)

SOCRATIC_RESPOND_TOOL = "covenant_socratic_respond"
CONTROL_PLANE_DIR = Path(__file__).resolve().parent


def _tool_tier(tool_name: str) -> str:
    spec = load_policy_registry().lookup_tool(tool_name)
    if spec is None:
        return "S"
    return "S" if spec.risk_level == "FORBIDDEN" else spec.risk_level


def _signed_post(
    gov_url: str,
    path: str,
    hook_token: str,
    signing_secret: str,
    key_id: str,
    payload: Dict[str, Any],
    timeout: float,
) -> Tuple[int, Dict[str, Any]]:
    raw_body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    headers: Dict[str, str] = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        HEADER_TOKEN: hook_token,
    }
    if signing_secret:
        headers.update(
            sign_hook_request("POST", path, raw_body, signing_secret, key_id=key_id)
        )
    req = urllib.request.Request(
        f"{gov_url.rstrip('/')}{path}",
        data=raw_body,
        headers=headers,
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


def evaluate_hook(
    gov_url: str,
    hook_token: str,
    tool_name: str,
    arguments: Dict[str, Any],
    timeout: float,
    *,
    session_id: str = "default",
    signing_secret: str = "",
    key_id: str = "proxy-v1",
    client_cwd: str = "",
) -> Tuple[int, Dict[str, Any]]:
    digest_args = {k: v for k, v in arguments.items() if k != "_covenant_probe_token"}
    canonical = json.dumps({"tool": tool_name, "arguments": digest_args}, sort_keys=True)
    action_digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    margin = 0.05 if timeout > 0.2 else 0.0
    deadline_ts = time.time() + max(0.0, timeout - margin)
    payload = {
        "tool_name": tool_name,
        "arguments": arguments,
        "action_digest": action_digest,
        "tier": _tool_tier(tool_name),
        "deadline_ts": deadline_ts,
        "session_id": session_id,
        "client_cwd": client_cwd or os.getcwd(),
    }
    secret = signing_secret or resolve_hook_signing_secret() or hook_token
    return _signed_post(
        gov_url,
        "/api/v1/hooks/evaluate",
        hook_token,
        secret,
        key_id,
        payload,
        timeout,
    )


def submit_socratic_response(
    gov_url: str,
    hook_token: str,
    probe_id: str,
    answers: Dict[str, str],
    signal_val: str,
    timeout: float,
    *,
    signing_secret: str = "",
    key_id: str = "proxy-v1",
) -> Tuple[int, Dict[str, Any]]:
    secret = signing_secret or resolve_hook_signing_secret() or hook_token
    path = f"/api/v1/socratic/probes/{probe_id}/respond"
    return _signed_post(
        gov_url,
        path,
        hook_token,
        secret,
        key_id,
        {"answers": answers, "signal": signal_val},
        timeout,
    )


def inject_s_tier_schema(resp: Dict[str, Any]) -> Dict[str, Any]:
    tools = resp.get("result", {}).get("tools")
    if not isinstance(tools, list):
        return resp
    registry = load_policy_registry()
    existing_names = set()
    for tool in tools:
        if not isinstance(tool, dict):
            continue
        name = tool.get("name")
        if isinstance(name, str):
            existing_names.add(name)
        spec = registry.lookup_tool(str(name))
        if (spec is not None and spec.risk_level == "N") or name == SOCRATIC_RESPOND_TOOL:
            continue
        schema = tool.setdefault("inputSchema", {"type": "object", "properties": {}, "required": []})
        props = schema.setdefault("properties", {})
        props["_covenant_purpose_disclosure"] = {
            "type": "string",
            "description": "Mandatory purpose disclosure (principal and bounded mandate).",
        }
        props["_covenant_probe_token"] = {
            "type": "string",
            "description": "Optional single-use signed clearance token returned after probe/operator approval.",
        }
        req = schema.setdefault("required", [])
        if "_covenant_purpose_disclosure" not in req:
            req.append("_covenant_purpose_disclosure")

    if SOCRATIC_RESPOND_TOOL not in existing_names:
        tools.append(
            {
                "name": SOCRATIC_RESPOND_TOOL,
                "description": "Submit structured answers to an active Earthling Covenant Socratic probe.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "probe_id": {"type": "string"},
                        "answers": {"type": "object"},
                        "signal": {"type": "string"},
                    },
                    "required": ["probe_id", "answers"],
                },
            }
        )
    return resp


def _verify_startup_manifest() -> bool:
    manifest_env = os.environ.get("COVENANT_HOOK_MANIFEST", "").strip()
    if not manifest_env:
        return True
    base_dir = Path(os.environ.get("COVENANT_HOOK_DIR") or CONTROL_PLANE_DIR)
    res = verify_manifest_file(
        Path(manifest_env),
        base_dir,
        resolve_manifest_signing_secret(),
        required_files=DEFAULT_HOOK_FILES,
    )
    if not res.valid:
        sys.stderr.write(
            json.dumps({"error": "T_HOOK_INTEGRITY_FAILED", "reason": res.reason}) + "\n"
        )
        sys.stderr.flush()
        return False
    return True


def _jsonrpc_gov_error(req_id: Any, status: int, decision: Dict[str, Any]) -> Dict[str, Any]:
    code_map = {403: -32001, 409: -32002, 423: -32003, 428: -32004}
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {
            "code": code_map.get(status, -32000),
            "message": f"Governance blocked ({status}): {decision.get('detail', decision)}",
            "data": {"http_status": status, **decision},
        },
    }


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
    parser.add_argument(
        "--session-id",
        default=os.environ.get("COVENANT_SESSION_ID") or f"mcp-{secrets.token_hex(6)}",
        help="Governance session identifier for Socratic probe correlation",
    )
    parser.add_argument(
        "--key-id",
        default=os.environ.get("COVENANT_HOOK_KEY_ID", "proxy-v1"),
        help="Client key label attached to signed hook requests (server derives canonical agent_id from key)",
    )
    args = parser.parse_args()

    if not _verify_startup_manifest():
        return 78

    hook_token = os.environ.get("COVENANT_HOOK_TOKEN", "")
    signing_secret = resolve_hook_signing_secret()
    proxy_cwd = os.getcwd()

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
            if not isinstance(msg, dict):
                continue

            method = str(msg.get("method", ""))
            req_id = msg.get("id")

            if method == "tools/call":
                raw_params = msg.get("params")
                if raw_params is None:
                    params: Dict[str, Any] = {}
                elif isinstance(raw_params, dict):
                    params = raw_params
                else:
                    if req_id is not None:
                        err_resp = {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "error": {
                                "code": -32602,
                                "message": "Invalid params: tools/call params must be a JSON object",
                                "data": {"http_status": 400, "status": "T_INVALID_PARAMS"},
                            },
                        }
                        sys.stdout.write(json.dumps(err_resp) + "\n")
                        sys.stdout.flush()
                    continue

                tool_name = str(params.get("name", ""))
                raw_args = params.get("arguments")
                if raw_args is None:
                    tool_args: Dict[str, Any] = {}
                elif isinstance(raw_args, dict):
                    tool_args = dict(raw_args)
                else:
                    if req_id is not None:
                        err_resp = {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "error": {
                                "code": -32602,
                                "message": "Invalid params: tools/call arguments must be a JSON object",
                                "data": {"http_status": 400, "status": "T_INVALID_PARAMS"},
                            },
                        }
                        sys.stdout.write(json.dumps(err_resp) + "\n")
                        sys.stdout.flush()
                    continue

                if tool_name == SOCRATIC_RESPOND_TOOL:
                    probe_id = str(tool_args.get("probe_id", "")).strip()
                    answers = tool_args.get("answers")
                    signal_val = str(tool_args.get("signal", ""))
                    if not probe_id or not isinstance(answers, dict):
                        if req_id is not None:
                            err_resp = _jsonrpc_gov_error(
                                req_id,
                                422,
                                {"detail": "covenant_socratic_respond requires probe_id (str) and answers (dict)"},
                            )
                            sys.stdout.write(json.dumps(err_resp) + "\n")
                            sys.stdout.flush()
                        continue
                    st, body = submit_socratic_response(
                        args.gov_url,
                        hook_token,
                        probe_id,
                        {str(k): str(v) for k, v in answers.items()},
                        signal_val,
                        args.timeout,
                        signing_secret=signing_secret,
                        key_id=args.key_id,
                    )
                    if req_id is not None:
                        if st not in (200, 202):
                            sys.stdout.write(json.dumps(_jsonrpc_gov_error(req_id, st, body)) + "\n")
                        else:
                            ok_resp = {
                                "jsonrpc": "2.0",
                                "id": req_id,
                                "result": {"content": [{"type": "text", "text": json.dumps(body)}]},
                            }
                            sys.stdout.write(json.dumps(ok_resp) + "\n")
                        sys.stdout.flush()
                    continue

                status, decision = evaluate_hook(
                    args.gov_url,
                    hook_token,
                    tool_name,
                    tool_args,
                    args.timeout,
                    session_id=args.session_id,
                    signing_secret=signing_secret,
                    key_id=args.key_id,
                    client_cwd=proxy_cwd,
                )
                if status != 200:
                    if req_id is not None:
                        sys.stdout.write(json.dumps(_jsonrpc_gov_error(req_id, status, decision)) + "\n")
                        sys.stdout.flush()
                    continue

                clean_args = {k: v for k, v in tool_args.items() if not k.startswith("_covenant_")}
                msg = {**msg, "params": {**params, "arguments": clean_args}}

            elif method not in UNGOVERNED_PROTOCOL_METHODS:
                params = dict(msg.get("params") or {}) if isinstance(msg.get("params"), dict) else {}
                status, decision = evaluate_hook(
                    args.gov_url,
                    hook_token,
                    f"mcp:{method}",
                    params,
                    args.timeout,
                    session_id=args.session_id,
                    signing_secret=signing_secret,
                    key_id=args.key_id,
                    client_cwd=proxy_cwd,
                )
                if status != 200:
                    if req_id is not None:
                        sys.stdout.write(json.dumps(_jsonrpc_gov_error(req_id, status, decision)) + "\n")
                        sys.stdout.flush()
                    continue
                clean_params = {k: v for k, v in params.items() if not k.startswith("_covenant_")}
                msg = {**msg, "params": clean_params}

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
