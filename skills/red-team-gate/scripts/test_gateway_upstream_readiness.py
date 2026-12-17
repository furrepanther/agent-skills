#!/usr/bin/env python3
"""Regression tests for the Common MCP upstream readiness response contract."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "runtime" / "primus-local-v1"
sys.path.insert(0, str(RUNTIME / "lib"))
ENTRYPOINT = RUNTIME / "bin" / "primus-general-code-review"
loader = importlib.machinery.SourceFileLoader(
    "primus_general_code_review_gateway_test", str(ENTRYPOINT)
)
spec = importlib.util.spec_from_loader(loader.name, loader)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
sys.modules[loader.name] = module
spec.loader.exec_module(module)


@pytest.mark.parametrize(
    "upstream,expected",
    [
        ({"name": "antigravity_local", "connected": True}, True),
        ({"name": "antigravity_local", "status": "ok", "tool_count": 36}, True),
        ({"name": "antigravity_local", "connected": False, "status": "ok", "tool_count": 36}, False),
        ({"name": "antigravity_local", "status": "ok", "tool_count": 0}, False),
        ({"name": "antigravity_local", "status": "ok", "tool_count": True}, False),
        ({"name": "other_upstream", "status": "ok", "tool_count": 36}, False),
        ({"name": "antigravity_local", "status": "ready", "tool_count": 36}, False),
    ],
)
def test_gateway_upstream_readiness_accepts_only_verified_contract_shapes(upstream, expected):
    assert module.gateway_upstream_is_ready(
        upstream, expected_name="antigravity_local"
    ) is expected


def test_refresh_accepts_current_status_and_tool_count_response(monkeypatch):
    class FakeClient:
        def call_gateway_tool(self, name, arguments):
            assert name == "gateway_list_tools"
            assert arguments["upstream"] == "antigravity_local"
            return {
                "status": "ok",
                "upstreams": [
                    {"name": "antigravity_local", "status": "ok", "tool_count": 36}
                ],
            }

        @staticmethod
        def extract_payload(response):
            return response

    monkeypatch.setattr(module, "_COMMON_MCP_CLIENT", FakeClient())
    module._refresh_memory_gateway_session()


def test_refresh_rejects_explicit_disconnected_upstream(monkeypatch):
    class FakeClient:
        closed = False

        def call_gateway_tool(self, _name, _arguments):
            return {
                "status": "ok",
                "upstreams": [
                    {
                        "name": "antigravity_local",
                        "connected": False,
                        "status": "ok",
                        "tool_count": 36,
                    }
                ],
            }

        @staticmethod
        def extract_payload(response):
            return response

        def close(self):
            self.closed = True

    client = FakeClient()
    monkeypatch.setattr(module, "_COMMON_MCP_CLIENT", client)
    with pytest.raises(RuntimeError, match="upstream is not ready"):
        module._refresh_memory_gateway_session()
    assert client.closed is True

