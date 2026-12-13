"""Missing router integrity support must stop the gate before any evidence write."""

import importlib.util
import io
import json
import sys
from pathlib import Path
from urllib.error import HTTPError

import pytest

fixture_path = Path(__file__).with_name("test_lane_source_preflight.py")
spec = importlib.util.spec_from_file_location("router_preflight_fixture", fixture_path)
fixture = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = fixture
spec.loader.exec_module(fixture)
gate = fixture.gate

COUNT = {"binding_token": "abc.def", "count_scope": "next_worker_dispatch",
         "max_completion_tokens": 16, "prompt_tokens": 12}
HEADERS = {"x-inference-route": "worker", "x-inference-adapter-id": "primus-inference-router",
           "x-inference-adapter-version": "router-contract-v1"}


class Response:
    status = 200

    def __init__(self, count=COUNT, headers=HEADERS):
        self.count, self.headers = count, headers

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def getcode(self):
        return self.status

    def read(self, maximum):
        return json.dumps(self.count).encode()[:maximum]


def test_count_interface_preflight_requests_no_generation_and_keeps_binding_private(monkeypatch):
    calls = []

    class Opener:
        def open(self, request, timeout):
            calls.append(request)
            return Response()

    monkeypatch.setattr(gate.urllib.request, "build_opener", lambda *args: Opener())
    result = gate.validate_local_router_review_count_interface()
    assert len(calls) == 1 and calls[0].full_url == "http://127.0.0.1:11888/v1/chat/completions/count_tokens"
    assert calls[0].get_method() == "POST"
    assert calls[0].get_header("X-inference-require-full-prompt") == "true"
    assert json.loads(calls[0].data)["max_tokens"] == 16
    assert result["status"] == "available" and "binding_token" not in result


@pytest.mark.parametrize("change", [
    {"binding_token": ""}, {"count_scope": "other"},
    {"prompt_tokens": 0}, {"max_completion_tokens": 15},
])
def test_bad_count_interface_attestation_is_rejected(monkeypatch, change):
    class Opener:
        def open(self, request, timeout):
            return Response(count={**COUNT, **change})

    monkeypatch.setattr(gate.urllib.request, "build_opener", lambda *args: Opener())
    with pytest.raises(ValueError, match="count interface"):
        gate.validate_local_router_review_count_interface()


@pytest.mark.parametrize("headers", [
    {}, {**HEADERS, "x-inference-route": "cloud"},
    {**HEADERS, "x-inference-adapter-id": "other"},
    {**HEADERS, "x-inference-cloud-required": "true"},
    {**HEADERS, "x-inference-direct-backend": "true"},
])
def test_count_interface_rejects_unverified_or_nonlocal_headers(monkeypatch, headers):
    class Opener:
        def open(self, request, timeout):
            return Response(headers=headers)

    monkeypatch.setattr(gate.urllib.request, "build_opener", lambda *args: Opener())
    with pytest.raises(ValueError, match="count interface"):
        gate.validate_local_router_review_count_interface()


def test_absent_count_interface_is_reported_without_other_requests(monkeypatch):
    calls = []

    class Opener:
        def open(self, request, timeout):
            calls.append(request.full_url)
            raise HTTPError(request.full_url, 404, "missing", {}, io.BytesIO(b"{}"))

    monkeypatch.setattr(gate.urllib.request, "build_opener", lambda *args: Opener())
    with pytest.raises(ValueError, match="count interface.*HTTP 404"):
        gate.validate_local_router_review_count_interface()
    assert len(calls) == 1


def test_missing_interface_stops_main_before_pointer_or_review_dispatch(tmp_path, monkeypatch):
    packet_path, config_path = tmp_path / "packet.json", tmp_path / "config.json"
    packet_path.write_text(json.dumps(fixture._packet(2)))
    config_path.write_text(json.dumps({"lanes": fixture._lanes()}))
    monkeypatch.setattr(gate, "gate_prompt_contract_errors", lambda *args: {})
    monkeypatch.setattr(gate, "validate_local_router_token_capacity", lambda *args: {})
    monkeypatch.setattr(gate, "validate_local_router_review_count_interface",
                        lambda: (_ for _ in ()).throw(ValueError("count interface unavailable")))
    writes = []
    monkeypatch.setattr(gate, "ensure_temporary_evidence_pointer", lambda *args: writes.append(args))
    monkeypatch.setattr(sys, "argv", ["review", "--input", str(packet_path), "--config", str(config_path),
                                      "--output", str(tmp_path / "result.json"), "--raw-dir", str(tmp_path / "raw"),
                                      "--disable-auto-superpowers", "--local"])
    with pytest.raises(SystemExit, match="before evidence-pointer writes.*count interface unavailable"):
        gate.main()
    assert writes == [] and not (tmp_path / "raw").exists()
