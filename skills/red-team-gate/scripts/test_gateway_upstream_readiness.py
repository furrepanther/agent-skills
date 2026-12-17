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


def test_gateway_tool_discovery_detects_missing_memory_delete(monkeypatch):
    class FakeClient:
        @staticmethod
        def call_gateway_tool(_name, _arguments):
            return {
                "status": "ok",
                "upstreams": [
                    {"name": "antigravity_local", "status": "ok", "tool_count": 36}
                ],
                "tools": [{"name": "memory_retrieve"}, {"name": "memory_store"}],
            }

        @staticmethod
        def extract_payload(response):
            return response

    monkeypatch.setattr(module, "_COMMON_MCP_CLIENT", FakeClient())
    assert module._common_mcp_advertises_memory_tool("memory_delete") is False


def test_rest_delete_fallback_uses_exact_identity_and_requires_receipt(monkeypatch):
    calls = []

    def api_call(path, payload):
        calls.append((path, dict(payload)))
        return {"status": "ok", "found": True, "deleted": True}

    monkeypatch.setattr(module, "_memory_api_json", api_call)
    monkeypatch.setattr(
        module,
        "_common_mcp_memory_call",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("unadvertised MCP delete tool must not be called")
        ),
    )
    result = module._delete_temporary_evidence_record(
        "lg-temporary-exact-id", "lg-temporary-exact-id", mcp_delete_available=False
    )
    assert result["deleted"] is True
    assert calls == [
        (
            "/memory/delete",
            {
                "memory_id": "lg-temporary-exact-id",
                "entry_id": "lg-temporary-exact-id",
                "user_id": "global",
                "reason": "temporary review evidence no longer needed",
                "origin_tool": "primus-general-code-review",
            },
        )
    ]


def test_rest_delete_fallback_rejects_missing_or_queued_result(monkeypatch):
    monkeypatch.setattr(
        module, "_memory_api_json", lambda *_args, **_kwargs: {"queued": True, "found": True}
    )
    with pytest.raises(RuntimeError, match="did not delete"):
        module._delete_temporary_evidence_record(
            "lg-temporary-exact-id", "lg-temporary-exact-id", mcp_delete_available=False
        )


def test_advertised_mcp_delete_remains_preferred(monkeypatch):
    calls = []
    monkeypatch.setattr(
        module,
        "_common_mcp_memory_call",
        lambda tool, payload: calls.append((tool, dict(payload)))
        or {"deleted": True, "found": True},
    )
    monkeypatch.setattr(
        module,
        "_memory_api_json",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("local API fallback must not replace an advertised MCP tool")
        ),
    )
    module._delete_temporary_evidence_record(
        "lg-temporary-exact-id", "lg-temporary-exact-id", mcp_delete_available=True
    )
    assert calls and calls[0][0] == "memory_delete"


def test_bounded_pointer_cleanup_uses_local_fallback_when_delete_tool_is_absent(monkeypatch):
    routes = []
    pointer = {
        "memory_id": "lg-temporary-exact-id",
        "entry_id": "lg-temporary-exact-id",
        "record_kind": "temporary_review_evidence",
        "canonical": False,
    }
    monkeypatch.setattr(module, "verify_temporary_evidence_pointer", lambda _pointer: None)
    monkeypatch.setattr(module, "_common_mcp_advertises_memory_tool", lambda _name: False)
    monkeypatch.setattr(
        module,
        "_delete_temporary_evidence_record",
        lambda memory_id, entry_id, *, mcp_delete_available: routes.append(
            (memory_id, entry_id, mcp_delete_available)
        ) or {"deleted": True, "found": True},
    )
    monkeypatch.setattr(
        module,
        "_memory_exact_result",
        lambda _memory_id: (_ for _ in ()).throw(RuntimeError("record did not find exact id")),
    )
    deleted = module.purge_temporary_evidence_pointers([pointer], max_records=1)
    assert deleted == ["lg-temporary-exact-id"]
    assert routes == [("lg-temporary-exact-id", "lg-temporary-exact-id", False)]

