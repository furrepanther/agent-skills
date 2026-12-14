"""The supported read-only model check must pass before any evidence write."""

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

MODEL_CHECK = {
    "status": "ok",
    "route_mode": "local_router_fail_loud",
    "route_scope": "general",
    "worker_model": "local-inference-11888",
    "physical_worker_model": "qwen4-35b-a3b-1m",
    "upstream_status": 200,
}


class Response:
    status = 200

    def __init__(self, payload=MODEL_CHECK):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def getcode(self):
        return self.status

    def read(self, maximum):
        return json.dumps(self.payload).encode()[:maximum]


def test_model_check_uses_supported_read_only_endpoint(monkeypatch):
    calls = []

    class Opener:
        def open(self, request, timeout):
            calls.append((request, timeout))
            return Response()

    monkeypatch.setattr(gate.urllib.request, "build_opener", lambda *args: Opener())
    result = gate.validate_local_router_model_check_interface()
    assert len(calls) == 1
    request, timeout = calls[0]
    assert request.full_url == "http://127.0.0.1:11888/internal/model-check"
    assert request.get_method() == "GET" and request.data is None
    assert request.get_header("Accept") == "application/json"
    assert timeout == 5.0
    assert result == {
        "status": "available",
        "route_mode": "local_router_fail_loud",
        "route_scope": "general",
        "model_alias": "local-inference-11888",
        "physical_worker_model": "qwen4-35b-a3b-1m",
    }


@pytest.mark.parametrize("change", [
    {"status": "degraded"},
    {"route_mode": "cloud_fallback"},
    {"route_scope": "other"},
    {"worker_model": "different-model"},
    {"physical_worker_model": "  "},
    {"upstream_status": 503},
])
def test_model_check_rejects_missing_or_noncanonical_attestation(monkeypatch, change):
    class Opener:
        def open(self, request, timeout):
            return Response({**MODEL_CHECK, **change})

    monkeypatch.setattr(gate.urllib.request, "build_opener", lambda *args: Opener())
    with pytest.raises(ValueError, match="model-check attestation"):
        gate.validate_local_router_model_check_interface()


def test_absent_model_check_fails_closed(monkeypatch):
    calls = []

    class Opener:
        def open(self, request, timeout):
            calls.append(request.full_url)
            raise HTTPError(request.full_url, 404, "missing", {}, io.BytesIO(b"{}"))

    monkeypatch.setattr(gate.urllib.request, "build_opener", lambda *args: Opener())
    with pytest.raises(ValueError, match="model-check returned HTTP 404"):
        gate.validate_local_router_model_check_interface()
    assert calls == ["http://127.0.0.1:11888/internal/model-check"]


def test_missing_model_check_stops_main_before_pointer_or_review_dispatch(tmp_path, monkeypatch):
    packet_path, config_path = tmp_path / "packet.json", tmp_path / "config.json"
    packet_path.write_text(json.dumps(fixture._packet(2)))
    config_path.write_text(json.dumps({"lanes": fixture._lanes()}))
    monkeypatch.setattr(gate, "gate_prompt_contract_errors", lambda *args: {})
    monkeypatch.setattr(gate, "validate_local_router_token_capacity", lambda *args: {})
    monkeypatch.setattr(
        gate,
        "validate_local_router_model_check_interface",
        lambda: (_ for _ in ()).throw(ValueError("model-check unavailable")),
    )
    writes = []
    monkeypatch.setattr(gate, "ensure_temporary_evidence_pointer", lambda *args: writes.append(args))
    monkeypatch.setattr(sys, "argv", [
        "review", "--input", str(packet_path), "--config", str(config_path),
        "--output", str(tmp_path / "result.json"), "--raw-dir", str(tmp_path / "raw"),
        "--disable-auto-superpowers", "--local",
    ])
    with pytest.raises(SystemExit, match="before evidence-pointer writes.*model-check unavailable"):
        gate.main()
    assert writes == [] and not (tmp_path / "raw").exists()
