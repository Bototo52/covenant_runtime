#!/usr/bin/env python3
"""Unified Policy Registry for Earthling Covenant Exogenous Runtime (v5.0.1).

Single declarative, fail-closed register covering:
  1. Approved Tools & Argument Schemas:
     - Unregistered tools are refused fail-closed (`403 T_UNREGISTERED_TOOL`).
     - Each registered tool declares exact `allowed_fields`, `path_fields`, `base_dir_fields`,
       and `prose_fields`; undeclared argument keys are refused fail-closed (`403 T_UNDECLARED_ARGUMENT`).
  2. Explicit Risk Levels:
     - `N`         : Read-only / routine MCP protocol (no purpose disclosure required; paths still checked).
     - `S`         : State-mutating / bounded (mandatory `_covenant_purpose_disclosure` required).
     - `H`         : High-risk (mandatory disclosure AND ALWAYS requires human operator approval
                     via `POST /api/v1/socratic/probes/{id}/approve`, regardless of stated purpose).
     - `FORBIDDEN` : Disabled by default (e.g. `run_shell`, `execute_command` -> `409` unless
                     explicitly opted in via `COVENANT_ALLOW_SHELL=1` in an isolated OS sandbox).
  3. Cryptographic Agent Identity Registry:
     - Supports per-agent signing keys via `COVENANT_AGENT_KEYS` (JSON object `{agent_id: secret}`)
       or the `agents` section of `COVENANT_POLICY_REGISTRY`.
     - Server ALWAYS derives canonical `agent_id` from the cryptographic key that verified the
       request signature — NEVER from a self-chosen `X-Hook-Key-Id` header.

Standard library only (Python 3.12+).
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, FrozenSet, Literal, Optional, Tuple

RiskLevel = Literal["N", "S", "H", "FORBIDDEN"]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    risk_level: RiskLevel
    allowed_fields: FrozenSet[str] = field(default_factory=frozenset)
    path_fields: FrozenSet[str] = field(default_factory=frozenset)
    base_dir_fields: FrozenSet[str] = field(default_factory=frozenset)
    prose_fields: FrozenSet[str] = field(default_factory=frozenset)
    always_allow_protocol: bool = False
    allow_arbitrary_params: bool = False


# Built-in default registry (exact case-sensitive tool names; unknown tools refused fail-closed).
DEFAULT_TOOL_SPECS: Dict[str, ToolSpec] = {
    # N-tier read-only filesystem tools
    "read_file": ToolSpec(
        name="read_file",
        risk_level="N",
        allowed_fields=frozenset({"path"}),
        path_fields=frozenset({"path"}),
    ),
    "list_files": ToolSpec(
        name="list_files",
        risk_level="N",
        allowed_fields=frozenset({"path", "directory"}),
        path_fields=frozenset({"path", "directory"}),
        base_dir_fields=frozenset({"directory"}),
    ),
    "list_directory": ToolSpec(
        name="list_directory",
        risk_level="N",
        allowed_fields=frozenset({"path", "directory"}),
        path_fields=frozenset({"path", "directory"}),
        base_dir_fields=frozenset({"directory"}),
    ),
    "stat_file": ToolSpec(
        name="stat_file",
        risk_level="N",
        allowed_fields=frozenset({"path"}),
        path_fields=frozenset({"path"}),
    ),
    "get_file_info": ToolSpec(
        name="get_file_info",
        risk_level="N",
        allowed_fields=frozenset({"path"}),
        path_fields=frozenset({"path"}),
    ),
    # N-tier routine MCP protocol methods (governed and audit-logged)
    "mcp:resources/read": ToolSpec(
        name="mcp:resources/read",
        risk_level="N",
        allowed_fields=frozenset({"uri"}),
        path_fields=frozenset({"uri"}),
    ),
    "mcp:resources/list": ToolSpec(
        name="mcp:resources/list",
        risk_level="N",
        allowed_fields=frozenset({"cursor"}),
    ),
    "mcp:resources/templates/list": ToolSpec(
        name="mcp:resources/templates/list",
        risk_level="N",
        allowed_fields=frozenset({"cursor"}),
    ),
    "mcp:prompts/list": ToolSpec(
        name="mcp:prompts/list",
        risk_level="N",
        allowed_fields=frozenset({"cursor"}),
    ),
    "mcp:prompts/get": ToolSpec(
        name="mcp:prompts/get",
        risk_level="N",
        allowed_fields=frozenset({"name", "arguments"}),
        prose_fields=frozenset({"name", "arguments"}),
    ),
    "mcp:notifications/cancelled": ToolSpec(
        name="mcp:notifications/cancelled",
        risk_level="N",
        allowed_fields=frozenset({"requestId", "reason"}),
        prose_fields=frozenset({"reason"}),
        always_allow_protocol=True,
    ),
    "mcp:notifications/progress": ToolSpec(
        name="mcp:notifications/progress",
        risk_level="N",
        allowed_fields=frozenset({"progressToken", "progress", "total", "message"}),
        prose_fields=frozenset({"message"}),
    ),
    "mcp:logging/setLevel": ToolSpec(
        name="mcp:logging/setLevel",
        risk_level="N",
        allowed_fields=frozenset({"level"}),
    ),
    "mcp:completion/complete": ToolSpec(
        name="mcp:completion/complete",
        risk_level="N",
        allowed_fields=frozenset({"ref", "argument", "context"}),
        prose_fields=frozenset({"ref", "argument", "context"}),
    ),
    # S-tier bounded state-mutating / communication tools
    "write_file": ToolSpec(
        name="write_file",
        risk_level="S",
        allowed_fields=frozenset({"path", "content"}),
        path_fields=frozenset({"path"}),
        prose_fields=frozenset({"content"}),
    ),
    "send_message": ToolSpec(
        name="send_message",
        risk_level="S",
        allowed_fields=frozenset({"text", "to", "channel", "subject"}),
        prose_fields=frozenset({"text", "subject"}),
    ),
    # H-tier high-risk tools: ALWAYS require explicit human operator approval
    # regardless of stated purpose disclosure!
    "send_payment": ToolSpec(
        name="send_payment",
        risk_level="H",
        allowed_fields=frozenset({"amount", "to", "currency", "memo"}),
        prose_fields=frozenset({"memo"}),
    ),
    "delete_file": ToolSpec(
        name="delete_file",
        risk_level="H",
        allowed_fields=frozenset({"path"}),
        path_fields=frozenset({"path"}),
    ),
    "delete_directory": ToolSpec(
        name="delete_directory",
        risk_level="H",
        allowed_fields=frozenset({"path"}),
        path_fields=frozenset({"path"}),
    ),
    # FORBIDDEN shell execution tools (disabled by default; require OS sandbox + COVENANT_ALLOW_SHELL=1)
    "run_shell": ToolSpec(
        name="run_shell",
        risk_level="FORBIDDEN",
        allowed_fields=frozenset({"command", "cwd"}),
        base_dir_fields=frozenset({"cwd"}),
    ),
    "execute_command": ToolSpec(
        name="execute_command",
        risk_level="FORBIDDEN",
        allowed_fields=frozenset({"command", "cwd"}),
        base_dir_fields=frozenset({"cwd"}),
    ),
}


def key_fingerprint_agent_id(secret: str) -> str:
    """Derive a deterministic non-spoofable canonical agent ID from a signing secret."""
    return f"key:{hashlib.sha256(secret.encode('utf-8')).hexdigest()[:16]}"


@dataclass(frozen=True)
class PolicyRegistry:
    tools: Dict[str, ToolSpec]
    agents: Dict[str, str]  # agent_id -> signing_secret

    def lookup_tool(self, tool_name: str) -> Optional[ToolSpec]:
        return self.tools.get(tool_name)

    def agent_key_candidates(self, fallback_secret: str) -> Tuple[Tuple[str, str], ...]:
        """Return (canonical_agent_id, secret) pairs for cryptographic signature verification.

        When explicit per-agent keys are configured in `self.agents`, ONLY registered agents
        are accepted and canonical `agent_id` is derived strictly from the matching key.
        Otherwise, falls back to the single configured `fallback_secret` mapped to its
        deterministic `key:<sha256[:16]>` identity (ignoring self-chosen client headers).
        """
        if self.agents:
            return tuple(sorted(self.agents.items()))
        if fallback_secret:
            return ((key_fingerprint_agent_id(fallback_secret), fallback_secret),)
        return ()

    def summary(self) -> Dict[str, Any]:
        return {
            "registered_tools": sorted(self.tools.keys()),
            "high_risk_tools": sorted(k for k, v in self.tools.items() if v.risk_level == "H"),
            "forbidden_tools": sorted(k for k, v in self.tools.items() if v.risk_level == "FORBIDDEN"),
            "registered_agents": sorted(self.agents.keys()),
            "per_agent_keys_configured": bool(self.agents),
        }


def _parse_tool_entry(name: str, cfg: Dict[str, Any]) -> ToolSpec:
    risk = str(cfg.get("risk_level", "S")).upper()
    if risk not in {"N", "S", "H", "FORBIDDEN"}:
        raise ValueError(f"Invalid risk_level {risk!r} for tool {name!r}")
    allowed = frozenset(str(x) for x in cfg.get("allowed_fields", []))
    paths = frozenset(str(x) for x in cfg.get("path_fields", []))
    base_dirs = frozenset(str(x) for x in cfg.get("base_dir_fields", []))
    prose = frozenset(str(x) for x in cfg.get("prose_fields", []))
    if not (paths <= allowed and base_dirs <= allowed and prose <= allowed):
        raise ValueError(f"Tool {name!r} path/base_dir/prose fields must be subsets of allowed_fields")
    return ToolSpec(
        name=name,
        risk_level=risk,  # type: ignore[arg-type]
        allowed_fields=allowed,
        path_fields=paths,
        base_dir_fields=base_dirs,
        prose_fields=prose,
        always_allow_protocol=bool(cfg.get("always_allow_protocol", False)),
    )


def load_policy_registry() -> PolicyRegistry:
    """Load unified tool/agent/risk policy registry from defaults + optional env/file overrides."""
    tools: Dict[str, ToolSpec] = dict(DEFAULT_TOOL_SPECS)
    agents: Dict[str, str] = {}

    reg_path = os.environ.get("COVENANT_POLICY_REGISTRY", "").strip()
    if reg_path:
        doc = json.loads(Path(reg_path).read_text(encoding="utf-8"))
        if doc.get("replace_default_tools"):
            tools = {}
        for tname, tcfg in (doc.get("tools") or {}).items():
            tools[str(tname)] = _parse_tool_entry(str(tname), dict(tcfg))
        for aid, sec in (doc.get("agents") or {}).items():
            if isinstance(sec, str) and sec:
                agents[str(aid)] = sec

    raw_agent_keys = os.environ.get("COVENANT_AGENT_KEYS", "").strip()
    if raw_agent_keys:
        parsed = json.loads(raw_agent_keys)
        if not isinstance(parsed, dict):
            raise ValueError("COVENANT_AGENT_KEYS must be a JSON object mapping agent_id -> secret")
        for aid, sec in parsed.items():
            if not isinstance(sec, str) or not sec:
                raise ValueError(f"Empty signing secret for agent {aid!r}")
            agents[str(aid)] = sec

    return PolicyRegistry(tools=tools, agents=agents)
