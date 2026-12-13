"""An impossible later lane must be detected before any review is dispatched."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

fixture_path = Path(__file__).with_name("test_grumpy_page_aggregation.py")
spec = importlib.util.spec_from_file_location("lane_preflight_fixture", fixture_path)
fixture = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = fixture
spec.loader.exec_module(fixture)
gate = fixture.gate


def _packet(line_count):
    return {
        "TASK": "review source",
        "ACCEPTANCE_CRITERIA": ["source is correct"],
        "DIFF_OR_FILES": [{"path": "module.py", "diff": "def example():\n" + "    # source bytes 0123456789\n" * line_count}],
        "TESTS": ["T1|assertion=example is correct|covers=AC-001|status=PASS"],
        "EVIDENCE": [{"id": "e1", "criterion_id": "AC-001", "test_or_locus": "fixture",
                      "input_boundary": "fixture", "observed_outcome": "pass", "status": "pass",
                      "artifact_ref": "inline:test"}],
        "KNOWN_CONSTRAINTS": ["local only"], "OUT_OF_SCOPE": ["deployment"],
        "PROVENANCE": {"repo_or_scope": "fixture", "base_revision": "a" * 40,
                       "provenance_verified": True, "complete_packet": True},
    }


def _lanes():
    return [{"id": "qwen3_primary_adversarial_checker", "status": "enabled"},
            {"id": gate.SOLID_SNAKE_LANE_ID, "status": "enabled"}]


def test_small_source_fits_every_lane_without_dispatch():
    gate.preflight_all_lane_source_packets(
        _packet(2), _lanes(), 12288, source_pages=[], source_samples=[], source_samples_sha256="")


def test_solid_snake_oversize_stops_main_before_any_dispatch_or_output(tmp_path, monkeypatch):
    packet_path = tmp_path / "packet.json"
    config_path = tmp_path / "config.json"
    output_path = tmp_path / "output" / "result.json"
    raw_dir = tmp_path / "raw"
    packet_path.write_text(json.dumps(_packet(500)))
    config_path.write_text(json.dumps({"lanes": _lanes()}))
    monkeypatch.setattr(gate, "gate_prompt_contract_errors", lambda *args: {})
    monkeypatch.setattr(gate, "validate_local_router_token_capacity", lambda *args: {})
    monkeypatch.setattr(gate, "validate_local_router_review_count_interface", lambda: {"status": "available"})
    dispatches = []
    monkeypatch.setattr(gate.subprocess, "run", lambda *args, **kwargs: dispatches.append(args))
    monkeypatch.setattr(sys, "argv", ["review", "--input", str(packet_path), "--config", str(config_path),
                                      "--output", str(output_path), "--raw-dir", str(raw_dir),
                                      "--disable-auto-superpowers", "--local"])
    with pytest.raises(SystemExit, match="before reviewer dispatch.*solid_snake"):
        gate.main()
    assert dispatches == []
    assert not output_path.exists() and not raw_dir.exists()
