"""A local review must attest its route and complete unchunked input on response."""

import importlib.util
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

fixture_path = Path(__file__).with_name("test_checker_requirement_status_fail_closed.py")
spec = importlib.util.spec_from_file_location("source_integrity_checker_fixture", fixture_path)
fixture = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = fixture
spec.loader.exec_module(fixture)
checker = fixture.checker

gate_path = Path(__file__).with_name("test_grumpy_page_aggregation.py")
gate_spec = importlib.util.spec_from_file_location("source_integrity_gate_fixture", gate_path)
gate_fixture = importlib.util.module_from_spec(gate_spec)
sys.modules[gate_spec.name] = gate_fixture
gate_spec.loader.exec_module(gate_fixture)
gate = gate_fixture.gate

URL = "http://127.0.0.1:11888/v1/chat/completions"
PAYLOAD = {"model": "local-inference-11888", "messages": [{"role": "user", "content": "source"}], "max_tokens": 4096}
HEADERS = {
    "x-inference-route": "worker",
    "x-inference-adapter-id": "primus-inference-router",
    "x-inference-adapter-version": "router-contract-v1",
    "x-inference-router-input-integrity": "unchunked-v1",
    "x-request-id": "request-1",
}


def test_generation_uses_canonical_local_route_and_requires_full_input():
    with patch.object(checker, "http_json_with_headers", return_value=(
        {"id": "review"}, HEADERS, b"request", b"response"
    )) as send:
        assert checker.http_json(URL, PAYLOAD)[0] == {"id": "review"}
    assert send.call_args_list[0].args == (URL, PAYLOAD, {
        "X-Inference-Route": "local", "X-Inference-Require-Full-Prompt": "true"})


@pytest.mark.parametrize("change", [
    {"x-inference-router-input-integrity": "managed-chunks-v1"},
    {"x-inference-route": "cloud"},
    {"x-inference-cloud-required": "true"},
    {"x-inference-direct-backend": "true"},
    {"x-inference-adapter-id": "untrusted-adapter"},
    {"x-request-id": "unknown"},
])
def test_unverified_generation_attestation_is_rejected(change):
    with patch.object(checker, "http_json_with_headers", return_value=(
        {"id": "review"}, {**HEADERS, **change}, b"", b""
    )) as send:
        with pytest.raises(ValueError, match="router attestation"):
            checker.http_json(URL, PAYLOAD)
    assert send.call_count == 1


@pytest.mark.parametrize("headers", [
    {},
    {**HEADERS, "x-inference-route": "cloud"},
    {**HEADERS, "x-inference-adapter-id": "untrusted-adapter"},
    {**HEADERS, "x-inference-cloud-required": "true"},
    {**HEADERS, "x-inference-direct-backend": "true"},
])
def test_unattested_response_never_becomes_review_evidence(headers):
    with patch.object(checker, "http_json_with_headers", return_value=(
        {"id": "review"}, headers, b"", b""
    )) as send:
        with pytest.raises(ValueError, match="router attestation"):
            checker.http_json(URL, PAYLOAD)
    assert send.call_count == 1


@pytest.mark.parametrize("url,payload", [
    ("http://127.0.0.1:11437/v1/chat/completions", PAYLOAD),
    (URL, {**PAYLOAD, "model": "other-model"}),
    (URL, {**PAYLOAD, "max_tokens": True}),
    (URL, {**PAYLOAD, "max_completion_tokens": 4096}),
])
def test_unapproved_endpoint_or_ambiguous_output_budget_is_rejected_before_io(url, payload):
    with patch.object(checker, "http_json_with_headers") as send:
        with pytest.raises(ValueError):
            checker.http_json(url, payload)
    send.assert_not_called()


def test_success_receipt_requires_untruncated_router_input_attestation():
    route = {"router_url": "http://127.0.0.1:11888/v1", "model_alias": "local-inference-11888",
             "route_header_consistent": True, "adapter_identity_verified": True,
             "adapter_id": "primus-inference-router", "adapter_version": "router-contract-v1",
             "request_id": "request-1", "cloud_used": False, "direct_backend_used": False,
             "truncated": False, "evidence_ref": "local-router:test"}
    assert not checker.local_router_route_evidence_is_valid(route)
    route["router_input_integrity"] = "unchunked-v1"
    assert checker.local_router_route_evidence_is_valid(route)
    route["route_evidence_verified"] = True
    receipt = gate.compact_route_receipt({"route_evidence": route}, lane_id="test")
    assert gate.local_route_receipt_valid(receipt)
    receipt.pop("router_input_integrity")
    assert not gate.local_route_receipt_valid(receipt)


@pytest.mark.parametrize("field,value", [
    ("request_id", "unknown"), ("request_id", "  "),
    ("adapter_id", "other-adapter"), ("adapter_version", "other-version"),
])
def test_success_receipt_rejects_ambiguous_request_or_adapter(field, value):
    route = {"router_url": "http://127.0.0.1:11888/v1", "model_alias": "local-inference-11888",
             "route_header_consistent": True, "adapter_identity_verified": True,
             "adapter_id": "primus-inference-router", "adapter_version": "router-contract-v1",
             "request_id": "request-1", "cloud_used": False, "direct_backend_used": False,
             "truncated": False, "evidence_ref": "local-router:test",
             "router_input_integrity": "unchunked-v1", "route_evidence_verified": True}
    route[field] = value
    assert not checker.local_router_route_evidence_is_valid(route)
    assert not gate.local_route_receipt_valid(gate.compact_route_receipt({"route_evidence": route}, lane_id="test"))
