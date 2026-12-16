"""Live Memory Fabric tool names and cleanup routes stay fail-closed."""

import importlib.util
import sys
from pathlib import Path

import pytest


fixture_path = Path(__file__).with_name("test_grumpy_page_aggregation.py")
spec = importlib.util.spec_from_file_location("memory_gateway_contract_fixture", fixture_path)
fixture = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = fixture
spec.loader.exec_module(fixture)
gate = fixture.gate


class FakeClient:
    def __init__(self, responses):
        self.responses = responses
        self.calls = []
        self.closed = False

    def call_gateway_tool(self, name, arguments):
        self.calls.append((name, arguments))
        return self.responses[name]

    @staticmethod
    def extract_payload(value):
        return value

    def close(self):
        self.closed = True


class FakeResponse:
    def __init__(self, payload, *, status=200):
        self.payload = payload
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def getcode(self):
        return self.status

    def read(self, _limit):
        import json

        return json.dumps(self.payload).encode("utf-8")


class FakeOpener:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.requests = []

    def open(self, request, timeout):
        self.requests.append((request, timeout))
        if self.error is not None:
            raise self.error
        return self.response


def _connected_degraded_responses(tools=None):
    return {
        "gateway_status": {
            "status": "degraded",
            "connected_count": 7,
            "upstream_count": 15,
            "upstreams": [{"name": "antigravity_local", "connected": True}],
        },
        "gateway_list_tools": {
            "status": "ok",
            "tools": tools
            or [
                {"name": "memory_store"},
                {"name": "memory_write_async_status"},
                {"name": "memory_retrieve"},
            ],
        },
    }


def test_router_preflight_uses_supported_read_only_model_check(monkeypatch):
    opener = FakeOpener(
        FakeResponse(
            {
                "status": "ok",
                "route_mode": "local_router_fail_loud",
                "route_scope": "general",
                "worker_model": "local-inference-11888",
                "physical_worker_model": "qwen4-35b-a3b-1m",
                "upstream_status": 200,
            }
        )
    )
    monkeypatch.setattr(gate.urllib.request, "build_opener", lambda *_: opener)

    result = gate.validate_local_router_model_check_interface()

    request, timeout = opener.requests[0]
    assert request.full_url == "http://127.0.0.1:11888/internal/model-check"
    assert request.get_method() == "GET"
    assert request.data is None
    assert timeout == 5.0
    assert result == {
        "status": "available",
        "route_mode": "local_router_fail_loud",
        "route_scope": "general",
        "model_alias": "local-inference-11888",
        "physical_worker_model": "qwen4-35b-a3b-1m",
    }


@pytest.mark.parametrize(
    "mutation",
    ["bad_status", "wrong_mode", "wrong_scope", "wrong_alias", "missing_model", "bad_upstream"],
)
def test_router_model_check_fails_closed_on_bad_attestation(monkeypatch, mutation):
    payload = {
        "status": "ok",
        "route_mode": "local_router_fail_loud",
        "route_scope": "general",
        "worker_model": "local-inference-11888",
        "physical_worker_model": "qwen4-35b-a3b-1m",
        "upstream_status": 200,
    }
    if mutation == "bad_status":
        payload["status"] = "error"
    elif mutation == "wrong_mode":
        payload["route_mode"] = "cloud_fallback"
    elif mutation == "wrong_scope":
        payload["route_scope"] = "local_agent"
    elif mutation == "wrong_alias":
        payload["worker_model"] = "another-model"
    elif mutation == "missing_model":
        payload["physical_worker_model"] = ""
    elif mutation == "bad_upstream":
        payload["upstream_status"] = 503
    opener = FakeOpener(FakeResponse(payload))
    monkeypatch.setattr(gate.urllib.request, "build_opener", lambda *_: opener)

    with pytest.raises(ValueError, match="model-check attestation is missing or invalid"):
        gate.validate_local_router_model_check_interface()


def test_router_model_check_failure_is_visible_and_closed(monkeypatch):
    opener = FakeOpener(error=OSError("router unavailable"))
    monkeypatch.setattr(gate.urllib.request, "build_opener", lambda *_: opener)

    with pytest.raises(ValueError, match="local router model-check unavailable"):
        gate.validate_local_router_model_check_interface()


def test_gateway_readiness_checks_required_upstream_and_live_tool_names(monkeypatch):
    client = FakeClient(_connected_degraded_responses())
    monkeypatch.setattr(gate, "_COMMON_MCP_CLIENT", None)
    monkeypatch.setattr(gate, "_load_common_mcp_client", lambda: lambda **_: client)

    gate._refresh_memory_gateway_session()

    assert client.calls == [
        ("gateway_status", {}),
        (
            "gateway_list_tools",
            {
                "upstream": "antigravity_local",
                "query": "memory",
                "include_schema": False,
            },
        ),
    ]
    assert not client.closed


def test_gateway_readiness_fails_closed_when_required_upstream_is_disconnected(monkeypatch):
    responses = _connected_degraded_responses()
    responses["gateway_status"]["upstreams"][0]["connected"] = False
    client = FakeClient(responses)
    monkeypatch.setattr(gate, "_COMMON_MCP_CLIENT", None)
    monkeypatch.setattr(gate, "_load_common_mcp_client", lambda: lambda **_: client)

    with pytest.raises(RuntimeError, match="antigravity_local upstream is not connected"):
        gate._refresh_memory_gateway_session()

    assert client.calls == [("gateway_status", {})]
    assert client.closed


