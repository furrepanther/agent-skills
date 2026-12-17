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

    def api_call(path, payload, *, timeout_s=None):
        calls.append((path, dict(payload)))
        assert timeout_s == module.MEMORY_DELETE_API_TIMEOUT_S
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


def test_exact_readback_can_use_local_identity_surface_without_mcp_fallback(monkeypatch):
    api_calls = []

    def api_call(path, payload):
        api_calls.append((path, dict(payload)))
        return {"status": "ok", "count": 0, "results": []}

    monkeypatch.setattr(module, "_memory_api_json", api_call)
    monkeypatch.setattr(
        module,
        "_common_mcp_memory_call",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("authoritative local exact absence must not fall through to MCP")
        ),
    )
    with pytest.raises(RuntimeError, match="did not find .* after 1 bounded read probes"):
        module._memory_exact_result(
            "lg-temporary-exact-id",
            lookup_query="lg-temporary-exact-id",
            allow_mcp_fallback=False,
        )
    assert api_calls == [
        (
            "/search",
            {
                "query": "lg-temporary-exact-id",
                "limit": 10,
                "user_id": "global",
                "force_exact": True,
            },
        )
    ]


def test_queued_delete_reconciles_success_when_exact_id_is_absent(monkeypatch):
    monkeypatch.setattr(
        module,
        "_memory_api_json",
        lambda *_args, **_kwargs: {
            "status": "queued",
            "queued": True,
            "queue_id": 73,
            "found": True,
            "deleted": False,
        },
    )
    monkeypatch.setattr(
        module,
        "_memory_exact_result",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            RuntimeError("Memory Fabric exact verification did not find exact id")
        ),
    )
    result = module._delete_temporary_evidence_record(
        "lg-temporary-exact-id", "lg-temporary-exact-id", mcp_delete_available=False
    )
    assert result["exact_absence_verified"] is True
    assert result["response_summary"]["queue_id"] == 73


def test_queued_delete_still_present_is_not_replayed(monkeypatch):
    delete_calls = []
    exact_calls = []

    def api_call(path, payload, *, timeout_s=None):
        delete_calls.append((path, payload["memory_id"], timeout_s))
        return {
            "status": "queued",
            "queued": True,
            "queue_id": 74,
            "found": True,
            "deleted": False,
        }

    def exact(memory_id, *, lookup_query="", allow_mcp_fallback=True):
        exact_calls.append((memory_id, lookup_query))
        return {"memory_id": memory_id, "entry_id": lookup_query, "write_state": "pending_delete"}

    monkeypatch.setattr(module, "_memory_api_json", api_call)
    monkeypatch.setattr(module, "_memory_exact_result", exact)
    with pytest.raises(RuntimeError, match="queued/pending.*queue_id=74.*no retry"):
        module._delete_temporary_evidence_record(
            "lg-temporary-exact-id", "lg-temporary-exact-id", mcp_delete_available=False
        )
    assert len(delete_calls) == 1
    assert exact_calls == [("lg-temporary-exact-id", "lg-temporary-exact-id")]


def test_non_success_delete_response_is_reconciled_by_exact_absence(monkeypatch):
    monkeypatch.setattr(
        module,
        "_memory_api_json",
        lambda *_args, **_kwargs: {
            "status": "missing", "queued": False, "found": False, "deleted": False
        },
    )
    monkeypatch.setattr(
        module,
        "_memory_exact_result",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            RuntimeError("Memory Fabric exact verification did not find exact id")
        ),
    )
    result = module._delete_temporary_evidence_record(
        "lg-temporary-exact-id", "lg-temporary-exact-id", mcp_delete_available=False
    )
    assert result["exact_absence_verified"] is True
    assert result["response_summary"]["status"] == "missing"


