#!/usr/bin/env python3
"""Shared helpers for Agent Mail bridge ops scripts."""

from __future__ import annotations

import argparse
import json
import os
import shlex
import sys
import socket
from pathlib import Path
from typing import Any


PLATFORM_PROFILES = {
    "datacube": {
        "host_prefixes": ("datacube",),
        "host_ips": ("192.168.0.134",),
        "identity_env_candidates": (
            "/mnt/f/Production/antigravity/runtime/mcp_agent_mail.codex.identity.env",
        ),
        "aliases": {
            "codex@primus": "RoseStone@Primus",
            "rosestone@primus": "RoseStone@Primus",
            "ambergrove": "AmberGrove",
            "ambergrove@primus-relay": "AmberGrove",
            "codex@datacube": "PurpleCanyon@Datacube",
            "purplecanyon@datacube": "PurpleCanyon@Datacube",
            "purplecanyon": "PurpleCanyon",
        },
    },
    "primus": {
        "host_prefixes": ("primus",),
        "host_ips": ("192.168.0.86",),
        "identity_env_candidates": (
            "/usr/production/runtime/mcp_agent_mail.codex.identity.env",
            "/usr/production/runtime/mcp_agent_mail.identity.env",
        ),
        "aliases": {
            "codex@datacube": "PurpleCanyon@Datacube",
            "purplecanyon@datacube": "PurpleCanyon@Datacube",
            "purplecanyon": "PurpleCanyon",
            "codex@primus": "RoseStone",
            "rosestone@primus": "RoseStone",
            "rosestone": "RoseStone",
        },
    },
}


class AgentMailOpsError(RuntimeError):
    """Raised when a bridge ops helper cannot complete safely."""


def _reject_noncanonical_home_path(path: Path, *, purpose: str) -> Path:
    if any(part.casefold() == "antigravity" and part != "antigravity" for part in path.parts):
        raise AgentMailOpsError(f"{purpose} uses a noncanonical Antigravity home path")
    return path


def _scripts_lib_path() -> Path:
    return _reject_noncanonical_home_path(
        Path(os.getenv("ANTIGRAVITY_COMMON_MCP_LIB", "/home/antigravity/scripts/lib")),
        purpose="Common MCP library path",
    )


def _import_common_mcp_client() -> Any:
    lib_path = _scripts_lib_path()
    if str(lib_path) not in sys.path:
        sys.path.insert(0, str(lib_path))
    try:
        from common_mcp_client import CommonMCPClient, CommonMCPError
    except Exception as exc:  # pragma: no cover - import failure path is environment-specific.
        raise AgentMailOpsError(f"Unable to import common_mcp_client from {lib_path}: {exc}") from exc
    return CommonMCPClient, CommonMCPError