def test_gateway_readiness_fails_closed_when_async_status_tool_is_missing(monkeypatch):
    client = FakeClient(
        _connected_degraded_responses(
            tools=[{"name": "memory_store"}, {"name": "memory_retrieve"}]
        )
    )
    monkeypatch.setattr(gate, "_COMMON_MCP_CLIENT", None)
    monkeypatch.setattr(gate, "_load_common_mcp_client", lambda: lambda **_: client)

    with pytest.raises(RuntimeError, match="memory_write_async_status"):
        gate._refresh_memory_gateway_session()

    assert client.closed


def test_async_memory_writer_polls_advertised_status_tool(monkeypatch):
    calls = []

    def memory_call(tool, payload):
        calls.append((tool, payload))
        if tool == "memory_store":
            return {"status": "accepted", "job_id": "job-1"}
        if tool == "memory_write_async_status":
            return {
                "status": "complete",
                "job_id": "job-1",
                "memory_id": "memory-1",
                "entry_id": "entry-1",
            }
        pytest.fail(f"unexpected Memory Fabric tool: {tool}")

    monkeypatch.setattr(gate, "_common_mcp_memory_call", memory_call)
    monkeypatch.setattr(
        gate,
        "_completed_memory_entry_identity",
        lambda _response, *, job_id: ("memory-1", "entry-1") if job_id == "job-1" else pytest.fail(job_id),
    )

    result = gate._write_temporary_evidence_via_async_mcp(
        content="temporary source evidence",
        metadata={"content_sha256": "a" * 64, "packet_sha256": "b" * 64},
        idempotency_key="review-packet-test",
    )

    assert result == ("memory-1", "entry-1")
    assert [tool for tool, _ in calls] == ["memory_store", "memory_write_async_status"]
    assert calls[1][1] == {"job_id": "job-1"}


def test_timeout_settlement_uses_advertised_async_status_tool(monkeypatch):
    calls = []

    def exact_read(*_args, **_kwargs):
        raise RuntimeError("exact record not visible yet")

    def memory_call(tool, payload):
        calls.append((tool, payload))
        assert tool == "memory_write_async_status"
        return {"status": "processing", "job_id": payload["job_id"]}

    monkeypatch.setattr(gate, "_memory_exact_result", exact_read)
    monkeypatch.setattr(gate, "_common_mcp_memory_call", memory_call)
    monkeypatch.setattr(gate, "MEMORY_TIMEOUT_SETTLEMENT_OBSERVATIONS", 2)
    error = gate.MemoryFabricTerminalWriteError(
        job_id="job-1", status="timeout", detail="write timeout"
    )

    with pytest.raises(RuntimeError, match="without an exact persisted record"):
        gate._reconcile_terminal_temporary_evidence_write(
            write_error=error,
            expected_content="expected exact bytes",
            lookup_query="review-marker",
        )

    assert calls == [("memory_write_async_status", {"job_id": "job-1"})]


def test_temporary_cleanup_uses_supported_api_and_verifies_both_read_planes(monkeypatch):
    calls = []
    delete_timeouts = []

    def api_call(path, payload, *, timeout=None):
        calls.append(("rest", path, payload))
        if path == "/memory/delete":
            delete_timeouts.append(timeout)
            return {"status": "ok", "found": True, "deleted": True}
        if path == "/search":
            assert timeout is None
            return {"results": [], "total": 0}
        pytest.fail(f"unexpected Memory Fabric API path: {path}")

    def mcp_call(tool, payload):
        calls.append(("mcp", tool, payload))
        assert tool == "memory_retrieve"
        return {"results": [], "total": 0}

    monkeypatch.setattr(gate, "_memory_api_json", api_call)
    monkeypatch.setattr(gate, "_common_mcp_memory_call", mcp_call)

    gate._delete_temporary_evidence_record(
        memory_id="memory-1",
        entry_id="memory-1",
        reason="temporary review evidence no longer needed",
    )

    assert [call[:2] for call in calls] == [
        ("rest", "/memory/delete"),
        ("rest", "/search"),
        ("mcp", "memory_retrieve"),
    ]
    assert delete_timeouts == [gate.MEMORY_DELETE_HTTP_TIMEOUT_S]


def test_temporary_cleanup_fails_if_mcp_exact_read_still_finds_record(monkeypatch):
    def api_call(path, _payload, *, timeout=None):
        if path == "/memory/delete":
            assert timeout == gate.MEMORY_DELETE_HTTP_TIMEOUT_S
            return {"status": "ok", "found": True, "deleted": True}
        if path == "/search":
            assert timeout is None
            return {"results": [], "total": 0}
        pytest.fail(f"unexpected Memory Fabric API path: {path}")

    monkeypatch.setattr(gate, "_memory_api_json", api_call)
    monkeypatch.setattr(
        gate,
        "_common_mcp_memory_call",
        lambda *_args, **_kwargs: {
            "results": [{"memory_id": "memory-1", "entry_id": "memory-1"}],
            "total": 1,
        },
    )

    with pytest.raises(RuntimeError, match="still finds memory-1 through MCP"):
        gate._delete_temporary_evidence_record(
            memory_id="memory-1",
            entry_id="memory-1",
            reason="temporary review evidence no longer needed",
        )