def test_non_success_delete_response_with_record_still_present_fails_closed(monkeypatch):
    monkeypatch.setattr(
        module,
        "_memory_api_json",
        lambda *_args, **_kwargs: {
            "status": "forbidden", "queued": False, "found": True, "deleted": False
        },
    )
    monkeypatch.setattr(
        module,
        "_memory_exact_result",
        lambda *_args, **_kwargs: {"write_state": "complete"},
    )
    with pytest.raises(RuntimeError, match="exact readback still finds the record.*no retry"):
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
    monkeypatch.setattr(
        module,
        "verify_temporary_evidence_pointer",
        lambda _pointer, **_kwargs: None,
    )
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
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            RuntimeError("record did not find exact id")
        ),
    )
    deleted = module.purge_temporary_evidence_pointers([pointer], max_records=1)
    assert deleted == ["lg-temporary-exact-id"]
    assert routes == [("lg-temporary-exact-id", "lg-temporary-exact-id", False)]


def test_bounded_pointer_cleanup_resumes_after_child_was_already_deleted(monkeypatch):
    child = {
        "memory_id": "lg-child-already-absent",
        "entry_id": "lg-child-already-absent",
        "chunk_index": 0,
        "chunk_count": 2,
        "chunk_content_sha256": "a" * 64,
        "envelope_sha256": "b" * 64,
        "parent_content_sha256": "c" * 64,
        "parent_packet_sha256": "d" * 64,
        "idempotency_key": "key-0",
        "purge_after_utc": "2026-12-24T00:00:00Z",
    }
    pointer = {
        "memory_id": "lg-temporary-manifest",
        "entry_id": "lg-temporary-manifest",
        "record_kind": "temporary_review_evidence",
        "canonical": False,
        "storage_format": module.TEMP_EVIDENCE_CHUNK_MANIFEST_SCHEMA,
    }
    refs_calls = []
    deleted_roots = []
    monkeypatch.setattr(
        module,
        "_verified_temporary_evidence_pointer_record",
        lambda _pointer, **_kwargs: (
            {}, {"storage_format": module.TEMP_EVIDENCE_CHUNK_MANIFEST_SCHEMA}, "d" * 64
        ),
    )
    monkeypatch.setattr(
        module,
        "_chunked_temporary_evidence_child_refs",
        lambda _pointer, *, verify_children, **_kwargs: refs_calls.append(verify_children) or [child],
    )
    monkeypatch.setattr(module, "_common_mcp_advertises_memory_tool", lambda _name: False)
    monkeypatch.setattr(
        module,
        "purge_partial_temporary_evidence",
        lambda refs, **_kwargs: [ref["memory_id"] for ref in refs],
    )
    monkeypatch.setattr(
        module,
        "_delete_temporary_evidence_record",
        lambda memory_id, _entry_id, **_kwargs: deleted_roots.append(memory_id)
        or {"found": True, "deleted": True},
    )
    monkeypatch.setattr(
        module,
        "_memory_exact_result",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            RuntimeError("exact lookup did not find id")
        ),
    )
    completed = module.purge_temporary_evidence_pointers([pointer], max_records=2)
    assert refs_calls == [False]
    assert completed == [child["memory_id"], pointer["memory_id"]]
    assert deleted_roots == [pointer["memory_id"]]