def detect_platform_id(explicit: str = "") -> str:
    for candidate in (
        explicit,
        os.getenv("AGENT_MAIL_PLATFORM_ID", ""),
        os.getenv("ANTIGRAVITY_PLATFORM_ID", ""),
        os.getenv("AG_PLATFORM_ID", ""),
    ):
        normalized = str(candidate).strip().lower()
        if normalized:
            if normalized.startswith("datacube"):
                return "datacube"
            if normalized.startswith("primus"):
                return "primus"
            return normalized
    hostname = socket.gethostname().strip().lower()
    for platform_id, profile in PLATFORM_PROFILES.items():
        if any(hostname.startswith(prefix) for prefix in profile["host_prefixes"]):
            return platform_id
    try:
        host_ips = set(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError:
        host_ips = set()
    for platform_id, profile in PLATFORM_PROFILES.items():
        if host_ips.intersection(profile["host_ips"]):
            return platform_id
    return "datacube"


def identity_env_candidates(platform_id: str) -> list[Path]:
    profile = PLATFORM_PROFILES.get(platform_id, PLATFORM_PROFILES["datacube"])
    return [Path(str(path)) for path in profile["identity_env_candidates"]]


def load_shell_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        try:
            parts = shlex.split(line, comments=False, posix=True)
        except ValueError as exc:
            raise AgentMailOpsError(f"Unable to parse env line in {path}: {raw_line}") from exc
        for part in parts:
            if "=" not in part:
                continue
            key, value = part.split("=", 1)
            values[key] = value
    return values


def identity_env_path(explicit: str = "", platform_id: str = "") -> Path:
    platform = detect_platform_id(platform_id)
    candidates: list[Path] = []
    if explicit:
        candidates.append(_reject_noncanonical_home_path(Path(explicit), purpose="Agent Mail identity path"))
    candidates.extend(identity_env_candidates(platform))
    env_path = os.getenv("ANTIGRAVITY_AGENT_MAIL_IDENTITY_ENV", "").strip()
    if env_path:
        candidates.append(_reject_noncanonical_home_path(Path(env_path), purpose="Agent Mail identity path"))
    for candidate in candidates:
        if candidate.exists():
            return candidate
    joined = ", ".join(str(path) for path in candidates)
    raise AgentMailOpsError(f"No Agent Mail identity env found for platform '{platform}'. Checked: {joined}")


def load_identity(explicit_env: str = "", platform_id: str = "") -> dict[str, str]:
    platform = detect_platform_id(platform_id)
    path = identity_env_path(explicit_env, platform)
    values = load_shell_env(path)
    project_key = values.get("AGENT_MAIL_PROJECT") or values.get("PROJECT_HUMAN_KEY")
    agent_name = values.get("AGENT_MAIL_AGENT")
    registration_token = values.get("AGENT_MAIL_REGISTRATION_TOKEN")
    if not project_key or not agent_name or not registration_token:
        raise AgentMailOpsError(f"Identity env {path} is missing project, agent, or registration token")
    expected_agent = "PurpleCanyon" if platform == "datacube" else "RoseStone" if platform == "primus" else ""
    if expected_agent and agent_name != expected_agent:
        raise AgentMailOpsError(
            f"{platform} Agent Mail must use {expected_agent}. "
            f"Selected identity env {path} resolved to {agent_name!r}."
        )
    if platform in {"datacube", "primus"} and project_key != "/home/antigravity":
        raise AgentMailOpsError(f"{platform} Agent Mail project must be /home/antigravity")
    return {
        "identity_env": str(path),
        "platform_id": platform,
        "project_key": project_key,
        "agent_name": agent_name,
        "registration_token": registration_token,
        "url": values.get("AGENT_MAIL_URL", ""),
    }


def load_aliases(config_path: str = "", platform_id: str = "") -> dict[str, str]:
    platform = detect_platform_id(platform_id)
    profile = PLATFORM_PROFILES.get(platform, PLATFORM_PROFILES["datacube"])
    aliases = {str(key).lower(): str(value) for key, value in profile["aliases"].items()}
    chosen = config_path or os.getenv("AGENT_MAIL_BRIDGE_OPS_CONFIG", "").strip()
    if chosen:
        path = Path(chosen)
        if not path.exists():
            raise AgentMailOpsError(f"Alias config does not exist: {path}")
        payload = json.loads(path.read_text(encoding="utf-8"))
        configured = payload.get("aliases", {})
        if not isinstance(configured, dict):
            raise AgentMailOpsError(f"Alias config {path} must contain an object at 'aliases'")
        aliases.update({str(key).lower(): str(value) for key, value in configured.items()})
    return aliases


def _local_host_aliases(platform_id: str) -> set[str]:
    if platform_id == "primus":
        return {"primus"}
    if platform_id == "datacube":
        return {"datacube"}
    return {platform_id.lower()}


def _recipient_host(value: str) -> str:
    if "@" not in value:
        return ""
    return value.rsplit("@", 1)[1].strip()


def resolve_recipient(
    target: str,
    *,
    config_path: str = "",
    federated: bool | None = None,
    platform_id: str = "",
) -> dict[str, Any]:
    raw = target.strip()
    if not raw:
        raise AgentMailOpsError("Recipient is empty")
    if raw.lower().split("@", 1)[0] == "swiftcat":
        raise AgentMailOpsError("SwiftCat is a stale Primus identity; use RoseStone@Primus")
    use_federated = (
        os.getenv("AGENT_MAIL_BRIDGE_OPS_FEDERATED", "0").strip().lower() in {"1", "true", "yes", "on"}
        if federated is None
        else federated
    )
    if use_federated and "@" in raw:
        return {"input": raw, "recipient": raw, "mode": "federated", "note": "Name@Host passed through"}
    platform = detect_platform_id(platform_id)
    aliases = load_aliases(config_path, platform)
    mapped = aliases.get(raw.lower(), raw)
    raw_host = _recipient_host(raw)
    if raw_host and raw_host.lower() not in _local_host_aliases(platform):
        if "@" not in mapped:
            mapped = f"{mapped}@{raw_host}"
        return {
            "input": raw,
            "recipient": mapped,
            "mode": "federated_alias" if mapped != raw else "federated",
            "platform_id": platform,
            "note": "cross-system Name@Host recipient preserved",
        }
    mode = "alias" if mapped != raw else "direct"
    return {"input": raw, "recipient": mapped, "mode": mode, "platform_id": platform}


def call_agent_mail(tool: str, arguments: dict[str, Any]) -> Any:
    CommonMCPClient, CommonMCPError = _import_common_mcp_client()
    client = CommonMCPClient(source_runner="agent-mail-bridge-ops")
    try:
        response = client.agent_mail(tool, arguments)
        payload = CommonMCPClient.extract_payload(response)
    except CommonMCPError as exc:
        raise AgentMailOpsError(str(exc)) from exc
    if isinstance(payload, dict) and isinstance(payload.get("raw"), str):
        raw = payload["raw"]
        if raw.startswith("Error calling tool"):
            raise AgentMailOpsError(raw)
    return payload


def json_dump(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True))


def add_common_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--identity-env", default="", help="Agent Mail identity env path")
    parser.add_argument("--alias-config", default="", help="Optional identity alias JSON config")
    parser.add_argument("--platform-id", default="", help="Override platform id: datacube or primus")