def test_partial_cleanup_skips_exactly_absent_child_and_deletes_remaining(monkeypatch):
    child_content = "source bytes"
    child_digest = module._text_sha256(child_content)
    envelope = {
        "schema": module.TEMP_EVIDENCE_CHUNK_ENVELOPE_SCHEMA,
        "content_encoding": "utf-8",
        "temporary": True,
        "canonical": False,
        "retention_verified": True,
        "record_kind": "temporary_review_evidence_chunk",
        "storage_format": module.TEMP_EVIDENCE_CHUNK_MANIFEST_SCHEMA,
        "purge_after_utc": "2026-12-24T00:00:00Z",
        "parent_content_sha256": "c" * 64,
        "parent_packet_sha256": "d" * 64,
        "chunk_index": 1,
        "chunk_count": 2,
        "chunk_content_sha256": child_digest,
        "idempotency_key": "d" * 64 + ":chunk:1:" + child_digest,
        "content": child_content,
    }
    envelope_content = __import__("json").dumps(
        envelope, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    envelope_digest = module._text_sha256(envelope_content)
    absent_id = "lg-child-already-absent"
    present_id = "lg-child-still-present"
    references = [
        {"memory_id": absent_id, "entry_id": absent_id, "envelope_sha256": "e" * 64},
        {
            "memory_id": present_id,
            "entry_id": present_id,
            "envelope_sha256": envelope_digest,
            "chunk_index": 1,
            "chunk_count": 2,
            "chunk_content_sha256": child_digest,
            "parent_content_sha256": "c" * 64,
            "parent_packet_sha256": "d" * 64,
            "idempotency_key": envelope["idempotency_key"],
            "purge_after_utc": envelope["purge_after_utc"],
        },
    ]
    child_metadata = {
        "temporary": True,
        "canonical": False,
        "retention_verified": True,
        "record_kind": "temporary_review_evidence_chunk",
        "storage_format": module.TEMP_EVIDENCE_CHUNK_MANIFEST_SCHEMA,
        "parent_content_sha256": "c" * 64,
        "parent_packet_sha256": "d" * 64,
        "chunk_index": 1,
        "chunk_count": 2,
        "chunk_content_sha256": child_digest,
        "purge_after_utc": "2026-12-24T00:00:00Z",
    }
    record = {"memory_id": present_id, "content": envelope_content, "metadata": child_metadata}
    deleted = set()
    calls = []

    def exact(memory_id, *, lookup_query="", allow_mcp_fallback=True):
        if memory_id == absent_id or memory_id in deleted:
            raise RuntimeError(f"exact lookup did not find {memory_id}")
        return record

    monkeypatch.setattr(module, "_memory_exact_result", exact)
    monkeypatch.setattr(module, "_memory_record_content", lambda item, **_kwargs: item["content"])
    monkeypatch.setattr(module, "_common_mcp_advertises_memory_tool", lambda _name: False)

    def delete(memory_id, _entry_id, *, mcp_delete_available):
        assert mcp_delete_available is False
        calls.append(memory_id)
        deleted.add(memory_id)
        return {"found": True, "deleted": True}

    monkeypatch.setattr(module, "_delete_temporary_evidence_record", delete)
    completed = module.purge_partial_temporary_evidence(references)
    assert calls == [present_id]
    assert completed == [absent_id, present_id]


def test_rest_delete_timeout_pending_exact_record_is_not_replayed(monkeypatch):
    calls = []
    exact_calls = []

    def api_timeout(path, _payload, *, timeout_s=None):
        calls.append((path, timeout_s))
        raise RuntimeError("Memory Fabric /memory/delete failed: TimeoutError: timed out")

    def exact(memory_id, *, lookup_query="", allow_mcp_fallback=True):
        exact_calls.append((memory_id, lookup_query))
        return {"memory_id": memory_id, "write_state": "pending_delete"}

    monkeypatch.setattr(module, "_memory_api_json", api_timeout)
    monkeypatch.setattr(module, "_memory_exact_result", exact)
    with pytest.raises(RuntimeError, match="queued/pending.*no retry"):
        module._delete_temporary_evidence_record(
            "lg-temporary-exact-id", "lg-temporary-exact-id", mcp_delete_available=False
        )
    assert calls == [("/memory/delete", module.MEMORY_DELETE_API_TIMEOUT_S)]
    assert exact_calls == [("lg-temporary-exact-id", "lg-temporary-exact-id")]


def test_rest_delete_timeout_is_resolved_by_exact_absence(monkeypatch):
    calls = []

    def api_timeout(path, _payload, *, timeout_s=None):
        calls.append((path, timeout_s))
        raise RuntimeError("Memory Fabric /memory/delete failed: TimeoutError: timed out")

    monkeypatch.setattr(module, "_memory_api_json", api_timeout)
    monkeypatch.setattr(
        module,
        "_memory_exact_result",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            RuntimeError("Memory Fabric exact verification did not find exact id")
        ),
    )
    result = module._delete_temporary_evidence_record(
        "lg-temporary-exact-id", "lg-temporary-exact-id", mcp_delete_available=False
    )
    assert result["exact_absence_verified"] is True
    assert calls == [("/memory/delete", module.MEMORY_DELETE_API_TIMEOUT_S)]

